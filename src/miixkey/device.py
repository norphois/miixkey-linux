"""Discover connected MiixKey devices through sysfs (no root required)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import limits

SYS_USB = Path("/sys/bus/usb/devices")
SYS_NET = Path("/sys/class/net")
SYS_BLOCK = Path("/sys/class/block")


@dataclass
class Device:
    sysfs_path: Path
    vendor_id: int
    product_id: int
    manufacturer: str
    product: str
    serial: str
    busnum: str
    devnum: str
    net_interfaces: list[str] = field(default_factory=list)
    block_devices: list[str] = field(default_factory=list)

    @property
    def recognized(self) -> bool:
        """Same strict identity check the vendor app applies."""
        return (
            self.vendor_id == limits.VENDOR_ID
            and self.product_id in limits.PRODUCT_IDS
            and self.product.strip().lower() in limits.PRODUCT_NAMES
            and self.manufacturer.strip().lower() == limits.MANUFACTURER
        )

    @property
    def usb_id(self) -> str:
        return f"{self.vendor_id:04x}:{self.product_id:04x}"


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def _is_candidate(vendor: int, product_name: str) -> bool:
    return vendor == limits.VENDOR_ID or product_name.strip().lower() in limits.PRODUCT_NAMES


def _children_of(device_path: Path, class_dir: Path) -> list[str]:
    """Names in a sysfs class directory whose device lives below device_path."""
    found = []
    prefix = str(device_path.resolve()) + os.sep
    try:
        names = sorted(os.listdir(class_dir))
    except OSError:
        return found
    for name in names:
        try:
            real = os.path.realpath(class_dir / name)
        except OSError:
            continue
        if real.startswith(prefix):
            found.append(name)
    return found



SERIAL_RE = __import__("re").compile(r"^[A-Za-z0-9_-]{1,64}$")


def clean_serial(raw: str) -> str:
    """USB serial numbers are attacker-controlled: anything but a plain token becomes empty (= untrusted)."""
    raw = (raw or "").strip()
    return raw if SERIAL_RE.match(raw) and raw not in ("unbekannt", "unknown") else ""

def discover(sys_usb: Path = SYS_USB) -> list[Device]:
    devices: list[Device] = []
    try:
        entries = sorted(os.listdir(sys_usb))
    except OSError:
        return devices
    for name in entries:
        # Interfaces look like "1-2:1.0"; we only want whole devices.
        if ":" in name:
            continue
        path = sys_usb / name
        vid_text = _read(path / "idVendor")
        pid_text = _read(path / "idProduct")
        if not vid_text or not pid_text:
            continue
        try:
            vid, pid = int(vid_text, 16), int(pid_text, 16)
        except ValueError:
            continue
        product = _read(path / "product")
        if not _is_candidate(vid, product):
            continue
        real = path.resolve()
        nets = _children_of(real, SYS_NET)
        blocks = [
            b for b in _children_of(real, SYS_BLOCK)
            if not (SYS_BLOCK / b / "partition").exists()
        ]
        devices.append(Device(
            sysfs_path=real,
            vendor_id=vid,
            product_id=pid,
            manufacturer=_read(path / "manufacturer"),
            product=product,
            serial=clean_serial(_read(path / "serial")),
            busnum=_read(path / "busnum"),
            devnum=_read(path / "devnum"),
            net_interfaces=nets,
            block_devices=blocks,
        ))
    return devices


def partitions_of(block: str) -> list[str]:
    """Return the partition names of a whole disk, or the disk itself."""
    base = SYS_BLOCK / block
    parts = sorted(
        p for p in os.listdir(base)
        if p.startswith(block) and (base / p / "partition").exists()
    ) if base.exists() else []
    return parts or [block]
