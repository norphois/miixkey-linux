"""Copy a KDBX database onto the MiixKey storage safely."""

from __future__ import annotations

import os

from pathlib import Path

from pykeepass import PyKeePass

from . import backup
from . import config as cfg
from . import limits
from . import vault
from .storage import Storage
from .i18n import _


class DeployError(Exception):
    pass


def backup_dir() -> Path:
    """Folder for misc backups (e.g. replaced config files)."""
    from .settings import data_dir
    d = data_dir() / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def deploy(storage: Storage, source: Path, password: str, target_name: str | None = None,
           write_password: bool = True, replace: bool = False,
           reset_config: bool = False, serial: str = "", keep: int = 50, mode: str = "") -> Path:
    """Validate source, back up the existing device database, copy, set config password.

    The firmware supports exactly one database file on the drive.
    """
    if write_password:
        cfg.check_target(storage.root)      # fail before the database is copied to a foreign drive
    kp = vault.open_vault(source, password)
    rep = vault.report(kp)
    data = None
    if rep.blockers and kp.version[0] >= 4:
        # e.g. KeePassXC saved KDBX 4.1: write a converted copy, the source file stays as it is
        import io
        data = vault.device_bytes(kp)
        check = vault.report(PyKeePass(io.BytesIO(data), password=password), file_bytes=len(data))
        if check.blockers:
            raise DeployError(_("Database is not compatible with the device:\n  - ") + "\n  - ".join(check.blockers))
    elif rep.blockers:
        raise DeployError(_("Database is not compatible with the device:\n  - ") + "\n  - ".join(rep.blockers))
    vault.validate_master_password(password)

    mode_file = {"": None, "emergency": "emg.kdbx", "duress": "drs.kdbx"}[mode]
    if mode_file:
        # a mode database lives next to the normal one; only its own file is replaced
        existing = [storage.mode_databases[mode_file]] if mode_file in storage.mode_databases else []
        target_name = mode_file
    else:
        existing = list(storage.databases)
    if existing and not replace:
        raise DeployError(_("There is already a database on the device: ")
                          + ", ".join(p.name for p in existing)
                          + _(" (replace with --replace; a backup is made first)"))
    if write_password and not reset_config:
        if not storage.config_present:
            raise DeployError(_("{storage_config_path_name} is missing on the drive (--reset-config creates it)").format(storage_config_path_name=storage.config_path.name))
        if not cfg.is_valid_layout(cfg.read_config(storage.config_path)):
            raise DeployError(_("{storage_config_path_name} has an invalid format (--reset-config)").format(storage_config_path_name=storage.config_path.name))

    for old in existing:
        try:
            backup.backup_file(old, serial, keep)
        except OSError:
            pass                    # the old file is unreadable (damaged drive) – nothing left to save

    name = target_name or (existing[0].name if len(existing) == 1 else source.name)
    if not name.lower().endswith(".kdbx"):
        name += ".kdbx"
    if name.lower() in limits.MODE_DATABASES and not mode_file:
        raise DeployError(_("{name} is reserved for the {limits_mode_databases_na} – please rename the file for the normal database").format(name=name, limits_mode_databases_na=_(limits.MODE_DATABASES[name.lower()])))
    target = storage.root / name
    cfg.atomic_write(target, data if data is not None else source.read_bytes())

    for old in existing:
        # FAT is case-insensitive: 'EMG.KDBX' and 'emg.kdbx' are the same entry – never delete the new file
        if old.name.casefold() != target.name.casefold():
            old.unlink()

    if write_password:
        cfg.set_password(storage.root, password, reset_invalid=reset_config)
    os.sync()                       # the drive may vanish as soon as USB mode is left
    vault.open_vault(target, password)  # read-back check
    return target
