import time

from miixkey.secrets import PasswordStore


def test_session_memory_and_idle_expiry(monkeypatch):
    s = PasswordStore("session", idle=10)
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    s.put("/run/media/x/Vault.kdbx", "pw")
    assert s.get("/home/p/Vault.kdbx") == "pw"      # same file name shares the entry
    now[0] += 9
    assert s.get("Vault.kdbx") == "pw"               # use refreshes the idle timer
    now[0] += 11
    assert s.get("Vault.kdbx") is None


def test_forget_lock_and_never():
    s = PasswordStore("session")
    s.put("a.kdbx", "1")
    s.put("b.kdbx", "2")
    s.forget("a.kdbx")
    assert s.get("a.kdbx") is None and s.get("b.kdbx") == "2"
    s.lock()
    assert s.get("b.kdbx") is None
    n = PasswordStore("never")
    n.put("a.kdbx", "1")
    assert n.get("a.kdbx") is None


def test_switching_to_never_clears_memory():
    s = PasswordStore("session")
    s.put("a.kdbx", "1")
    s.set_mode("never")
    assert s.get("a.kdbx") is None



def test_purge_expired_actively(monkeypatch):
    s = PasswordStore("session", idle=10)
    now = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    s.put("a.kdbx", "pw")
    now[0] = 11
    assert s.purge_expired() == 1 and s._mem == {}
