"""Import passwords from Bitwarden, Chrome/Chromium/Edge, Firefox, KeePassXC CSV and generic CSV.

All parsing is local. Records are fitted to the MiixKey limits on import
(overlong titles are shortened; other overlong fields are reported).
"""

from __future__ import annotations

import csv
import io
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from . import limits, vault
from .i18n import _


@dataclass
class Record:
    title: str
    username: str = ""
    password: str = ""
    url: str = ""
    notes: str = ""
    otp: str = ""
    group: str = ""


@dataclass
class ImportResult:
    fmt: str
    imported: int = 0
    duplicates: int = 0
    shortened: list[str] = field(default_factory=list)
    too_long: list[str] = field(default_factory=list)
    skipped_empty: int = 0


ALIASES = {
    "title": ("title", "name", "titel", "account", "site", "eintrag"),
    "username": ("username", "user", "login", "login_username", "benutzername", "email", "e-mail", "user name"),
    "password": ("password", "pass", "login_password", "passwort", "kennwort", "pwd"),
    "url": ("url", "uri", "login_uri", "website", "web site", "adresse", "origin"),
    "notes": ("notes", "note", "notizen", "comment", "comments", "extra"),
    "otp": ("totp", "otp", "login_totp", "otpauth", "one-time password"),
    "group": ("group", "folder", "grouping", "gruppe", "ordner", "category"),
}


def _title_from_url(url: str) -> str:
    host = urlparse(url if "://" in url else f"https://{url}").hostname or url
    return host.removeprefix("www.")


def detect(header: list[str]) -> str:
    h = [c.strip().lower() for c in header]
    if {"login_uri", "login_username", "login_password"} <= set(h):
        return "Bitwarden-CSV"
    if h[:5] == ["name", "url", "username", "password", "note"] or h[:4] == ["name", "url", "username", "password"]:
        return "Chrome/Edge-CSV"
    if {"url", "username", "password", "httprealm"} <= set(h):
        return "Firefox-CSV"
    if {"group", "title", "username", "password", "url"} <= set(h):
        return "KeePassXC-CSV"
    return "CSV"


def parse_csv(text: str) -> tuple[str, list[Record]]:
    text = text.lstrip("﻿")
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return "CSV", []
    header = rows[0]
    fmt = detect(header)
    lower = [c.strip().lower() for c in header]
    idx = {}
    for key, names in ALIASES.items():
        for n in names:
            if n in lower:
                idx[key] = lower.index(n)
                break
    if "password" not in idx:
        raise ValueError(_("No password column found"))
    out = []
    for row in rows[1:]:
        if not any(c.strip() for c in row):
            continue
        get = lambda k: row[idx[k]].strip() if k in idx and idx[k] < len(row) else ""  # noqa: E731
        if fmt == "Bitwarden-CSV" and (row[lower.index("type")] if "type" in lower else "login") != "login":
            continue
        url = get("url")
        title = get("title") or _title_from_url(url) if url else get("title")
        group = get("group").replace("\\", "/").strip("/")
        out.append(Record(title or get("username") or _("(untitled)"), get("username"), get("password"),
                          url, get("notes"), get("otp"), group))
    return fmt, out


def parse_bitwarden_json(text: str) -> list[Record]:
    data = json.loads(text)
    if data.get("encrypted"):
        raise ValueError(_("Encrypted Bitwarden export – please export unencrypted (JSON)"))
    folders = {f["id"]: f["name"] for f in data.get("folders", [])}
    out = []
    for it in data.get("items", []):
        login = it.get("login") or {}
        if it.get("type") not in (None, 1) or not login:
            continue
        uris = login.get("uris") or []
        out.append(Record(it.get("name") or _("(untitled)"), login.get("username") or "", login.get("password") or "",
                          (uris[0].get("uri") if uris else "") or "", it.get("notes") or "",
                          login.get("totp") or "", folders.get(it.get("folderId"), "")))
    return out


def load(path: Path) -> tuple[str, list[Record]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if path.suffix.lower() == ".json" or text.lstrip().startswith("{"):
        return "Bitwarden-JSON", parse_bitwarden_json(text)
    return parse_csv(text)


def _otp_uri(otp: str, title: str) -> str:
    if not otp:
        return ""
    if otp.startswith("otpauth://"):
        return otp
    secret = otp.replace(" ", "").upper()
    return f"otpauth://totp/{title.replace(':', ' ')}?secret={secret}"


def import_records(kp, records: list[Record], fmt: str, base_group: str | None = None) -> ImportResult:
    """Add records to an opened database below a new group 'Import <format> <date>'."""
    res = ImportResult(fmt)
    existing = {(e.title, e.username, e.url, e.password) for e in kp.entries}
    base = kp.add_group(kp.root_group, base_group or f"Import {fmt} {time.strftime('%Y-%m-%d')}")
    groups = {"": base}
    for r in records:
        if not (r.password or r.username):
            res.skipped_empty += 1
            continue
        title = r.title
        if vault.utf8_len(title) > limits.MAX_TITLE_BYTES:
            title = vault.truncate_utf8(title, limits.MAX_TITLE_BYTES)
            res.shortened.append(title)
        if (title, r.username, r.url, r.password) in existing:
            res.duplicates += 1
            continue
        g = groups.get(r.group)
        if g is None:
            parent = base
            for part in [p for p in r.group.split("/") if p]:
                child = next((x for x in parent.subgroups if x.name == part), None)
                parent = child or kp.add_group(parent, part)
            groups[r.group] = g = parent
        e = kp.add_entry(g, title, r.username, r.password, url=r.url or None, notes=r.notes or None,
                         force_creation=True)
        if r.otp:
            e.otp = _otp_uri(r.otp, title)
        for name, val, lim in ((_("User name"), r.username, limits.MAX_USERNAME_BYTES),
                               (_("Password"), r.password, limits.MAX_PASSWORD_BYTES),
                               ("URL", r.url, limits.MAX_URL_BYTES)):
            if vault.utf8_len(val) > lim:
                res.too_long.append(f"{title}: {name}")
        existing.add((title, r.username, r.url, r.password))
        res.imported += 1
    return res


# ---------------------------------------------------------------- device temp.csv
TEMP_HEADER = "id,title,username,password,url,notes"


def read_temp_csv(path: Path) -> list[Record]:
    """Entries created on the device ("New" → "Save Temp"). The file holds plaintext passwords."""
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return []
    header = [c.strip().lower() for c in rows[0]]
    if "password" not in header:
        raise ValueError(_("temp.csv has an unexpected format"))
    col = {name: header.index(name) for name in header}
    out = []
    for row in rows[1:]:
        if not any(c.strip() for c in row):
            continue
        get = lambda k: row[col[k]] if k in col and col[k] < len(row) else ""  # noqa: E731
        title = get("title") or _title_from_url(get("url")) if get("url") else get("title")
        out.append(Record(title or get("username") or _("(from MiixKey)"), get("username"), get("password"),
                          get("url"), get("notes")))
    return out


def clear_temp_csv(path: Path) -> None:
    """Keep only the header line (the device recreates the file anyway)."""
    first = TEMP_HEADER
    try:
        first = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()[0] or TEMP_HEADER
    except (OSError, IndexError):
        pass
    from .config import atomic_write
    atomic_write(path, (first + "\n").encode("utf-8"))


def import_temp(kp, path: Path) -> ImportResult:
    recs = read_temp_csv(path)
    return import_records(kp, recs, "MiixKey", base_group=f"Vom MiixKey {time.strftime('%Y-%m-%d %H%M')}")
