"""Password health check: duplicates, weak, empty, old, device limits, optional Have I Been Pwned.

HIBP uses the k-anonymity range API: only the first 5 hex characters of the
SHA-1 hash leave this computer (with response padding); never the password.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
import re
import urllib.request
from dataclasses import dataclass, field

from . import __version__, limits, vault
from .i18n import _

COMMON = {
    "123456", "123456789", "12345678", "password", "qwerty", "123123", "111111", "abc123", "1234567", "passwort",
    "password1", "12345", "1234567890", "000000", "iloveyou", "1q2w3e4r", "qwertz", "hallo123", "admin", "welcome",
    "letmein", "monkey", "dragon", "football", "baseball", "master", "sunshine", "princess", "shadow", "superman",
    "michael", "qwerty123", "654321", "666666", "121212", "secret", "geheim", "test", "test123", "schalke04",
}
KEYBOARD_RUNS = ("qwertzuiop", "asdfghjkl", "yxcvbnm", "qwertyuiop", "zxcvbnm", "1234567890", "abcdefghijklmnopqrstuvwxyz")
COMMON_WORDS = (
    "passwort", "password", "kennwort", "geheim", "secret", "hallo", "hello", "admin", "welcome", "willkommen",
    "sommer", "summer", "winter", "herbst", "autumn", "fruehling", "frühling", "spring", "januar", "februar",
    "maerz", "märz", "april", "juni", "juli", "august", "september", "oktober", "november", "dezember",
    "love", "liebe", "schatz", "monkey", "dragon", "master", "football", "fussball", "bayern", "schalke",
    "berlin", "zuerich", "zürich", "schweiz", "deutschland", "test", "qwertz", "qwerty", "login", "user",
)
WEAK_BITS = 50
OLD_DAYS = 2 * 365


@dataclass
class Finding:
    title: str
    group: str
    kind: str      # "leer" | "schwach" | "doppelt" | "alt" | "zu lang" | "geleakt"
    detail: str
    severity: int  # 3 high, 2 medium, 1 low


@dataclass
class Report:
    total: int
    findings: list[Finding] = field(default_factory=list)

    def by_kind(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.findings:
            out[f.kind] = out.get(f.kind, 0) + 1
        return out


def entropy_bits(pw: str) -> float:
    """Rough strength estimate: charset × length, penalised for common patterns."""
    if not pw:
        return 0.0
    low = pw.lower()
    if low in COMMON or re.sub(r"\d+$", "", low) in COMMON:
        return 8.0
    pool = 0
    pool += 26 if re.search(r"[a-z]", pw) else 0
    pool += 26 if re.search(r"[A-Z]", pw) else 0
    pool += 10 if re.search(r"\d", pw) else 0
    pool += 33 if re.search(r"[^A-Za-z0-9]", pw) else 0
    pool += 50 if re.search(r"[^\x00-\x7f]", pw) else 0
    # collapse repeats and keyboard/alphabet runs before measuring length
    eff = re.sub(r"(.)\1{2,}", r"\1", pw)
    length = len(eff)
    lowered = eff.lower()
    for word in COMMON_WORDS:                      # dictionary words count like ~2 characters
        if len(word) >= 4 and word in lowered:
            length -= len(word) - 2
            lowered = lowered.replace(word, "")
    if re.search(r"(19|20)\d\d", eff):              # years are highly predictable
        length -= 2
    for run in KEYBOARD_RUNS:
        # subtract only the longest matching run (≥ 4 chars) once per keyboard row
        best = next((n for n in range(len(run), 3, -1)
                     if any(run[i:i + n] in lowered for i in range(len(run) - n + 1))), 0)
        if best:
            length -= best - 2
    return max(length, 1) * math.log2(max(pool, 2))


def analyze(kp, now: dt.datetime | None = None, bad_chars: str = "") -> Report:
    now = now or dt.datetime.now(dt.timezone.utc)
    entries = [e for e in kp.entries if not e.is_a_history_entry
               and not (kp.recyclebin_group and e.group and e.group.uuid == kp.recyclebin_group.uuid)]
    rep = Report(len(entries))
    seen: dict[str, list] = {}
    for e in entries:
        title = e.title or e.username or _("(untitled)")
        group = "/".join(e.path[:-1] or [])
        pw = e.password or ""
        if not pw:
            rep.findings.append(Finding(title, group, _("empty"), _("no password"), 2))
            continue
        seen.setdefault(pw, []).append(e)
        bits = entropy_bits(pw)
        if bits < WEAK_BITS:
            rep.findings.append(Finding(title, group, "schwach", _("≈{bits:.0f} bits (recommended ≥ 60)").format(bits=bits),
                                        3 if bits < 30 else 2))
        wrong = sorted(set(pw) & set(bad_chars)) if bad_chars else []
        if wrong:
            rep.findings.append(Finding(title, group, _("Keyboard"), _("contains characters the device types wrongly here: {join_wrong}").format(join_wrong=''.join(wrong)), 2))
        if vault.utf8_len(pw) > limits.MAX_PASSWORD_BYTES:
            rep.findings.append(Finding(title, group, _("too long"), _("longer than 127 bytes – the device cannot type it"), 2))
        mt = e.mtime
        if mt and (now - mt).days > OLD_DAYS:
            rep.findings.append(Finding(title, group, "alt", _("unchanged for {now_mt_days_365} years").format(now_mt_days_365=(now - mt).days // 365), 1))
    for pw, group_entries in seen.items():
        if len(group_entries) > 1:
            names = ", ".join(sorted({x.title or x.username or "?" for x in group_entries}))
            for x in group_entries:
                rep.findings.append(Finding(x.title or x.username or _("(untitled)"), "/".join(x.path[:-1] or []),
                                            _("duplicate"), _("same password as: {names}").format(names=names), 3))
    rep.findings.sort(key=lambda f: (-f.severity, f.kind, f.title.lower()))
    return rep


def hibp_count(password: str, opener=urllib.request.urlopen) -> int:
    sha = hashlib.sha1(password.encode("utf-8")).hexdigest().upper()
    prefix, suffix = sha[:5], sha[5:]
    req = urllib.request.Request(f"https://api.pwnedpasswords.com/range/{prefix}",
                                 headers={"Add-Padding": "true", "User-Agent": f"miixkey-linux/{__version__}"})
    with opener(req, timeout=15) as resp:
        for line in resp.read().decode().splitlines():
            h, _x, count = line.partition(":")
            if h == suffix:
                return int(count)
    return 0


def check_hibp(kp, opener=urllib.request.urlopen, progress=None) -> list[Finding]:
    entries = [e for e in kp.entries if not e.is_a_history_entry and e.password]
    cache: dict[str, int] = {}
    out = []
    for i, e in enumerate(entries):
        if e.password not in cache:
            cache[e.password] = hibp_count(e.password, opener)
        n = cache[e.password]
        if n:
            out.append(Finding(e.title or e.username or _("(untitled)"), "/".join(e.path[:-1] or []), "geleakt",
                               _("in {n:,} known data breaches").format(n=n).replace(",", "'"), 3))
        if progress:
            progress(i + 1, len(entries))
    return out


def generate(length: int = 20, symbols: bool = True, avoid_ambiguous: bool = True, exclude: str = "") -> str:
    """Password generator safe for the MiixKey keyboard output (no dead-key characters ´ ` ^ ¨ ~)."""
    import secrets
    length = max(8, min(length, limits.MAX_PASSWORD_BYTES))
    letters = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ" if avoid_ambiguous else \
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    digits = "23456789" if avoid_ambiguous else "0123456789"
    syms = "!#$%&*+-=?@_.,:;" if symbols else ""
    letters = "".join(c for c in letters if c not in exclude)
    digits = "".join(c for c in digits if c not in exclude)
    syms = "".join(c for c in syms if c not in exclude)
    alphabet = letters + digits + syms
    while True:
        pw = "".join(secrets.choice(alphabet) for _x in range(length))
        if (any(c.islower() for c in pw) and any(c.isupper() for c in pw) and any(c.isdigit() for c in pw)
                and (not syms or any(c in syms for c in pw))):
            return pw
