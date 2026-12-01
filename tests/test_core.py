import struct
from pathlib import Path

import pytest
from pykeepass import create_database

from miixkey import config, deploy, limits, storage, timesync, vault

PW = "correct horse"
CONFIG = (limits.CONFIG_PASSWORD_PREFIX + "\r\nOther setting:1\r\n").encode()


def test_truncate_utf8_respects_code_points():
    text = "ä" * 60  # 120 bytes
    out = vault.truncate_utf8(text, limits.MAX_TITLE_BYTES)
    assert vault.utf8_len(out) <= limits.MAX_TITLE_BYTES
    assert out.endswith("…")
    assert vault.truncate_utf8("kurz", 95) == "kurz"


def test_config_password_roundtrip_keeps_crlf_and_rest():
    updated = config.format_config(CONFIG, "geheim")
    assert updated == (limits.CONFIG_PASSWORD_PREFIX + "geheim\r\nOther setting:1\r\n").encode()
    assert config.has_pending_password(updated)
    assert not config.has_pending_password(CONFIG)
    # replacing an existing password must not append
    again = config.format_config(updated, "neu")
    assert again.startswith((limits.CONFIG_PASSWORD_PREFIX + "neu\r\n").encode())


@pytest.mark.parametrize("bad", ["", "a\nb", "a\rb"])
def test_config_rejects_bad_passwords(bad):
    with pytest.raises(config.ConfigError):
        config.format_config(CONFIG, bad)


def test_config_rejects_unknown_layout():
    with pytest.raises(config.ConfigError):
        config.format_config(b"foo\n", "x")


def test_create_produces_v2_profile(tmp_path):
    kp = vault.create(tmp_path / "a.kdbx", PW)
    rep = vault.report(kp)
    assert rep.profile is vault.Profile.V2
    assert rep.version == (4, 0)
    assert rep.kdf_rounds == limits.DEFAULT_AES_KDF_ROUNDS
    assert rep.compatible, rep.blockers


def test_default_pykeepass_db_is_flagged_and_converts(tmp_path):
    p = tmp_path / "b.kdbx"
    kp = create_database(str(p), password=PW)  # AES + Argon2 + GZip
    kp.add_entry(kp.root_group, "x" * 120, "user", "secretpw")
    kp.save()
    kp = vault.open_vault(p, PW)
    rep = vault.report(kp)
    assert rep.profile is vault.Profile.UNKNOWN
    assert any("Titel" in b for b in rep.blockers)

    vault.apply_v2_profile(kp)
    assert vault.repair_titles(kp) == 1
    kp.save()
    kp2 = vault.open_vault(p, PW)
    rep2 = vault.report(kp2)
    assert rep2.profile is vault.Profile.V2, rep2
    assert rep2.compatible, rep2.blockers
    entry = kp2.entries[0]
    assert entry.password == "secretpw"  # protected values survive the inner-stream switch
    assert vault.utf8_len(entry.title) <= limits.MAX_TITLE_BYTES


def test_field_limits_reported(tmp_path):
    kp = vault.create(tmp_path / "c.kdbx", PW)
    kp.add_entry(kp.root_group, "t", "u" * 96, "p" * 128, url="h" * 128)
    kp.save()
    rep = vault.report(vault.open_vault(tmp_path / "c.kdbx", PW))
    text = "\n".join(rep.blockers)
    assert "Benutzername" in text and "Passwort" in text and "URL" in text


@pytest.mark.parametrize("bad", ["", " lead", "trail ", "x" * 128])
def test_master_password_rules(bad):
    with pytest.raises(ValueError):
        vault.validate_master_password(bad)


def _fake_drive(root: Path) -> None:
    (root / limits.CONFIG_FILE_NAME).write_bytes(CONFIG)
    (root / "Ducky").mkdir()


def test_storage_layout_detection(tmp_path):
    _fake_drive(tmp_path)
    (tmp_path / "._vault.kdbx").write_bytes(b"")
    (tmp_path / "emg.kdbx").write_bytes(b"")
    st = storage.make(tmp_path, storage.Confidence.DEVICE)
    assert st.config_present and st.script_directory and st.databases == []
    assert list(st.mode_databases) == ["emg.kdbx"]


def test_deploy_copies_backs_up_and_sets_password(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    drive = tmp_path / "drive"
    drive.mkdir()
    _fake_drive(drive)
    (drive / "old.kdbx").write_bytes(b"old")
    src = tmp_path / "new.kdbx"
    vault.create(src, PW)

    (drive / "drs.kdbx").write_bytes(b"duress")             # mode databases must never be touched
    st = storage.make(drive, storage.Confidence.EXACT_LAYOUT)
    with pytest.raises(deploy.DeployError):
        deploy.deploy(st, src, PW)  # existing database, no replace

    target = deploy.deploy(st, src, PW, replace=True)
    assert target == drive / "old.kdbx"
    assert target.read_bytes() == src.read_bytes()
    from miixkey import backup
    assert backup.list_backups("")[0].path.read_bytes() == b"old"
    assert config.has_pending_password((drive / limits.CONFIG_FILE_NAME).read_bytes())
    assert [p.name for p in drive.iterdir() if p.name.startswith(".")] == []
    assert (drive / "drs.kdbx").read_bytes() == b"duress"


def test_timesync_payload():
    assert timesync.build_payload(2_147_483_648) == b"timestamp=2147483648"


def test_keepassxc_public_custom_data_accepted_and_dropped_on_convert(tmp_path):
    """KeePassXC adds header field 12; the firmware profile has none."""
    from construct import Container
    p = tmp_path / "kx.kdbx"
    kp = vault.create(p, PW)
    hdr = kp.kdbx.header.value.dynamic_header
    hdr2 = Container()
    for k in hdr.keys():
        if k == "end":
            key = b"KPXC_DECRYPTION_TIME_PREFERENCE"
            raw = (b"\x00\x01" + b"\x04" + struct.pack("<I", len(key)) + key
                   + struct.pack("<I", 4) + struct.pack("<I", 1000) + b"\x00")
            hdr2["public_custom_data"] = Container(id="public_custom_data", data=raw)
        hdr2[k] = hdr[k]
    kp.kdbx.header.value.dynamic_header = hdr2
    kp.save()
    kp = vault.open_vault(p, PW)
    assert "public_custom_data" in kp.kdbx.header.value.dynamic_header
    # accepted as-is: the firmware loads unmodified KeePassXC files
    assert vault.detect_profile(kp) is vault.Profile.V2
    vault.apply_v2_profile(kp)
    kp.save()
    kp = vault.open_vault(p, PW)
    assert list(kp.kdbx.header.value.dynamic_header.keys()) == vault.V2_ORDER
    assert vault.detect_profile(kp) is vault.Profile.V2


def test_reset_invalid_config(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    (tmp_path / limits.CONFIG_FILE_NAME).write_bytes(b"Test123456")
    with pytest.raises(config.ConfigError):
        config.set_password(tmp_path, "Test123456")
    assert config.set_password(tmp_path, "Test123456", reset_invalid=True) is True
    # the old file (which may hold a plaintext password) must not be copied anywhere
    assert not (tmp_path / "xdg").exists() or not any((tmp_path / "xdg").rglob("*MiixKeyConfig*"))
    data = (tmp_path / limits.CONFIG_FILE_NAME).read_bytes()
    assert data.startswith((limits.CONFIG_PASSWORD_PREFIX + "Test123456\n").encode())


def _inner_xml(path, pw=PW):
    """Decrypt and return the raw inner XML bytes as written to disk."""
    from pykeepass.kdbx_parsing import KDBX
    from pykeepass.kdbx_parsing import common
    captured = {}
    orig = common.XML._decode

    def grab(self, data, con, p):
        captured["xml"] = data
        return orig(self, data, con, p)

    common.XML._decode = grab
    try:
        KDBX.parse_file(str(path), password=pw, keyfile=None, transformed_key=None, decrypt=True)
    finally:
        common.XML._decode = orig
    return captured["xml"]


def test_saved_xml_is_line_oriented_like_keepassxc(tmp_path):
    p = tmp_path / "x.kdbx"
    kp = vault.create(p, PW)
    kp.add_entry(kp.root_group, "Titel", "user", "pw", notes="a\nb")
    kp.save()
    xml = _inner_xml(p)
    assert xml.startswith(b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<KeePassFile>\n\t<Meta>')
    assert max(len(line) for line in xml.split(b"\n")) < 200
    assert b"\t\t\t\t<String>" in xml or b"\t\t\t<String>" in xml
    # reading back still works and values are intact
    e = vault.open_vault(p, PW).find_entries(title="Titel", first=True)
    assert (e.username, e.password, e.notes) == ("user", "pw", "a\nb")



def test_new_entries_get_keepassxc_shape(tmp_path):
    """Regression: a pykeepass-created entry crashed the firmware (missing IconID/URL/Notes, order)."""
    from lxml import etree
    p = tmp_path / "s.kdbx"
    kp = vault.create(p, PW)
    e = kp.add_entry(kp.root_group, "neu", "user", "pw")
    e.save_history()
    e.password = "pw2"
    g = kp.add_group(kp.root_group, "Ordner")
    kp.add_entry(g, "in Ordner", "u", "p")
    kp.save()
    kp = vault.open_vault(p, PW)
    assert vault.shape_issues(kp) == []
    root = etree.fromstring(_inner_xml(p).split(b"\n", 1)[1])
    for entry in root.iter("Entry"):
        tags = [c.tag if c.tag != "String" else "S:" + c.findtext("Key") for c in entry]
        assert tags[:12] == ["UUID", "IconID", "ForegroundColor", "BackgroundColor", "OverrideURL", "Tags",
                             "Times", "S:Notes", "S:Password", "S:Title", "S:URL", "S:UserName"], tags
        assert tags[12] == "AutoType"
        assert entry.find("AutoType/Association") is None
    assert kp.find_entries(title="neu", first=True).password == "pw2"
    assert vault.report(kp).compatible



def test_repair_db_keeps_backups_off_the_device(tmp_path, monkeypatch):
    from miixkey import backup, cli
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("MIIXKEY_PASSWORD", PW)
    drive = tmp_path / "drive"
    drive.mkdir()
    _fake_drive(drive)
    kp = vault.create(drive / "Vault.kdbx", PW)
    kp.add_entry(kp.root_group, "x", "u", "p")
    kp.save()
    assert cli.main(["repair-db", "--storage", str(drive)]) == 0
    assert sorted(p.name for p in drive.iterdir() if p.is_file()) == [limits.CONFIG_FILE_NAME, "Vault.kdbx"]
    assert backup.list_backups("")                         # backup went to the local backup folder
    assert config.has_pending_password((drive / limits.CONFIG_FILE_NAME).read_bytes())


def test_deploy_mode_databases_side_by_side(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    drive = tmp_path / "drive"
    drive.mkdir()
    _fake_drive(drive)
    normal = tmp_path / "normal.kdbx"
    vault.create(normal, PW)
    emg = tmp_path / "erbe.kdbx"
    vault.create(emg, "anderes-pw")
    st = storage.make(drive, storage.Confidence.EXACT_LAYOUT)
    deploy.deploy(st, normal, PW)
    st = storage.make(drive, storage.Confidence.EXACT_LAYOUT)
    t = deploy.deploy(st, emg, "anderes-pw", mode="emergency")
    assert t.name == "emg.kdbx"
    st = storage.make(drive, storage.Confidence.EXACT_LAYOUT)
    assert [p.name for p in st.databases] == ["normal.kdbx"] and list(st.mode_databases) == ["emg.kdbx"]
    # re-deploying the normal DB keeps emg.kdbx
    deploy.deploy(st, normal, PW, replace=True)
    assert (drive / "emg.kdbx").exists()
    with pytest.raises(deploy.DeployError, match="reserviert"):
        deploy.deploy(st, normal, PW, target_name="drs.kdbx", replace=True)


def test_deploy_case_insensitive_names_do_not_delete_new_file(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    drive = tmp_path / "drive"
    drive.mkdir()
    _fake_drive(drive)
    src = tmp_path / "e.kdbx"
    vault.create(src, PW)
    (drive / "EMG.KDBX").write_bytes(b"old emergency")     # firmware-style 8.3 upper-case name
    st = storage.make(drive, storage.Confidence.EXACT_LAYOUT)
    # simulate FAT: writing emg.kdbx replaces EMG.KDBX → here we emulate by removing the old name
    monkeypatch.setattr(deploy.cfg, "atomic_write",
                        lambda target, data: ((drive / "EMG.KDBX").unlink(missing_ok=True), target.write_bytes(data)))
    t = deploy.deploy(st, src, PW, mode="emergency", write_password=False, replace=True)
    assert t.exists() and t.read_bytes() == src.read_bytes()


def test_backups_dedupe_per_file(tmp_path, monkeypatch):
    from miixkey import backup
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    a, b = tmp_path / "Main.kdbx", tmp_path / "emg.kdbx"
    a.write_bytes(b"main")
    b.write_bytes(b"emg")
    for _ in range(3):
        backup.backup_file(a, "S")
        backup.backup_file(b, "S")
    assert len(backup.list_backups("S")) == 2               # no duplicates when nothing changed
    for i in range(4):
        a.write_bytes(f"main{i}".encode())
        backup.backup_file(a, "S", keep=2)
    names = [x.original_name for x in backup.list_backups("S")]
    assert names.count("Main.kdbx") == 2 and names.count("emg.kdbx") == 1   # emg not pushed out


def test_convert_refuses_kdbx3_with_hint(tmp_path):
    kp = vault.create(tmp_path / "x.kdbx", PW)
    kp.kdbx.header.value.major_version = 3          # simulate an old KDBX 3.1 file
    with pytest.raises(ValueError, match="KDBX 4"):
        vault.apply_v2_profile(kp)


def test_new_entry_has_no_shape_issue_after_normalize(tmp_path):
    from miixkey import kbdtest, vault
    kp = vault.create(tmp_path / "n.kdbx", "Test123456")
    kp.add_entry(kp.root_group, kbdtest.TEST_ENTRY_TITLE, "test", kbdtest.PASSWORD_TEXT, force_creation=True)
    assert vault.shape_issues(kp)            # raw pykeepass entry lacks fields
    vault.normalize_tree(kp.tree)
    assert vault.shape_issues(kp) == []
    assert not vault.report(kp, file_bytes=0).blockers


def test_save_fsyncs_file(tmp_path, monkeypatch):
    import os
    from miixkey import vault
    kp = vault.create(tmp_path / "s.kdbx", "Test123456")
    synced = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(fd), real(fd)))
    kp.save()
    assert len(synced) >= 2                  # file and directory
    vault.open_vault(tmp_path / "s.kdbx", "Test123456")


def test_sync_unreadable_device_db(tmp_path, monkeypatch):
    from miixkey import storage, sync
    src = tmp_path / "src.kdbx"
    src.write_bytes(b"a")
    root = tmp_path / "dev"
    root.mkdir()
    (root / "Test.kdbx").write_bytes(b"b")
    st = storage.make(root, storage.Confidence.CONFIRMED if hasattr(storage.Confidence, "CONFIRMED")
                      else list(storage.Confidence)[0])

    def boom(p):
        raise OSError(5, "Eingabe-/Ausgabefehler")
    monkeypatch.setattr(sync, "sha256", boom)
    assert sync.compare(src, st).state is sync.SyncState.UNREADABLE
    assert st.read_only is False
