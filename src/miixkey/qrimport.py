"""Read otpauth:// QR codes from an image (file or clipboard) using zbarimg (package 'zbar')."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from . import totp
from .i18n import _


class QrError(Exception):
    pass


def available() -> bool:
    return shutil.which("zbarimg") is not None


def decode_file(path: Path) -> list[str]:
    if not available():
        raise QrError(_("Reading QR codes needs “zbar”:  sudo dnf install zbar"))
    r = subprocess.run(["zbarimg", "--raw", "-q", "-Sdisable", "-Sqrcode.enable", str(path)],
                       capture_output=True, text=True, timeout=30)
    codes = [line.strip() for line in r.stdout.splitlines() if line.strip()]
    if not codes:
        raise QrError(_("No QR code found in the image"))
    return codes


def decode_qimage(image) -> list[str]:
    with tempfile.TemporaryDirectory(prefix="miixkey-qr-") as d:
        p = Path(d) / "qr.png"
        if not image.save(str(p)):
            raise QrError(_("Image could not be processed"))
        return decode_file(p)


def pick_totp(codes: list[str]) -> str:
    """Return the first valid otpauth://totp URI (validated)."""
    for c in codes:
        if c.startswith("otpauth-migration://"):
            raise QrError(_("This is a Google Authenticator export (several accounts). Please use the QR code shown by the website when setting up 2FA."))
        if c.startswith("otpauth://totp/"):
            totp.parse_uri(c)            # raises ValueError if broken
            return c
        if c.startswith("otpauth://hotp/"):
            raise QrError(_("HOTP (counter based) is not supported – only TOTP"))
    raise QrError(_("The QR code contains no TOTP secret (otpauth://totp/…)"))
