import pytest

from miixkey import kbdtest, qrimport, twofa, vault


def test_kbd_compare_perfect_and_us_vs_qwertz():
    ok = kbdtest.compare(kbdtest.TEST_TEXT)
    assert ok.ok
    # device in US layout, computer in German: y/z swapped and some symbols wrong
    typed = kbdtest.TEST_TEXT.translate(str.maketrans({"y": "z", "z": "y", "Y": "Z", "Z": "Y", "@": "\"",
                                                       "-": "ß"}))
    res = kbdtest.compare(typed)
    assert not res.ok
    assert {"y", "z", "@", "-"} <= set(res.bad_chars)
    assert any("German" in h for h in kbdtest.diagnose(res, "de"))


def test_kbd_missing_chars():
    typed = kbdtest.TEST_TEXT.replace("^", "").replace("`", "")       # dead keys swallowed completely
    res = kbdtest.compare(typed)
    assert "^" in res.bad_chars and "`" in res.bad_chars


def test_kbd_script_has_all_chars():
    s = kbdtest.script_text()
    lines = s.splitlines()
    assert kbdtest.TEST_TEXT in s and lines[-2].startswith("STRING ") and lines[-1] == "ENTER"
    assert "STRINGLN" not in s


TFA = [["GitHub", {"domain": "github.com", "tfa": ["totp", "u2f"], "documentation": "https://docs.github.com"}],
       ["Example", {"domain": "example.org", "tfa": ["sms"]}],
       ["PayPal", {"domain": "paypal.com", "additional-domains": ["paypal.ch"], "tfa": ["sms", "totp"]}]]
PK = {"github.com": {"passwordless": "supported", "mfa": "supported"}, "paypal.ch": {"passwordless": "supported"}}


def test_twofa_matching(tmp_path):
    idx = twofa.build_index(TFA, PK)
    assert twofa.lookup(idx, "login.github.com").domain == "github.com"
    assert twofa.lookup(idx, "paypal.ch").passkey_login
    assert twofa.lookup(idx, "paypal.de").domain == "paypal.com"                  # ccTLD → .com
    idx2 = twofa.build_index([["Gmail", {"domain": "mail.google.com", "tfa": ["totp", "u2f"]}]], {})
    assert twofa.lookup(idx2, "accounts.google.com").name == "Google (über Gmail)"   # same site
    assert twofa.registrable("www.bbc.co.uk") == "bbc.co.uk"
    kp = vault.create(tmp_path / "t.kdbx", "pw")
    kp.add_entry(kp.root_group, "GitHub", "me", "x", url="https://github.com/login")
    e = kp.add_entry(kp.root_group, "PayPal", "me", "x", url="https://www.paypal.ch")
    e.otp = "otpauth://totp/p?secret=JBSWY3DPEHPK3PXP"
    kp.add_entry(kp.root_group, "Example", "me", "x", url="https://example.org")   # SMS only → nothing
    sug = {s.title: s.actions for s in twofa.suggestions(kp, idx)}
    assert "Example" not in sug
    assert any("Passkey" in a for a in sug["GitHub"]) and any("TOTP" in a for a in sug["GitHub"])
    assert not any("TOTP" in a for a in sug["PayPal"])            # already has TOTP


def test_qr_pick_totp():
    uri = "otpauth://totp/GitHub:me?secret=JBSWY3DPEHPK3PXP&issuer=GitHub"
    assert qrimport.pick_totp(["hello", uri]) == uri
    with pytest.raises(qrimport.QrError, match="Google"):
        qrimport.pick_totp(["otpauth-migration://offline?data=abc"])
    with pytest.raises(qrimport.QrError):
        qrimport.pick_totp(["https://example.org"])
