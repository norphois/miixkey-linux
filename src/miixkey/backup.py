"""Versioned backups of the device database (only distinct contents are kept)."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from .settings import data_dir
from .storage import Storage

NAME_RE = re.compile(r"^(\d{8}-\d{6})-([0-9a-f]{12})-(.+)$")


@dataclass
class Backup:
    path: Path
    created: float
    digest: str
    original_name: str

    @property
    def size(self) -> int:
        return self.path.stat().st_size


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def root_dir() -> Path:
    d = data_dir() / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe(serial: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", serial or "unbekannt")


def device_dir(serial: str) -> Path:
    d = root_dir() / _safe(serial)
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def list_backups(serial: str) -> list[Backup]:
    out = []
    d = data_dir() / "backups" / _safe(serial)
    if not d.is_dir():
        return out
    for p in d.iterdir():
        m = NAME_RE.match(p.name)
        if not m or not p.is_file():
            continue
        created = time.mktime(time.strptime(m.group(1), "%Y%m%d-%H%M%S"))
        out.append(Backup(p, created, m.group(2), m.group(3)))
    # same-second backups: the file's change time (set when copied) breaks ties
    out.sort(key=lambda b: (b.created, b.path.stat().st_ctime_ns), reverse=True)
    return out


def backup_file(src: Path, serial: str, keep: int = 50) -> Backup | None:
    """Copy src into the backup folder unless identical content is already the newest backup.

    Returns the new backup, or None if nothing changed.
    """
    digest = sha256(src)
    same_file = [b for b in list_backups(serial) if b.original_name.casefold() == src.name.casefold()]
    if same_file and digest.startswith(same_file[0].digest):
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = device_dir(serial) / f"{stamp}-{digest[:12]}-{src.name}"
    n = 1
    while target.exists():
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() + n))
        target = device_dir(serial) / f"{stamp}-{digest[:12]}-{src.name}"
        n += 1
    shutil.copy2(src, target)
    os.chmod(target, 0o600)
    prune(serial, keep)
    m = NAME_RE.match(target.name)
    return Backup(target, time.time(), digest[:12], m.group(3) if m else src.name)


def backup_storage(storage: Storage, serial: str, keep: int = 50) -> list[Backup]:
    made = []
    for db in storage.all_databases:
        b = backup_file(db, serial, keep)
        if b:
            made.append(b)
    return made


def prune(serial: str, keep: int) -> int:
    """Keep the newest `keep` versions per original file (main, emg.kdbx, drs.kdbx counted separately)."""
    removed = 0
    per_file: dict[str, int] = {}
    for b in list_backups(serial):
        key = b.original_name.casefold()
        per_file[key] = per_file.get(key, 0) + 1
        if per_file[key] > max(keep, 1):
            b.path.unlink(missing_ok=True)
            removed += 1
    return removed
