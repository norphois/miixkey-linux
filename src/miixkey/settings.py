"""Persistent user settings (~/.config/miixkey/settings.json). No secrets."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


def config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "miixkey"


def data_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "miixkey"


def cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "miixkey"


def harden_permissions() -> None:
    """Private files only: umask 077 and tighten what older versions created (0755/0644)."""
    os.umask(0o077)
    for d in (config_dir(), data_dir(), cache_dir()):
        if not d.is_dir() or d.is_symlink():
            continue
        for root, dirs, files in os.walk(d):
            for name in dirs:
                p = os.path.join(root, name)
                if not os.path.islink(p):
                    os.chmod(p, 0o700)
            for name in files:
                p = os.path.join(root, name)
                if not os.path.islink(p):
                    os.chmod(p, 0o600)
        os.chmod(d, 0o700)


@dataclass
class Settings:
    kdbx_source: str = ""             # KeePassXC database to keep in sync with the device
    auto_backup: bool = True          # back up the device database whenever storage mounts
    backup_keep: int = 50             # number of distinct backups kept per device
    auto_mount: bool = True           # mount MiixKey storage automatically
    auto_timesync: bool = True        # send time when the NCM interface appears (GUI)
    device_timezone: str = ""         # what the user set on the device, e.g. "+0100"
    firmware_installed: str = ""      # e.g. "1.5.2" (the device does not report it over USB)
    nrf_installed: str = ""           # NRF52840 firmware (shown in ChameleonUltraGUI), e.g. "1.4.2"
    firmware_check: bool = True       # look for new firmware on GitHub at most once a day
    firmware_last_check: float = 0.0
    password_memory: str = "session"      # never | session | wallet
    password_idle_minutes: int = 15
    autostart_initialized: bool = False
    full_backup_last: float = 0.0       # time of the last encrypted full backup
    backup_reminder_days: int = 30      # remind to make a full backup (0 = off)
    backup_reminded: float = 0.0
    language: str = ""                # "" = like the system; en/de/fr/it
    keyboard_tested: bool = False
    keyboard_test_layout: str = ""
    keyboard_device_layout: str = ""     # legacy: layout inferred from the last test of either kind
    keyboard_password_layout: str = ""   # how the device types passwords ("Deutsch", "Englisch (US)", …)
    keyboard_script_layout: str = ""     # how it types Ducky scripts – firmware may always use US here
    script_bad_chars: str = ""           # characters scripts type wrong on this computer
    emergency_sheet_created: bool = False
    setup_done: dict = field(default_factory=dict)        # manual ticks of the setup assistant
    bad_chars: str = ""                  # characters the device types wrong on this computer (keyboard test)
    lock_on_unplug: bool = False
    lock_delay: int = 5
    device_names: dict = field(default_factory=dict)
    trusted_devices: list = field(default_factory=list)   # serials the user confirmed as own MiixKey
    sync_state: dict = field(default_factory=dict)        # serial -> {"src": sha256, "dev": sha256}

    @classmethod
    def path(cls) -> Path:
        return config_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        try:
            raw = json.loads(cls.path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        s = cls(**{k: v for k, v in raw.items() if k in known})
        from .kbdtest import layout_code               # German labels of older versions -> codes
        for f in ("keyboard_password_layout", "keyboard_script_layout", "keyboard_device_layout"):
            setattr(s, f, layout_code(getattr(s, f)))
        if "trusted_devices" not in raw:               # file from a version without trust list
            s._migrate_trust()
            try:
                s.save()
            except OSError:
                pass
        return s

    def save(self) -> None:
        p = self.path()
        p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(self), indent=2, ensure_ascii=False))
        os.replace(tmp, p)

    def is_trusted(self, serial: str) -> bool:
        """Only serials the user explicitly confirmed (or migrated once from an old settings file)."""
        from .device import clean_serial
        return bool(serial) and clean_serial(serial) == serial and serial in self.trusted_devices

    def _migrate_trust(self) -> None:
        """Settings written before the trust list existed: trust the devices used back then – once.

        Must never run again later: a declined, foreign device could otherwise become trusted just
        because a backup folder or sync state was created for it.
        """
        from .device import clean_serial
        known = set(self.device_names) | set(self.sync_state)
        root = data_dir() / "backups"
        if root.is_dir():
            known |= {p.name for p in root.iterdir() if p.is_dir()}
        self.trusted_devices = sorted(k for k in known if k and clean_serial(k) == k)

    def trust(self, serial: str) -> None:
        if serial and serial not in self.trusted_devices:
            self.trusted_devices.append(serial)
            self.save()
