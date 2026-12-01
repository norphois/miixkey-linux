"""Read and update the password line of MiixKeyConfig.txt.

The firmware reads the KDBX master password from the first line, which starts
with ``Kdbx文件密码(Kdbx file password):``. It imports the database and then
clears that line, so the password only rests on the drive temporarily.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from . import limits
from .i18n import _

PREFIX = limits.CONFIG_PASSWORD_PREFIX.encode("utf-8")


class ConfigError(Exception):
    pass


def read_config(path: Path) -> bytes:
    st = os.lstat(path)
    if not os.path.isfile(path) or os.path.islink(path):
        raise ConfigError(_("{path_name} is not a regular file").format(path_name=path.name))
    if st.st_size > limits.MAX_CONFIG_BYTES:
        raise ConfigError(_("{path_name} is too large").format(path_name=path.name))
    return path.read_bytes()


def has_pending_password(existing: bytes) -> bool:
    """True if a password is still waiting on the first line."""
    if not existing.startswith(PREFIX):
        return False
    rest = existing[len(PREFIX):]
    first = rest.split(b"\n", 1)[0].rstrip(b"\r")
    return bool(first)


def format_config(existing: bytes, password: str) -> bytes:
    if not password:
        raise ConfigError(_("The KDBX master password must not be empty"))
    pw = password.encode("utf-8")
    if any(b in pw for b in (b"\r", b"\n", b"\0")):
        raise ConfigError(_("The password must not contain a line break or a NUL character"))
    try:
        existing.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(_("MiixKeyConfig.txt is not UTF-8 encoded")) from exc
    if not existing.startswith(PREFIX):
        raise ConfigError(_("MiixKeyConfig.txt does not contain the expected password line"))
    rest = existing[len(PREFIX):]
    nl = rest.find(b"\n")
    if nl < 0:
        raise ConfigError(_("The first line of MiixKeyConfig.txt is not terminated"))
    line_break = nl - 1 if nl > 0 and rest[nl - 1:nl] == b"\r" else nl
    updated = PREFIX + pw + rest[line_break:]
    if len(updated) > limits.MAX_CONFIG_BYTES:
        raise ConfigError(_("The updated MiixKeyConfig.txt would be too large"))
    return updated


def atomic_write(target: Path, data: bytes) -> None:
    """Write via a temporary file in the same directory, fsync, then rename."""
    tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        dfd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def template() -> bytes:
    """Fresh config, byte-identical to what firmware writes after an import."""
    return PREFIX + (
        "\n"
        "注意!!!上面填写的密码在设备读取后文件会被删除覆盖!!!\n"
        "Warning!!! The password entered above will result in the file being deleted "
        "and overwritten after it is read by the device!!!\n"
        "请妥善保管好你的kdbx密码库密码!!!\n"
        "Please securely keep your KDBX password database password!!!\n"
    ).encode("utf-8")


def is_valid_layout(existing: bytes) -> bool:
    return existing.startswith(PREFIX) and b"\n" in existing[len(PREFIX):]


# Writing the master password in plain text is only allowed onto a connected, recognised and
# user-confirmed MiixKey (FAT drive). Tests switch this off for temporary directories.
REQUIRE_DEVICE = True


def check_target(root: Path) -> None:
    """Raise ConfigError unless `root` is the drive of a trusted MiixKey."""
    if not REQUIRE_DEVICE:
        return
    from . import storage
    from .settings import Settings
    s = storage.device_storage(root)
    if s is None:
        raise ConfigError(_("{root} is not a connected MiixKey (USB device with FAT drive). The database password is only written to the real device.").format(root=root))
    if not Settings.load().is_trusted(s.serial):
        raise ConfigError(_("The MiixKey with serial number {s_serial_or} has not been confirmed as your device yet. Confirm it in the app (question when plugging in) or: miixkey trust").format(s_serial_or=s.serial or '?'))


def set_password(root: Path, password: str, reset_invalid: bool = False) -> bool:
    """Write the import password. Returns True if an invalid file was replaced.

    The old file is deliberately not backed up: it may itself contain a
    plaintext password, and its regular content is the known firmware template.
    """
    check_target(root)
    target = root / limits.CONFIG_FILE_NAME
    previous = read_config(target) if target.exists() else b""
    was_reset = False
    base = previous
    if not is_valid_layout(previous):
        if not reset_invalid:
            raise ConfigError(_("MiixKeyConfig.txt does not have the expected format (the first line must start with 'Kdbx文件密码(Kdbx file password):'). Rewrite it with --reset-config."))
        was_reset = True
        base = template()
    updated = format_config(base, password)
    if target.exists() and read_config(target) != previous:
        raise ConfigError(_("MiixKeyConfig.txt was changed in the meantime, please try again"))
    atomic_write(target, updated)
    return was_reset
