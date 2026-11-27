"""Watch for MiixKey devices, network links and storage via cheap sysfs polling."""

from __future__ import annotations

import socket
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QSocketNotifier, QTimer, Signal

from .. import chameleon, device, storage, timesync
from ..i18n import _


@dataclass
class Snapshot:
    devices: list[device.Device] = field(default_factory=list)
    storages: list[storage.Storage] = field(default_factory=list)
    unmounted: list[str] = field(default_factory=list)   # /dev/sdX1 of the device, not mounted
    net: dict[str, str | None] = field(default_factory=dict)  # iface -> IPv4
    chameleon_ports: list[str] = field(default_factory=list)  # NRF switched to USB (ChameleonUltra)

    @property
    def device(self) -> device.Device | None:
        rec = [d for d in self.devices if d.recognized]
        return rec[0] if rec else (self.devices[0] if self.devices else None)

    @property
    def storage(self) -> storage.Storage | None:
        dev = [s for s in self.storages if s.confidence is storage.Confidence.DEVICE]
        return dev[0] if dev else None

    @property
    def mode(self) -> str:
        d = self.device
        if not d and self.chameleon_ports:
            return _("Chameleon mode (USB on the NRF chip)")
        if not d:
            return _("not connected")
        if d.block_devices and not d.net_interfaces:
            return "USB-Speichermodus"
        if d.block_devices:
            return _("Normal mode + storage")
        return _("Normal mode")


def take_snapshot() -> Snapshot:
    devs = device.discover()
    snap = Snapshot(devices=devs, storages=storage.find(devs))
    mounted_sources = {s.source for s in snap.storages}
    for d in devs:
        if not d.recognized:
            continue
        for b in d.block_devices:
            for part in device.partitions_of(b):
                if f"/dev/{part}" not in mounted_sources:
                    snap.unmounted.append(f"/dev/{part}")
        for n in d.net_interfaces:
            snap.net[n] = timesync.interface_ipv4(n)
    snap.chameleon_ports = chameleon.find_ports()
    return snap


class DeviceMonitor(QObject):
    changed = Signal(object)            # Snapshot
    connected = Signal(object)          # Device
    disconnected = Signal()
    storage_mounted = Signal(object)    # Storage
    storage_unmounted_available = Signal(str)  # block device path
    link_ready = Signal(str, str)       # iface, ipv4
    chameleon_connected = Signal(str)   # serial port

    def __init__(self, interval_ms: int = 2000, parent=None):
        super().__init__(parent)
        self.snapshot = Snapshot()
        self._notifiers: list[QSocketNotifier] = []
        self._keep: list = []          # objects whose fds back the notifiers
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(250)
        self._debounce.timeout.connect(self.poll)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.poll)
        self.event_driven = self._setup_events()
        # Event-driven: only a slow safety net. Otherwise classic polling.
        self._timer.start(60_000 if self.event_driven else interval_ms)

    # ---------------------------------------------------------- event sources
    def _notify(self, fd: int, kind, handler) -> None:
        n = QSocketNotifier(fd, kind, self)
        n.activated.connect(handler)
        self._notifiers.append(n)

    def _setup_events(self) -> bool:
        try:
            import pyudev
            ctx = pyudev.Context()
            mon = pyudev.Monitor.from_netlink(ctx)
            for sub in ("usb", "net", "block", "tty"):
                mon.filter_by(sub)
            mon.start()
            self._keep.append(mon)
            self._notify(mon.fileno(), QSocketNotifier.Type.Read, lambda *_x: self._on_udev(mon))
        except Exception:
            return False
        try:  # mount/unmount: mountinfo signals POLLPRI on change
            fh = open("/proc/self/mountinfo", "rb")
            self._keep.append(fh)
            self._notify(fh.fileno(), QSocketNotifier.Type.Exception, lambda *_x: self._on_mounts(fh))
        except OSError:
            pass
        try:  # IPv4 address added/removed (DHCP on the MiixKey link)
            RTMGRP_IPV4_IFADDR = 0x10
            s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE)
            s.bind((0, RTMGRP_IPV4_IFADDR))
            s.setblocking(False)
            self._keep.append(s)
            self._notify(s.fileno(), QSocketNotifier.Type.Read, lambda *_x: self._on_netlink(s))
        except OSError:
            pass
        return True

    def _on_udev(self, mon) -> None:
        relevant = False
        while (dev := mon.poll(timeout=0)) is not None:
            relevant = relevant or dev.subsystem in ("net", "block", "tty") or \
                (dev.get("ID_VENDOR_ID") or "").lower() in ("303a", "6868")
        if relevant:
            self._debounce.start()

    def _on_mounts(self, fh) -> None:
        fh.seek(0)
        fh.read()          # re-arm the notification
        self._debounce.start()

    def _on_netlink(self, s) -> None:
        try:
            while s.recv(65536):
                pass
        except BlockingIOError:
            pass
        self._debounce.start()

    def poll(self) -> None:
        try:
            new = take_snapshot()
        except Exception:
            return
        old = self.snapshot
        self.snapshot = new
        old_serials = {d.serial for d in old.devices}
        for d in new.devices:
            if d.serial not in old_serials:
                self.connected.emit(d)
        if old.devices and not new.devices:
            self.disconnected.emit()
        old_roots = {s.root for s in old.storages if s.confidence is storage.Confidence.DEVICE}
        for s in new.storages:
            if s.confidence is storage.Confidence.DEVICE and s.root not in old_roots:
                self.storage_mounted.emit(s)
        for part in new.unmounted:
            if part not in old.unmounted:
                self.storage_unmounted_available.emit(part)
        for iface, ip in new.net.items():
            if ip and ip.startswith("172.16.8.") and old.net.get(iface) != ip:
                self.link_ready.emit(iface, ip)
        for port in new.chameleon_ports:
            if port not in old.chameleon_ports:
                self.chameleon_connected.emit(port)
        if (old.devices, [(s.root, s.databases) for s in old.storages], old.net, old.unmounted,
                old.chameleon_ports) != \
                (new.devices, [(s.root, s.databases) for s in new.storages], new.net, new.unmounted,
                 new.chameleon_ports):
            self.changed.emit(new)
