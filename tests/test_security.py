"""Security regressions (pentest findings)."""
import os

import pytest

from miixkey import config, limits, storage


@pytest.mark.real_guard
def test_password_never_written_to_non_device(tmp_path, monkeypatch):
    (tmp_path / limits.CONFIG_FILE_NAME).write_bytes(config.template())
    (tmp_path / "Ducky").mkdir()
    (tmp_path / "Test.kdbx").write_bytes(b"x")          # perfect MiixKey layout, but no MiixKey
    monkeypatch.setattr(storage, "find", lambda devices=None: [])
    with pytest.raises(config.ConfigError, match="kein angeschlossener MiixKey"):
        config.set_password(tmp_path, "geheim123456", reset_invalid=True)
    assert b"geheim" not in (tmp_path / limits.CONFIG_FILE_NAME).read_bytes()


@pytest.mark.real_guard
def test_password_needs_trusted_serial(tmp_path, monkeypatch):
    from miixkey import settings as st
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    (tmp_path / limits.CONFIG_FILE_NAME).write_bytes(config.template())
    dev = storage.Storage(tmp_path, storage.Confidence.DEVICE, True, None, [], "/dev/sdz1", "999", {}, "vfat")
    monkeypatch.setattr(storage, "find", lambda devices=None: [dev])
    with pytest.raises(config.ConfigError, match="nicht als Ihr Gerät"):
        config.set_password(tmp_path, "geheim123456")
    s = st.Settings.load()
    s.trust("999")
    config.set_password(tmp_path, "geheim123456")
    assert b"geheim123456" in (tmp_path / limits.CONFIG_FILE_NAME).read_bytes()
    assert os.stat(st.Settings.path()).st_mode & 0o077 == 0


def test_non_fat_miixkey_is_not_the_device(monkeypatch, tmp_path):
    from miixkey import device as devmod

    class D:
        recognized, serial, block_devices = True, "1", ["sdz"]
    monkeypatch.setattr(devmod, "partitions_of", lambda b: ["sdz1"])
    monkeypatch.setattr(storage, "mounts", lambda: [("/dev/sdz1", tmp_path, "ext4")])
    assert [s for s in storage.find([D()]) if s.confidence is storage.Confidence.DEVICE] == []
    monkeypatch.setattr(storage, "mounts", lambda: [("/dev/sdz1", tmp_path, "vfat")])
    assert storage.find([D()])[0].confidence is storage.Confidence.DEVICE


def _helper():
    import importlib.machinery
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / "packaging" / "miixkey-pam-helper"
    loader = importlib.machinery.SourceFileLoader("pam_helper", str(path))
    spec = importlib.util.spec_from_loader("pam_helper", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


GOOD_CRED = "A" * 40 + "," + "B" * 60 + ",es256,+presence"


def test_pam_helper_validates_mapping():
    h = _helper()
    assert h.validated_mapping("anna", f"anna:{GOOD_CRED}\n") == f"anna:{GOOD_CRED}"
    for bad in (f"root:{GOOD_CRED}", f"anna:{GOOD_CRED}\nroot:{GOOD_CRED}", "anna:x,y,z,w",
                f"anna:{GOOD_CRED} authfile=/tmp/x", f"anna:{GOOD_CRED};rm"):
        with pytest.raises(SystemExit):
            h.validated_mapping("anna", bad)
    assert "authfile=/etc/miixkey/u2f_mappings" in h.line(True) and "pinverification=1" in h.line(True)


def test_harden_permissions(tmp_path, monkeypatch):
    from miixkey import settings
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    d = tmp_path / "miixkey" / "backups"
    d.mkdir(parents=True)
    (d / "old.kdbx").write_bytes(b"x")
    os.chmod(d / "old.kdbx", 0o644)
    old = os.umask(0o022)
    try:
        settings.harden_permissions()
        assert os.stat(d / "old.kdbx").st_mode & 0o777 == 0o600
        assert os.stat(d).st_mode & 0o777 == 0o700
    finally:
        os.umask(old)


@pytest.mark.parametrize("serial", ["..", "../x", "a/b", "unbekannt", "<b>1</b>", "x" * 65, ""])
def test_forged_serials_are_never_trusted(serial, tmp_path, monkeypatch):
    from miixkey import device, settings
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    (tmp_path / "miixkey" / "backups" / "x").mkdir(parents=True)
    s = settings.Settings(sync_state={"unbekannt": {}}, device_names={"unbekannt": "x"})
    assert device.clean_serial(serial) == ""
    assert not s.is_trusted(serial)


def test_ssh_authorize_template_cannot_break_quotes():
    from miixkey import ducky_templates as dt
    t = dt.ssh_authorize_template("sk-ssh-ed25519@openssh.com AAAA me'; rm -rf ~ #", "me")
    assert "'; rm" not in t.body and t.body.count("'") == 2


def test_kdbx41_is_converted_on_deploy_source_untouched(tmp_path):
    from pykeepass import PyKeePass
    from miixkey import deploy, storage, vault
    src = tmp_path / "Passwoerter.kdbx"
    kp = vault.create(src, "Test123456")
    e = kp.add_entry(kp.root_group, "Mail", "me", "pw-1", force_creation=True)
    g = kp.add_group(kp.root_group, "Privat")
    from lxml import etree
    etree.SubElement(e._element, "QualityCheck").text = "False"          # KDBX 4.1 elements
    etree.SubElement(g._element, "Tags").text = "x"
    vault.normalize_tree(kp.tree)                                        # KeePassXC writes complete entries
    kp.kdbx.header.value.minor_version = 1                               # like KeePassXC 2.7
    vault._original_save(kp)                                             # save raw, without our 4.0 cleanup
    assert vault.read_header(src).version == (4, 1)
    before = src.read_bytes()
    dev = tmp_path / "dev"
    dev.mkdir()
    st = storage.make(dev, storage.Confidence.DEVICE)
    target = deploy.deploy(st, src, "Test123456", write_password=False)
    assert src.read_bytes() == before                                    # original untouched
    h = vault.read_header(target)
    assert h.version == (4, 0) and all(ok for ok, _t in vault.header_checks(h))
    out = PyKeePass(str(target), password="Test123456")
    assert out.find_entries(title="Mail", first=True).password == "pw-1"
    xml = etree.tostring(out.tree).decode()
    assert "QualityCheck" not in xml and "<Tags>x</Tags>" not in xml
    assert not vault.report(out).blockers


def test_header_check_names_the_reason(tmp_path):
    from miixkey import vault
    p = tmp_path / "a.kdbx"
    kp = vault.create(p, "Test123456")
    kp.kdbx.header.value.minor_version = 1
    vault._original_save(kp)
    failed = [t for ok, t in vault.header_checks(vault.read_header(p)) if not ok]
    assert len(failed) == 1 and "4.1" in failed[0]


@pytest.mark.parametrize("lang", ["de", "fr", "it", "en"])
def test_decoy_database_is_valid_and_believable(tmp_path, lang):
    import collections
    from miixkey import decoy, vault
    p = tmp_path / "drs.kdbx"
    n = decoy.generate(p, "Decoy-Pass-123", 278, name="Alice Muster", lang=lang, seed=7)
    kp = vault.open_vault(p, "Decoy-Pass-123")
    assert n == len(kp.entries) == 278
    assert not vault.report(kp).blockers                       # device limits and firmware profile
    titles = [e.title for e in kp.entries]
    assert len(set(titles)) == len(titles)                     # no duplicate titles
    assert sum(t.endswith(")") for t in titles) < 0.15 * n     # mostly distinct services
    pws = collections.Counter(e.password for e in kp.entries)
    assert 1 < max(pws.values()) < 0.2 * n                     # some reuse, like a real person – not everywhere
    assert any("alice.muster" in (e.username or "") for e in kp.entries)
    years = {e.ctime.year for e in kp.entries}
    assert len(years) >= 4                                     # created over several years
    assert len({e.group.name for e in kp.entries}) >= 8
