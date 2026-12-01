"""Read-only status of the MiixKey Chameleon (ChameleonUltra-compatible NRF52840).

On the device: NRF Mode → Chameleon and "Switch USB to NRF". The NRF then shows
up as a USB serial port (ChameleonUltra: 6868:8686). Only GET commands of the
open ChameleonUltra protocol are sent; editing slots, cloning and DFU are left
to the official ChameleonUltraGUI client.

Frame: SOF 0x11 | LRC1 | CMD u16 | STATUS u16 | LEN u16 | LRC2 | DATA | LRC3 (big-endian)
"""

from __future__ import annotations

import os
import select
import struct
import termios
import time
import tty
from dataclasses import dataclass, field
from pathlib import Path
from .i18n import _

CHAMELEON_IDS = {(0x6868, 0x8686)}
FLATPAK_ID = "run.chameleon.chameleonultragui"
SOF = 0x11
STATUS_SUCCESS = 0x68
SLOTS = 8

CMD_GET_APP_VERSION = 1000
CMD_GET_DEVICE_MODE = 1002
CMD_GET_SLOT_TAG_NICK = 1008
CMD_GET_GIT_VERSION = 1017
CMD_GET_ACTIVE_SLOT = 1018
CMD_GET_SLOT_INFO = 1019
CMD_GET_ENABLED_SLOTS = 1023
READ_ONLY_COMMANDS = {CMD_GET_APP_VERSION, CMD_GET_DEVICE_MODE, CMD_GET_SLOT_TAG_NICK, CMD_GET_GIT_VERSION,
                      CMD_GET_ACTIVE_SLOT, CMD_GET_SLOT_INFO, CMD_GET_ENABLED_SLOTS}

TAG_TYPES = {
    0: "–", 100: "EM410x", 101: "EM410x/16", 102: "EM410x/32", 103: "EM410x/64", 104: "EM410x Electra",
    150: "PAC/Stanley", 170: "Viking", 180: "Jablotron", 200: "HID Prox", 201: "ioProx", 202: "Pyramid",
    310: "IDTECK", 1000: "MIFARE Mini", 1001: "MIFARE Classic 1K", 1002: "MIFARE Classic 2K",
    1003: "MIFARE Classic 4K", 1100: "NTAG213", 1101: "NTAG215", 1102: "NTAG216", 1103: "Ultralight",
    1104: "Ultralight C", 1105: "Ultralight EV1 (11)", 1106: "Ultralight EV1 (21)", 1107: "NTAG210",
    1108: "NTAG212", 3000: "ISO14443-4", 3001: "SEOS",
}


class ChameleonError(Exception):
    pass


# ------------------------------------------------------------------ frames
def lrc(data: bytes) -> int:
    return (0x100 - (sum(data) & 0xFF)) & 0xFF


def make_frame(cmd: int, data: bytes = b"", status: int = 0) -> bytes:
    head = bytearray(struct.pack("!BBHHHB", SOF, 0, cmd, status, len(data), 0))
    head[1] = lrc(head[:1])
    head[8] = lrc(head[:8])
    body = bytes(head) + data
    return body + bytes([lrc(body)])


def parse_frame(buf: bytes) -> tuple[tuple[int, int, bytes], int] | None:
    """Return ((cmd, status, data), consumed) once a complete, valid frame is in buf."""
    start = buf.find(bytes([SOF]))
    while start != -1:
        b = buf[start:]
        if len(b) < 9:
            return None
        if b[1] == lrc(b[:1]) and b[8] == lrc(b[:8]):
            cmd, status, length = struct.unpack("!HHH", b[2:8])
            total = 9 + length + 1
            if len(b) < total:
                return None
            if b[total - 1] != lrc(b[:total - 1]):
                raise ChameleonError(_("Checksum error in the answer"))
            return (cmd, status, bytes(b[9:9 + length])), start + total
        start = buf.find(bytes([SOF]), start + 1)
    return None


# ------------------------------------------------------------------ ports
def find_ports() -> list[str]:
    """Serial ports that belong to a Chameleon (or to the MiixKey's NRF)."""
    out = []
    for tty_dir in sorted(Path("/sys/class/tty").glob("ttyACM*")):
        dev = (tty_dir / "device").resolve()
        usb = dev.parent  # interface → device
        try:
            vid = int((usb / "idVendor").read_text(), 16)
            pid = int((usb / "idProduct").read_text(), 16)
        except (OSError, ValueError):
            continue
        if (vid, pid) in CHAMELEON_IDS or vid == 0x303A:
            out.append(f"/dev/{tty_dir.name}")
    return out


class Port:
    def __init__(self, path: str, timeout: float = 2.0):
        self.timeout = timeout
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        except PermissionError as exc:
            raise ChameleonError(_("No permission for {path} (MiixKey package installed? plug in again)").format(path=path)) \
                from exc
        except OSError as exc:
            raise ChameleonError(_("Cannot open {path}: {exc}").format(path=path, exc=exc)) from exc
        try:
            tty.setraw(self.fd)
            attrs = termios.tcgetattr(self.fd)
            attrs[4] = attrs[5] = termios.B115200
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
            termios.tcflush(self.fd, termios.TCIOFLUSH)
        except termios.error:
            pass

    def close(self) -> None:
        os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def call(self, cmd: int, data: bytes = b"") -> tuple[int, bytes]:
        if cmd not in READ_ONLY_COMMANDS:
            raise ChameleonError(_("Only read-only commands are allowed"))
        os.write(self.fd, make_frame(cmd, data))
        buf = b""
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            r, _x, _x = select.select([self.fd], [], [], max(0.0, deadline - time.monotonic()))
            if not r:
                break
            buf += os.read(self.fd, 4096)
            parsed = parse_frame(buf)
            if parsed:
                (rcmd, status, payload), used = parsed
                buf = buf[used:]
                if rcmd == cmd:
                    return status, payload
        raise ChameleonError(_("No answer from the Chameleon (timeout)"))


# ------------------------------------------------------------------ status
@dataclass
class Slot:
    index: int
    hf_type: int
    lf_type: int
    hf_enabled: bool
    lf_enabled: bool
    hf_nick: str = ""
    lf_nick: str = ""

    @property
    def hf_name(self) -> str:
        return TAG_TYPES.get(self.hf_type, f"Typ {self.hf_type}")

    @property
    def lf_name(self) -> str:
        return TAG_TYPES.get(self.lf_type, f"Typ {self.lf_type}")


def miixkey_nrf_version(git: str) -> str | None:
    """Extract the MiixKey NRF firmware version, e.g. 'v2.1.0-…-MiixKey_v1.4.2' → '1.4.2'."""
    import re
    m = re.search(r"MiixKey[_-]v?(\d+(?:\.\d+)+)", git or "", re.I)
    return m.group(1) if m else None


@dataclass
class Status:
    port: str
    version: str
    git: str
    reader_mode: bool | None
    active_slot: int | None
    slots: list[Slot] = field(default_factory=list)

    @property
    def nrf_version(self) -> str | None:
        return miixkey_nrf_version(self.git)


def read_status(port_path: str | None = None, timeout: float = 2.0) -> Status:
    ports = [port_path] if port_path else find_ports()
    if not ports:
        raise ChameleonError(_("No Chameleon port found. On the device enable NRF Mode → Chameleon and “Switch USB to NRF”."))
    with Port(ports[0], timeout) as p:
        st, d = p.call(CMD_GET_APP_VERSION)
        version = f"{d[0]}.{d[1]}" if st == STATUS_SUCCESS and len(d) >= 2 else "?"
        st, d = p.call(CMD_GET_GIT_VERSION)
        git = d.decode("utf-8", "replace") if st == STATUS_SUCCESS else ""
        st, d = p.call(CMD_GET_DEVICE_MODE)
        reader = bool(d[0]) if st == STATUS_SUCCESS and d else None
        st, d = p.call(CMD_GET_ACTIVE_SLOT)
        active = d[0] if st == STATUS_SUCCESS and d else None
        st, info = p.call(CMD_GET_SLOT_INFO)
        st2, enabled = p.call(CMD_GET_ENABLED_SLOTS)
        slots = []
        if st == STATUS_SUCCESS:
            types = list(struct.iter_unpack("!HH", info[:SLOTS * 4]))
            en = list(struct.iter_unpack("!BB", enabled[:SLOTS * 2])) if st2 == STATUS_SUCCESS else []
            for i, (hf, lf) in enumerate(types):
                he, le = en[i] if i < len(en) else (0, 0)
                slot = Slot(i, hf, lf, bool(he), bool(le))
                for sense, attr in ((2, "hf_nick"), (1, "lf_nick")):
                    s, n = p.call(CMD_GET_SLOT_TAG_NICK, struct.pack("!BB", i, sense))
                    if s == STATUS_SUCCESS:
                        setattr(slot, attr, n.decode("utf-8", "replace"))
                slots.append(slot)
    return Status(ports[0], version, git, reader, active, slots)


# ------------------------------------------------------------------ client
def client_installed() -> bool:
    import subprocess
    try:
        return subprocess.run(["flatpak", "info", FLATPAK_ID], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
