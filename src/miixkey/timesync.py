"""Set the MiixKey clock over its USB NCM network interface.

The device listens on UDP 172.16.8.1:22 and accepts a single ASCII datagram
``timestamp=<unix seconds, UTC>``. There is no reply.
"""

from __future__ import annotations

import fcntl
import ipaddress
import socket
import struct
import time

from . import device as devmod
from . import limits
from .i18n import _

SIOCGIFADDR = 0x8915


class TimeSyncError(Exception):
    pass


def interface_ipv4(iface: str) -> str | None:
    """IPv4 address of a network interface, or None if it has none yet."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        req = struct.pack("256s", iface.encode()[:15])
        res = fcntl.ioctl(s.fileno(), SIOCGIFADDR, req)
        return socket.inet_ntoa(res[20:24])
    except OSError:
        return None
    finally:
        s.close()


def device_interfaces() -> list[str]:
    ifaces = []
    for dev in devmod.discover():
        if dev.recognized or dev.vendor_id == limits.VENDOR_ID:
            ifaces.extend(dev.net_interfaces)
    return ifaces


def wait_for_address(iface: str, timeout: float) -> str:
    deadline = time.monotonic() + timeout
    while True:
        addr = interface_ipv4(iface)
        if addr and addr.startswith(limits.DEVICE_SUBNET_PREFIX):
            return addr
        if time.monotonic() >= deadline:
            if addr:
                raise TimeSyncError(_("{iface} has the address {addr}, expected 172.16.8.x").format(iface=iface, addr=addr))
            raise TimeSyncError(_("{iface} got no IPv4 address after {timeout:.0f}s (is NetworkManager running and the connection active?)").format(iface=iface, timeout=timeout))
        time.sleep(0.5)


def build_payload(timestamp: int) -> bytes:
    if timestamp <= 0:
        raise TimeSyncError(_("invalid timestamp"))
    return f"timestamp={timestamp}".encode("ascii")


def send(iface: str | None = None, wait: float = 0.0, timestamp: int | None = None) -> tuple[str, str, int]:
    """Send the current UTC time. Returns (interface, local address, timestamp)."""
    if iface is None:
        candidates = device_interfaces()
        if not candidates:
            raise TimeSyncError(_("No MiixKey network interface found. Is the device plugged in?"))
        iface = candidates[0]
    local = wait_for_address(iface, wait)
    ipaddress.IPv4Address(local)
    ts = int(time.time()) if timestamp is None else timestamp
    payload = build_payload(ts)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Binding to the interface's own address keeps the packet on the
        # MiixKey link without needing CAP_NET_RAW for SO_BINDTODEVICE.
        s.bind((local, 0))
        s.sendto(payload, (limits.DEVICE_IP, limits.TIME_SYNC_PORT))
    finally:
        s.close()
    return iface, local, ts
