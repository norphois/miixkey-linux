import pytest

from miixkey import totp, vault

# RFC 6238 Appendix B test vectors (8 digits)
SEEDS = {
    "SHA1": b"12345678901234567890",
    "SHA256": b"12345678901234567890123456789012",
    "SHA512": b"1234567890123456789012345678901234567890123456789012345678901234",
}
VECTORS = [
    (59, "94287082", "46119246", "90693936"),
    (1111111109, "07081804", "68084774", "25091201"),
    (1111111111, "14050471", "67062674", "99943326"),
    (1234567890, "89005924", "91819424", "93441116"),
    (2000000000, "69279037", "90698825", "38618901"),
    (20000000000, "65353130", "77737706", "47863826"),
]


@pytest.mark.parametrize("t,sha1,sha256,sha512", VECTORS)
def test_rfc6238_vectors(t, sha1, sha256, sha512):
    for algo, expected in (("SHA1", sha1), ("SHA256", sha256), ("SHA512", sha512)):
        spec = totp.TotpSpec(SEEDS[algo], digits=8, algorithm=algo)
        assert spec.code(t) == expected


def test_parse_uri_and_fields():
    s = totp.parse_uri("otpauth://totp/GitHub:alice?secret=JBSWY3DPEHPK3PXP&issuer=GitHub&digits=6")
    assert (s.issuer, s.account, s.digits, s.period) == ("GitHub", "alice", 6, 30)
    assert len(s.code(0)) == 6
    legacy = totp.from_fields({"TOTP Seed": "JBSWY3DPEHPK3PXP", "TOTP Settings": "30;8"})
    assert legacy.digits == 8 and legacy.secret == s.secret
    steam = totp.from_fields({"TOTP Seed": "JBSWY3DPEHPK3PXP", "TOTP Settings": "30;S"})
    assert steam.steam and len(steam.code(0)) == 5 and set(steam.code(0)) <= set(totp.STEAM_CHARS)
    native = totp.from_fields({"TimeOtp-Secret-Base32": "JBSWY3DPEHPK3PXP", "TimeOtp-Length": "6"})
    assert native.code(1234567890) == s.code(1234567890)
    assert totp.from_fields({"Notes": "x"}) is None


def test_entries_from_database(tmp_path):
    kp = vault.create(tmp_path / "t.kdbx", "pw")
    e = kp.add_entry(kp.root_group, "GitHub", "alice", "x")
    e.otp = "otpauth://totp/GitHub:alice?secret=JBSWY3DPEHPK3PXP&issuer=GitHub"
    kp.add_entry(kp.root_group, "Ohne", "u", "x")
    kp.save()
    found = totp.entries_with_totp(vault.open_vault(tmp_path / "t.kdbx", "pw"))
    assert [f.title for f in found] == ["GitHub"]
    assert found[0].spec.remaining(0) == 30
