"""2FA / passkey recommendations from the public 2fa.directory and passkeys.directory lists.

Only the public lists are downloaded (cached for 7 days); nothing about the
user's entries leaves the computer – matching happens locally.
"""

from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import urlparse

from . import __version__
from .settings import cache_dir
from .i18n import _

TFA_URL = "https://api.2fa.directory/v3/all.json"
PASSKEY_URL = "https://passkeys-api.2fa.directory/v1/all.json"
MAX_AGE = 7 * 86400


@dataclass
class Service:
    name: str
    domain: str
    tfa: list[str] = field(default_factory=list)        # totp, u2f, sms, email, …
    passkey_login: bool = False                          # passwordless
    passkey_mfa: bool = False                            # passkey/security key as second factor
    documentation: str = ""


@dataclass
class Suggestion:
    title: str
    domain: str
    service: Service
    has_totp: bool
    actions: list[str]


def _fetch(url: str, name: str):
    p = cache_dir() / name
    try:
        if p.exists() and time.time() - p.stat().st_mtime < MAX_AGE:
            return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    req = urllib.request.Request(url, headers={"User-Agent": f"miixkey-linux/{__version__}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.load(resp)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data), encoding="utf-8")
    return data


def build_index(tfa_data, passkey_data) -> dict[str, Service]:
    idx: dict[str, Service] = {}
    for name, e in tfa_data:
        svc = Service(name, e["domain"], list(e.get("tfa", [])), documentation=e.get("documentation", ""))
        for d in [e["domain"], *e.get("additional-domains", [])]:
            idx[d.lower()] = svc
    for domain, e in (passkey_data or {}).items():
        svc = idx.get(domain.lower())
        if svc is None:
            svc = Service(domain, domain, documentation=e.get("documentation", ""))
            idx[domain.lower()] = svc
        svc.passkey_login = svc.passkey_login or e.get("passwordless") in ("supported", "allowed")
        svc.passkey_mfa = svc.passkey_mfa or e.get("mfa") in ("supported", "allowed")
        if not svc.documentation:
            svc.documentation = e.get("documentation", "")
    return idx


def load_index() -> dict[str, Service]:
    return build_index(_fetch(TFA_URL, "2fa-directory.json"), _fetch(PASSKEY_URL, "passkeys-directory.json"))


def host_of(url: str) -> str:
    if not url:
        return ""
    u = urlparse(url if "://" in url else f"https://{url}")
    return (u.hostname or "").lower().removeprefix("www.")


SECOND_LEVEL = {"co.uk", "org.uk", "ac.uk", "com.au", "net.au", "co.jp", "co.nz", "com.br", "co.za", "com.mx",
                "co.in", "com.tr", "com.cn", "co.kr", "com.sg", "com.hk"}


def registrable(host: str) -> str:
    parts = host.split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in SECOND_LEVEL:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def lookup(idx: dict[str, Service], host: str) -> Service | None:
    """Match host, parent domains, sibling services of the same site, then the .com variant of ccTLDs."""
    parts = host.split(".")
    for i in range(len(parts) - 1):
        svc = idx.get(".".join(parts[i:]))
        if svc:
            return svc
    base = registrable(host)
    siblings = sorted((d for d in idx if d.endswith("." + base)), key=lambda d: (d.count("."), d))
    if siblings:                     # e.g. accounts.google.com → mail.google.com (same Google account)
        from dataclasses import replace
        svc = idx[siblings[0]]
        return replace(svc, name=_("{base_split_0_capitalize} (via {svc_name})").format(base_split_0_capitalize=base.split('.')[0].capitalize(), svc_name=svc.name))
    label, _x, tld = base.partition(".")
    if len(tld) == 2 and tld != "co":      # country domain: paypal.ch → paypal.com
        alt = f"{label}.com"
        if alt != host:
            return lookup(idx, alt)
    return None


def suggestions(kp, idx: dict[str, Service]) -> list[Suggestion]:
    out = []
    seen = set()
    for e in kp.entries:
        if e.is_a_history_entry:
            continue
        host = host_of(e.url or "")
        svc = lookup(idx, host) if host else None
        if not svc or (svc.domain, e.username) in seen:
            continue
        seen.add((svc.domain, e.username))
        has_totp = bool(e.otp)
        actions = []
        if svc.passkey_login:
            actions.append(_("Set up passkey sign-in (without password) with the MiixKey"))
        elif svc.passkey_mfa or "u2f" in svc.tfa:
            actions.append(_("Register the MiixKey as a security key (second factor)"))
        if "totp" in svc.tfa and not has_totp:
            actions.append(_("Enable TOTP (store the code in the MiixKey)"))
        if actions:
            out.append(Suggestion(e.title or host, svc.domain, svc, has_totp, actions))
    out.sort(key=lambda s: (not s.service.passkey_login, s.title.lower()))
    return out
