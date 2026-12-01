import pytest

from miixkey import diagnostics, fullbackup, inventory, limits


@pytest.fixture(autouse=True)
def xdg(tmp_path, monkeypatch):
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(k, str(tmp_path / k.lower()))


def test_encrypt_roundtrip_and_wrong_pass():
    blob = fullbackup.encrypt(b"secret data", "correct horse battery")
    assert b"secret" not in blob
    assert fullbackup.decrypt(blob, "correct horse battery") == b"secret data"
    with pytest.raises(fullbackup.BackupError):
        fullbackup.decrypt(blob, "wrong passphrase!")
    tampered = bytearray(blob)
    tampered[-1] ^= 1
    with pytest.raises(fullbackup.BackupError):
        fullbackup.decrypt(bytes(tampered), "correct horse battery")
    with pytest.raises(fullbackup.BackupError):
        fullbackup.encrypt(b"x", "short")


def test_full_backup_and_restore(tmp_path):
    from miixkey import wallpaper as wp
    drive = tmp_path / "drive"
    (drive / "Ducky").mkdir(parents=True)
    (drive / "Vault.kdbx").write_bytes(b"kdbx-bytes")
    (drive / limits.CONFIG_FILE_NAME).write_text("x")
    (drive / "Ducky" / "hello.txt").write_text("STRING hi")
    wall = wp.rgba_to_bin(b"\x10\x20\x30\xff" * (wp.WIDTH * wp.HEIGHT))
    (drive / wp.FILE_NAME).write_bytes(wall)
    recs = {"S:1": inventory.CardRecord("S", 1, passkeys=["github.com (alice)"])}
    inventory.save(recs)

    blob = fullbackup.create(drive, "S", "a long passphrase")
    manifest, files = fullbackup.open_backup(blob, "a long passphrase")
    assert manifest.device_serial == "S"
    assert manifest.passkey_accounts == ["github.com (alice)"]
    assert files["database/Vault.kdbx"] == b"kdbx-bytes"
    assert files["Ducky/hello.txt"] == b"STRING hi"
    assert limits.CONFIG_FILE_NAME not in files            # never back up the config (may hold a password)

    new = tmp_path / "new"
    new.mkdir()
    done = fullbackup.restore_items(files, new, scripts=True, wallpaper=True)
    assert (new / "Ducky" / "hello.txt").read_text() == "STRING hi"
    assert (new / wp.FILE_NAME).read_bytes() == wall
    assert sorted(done) == ["Ducky/hello.txt", wp.FILE_NAME]


def test_inventory_identify_and_single_device():
    a = inventory.CardRecord("DEV1", 1, openpgp_serial="E270B401", passkeys=["github.com (p)", "gitlab.com (p)"])
    b = inventory.CardRecord("DEV2", 1, openpgp_serial="AAAA0001", passkeys=["github.com (p)"])
    recs = {a.key: a, b.key: b}
    inventory.save(recs)
    loaded = inventory.load()
    assert inventory.identify(loaded, "DEV1", "E270B401").number == 1
    assert inventory.identify(loaded, "DEV1", "AAAA0001") is None
    assert inventory.single_device_passkeys(loaded) == [("gitlab.com (p)", "DEV1")]


def test_report_anonymizes():
    r = diagnostics.Report(0)
    r.add("Gerät", "Verbindung", diagnostics.OK, "Seriennummer 100001")
    text = r.as_text(serials=["100001"])
    assert "100001" not in text and "••••••" in text
    assert "1 ok" in text


def test_emergency_sheet_has_no_secrets(tmp_path):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from miixkey import emergency
    from miixkey.settings import Settings
    st = Settings.load()
    st.device_names = {"100001": "Haupt-Key"}
    st.kdbx_source = "/home/x/Passwords.kdbx"
    st.save()
    inventory.save({"100001:1": inventory.CardRecord("100001", 1, "Privat", passkeys=["github.com (p)"])})
    html_text = emergency.build_html()
    assert "Haupt-Key" in html_text and "github.com (p)" in html_text and "Passwords.kdbx" in html_text
    assert "Masterpasswort hinterlegt bei" in html_text
    pdf = emergency.write_pdf(html_text, tmp_path / "n.pdf")
    assert pdf.read_bytes().startswith(b"%PDF")
