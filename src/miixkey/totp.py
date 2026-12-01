"""TOTP (RFC 6238) codes from KeePass entries.

Supported storage formats:
* ``otp`` attribute with an ``otpauth://totp/...`` URI (KeePassXC, KeePass 2.x via plugin)
* KeePassXC legacy fields ``TOTP Seed`` + ``TOTP Settings`` ("30;6" or "30;S" for Steam)
* KeePass 2.47+ native fields ``TimeOtp-Secret-Base32`` / ``TimeOtp-Period`` / ``TimeOtp-Length``
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import struct
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlparse
from .i18n import _

STEAM_CHARS = "23456789BCDFGHJKMNPQRTVWXY"
ALGOS = {"SHA1": hashlib.sha1, "SHA256": hashlib.sha256, "SHA512": hashlib.sha512}


@dataclass
class TotpSpec:
    secret: bytes
    digits: int = 6
    period: int = 30
    algorithm: str = "SHA1"
    steam: bool = False
    issuer: str = ""
    account: str = ""

    def code(self, at: float | None = None) -> str:
        return totp(self, at)

    def remaining(self, at: float | None = None) -> int:
        now = time.time() if at is None else at
        return self.period - int(now) % self.period


def b32decode(secret: str) -> bytes:
    s = secret.replace(" ", "").replace("-", "").upper()
    s += "=" * (-len(s) % 8)
    return base64.b32decode(s)


def hotp(key: bytes, counter: int, digits: int = 6, algorithm: str = "SHA1", steam: bool = False) -> str:
    mac = hmac.new(key, struct.pack(">Q", counter), ALGOS[algorithm]).digest()
    off = mac[-1] & 0x0F
    value = struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF
    if steam:
        out = ""
        for _x in range(5):
            out += STEAM_CHARS[value % len(STEAM_CHARS)]
            value //= len(STEAM_CHARS)
        return out
    return str(value % (10 ** digits)).zfill(digits)


def totp(spec: TotpSpec, at: float | None = None) -> str:
    now = time.time() if at is None else at
    return hotp(spec.secret, int(now) // spec.period, spec.digits, spec.algorithm, spec.steam)


def parse_uri(uri: str) -> TotpSpec:
    u = urlparse(uri.strip())
    if u.scheme != "otpauth" or u.netloc.lower() != "totp":
        raise ValueError(_("not an otpauth://totp URI"))
    q = {k.lower(): v[0] for k, v in parse_qs(u.query).items()}
    label = unquote(u.path.lstrip("/"))
    issuer, _x, account = label.partition(":") if ":" in label else ("", "", label)
    algo = q.get("algorithm", "SHA1").upper()
    if algo not in ALGOS:
        raise ValueError(_("unsupported algorithm {algo}").format(algo=algo))
    steam = q.get("encoder", "").lower() == "steam"
    return TotpSpec(b32decode(q["secret"]), 5 if steam else int(q.get("digits", 6)),
                    int(q.get("period", 30)), algo, steam, q.get("issuer", issuer), account)


def from_fields(fields: dict[str, str]) -> TotpSpec | None:
    """Find TOTP data among an entry's string fields (any supported format)."""
    if fields.get("otp"):
        try:
            return parse_uri(fields["otp"])
        except (ValueError, KeyError):
            pass
    if fields.get("TOTP Seed"):
        period, digits, steam = 30, 6, False
        settings = fields.get("TOTP Settings", "")
        if settings:
            p, _x, d = settings.partition(";")
            period = int(p or 30)
            if d.upper() == "S":
                steam, digits = True, 5
            elif d:
                digits = int(d)
        return TotpSpec(b32decode(fields["TOTP Seed"]), digits, period, steam=steam)
    if fields.get("TimeOtp-Secret-Base32"):
        algo = fields.get("TimeOtp-Algorithm", "HMAC-SHA-1").replace("HMAC-", "").replace("-", "")
        return TotpSpec(b32decode(fields["TimeOtp-Secret-Base32"]),
                        int(fields.get("TimeOtp-Length", 6)), int(fields.get("TimeOtp-Period", 30)),
                        algo if algo in ALGOS else "SHA1")
    return None


@dataclass
class TotpEntry:
    title: str
    username: str
    group: str
    spec: TotpSpec


def entries_with_totp(kp) -> list[TotpEntry]:
    out = []
    for e in kp.entries:
        fields = dict(e.custom_properties or {})
        if getattr(e, "otp", None):
            fields["otp"] = e.otp
        try:
            spec = from_fields(fields)
        except Exception:
            spec = None
        if spec:
            out.append(TotpEntry(e.title or e.username or _("(untitled)"), e.username or "",
                                 "/".join(e.path[:-1] or []), spec))
    out.sort(key=lambda x: x.title.lower())
    return out
