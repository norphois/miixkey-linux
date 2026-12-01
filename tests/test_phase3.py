import importlib.machinery
import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

from miixkey import integration as it

ROOT = Path(__file__).resolve().parents[1]


def load_helper():
    loader = importlib.machinery.SourceFileLoader("pamhelper", str(ROOT / "packaging" / "miixkey-pam-helper"))
    spec = importlib.util.spec_from_loader("pamhelper", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


SUDO_PAM = """#%PAM-1.0
auth       include      system-auth
account    include      system-auth
password   include      system-auth
session    include      system-auth
"""


def test_pam_helper_insert_and_remove(tmp_path, monkeypatch):
    h = load_helper()
    f = tmp_path / "sudo"
    f.write_text(SUDO_PAM)
    monkeypatch.setattr(h, "SUDO", str(f))
    monkeypatch.setattr(h, "BACKUP_DIR", str(tmp_path / "bak"))
    monkeypatch.setattr(os, "chown", lambda *a: None)
    h.write_sudo(True, pin=True)
    lines = f.read_text().splitlines()
    assert lines[0] == "#%PAM-1.0" and "pam_u2f.so cue authfile=/etc/miixkey/u2f_mappings pinverification=1" in lines[1]
    assert "sufficient" in lines[1] and lines[2] == "auth       include      system-auth"   # password still follows
    assert h.sudo_state() == "pin"
    h.write_sudo(True, pin=False)                                  # re-enabling never duplicates
    assert f.read_text().count("pam_u2f") == 1 and h.sudo_state() == "on"
    h.write_sudo(False, pin=False)
    assert f.read_text() == SUDO_PAM and h.sudo_state() == "off"
    assert not list(tmp_path.glob("sudo.miixkey-*"))                      # nothing left in pam.d
    assert 1 <= len(list((tmp_path / "bak").iterdir())) <= h.KEEP_BACKUPS


def test_mapping_merge_multiple_keys():
    first = it.merge_mapping("", "alice", "alice:KH1,PK1,es256,+presence")
    assert first == "alice:KH1,PK1,es256,+presence\n"
    both = it.merge_mapping(first + "other:X,Y,es256,+presence\n", "alice", "alice:KH2,PK2,es256,+presence")
    assert "alice:KH1,PK1,es256,+presence:KH2,PK2,es256,+presence" in both and "other:X" in both
    assert it.merge_mapping(both, "alice", "alice:KH2,PK2,es256,+presence") == both   # no duplicates
    with pytest.raises(it.IntegrationError):
        it.merge_mapping("", "alice", "mallory:KH,PK,es256,+presence")


def test_u2f_registered_count(tmp_path, monkeypatch):
    monkeypatch.setattr(it.getpass, "getuser", lambda: "alice")
    f = tmp_path / "u2f_keys"
    f.write_text("alice:A,B,es256,+presence:C,D,es256,+presence\n")
    assert it.u2f_registered(f) == 2


def test_git_ssh_signing_config(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setattr(it.Path, "home", staticmethod(lambda: tmp_path))
    subprocess.run(["git", "config", "--global", "user.email", "p@example.org"], check=True)
    pub = tmp_path / "id_ed25519_sk.pub"
    pub.write_text("sk-ssh-ed25519@openssh.com AAAAKEY MiixKey\n")
    signers = it.enable_git_ssh(pub)
    st = it.git_status()
    assert (st.format, st.key, st.commit_sign, st.tag_sign) == ("ssh", str(pub), True, True)
    assert signers.read_text() == 'p@example.org namespaces="git" sk-ssh-ed25519@openssh.com AAAAKEY\n'
    it.enable_git_ssh(pub)
    assert signers.read_text().count("AAAAKEY") == 1
    it.disable_git_signing()
    assert not it.git_status().commit_sign
