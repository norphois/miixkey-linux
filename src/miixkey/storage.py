"""Locate the MiixKey USB storage among mounted filesystems."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from . import device as devmod
from . import limits


class Confidence(str, Enum):
    DEVICE = "device"            # mounted from a block device of a recognised MiixKey
    EXACT_LAYOUT = "exact"       # config, Ducky folder and database present
    LIKELY_LAYOUT = "likely"     # two of the three markers present


@dataclass
class Storage:
    root: Path
    confidence: Confidence
    config_present: bool
    script_directory: Path | None
    databases: list[Path] = field(default_factory=list)       # normal-mode database(s) only
    source: str = ""             # block device, if known
    serial: str = ""             # serial of the MiixKey the drive belongs to, if known

    mode_databases: dict = field(default_factory=dict)       # "emg.kdbx"/"drs.kdbx" -> Path
    fstype: str = ""

    @property
    def all_databases(self) -> list[Path]:
        return [*self.databases, *self.mode_databases.values()]

    @property
    def temp_csv(self) -> Path:
        return self.root / limits.TEMP_CSV_NAME

    @property
    def read_only(self) -> bool:
        """True if the drive is mounted read-only – Linux does that itself after FAT errors."""
        try:
            return bool(os.statvfs(self.root).f_flag & os.ST_RDONLY)
        except OSError:
            return False

    @property
    def config_path(self) -> Path:
        return self.root / limits.CONFIG_FILE_NAME

    @property
    def single_database(self) -> Path | None:
        return self.databases[0] if len(self.databases) == 1 else None


def _unescape_mount(path: str) -> str:
    # /proc/self/mountinfo escapes space, tab, newline and backslash as octal.
    out, i = [], 0
    while i < len(path):
        if path[i] == "\\" and i + 3 < len(path) and path[i + 1:i + 4].isdigit():
            out.append(chr(int(path[i + 1:i + 4], 8)))
            i += 4
        else:
            out.append(path[i])
            i += 1
    return "".join(out)


def mounts() -> list[tuple[str, Path, str]]:
    """(source, mountpoint, fstype) for every mount of the current namespace."""
    result = []
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                left, _, right = line.partition(" - ")
                fields, rfields = left.split(), right.split()
                if len(fields) < 5 or len(rfields) < 2:
                    continue
                result.append((rfields[1], Path(_unescape_mount(fields[4])), rfields[0]))
    except OSError:
        pass
    return result


def inspect_root(root: Path) -> tuple[bool, Path | None, list[Path]]:
    config = False
    scripts: Path | None = None
    databases: list[Path] = []
    try:
        with os.scandir(root) as it:
            for entry in it:
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                    is_file = entry.is_file(follow_symlinks=False)
                except OSError:
                    continue
                name = entry.name
                lower = name.lower()
                if is_file and lower == limits.CONFIG_FILE_NAME.lower():
                    config = True
                elif is_dir and lower == limits.SCRIPT_DIR_NAME.lower():
                    scripts = root / name
                elif (is_file and not name.startswith("._") and not name.startswith(".")
                      and lower.endswith((".kdbx", ".kdb"))):
                    databases.append(root / name)
    except OSError:
        pass
    return config, scripts, sorted(databases)


def split_modes(databases: list[Path]) -> tuple[list[Path], dict]:
    normal, modes = [], {}
    for p in databases:
        if p.name.lower() in limits.MODE_DATABASES:
            modes[p.name.lower()] = p
        else:
            normal.append(p)
    return normal, modes


def make(root: Path, confidence: Confidence, source: str = "", serial: str = "") -> "Storage":
    config, scripts, dbs = inspect_root(root)
    normal, modes = split_modes(dbs)
    return Storage(root, confidence, config, scripts, normal, source, serial, modes)


FAT_FS = {"vfat", "msdos"}


def device_storage(root: Path) -> "Storage | None":
    """The connected, recognised MiixKey drive mounted at `root` – or None."""
    try:
        want = Path(root).resolve()
    except OSError:
        return None
    for s in find():
        if s.confidence is Confidence.DEVICE and s.root.resolve() == want:
            return s
    return None


def find(devices: list[devmod.Device] | None = None) -> list[Storage]:
    """Return MiixKey storage candidates, best matches first."""
    if devices is None:
        devices = devmod.discover()
    device_sources: dict[str, str] = {}
    for dev in devices:
        if not dev.recognized:
            continue
        for block in dev.block_devices:
            for part in devmod.partitions_of(block):
                device_sources[f"/dev/{part}"] = dev.serial

    found: list[Storage] = []
    seen: set[Path] = set()
    skip_fs = {"proc", "sysfs", "tmpfs", "devtmpfs", "cgroup2", "overlay", "squashfs",
               "securityfs", "debugfs", "tracefs", "bpf", "mqueue", "devpts", "pstore",
               "configfs", "fusectl", "hugetlbfs", "autofs", "efivarfs", "binfmt_misc",
               "ramfs", "rpc_pipefs", "nsfs", "btrfs", "ext4", "xfs"}
    for source, mountpoint, fstype in mounts():
        if mountpoint in seen:
            continue
        # The MiixKey drive is always FAT. Anything else on a "MiixKey" USB device is an impostor
        # (FAT has no symlinks – other filesystems could redirect our writes).
        on_device = source in device_sources and fstype in FAT_FS
        if not on_device and fstype in skip_fs:
            continue
        config, scripts, dbs = inspect_root(mountpoint)
        markers = int(config) + int(scripts is not None) + int(bool(dbs))
        if on_device:
            confidence = Confidence.DEVICE
        elif markers == 3:
            confidence = Confidence.EXACT_LAYOUT
        elif markers == 2:
            confidence = Confidence.LIKELY_LAYOUT
        else:
            continue
        seen.add(mountpoint)
        normal, modes = split_modes(dbs)
        found.append(Storage(mountpoint, confidence, config, scripts, normal, source,
                             device_sources.get(source, ""), modes, fstype))
    order = {Confidence.DEVICE: 0, Confidence.EXACT_LAYOUT: 1, Confidence.LIKELY_LAYOUT: 2}
    found.sort(key=lambda s: order[s.confidence])
    return found
