import datetime as dt

from miixkey import card


def tlv(tag: int, value: bytes) -> bytes:
    t = tag.to_bytes(2, "big") if tag > 0xFF else bytes([tag])
    n = len(value)
    ln = bytes([n]) if n < 0x80 else (bytes([0x81, n]) if n < 0x100 else bytes([0x82]) + n.to_bytes(2, "big"))
    return t + ln + value


ED25519 = bytes([0x16]) + bytes.fromhex("2b06010401da470f01")
X25519 = bytes([0x12]) + bytes.fromhex("2b060104019755010501")


def test_tlv_nested_and_long_lengths():
    inner = tlv(0xC5, b"\x11" * 60) + tlv(0xC1, ED25519)
    data = tlv(0x6E, tlv(0x73, inner) + tlv(0x5F52, b"\x00" * 3))
    assert card.find_tag(data, 0xC5) == b"\x11" * 60
    assert card.find_tag(data, 0xC1) == ED25519
    assert card.find_tag(data, 0x5F52) == b"\x00" * 3


def test_decode_algorithms():
    assert card.decode_algo(bytes([0x01, 0x08, 0x00, 0x00, 0x20, 0x00])) == "RSA 2048"
    assert card.decode_algo(ED25519) == "EdDSA Ed25519"
    assert card.decode_algo(X25519) == "ECDH Curve25519 (X25519)"
    assert card.decode_algo(ED25519 + b"\xff") == "EdDSA Ed25519"


def test_decode_openpgp_with_keys():
    aid = bytes.fromhex("d276000124010304fffee270b4010000")
    fp_sig = bytes(range(1, 21))
    ts = int(dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc).timestamp()).to_bytes(4, "big")
    app = tlv(0x6E, tlv(0x73, tlv(0xC1, ED25519) + tlv(0xC2, X25519) + tlv(0xC3, ED25519)
                         + tlv(0xC5, fp_sig + b"\x00" * 40) + tlv(0xCD, ts + b"\x00" * 8)))
    holder = tlv(0x65, tlv(0x5B, b"Muster<<Max"))
    sec = tlv(0x7A, tlv(0x93, b"\x00\x00\x2a"))
    info = card.decode_openpgp(aid, app, bytes.fromhex("00404040030003"), holder, b"", sec)
    assert (info.version, info.manufacturer, info.serial) == ("3.4", "FFFE", "E270B401")
    assert info.cardholder == "Muster Max"
    assert info.keys[0].fingerprint == fp_sig.hex().upper() and info.keys[0].created == "2026-01-02"
    assert info.keys[1].fingerprint is None
    assert info.keys[1].algorithm.startswith("ECDH")
    assert (info.pin_retries, info.reset_retries, info.admin_retries) == (3, 0, 3)
    assert info.signature_count == 42


def test_decode_piv_certificate():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test PIV")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + dt.timedelta(days=365))
            .sign(key, hashes.SHA256()))
    der = cert.public_bytes(serialization.Encoding.DER)
    obj = tlv(0x70, der) + tlv(0x71, b"\x00") + tlv(0xFE, b"")
    pc = card.decode_piv_cert("9A", "Authentifizierung", obj)
    assert pc.present and pc.subject == "CN=Test PIV"
    assert pc.key == "EC secp256r1"
