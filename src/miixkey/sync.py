"""Keep a KeePassXC database and the device database in step."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .backup import sha256
from .storage import Storage
from .i18n import _


class SyncState(str, Enum):
    NO_SOURCE = _("No KeePassXC file configured")
    SOURCE_MISSING = _("KeePassXC file not found")
    NO_DEVICE_DB = _("There is no database on the device")
    MULTIPLE_DEVICE_DB = _("Several databases on the device")
    IN_SYNC = _("Identical")
    SOURCE_NEWER = _("KeePassXC file is newer")
    DEVICE_NEWER = _("Device database is newer")
    BOTH_CHANGED = _("Both sides changed – merge")
    UNREADABLE = _("Device database not readable (drive damaged?)")


@dataclass
class SyncStatus:
    state: SyncState
    source: Path | None = None
    device_db: Path | None = None

    @property
    def needs_upload(self) -> bool:
        return self.state in (SyncState.SOURCE_NEWER, SyncState.NO_DEVICE_DB)


def compare(source: str | Path | None, storage: Storage, last: dict | None = None) -> SyncStatus:
    """Compare KeePassXC file and device DB. `last` = {"src": sha, "dev": sha} after the previous sync."""
    if not source:
        return SyncStatus(SyncState.NO_SOURCE)
    src = Path(source).expanduser()
    if not src.is_file():
        return SyncStatus(SyncState.SOURCE_MISSING, src)
    if not storage.databases:
        return SyncStatus(SyncState.NO_DEVICE_DB, src)
    if len(storage.databases) > 1:
        return SyncStatus(SyncState.MULTIPLE_DEVICE_DB, src)
    dev = storage.databases[0]
    try:
        s_hash, d_hash = sha256(src), sha256(dev)
    except OSError:
        return SyncStatus(SyncState.UNREADABLE, src, dev)
    if s_hash == d_hash:
        return SyncStatus(SyncState.IN_SYNC, src, dev)
    if last and last.get("src") and last.get("dev"):
        src_changed, dev_changed = s_hash != last["src"], d_hash != last["dev"]
        if not src_changed and not dev_changed:
            # the device holds a converted copy (e.g. KDBX 4.1 -> 4.0): different bytes, same state
            return SyncStatus(SyncState.IN_SYNC, src, dev)
        if src_changed and dev_changed:
            return SyncStatus(SyncState.BOTH_CHANGED, src, dev)
        if dev_changed and not src_changed:
            return SyncStatus(SyncState.DEVICE_NEWER, src, dev)
        if src_changed and not dev_changed:
            return SyncStatus(SyncState.SOURCE_NEWER, src, dev)
    # FAT stores local time with 2 s resolution; compare with tolerance.
    if src.stat().st_mtime > dev.stat().st_mtime + 2:
        return SyncStatus(SyncState.SOURCE_NEWER, src, dev)
    return SyncStatus(SyncState.DEVICE_NEWER, src, dev)


def record(settings, serial: str, source: Path, device_db: Path) -> None:
    """Remember both hashes after a successful sync (basis for 'both changed' detection)."""
    settings.sync_state[serial or "unbekannt"] = {"src": sha256(source), "dev": sha256(device_db)}
    settings.save()
