import pytest

from miixkey import ssh

USER_CONFIG = """Host winvm
    HostName 192.168.122.10
    IdentityFile ~/.ssh/id_ed25519_winvm

Host *
    ServerAliveInterval 60
"""


def test_block_insert_update_remove_keeps_user_config():
    once = ssh.apply_block(USER_CONFIG, ["server1", "*.example.org"])
    assert once.startswith(ssh.BLOCK_BEGIN)          # first, so it wins over 'Host *'
    assert USER_CONFIG in once
    assert ssh.read_block(once) == ["server1", "*.example.org"]
    block = once.split(ssh.BLOCK_END)[0]
    assert block.rstrip().splitlines()[-1] == "Match all"      # following global options stay global
    twice = ssh.apply_block(once, ["server2"])
    assert twice.count(ssh.BLOCK_BEGIN) == 1 and ssh.read_block(twice) == ["server2"]
    assert ssh.apply_block(twice, []) == USER_CONFIG


def test_write_config_makes_backup(tmp_path):
    cfg = tmp_path / "config"
    cfg.write_text(USER_CONFIG)
    backup = ssh.write_config_hosts(["git.example.org"], cfg)
    assert backup.read_text() == USER_CONFIG
    assert "IdentityAgent ${XDG_RUNTIME_DIR}/gnupg/S.gpg-agent.ssh" in cfg.read_text()
    assert oct(cfg.stat().st_mode & 0o777) == "0o600"
    assert ssh.write_config_hosts(["git.example.org"], cfg) is None   # unchanged → nothing written


@pytest.mark.parametrize("bad", ["a;b", "host name\nIdentityFile x", "x$(rm)"])
def test_host_validation(bad):
    with pytest.raises(ssh.SshError):
        ssh.validate_hosts(bad)


def test_fido_key_listing(tmp_path):
    (tmp_path / "id_ed25519.pub").write_text("ssh-ed25519 AAAAC3 me@host\n")
    (tmp_path / "id_ed25519_sk.pub").write_text("sk-ssh-ed25519@openssh.com AAAAGnNr MiixKey\n")
    keys = ssh.fido_keys(tmp_path)
    assert [k.path.name for k in keys] == ["id_ed25519_sk.pub"]
    assert keys[0].line == "sk-ssh-ed25519@openssh.com AAAAGnNr MiixKey"


def test_generate_refuses_to_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(ssh, "preflight", lambda for_import: None)
    (tmp_path / "k").write_text("x")
    with pytest.raises(ssh.SshError, match="überschrieben"):
        ssh.generate_fido_key(tmp_path / "k", "c")
    with pytest.raises(ssh.SshError, match="ssh:"):
        ssh.generate_fido_key(tmp_path / "new", "c", application="evil; rm")


def test_misleading_openssh_errors_are_explained():
    msg = ssh._explain("Unable to load resident keys: invalid format")
    assert "falsche" in msg and "Karte" in msg


def test_preflight_detects_card_without_pin(monkeypatch):
    from miixkey import fido

    class Info:
        pin_set, pin_retries = False, None

    monkeypatch.setattr(fido, "info", lambda: Info())
    with pytest.raises(ssh.SshError, match="keine FIDO-PIN"):
        ssh.preflight(for_import=True)
    with pytest.raises(ssh.SshError, match="PIN setzen"):
        ssh.preflight(for_import=False)
    Info.pin_set, Info.pin_retries = True, 2
    with pytest.raises(ssh.SshError, match="Nur noch 2"):
        ssh.preflight(for_import=True)
