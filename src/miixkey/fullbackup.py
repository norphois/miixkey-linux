"""Encrypted full backup of everything on the MiixKey drive plus local metadata.

Contents (tar inside an AES-256-GCM envelope, key from scrypt):
  manifest.json, database/*.kdbx, Ducky/*, wallpaper.bin, settings.json, inventory.json

Not included – and impossible to back up by design: passkeys, OpenPGP/PIV
private keys generated on the card, FIDO/card PINs. The manifest lists the
passkey accounts so they can be re-registered on a replacement device.
"""

from __future__ import annotations

import io
import json
import os
import struct
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path

from . import __version__, ducky, inventory, limits
from . import wallpaper as wp
from .settings import Settings, data_dir
from .i18n import _

MAGIC = b"MIIXBAK1"
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 17, 8, 1
MIN_PASSPHRASE = 10


class BackupError(Exception):
    pass


def _key(passphrase: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P).derive(passphrase.encode("utf-8"))


def encrypt(data: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if len(passphrase) < MIN_PASSPHRASE:
        raise BackupError(_("The passphrase must have at least {min_passphrase} characters").format(min_passphrase=MIN_PASSPHRASE))
    salt, nonce = os.urandom(16), os.urandom(12)
    header = MAGIC + struct.pack("<IBB", SCRYPT_N.bit_length() - 1, SCRYPT_R, SCRYPT_P) + salt + nonce
    return header + AESGCM(_key(passphrase, salt)).encrypt(nonce, data, header)


def decrypt(blob: bytes, passphrase: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not blob.startswith(MAGIC):
        raise BackupError(_("Not a MiixKey backup"))
    log_n, r, p = struct.unpack("<IBB", blob[8:14])
    if (2 ** log_n, r, p) != (SCRYPT_N, SCRYPT_R, SCRYPT_P):
        raise BackupError(_("Unsupported backup version"))
    salt, nonce = blob[14:30], blob[30:42]
    try:
        return AESGCM(_key(passphrase, salt)).decrypt(nonce, blob[42:], blob[:42])
    except InvalidTag as exc:
        raise BackupError(_("Wrong passphrase or damaged file")) from exc


@dataclass
class Manifest:
    created: float
    tool_version: str
    device_serial: str
    firmware: str
    nrf_firmware: str
    files: list[str]
    passkey_accounts: list[str]

    @classmethod
    def from_json(cls, raw: bytes) -> "Manifest":
        return cls(**json.loads(raw))


def _add(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mtime = int(time.time())
    info.mode = 0o600
    tar.addfile(info, io.BytesIO(data))


def create(root: Path, device_serial: str, passphrase: str) -> bytes:
    """Collect the drive contents and local metadata into an encrypted blob."""
    st = Settings.load()
    files: dict[str, bytes] = {}
    for p in root.iterdir():
        if p.is_file() and p.suffix.lower() in (".kdbx", ".kdb") and not p.name.startswith("."):
            files[f"database/{p.name}"] = p.read_bytes()
    scripts = root / limits.SCRIPT_DIR_NAME
    for sc in ducky.list_scripts(scripts):
        files[f"Ducky/{sc.name}"] = sc.path.read_bytes()
    if (root / wp.FILE_NAME).is_file():
        files[wp.FILE_NAME] = (root / wp.FILE_NAME).read_bytes()
    files["settings.json"] = Settings.path().read_bytes() if Settings.path().exists() else b"{}"
    recs = inventory.load()
    files["inventory.json"] = inventory.path().read_bytes() if inventory.path().exists() else b"{}"
    accounts = sorted({pk for r in recs.values() if r.device_serial == device_serial for pk in (r.passkeys or [])})
    manifest = Manifest(time.time(), __version__, device_serial, st.firmware_installed, st.nrf_installed,
                        sorted(files), accounts)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        _add(tar, "manifest.json", json.dumps(manifest.__dict__, indent=2, ensure_ascii=False).encode())
        for name, data in files.items():
            _add(tar, name, data)
    return encrypt(buf.getvalue(), passphrase)


def open_backup(blob: bytes, passphrase: str) -> tuple[Manifest, dict[str, bytes]]:
    raw = decrypt(blob, passphrase)
    out: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        for m in tar.getmembers():
            if not m.isfile() or m.name.startswith("/") or ".." in Path(m.name).parts:
                continue   # never trust paths inside an archive
            out[m.name] = tar.extractfile(m).read()
    if "manifest.json" not in out:
        raise BackupError(_("Backup without manifest"))
    return Manifest.from_json(out.pop("manifest.json")), out


def default_dir() -> Path:
    d = data_dir() / "full-backups"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def write(blob: bytes, target: Path) -> Path:
    tmp = target.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)   # private from the start
    with os.fdopen(fd, "wb") as fh:
        fh.write(blob)
    os.replace(tmp, target)
    return target


def restore_items(files: dict[str, bytes], root: Path, scripts: bool, wallpaper: bool,
                  overwrite_scripts: bool = False) -> list[str]:
    """Write scripts and wallpaper back to a drive. Databases go through deploy() (needs the password)."""
    done = []
    if scripts:
        for name, data in files.items():
            if name.startswith("Ducky/"):
                try:
                    ducky.write_script(root / limits.SCRIPT_DIR_NAME, Path(name).name,
                                       data.decode("utf-8", "replace"), overwrite=overwrite_scripts)
                    done.append(name)
                except ducky.ScriptError:
                    pass
    if wallpaper and wp.FILE_NAME in files:
        wp.deploy(files[wp.FILE_NAME], root)
        done.append(wp.FILE_NAME)
    return done


MIGRATION_CHECKLIST = _("Moving to a new / replacement MiixKey\n\n1. New device: update the firmware, set the time zone (Settings → System → Timezone).\n2. USB mode → in the app “Backup & migration → Restore”: restore database, scripts and wallpaper.\n   Then eject the drive so that the device imports the database.\n3. On the device enable “Custom Background” if a wallpaper was restored.\n4. Passkeys can NOT be transferred. For every account in the list below register an additional\n   passkey with the new device (and remove the one of the lost device there).\n5. SSH: create a new FIDO key (SSH page) and add it on the servers; remove the old one.\n6. OpenPGP/PIV: keys generated on the card cannot be copied. Generate new keys or\n   – if available – load them onto the card from your offline backup.\n7. Old device lost? Revoke its passkeys and SSH keys at all services.\n")
