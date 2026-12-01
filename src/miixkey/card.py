"""Read-only overview of the MiixKey smart card (OpenPGP and PIV applets).

Only SELECT, GET DATA and the status form of VERIFY (no PIN data, which returns
the remaining retries without consuming one) are sent. Nothing is written.
The device has 5 selectable cards; this reads whichever is active.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from .i18n import _

OPENPGP_AID = bytes.fromhex("D27600012401")
PIV_AID = bytes.fromhex("A000000308")

PIV_SLOTS = {
    "9A": (_("Authentication"), "5FC105"),
    "9C": (_("Digital signature"), "5FC10A"),
    "9D": (_("Key management"), "5FC10B"),
    "9E": (_("Card authentication"), "5FC101"),
}

CURVES = {
    "2b060104019755010501": "Curve25519 (X25519)",
    "2b06010401da470f01": "Ed25519",
    "2a8648ce3d030107": "NIST P-256",
    "2b81040022": "NIST P-384",
    "2b81040023": "NIST P-521",
    "2b8104000a": "secp256k1",
    "2b2403030208010107": "brainpoolP256r1",
}
ALGO_IDS = {0x01: "RSA", 0x12: "ECDH", 0x13: "ECDSA", 0x16: "EdDSA"}


class CardError(Exception):
    pass


# ---------------------------------------------------------------- BER-TLV
def parse_tlv(data: bytes) -> list[tuple[int, bytes]]:
    out, i = [], 0
    while i < len(data):
        if data[i] in (0x00, 0xFF):  # padding
            i += 1
            continue
        tag = data[i]
        i += 1
        if tag & 0x1F == 0x1F:
            while True:
                if i >= len(data):
                    raise CardError(_("TLV truncated"))
                tag = (tag << 8) | data[i]
                i += 1
                if not data[i - 1] & 0x80:
                    break
        if i >= len(data):
            raise CardError(_("TLV without length"))
        length = data[i]
        i += 1
        if length & 0x80:
            n = length & 0x7F
            length = int.from_bytes(data[i:i + n], "big")
            i += n
        if i + length > len(data):
            raise CardError(_("TLV length outside the data"))
        out.append((tag, data[i:i + length]))
        i += length
    return out


def find_tag(data: bytes, wanted: int, constructed=(0x6E, 0x73, 0x7F74, 0x65, 0x7A, 0x53)) -> bytes | None:
    """Depth-first search for a tag inside nested constructed templates."""
    for tag, value in parse_tlv(data):
        if tag == wanted:
            return value
        if tag in constructed:
            found = find_tag(value, wanted, constructed)
            if found is not None:
                return found
    return None


# --------------------------------------------------------------- results
@dataclass
class PgpKey:
    role: str
    algorithm: str
    fingerprint: str | None
    created: str | None


@dataclass
class OpenPGPInfo:
    version: str
    manufacturer: str
    serial: str
    cardholder: str
    url: str
    keys: list[PgpKey]
    pin_retries: int
    reset_retries: int
    admin_retries: int
    signature_count: int | None


@dataclass
class PivCert:
    slot: str
    purpose: str
    subject: str | None = None
    issuer: str | None = None
    not_after: str | None = None
    key: str | None = None
    present: bool = False


@dataclass
class PivInfo:
    pin_retries: int | None
    certs: list[PivCert] = field(default_factory=list)


@dataclass
class CardOverview:
    reader: str
    atr: str
    openpgp: OpenPGPInfo | None
    piv: PivInfo | None
    errors: list[str] = field(default_factory=list)


# ------------------------------------------------------------- decoding
def decode_algo(attr: bytes | None) -> str:
    if not attr:
        return "–"
    kind = ALGO_IDS.get(attr[0], f"Algo {attr[0]:#x}")
    if attr[0] == 0x01 and len(attr) >= 3:
        return f"RSA {int.from_bytes(attr[1:3], 'big')}"
    oid = attr[1:]
    if oid and oid[-1] in (0x00, 0xFF) and oid[:-1].hex() in CURVES:
        oid = oid[:-1]  # optional import-format byte
    return f"{kind} {CURVES.get(oid.hex(), oid.hex())}"


def decode_openpgp(aid: bytes, app_data: bytes, pw_status: bytes | None,
                   cardholder: bytes | None, url: bytes | None, sec: bytes | None) -> OpenPGPInfo:
    version = f"{aid[6]}.{aid[7]}" if len(aid) >= 8 else "?"
    manufacturer = aid[8:10].hex().upper() if len(aid) >= 10 else "?"
    serial = aid[10:14].hex().upper() if len(aid) >= 14 else "?"
    fprs = find_tag(app_data, 0xC5) or b""
    dates = find_tag(app_data, 0xCD) or b""
    keys = []
    for idx, (role, tag) in enumerate(((_("Sign"), 0xC1), (_("Encrypt"), 0xC2),
                                       (_("Authenticate"), 0xC3))):
        fp = fprs[idx * 20:(idx + 1) * 20]
        ts = dates[idx * 4:(idx + 1) * 4]
        has = bool(fp) and any(fp)
        created = None
        if len(ts) == 4 and any(ts):
            created = dt.datetime.fromtimestamp(int.from_bytes(ts, "big"), dt.timezone.utc).strftime("%Y-%m-%d")
        keys.append(PgpKey(role, decode_algo(find_tag(app_data, tag)),
                           fp.hex().upper() if has else None, created))
    pw = pw_status or find_tag(app_data, 0xC4) or b"\x00" * 7
    name = ""
    if cardholder:
        raw = find_tag(cardholder, 0x5B) or b""
        name = raw.decode("utf-8", "replace").replace("<<", " ").replace("<", " ").strip()
    counter = None
    if sec:
        c = find_tag(sec, 0x93)
        counter = int.from_bytes(c, "big") if c else None
    return OpenPGPInfo(version, manufacturer, serial, name,
                       (url or b"").decode("utf-8", "replace"), keys,
                       pw[4] if len(pw) > 4 else 0, pw[5] if len(pw) > 5 else 0,
                       pw[6] if len(pw) > 6 else 0, counter)


def decode_piv_cert(slot: str, purpose: str, obj: bytes) -> PivCert:
    pc = PivCert(slot, purpose, present=True)
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
        der = find_tag(obj, 0x70)
        if der is None:
            return pc
        cert = x509.load_der_x509_certificate(der)
        pc.subject = cert.subject.rfc4514_string()
        pc.issuer = cert.issuer.rfc4514_string()
        pc.not_after = cert.not_valid_after_utc.strftime("%Y-%m-%d")
        pk = cert.public_key()
        if isinstance(pk, rsa.RSAPublicKey):
            pc.key = f"RSA {pk.key_size}"
        elif isinstance(pk, ec.EllipticCurvePublicKey):
            pc.key = f"EC {pk.curve.name}"
        elif isinstance(pk, ed25519.Ed25519PublicKey):
            pc.key = "Ed25519"
    except Exception as exc:  # malformed or unsupported certificate
        pc.key = _("not readable ({exc})").format(exc=exc)
    return pc


# --------------------------------------------------------------- reading
class _Conn:
    def __init__(self, reader):
        from smartcard.scard import SCARD_SHARE_SHARED
        self.c = reader.createConnection()
        self.c.connect(mode=SCARD_SHARE_SHARED)

    def tx(self, apdu: list[int]) -> tuple[bytes, int]:
        data, sw1, sw2 = self.c.transmit(apdu)
        while sw1 == 0x61:
            more, sw1, sw2 = self.c.transmit([0x00, 0xC0, 0x00, 0x00, sw2])
            data += more
        return bytes(data), (sw1 << 8) | sw2

    def select(self, aid: bytes) -> bool:
        return self.tx([0x00, 0xA4, 0x04, 0x00, len(aid), *aid, 0x00])[1] == 0x9000

    def get_data(self, tag: int) -> bytes | None:
        d, sw = self.tx([0x00, 0xCA, (tag >> 8) & 0xFF, tag & 0xFF, 0x00])
        return d if sw == 0x9000 else None


def find_reader():
    try:
        from smartcard.System import readers
    except ImportError as exc:
        raise CardError(_("python3-pyscard is not installed")) from exc
    try:
        rs = readers()
    except Exception as exc:
        raise CardError(_("pcscd not reachable: {exc}").format(exc=exc)) from exc
    for r in rs:
        if "miixkey" in str(r).lower():
            return r
    raise CardError(_("No MiixKey card reader found (normal mode active? pcscd running?)"))


class CardBusy(CardError):
    """Another program (usually GnuPG's scdaemon) holds the reader exclusively."""


def release_gnupg() -> bool:
    """Stop scdaemon; GnuPG restarts it on demand (a cached card PIN is dropped)."""
    import subprocess
    try:
        return subprocess.run(["gpgconf", "--kill", "scdaemon"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def read_overview(release_gpg: bool = False) -> CardOverview:
    reader = find_reader()
    try:
        conn = _Conn(reader)
    except Exception as exc:
        if release_gpg and "sharing" in str(exc).lower() and release_gnupg():
            import time
            time.sleep(0.5)
            return read_overview(release_gpg=False)
        if "sharing" in str(exc).lower():
            raise CardBusy(_("The card is used by another program, usually by the GnuPG card daemon (scdaemon).")) from exc
        raise CardError(_("Card not ready ({exc})").format(exc=exc)) from exc
    ov = CardOverview(str(reader), bytes(conn.c.getATR()).hex(), None, None)
    try:
        if conn.select(OPENPGP_AID):
            aid = conn.get_data(0x4F) or b""
            app = conn.get_data(0x6E) or b""
            ov.openpgp = decode_openpgp(aid, app, conn.get_data(0xC4), conn.get_data(0x65),
                                        conn.get_data(0x5F50), conn.get_data(0x7A))
        else:
            ov.errors.append(_("OpenPGP application not available (disabled on the device?)"))
        if conn.select(PIV_AID):
            _x, sw = conn.tx([0x00, 0x20, 0x00, 0x80])   # status only, no PIN data
            retries = sw & 0x0F if sw & 0xFFF0 == 0x63C0 else (None if sw != 0x9000 else None)
            piv = PivInfo(retries)
            for slot, (purpose, tag) in PIV_SLOTS.items():
                t = bytes.fromhex(tag)
                d, sw = conn.tx([0x00, 0xCB, 0x3F, 0xFF, 0x05, 0x5C, 0x03, *t, 0x00])
                piv.certs.append(decode_piv_cert(slot, purpose, find_tag(d, 0x53) or d)
                                 if sw == 0x9000 and d else PivCert(slot, purpose))
            ov.piv = piv
        else:
            ov.errors.append(_("PIV application not available (disabled on the device?)"))
    finally:
        try:
            conn.c.disconnect()
        except Exception:
            pass
    return ov
