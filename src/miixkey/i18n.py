"""Translations. Source language is English; catalogues live in locale/<lang>.po.

The language follows the operating system (LANGUAGE, LC_ALL, LC_MESSAGES, LANG – KDE
and GNOME set these). It can be overridden with MIIXKEY_LANG or the "language" setting.
The language is fixed at the first import, because module-level texts are translated
when the modules are imported; changing it in the settings takes effect after a restart.

The .po files are parsed directly (no compiled .mo needed): they are small and this
keeps building and testing free of extra tools.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

SUPPORTED = ("en", "de", "fr", "it")
NAMES = {"en": "English", "de": "Deutsch", "fr": "Français", "it": "Italiano"}
DEFAULT = "en"
LOCALE_DIR = Path(__file__).resolve().parent / "locale"


def _unquote(s: str) -> str:
    s = s.strip()
    if len(s) < 2 or s[0] != '"' or s[-1] != '"':
        raise ValueError(f"bad po string: {s!r}")
    out, i, body = [], 0, s[1:-1]
    esc = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "r": "\r"}
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            out.append(esc.get(body[i + 1], body[i + 1]))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def parse_po(text: str) -> dict[str, str]:
    """msgid -> msgstr for all translated, non-fuzzy entries (entries are separated by blank lines)."""
    catalog: dict[str, str] = {}
    entry: dict = {}

    def flush() -> None:
        mid, mstr = entry.get("msgid"), entry.get("msgstr")
        if mid and mstr and not entry.get("fuzzy"):
            catalog[mid] = mstr
        entry.clear()

    field = None
    for raw in text.splitlines() + [""]:
        line = raw.strip()
        if not line:
            flush()
            field = None
            continue
        if line.startswith("#"):
            if line.startswith("#,") and "fuzzy" in line:
                entry["fuzzy"] = True
            continue
        if line.startswith("msgid "):
            if "msgstr" in entry:          # entries without a blank line in between
                fuzzy = False
                flush()
                entry["fuzzy"] = fuzzy
            entry["msgid"], field = _unquote(line[6:]), "msgid"
        elif line.startswith("msgstr "):
            entry["msgstr"], field = _unquote(line[7:]), "msgstr"
        elif line.startswith('"') and field:
            entry[field] += _unquote(line)
    return catalog


def _setting_language() -> str:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    try:
        value = json.loads((base / "miixkey" / "settings.json").read_text(encoding="utf-8")).get("language", "")
    except (OSError, ValueError, AttributeError):
        return ""
    return value if value in SUPPORTED else ""


def _from_env() -> str:
    candidates: list[str] = []
    if os.environ.get("LANGUAGE"):
        candidates += os.environ["LANGUAGE"].split(":")
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(var):
            candidates.append(os.environ[var])
    for c in candidates:
        code = c.split(".")[0].split("@")[0].split("_")[0].lower()
        if code in ("c", "posix", ""):
            continue
        if code in SUPPORTED:
            return code
    return ""


def detect() -> str:
    forced = os.environ.get("MIIXKEY_LANG", "").strip().lower()
    if forced in SUPPORTED:
        return forced
    return _setting_language() or _from_env() or DEFAULT


LANG = detect()
_catalog: dict[str, str] = {}


def load(lang: str) -> dict[str, str]:
    if lang == "en":
        return {}
    try:
        return parse_po((LOCALE_DIR / f"{lang}.po").read_text(encoding="utf-8"))
    except OSError:
        return {}


_catalog = load(LANG)


def _(text: str) -> str:
    """Translate an English source text."""
    return _catalog.get(text, text)


def N_(text: str) -> str:
    """Mark for extraction only (translated later with _())."""
    return text


def qt_translators(app) -> list:
    """Install Qt's own translations (standard buttons such as Yes/No/Cancel)."""
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    out = []
    if LANG == "en":
        return out
    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    for name in ("qtbase",):
        tr = QTranslator(app)
        if tr.load(QLocale(LANG), name, "_", path):
            app.installTranslator(tr)
            out.append(tr)
    QLocale.setDefault(QLocale(LANG))
    return out
