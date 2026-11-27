"""FIDO safety rules, tested against a fake authenticator (no hardware)."""

import enum

import pytest

from miixkey import fido


class FakeErr(enum.IntEnum):
    PIN_INVALID = 0x31
    PIN_BLOCKED = 0x32
    PIN_AUTH_BLOCKED = 0x34
    PIN_NOT_SET = 0x35
    PIN_POLICY_VIOLATION = 0x37


class FakeCtapError(Exception):
    ERR = FakeErr

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class FakeInfo:
    options = {"clientPin": True, "credMgmt": True}
    min_pin_length = 4


class FakeCtap2:
    def __init__(self, dev):
        self.info = FakeInfo()


class FakeClientPin:
    retries = 8
    sent: list = []

    class PERMISSION(enum.IntFlag):
        CREDENTIAL_MGMT = 4

    def __init__(self, ctap):
        self.protocol = None

    def get_pin_retries(self):
        return (FakeClientPin.retries, None)

    def get_pin_token(self, pin, permissions=None):
        FakeClientPin.sent.append(pin)
        if pin != "123456":
            FakeClientPin.retries -= 1
            raise FakeCtapError(FakeErr.PIN_INVALID)
        return b"token"

    def change_pin(self, old, new):
        FakeClientPin.sent.append(old)


class FakeCM:
    class RESULT(enum.IntEnum):
        EXISTING_CRED_COUNT = 1
        MAX_REMAINING_COUNT = 2
        RP = 3
        RP_ID_HASH = 4
        USER = 6
        CREDENTIAL_ID = 7
        CRED_PROTECT = 10

    deleted: list = []

    def __init__(self, ctap, proto, token):
        pass

    @staticmethod
    def is_supported(info):
        return True

    def get_metadata(self):
        return {self.RESULT.EXISTING_CRED_COUNT: 1, self.RESULT.MAX_REMAINING_COUNT: 99}

    def enumerate_rps(self):
        return [{self.RESULT.RP: {"id": "github.com"}, self.RESULT.RP_ID_HASH: b"h"}]

    def enumerate_creds(self, h):
        return [{self.RESULT.USER: {"name": "alice", "id": b"u"},
                 self.RESULT.CREDENTIAL_ID: {"id": b"c", "type": "public-key"}}]

    def delete_cred(self, cid):
        FakeCM.deleted.append(cid)


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeClientPin.retries = 8
    FakeClientPin.sent = []
    FakeCM.deleted = []
    monkeypatch.setattr(fido, "_imports",
                        lambda: (None, FakeCtap2, FakeClientPin, FakeCM, FakeCtapError))


def test_module_has_no_reset():
    assert not [n for n in dir(fido) if "reset" in n.lower()]


def test_list_passkeys():
    inv = fido.list_passkeys("123456", dev=object())
    assert inv.existing == 1 and inv.passkeys[0].rp_id == "github.com"
    assert inv.passkeys[0].user_name == "alice"


def test_wrong_pin_is_sent_once_and_not_retried():
    with pytest.raises(fido.FidoError, match="PIN falsch"):
        fido.list_passkeys("000000", dev=object())
    assert FakeClientPin.sent == ["000000"]
    assert FakeClientPin.retries == 7


def test_low_retries_refuse_without_sending_pin():
    FakeClientPin.retries = 3
    with pytest.raises(fido.FidoError, match="Nur noch 3"):
        fido.list_passkeys("123456", dev=object())
    with pytest.raises(fido.FidoError):
        fido.change_pin("123456", "654321", dev=object())
    assert FakeClientPin.sent == []


def test_delete_single_passkey():
    pk = fido.list_passkeys("123456", dev=object()).passkeys[0]
    fido.delete_passkey("123456", pk, dev=object())
    assert FakeCM.deleted == [{"id": b"c", "type": "public-key"}]


def test_new_pin_policy():
    with pytest.raises(fido.FidoError, match="mindestens 4"):
        fido.change_pin("123456", "12", dev=object())
    assert FakeClientPin.sent == []


def test_set_pin_only_without_existing_pin(monkeypatch):
    sent = []
    monkeypatch.setattr(FakeClientPin, "set_pin", lambda self, pin: sent.append(pin), raising=False)
    with pytest.raises(fido.FidoError, match="bereits eine PIN"):     # PIN present: must use "change"
        fido.set_pin("24681357", dev=object())
    monkeypatch.setattr(FakeInfo, "options", {"clientPin": False, "credMgmt": True})
    with pytest.raises(fido.FidoError, match="mindestens 4"):
        fido.set_pin("12", dev=object())
    fido.set_pin("24681357", dev=object())
    assert sent == ["24681357"]                                         # sent exactly once
