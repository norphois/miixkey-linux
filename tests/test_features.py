import hashlib
import os
import time
from pathlib import Path

import pytest

from miixkey import backup, firmware, limits, storage, sync
from miixkey.settings import Settings


@pytest.fixture(autouse=True)
def xdg(tmp_path, monkeypatch):
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(k, str(tmp_path / k.lower()))


def test_backup_dedupes_and_prunes(tmp_path):
    src = tmp_path / "vault.kdbx"
    src.write_bytes(b"one")
    assert backup.backup_file(src, "100001") is not None
    assert backup.backup_file(src, "100001") is None  # unchanged → no new copy
    for i in range(5):
        src.write_bytes(f"v{i}".encode())
        backup.backup_file(src, "100001", keep=3)
    items = backup.list_backups("100001")
    assert len(items) == 3
    assert items[0].path.read_bytes() == b"v4"
    assert items[0].original_name == "vault.kdbx"
    assert oct(items[0].path.stat().st_mode & 0o777) == "0o600"


def test_settings_roundtrip_ignores_unknown_keys():
    s = Settings.load()
    s.kdbx_source = "/tmp/x.kdbx"
    s.save()
    Settings.path().write_text(Settings.path().read_text().replace("{", '{"bogus": 1,', 1))
    assert Settings.load().kdbx_source == "/tmp/x.kdbx"


def _api(tag, name, data, digest=True, body=""):
    sha = hashlib.sha256(data).hexdigest()
    return {"tag_name": tag, "published_at": "2026-10-01T00:00:00Z", "body": body,
            "assets": [{"name": name, "size": len(data),
                        "browser_download_url": f"https://github.com/Miixpro/x/releases/download/{tag}/{name}",
                        "digest": f"sha256:{sha}" if digest else None}]}


def test_release_parsing_and_versions():
    rels = firmware.releases_from_api("Miixpro/x", [
        _api("v1.5.2", "MiixKey_V1.5.2.bin", b"a"),
        _api("v1.4.8", "MiixKey-v1.4.8.bin", b"b"),
        _api("nrf-v1.4.2", "MiixKey_NRF_V1.4.2.zip", b"c"),  # NRF firmware must be ignored
    ])
    assert [r.version_str for r in rels] == ["1.5.2", "1.4.8"]
    assert firmware.is_newer(rels[0], "1.5.1")
    assert not firmware.is_newer(rels[0], "1.5.2")
    assert firmware.is_newer(rels[0], "")


def test_release_with_conflicting_checksums_is_dropped():
    bad = _api("v9.9.9", "MiixKey_V9.9.9.bin", b"x", body="SHA-256: `" + "0" * 64 + "`")
    assert firmware.releases_from_api("Miixpro/x", [bad]) == []


def test_firmware_copy_verifies(tmp_path):
    data = b"firmware-bytes"
    rel = firmware.releases_from_api("Miixpro/x", [_api("v1.5.3", "MiixKey_V1.5.3.bin", data)])[0]
    local = tmp_path / rel.asset_name
    local.write_bytes(data)
    drive = tmp_path / "drive"
    drive.mkdir()
    target = firmware.copy_to_storage(local, rel, drive)
    assert target.read_bytes() == data
    local.write_bytes(b"tampered")
    with pytest.raises(firmware.FirmwareError):
        firmware.copy_to_storage(local, rel, drive)


def test_download_rejects_foreign_urls():
    rel = firmware.releases_from_api("Miixpro/x", [_api("v1.5.3", "MiixKey_V1.5.3.bin", b"x")])[0]
    rel.url = "https://evil.example/MiixKey_V1.5.3.bin"
    with pytest.raises(firmware.FirmwareError):
        firmware.download(rel)


def _drive(tmp_path, db: bytes | None):
    d = tmp_path / "drive"
    d.mkdir(exist_ok=True)
    (d / limits.CONFIG_FILE_NAME).write_bytes(b"x")
    if db is not None:
        (d / "vault.kdbx").write_bytes(db)
    return storage.make(d, storage.Confidence.DEVICE)


def test_sync_states(tmp_path):
    src = tmp_path / "Passwords.kdbx"
    assert sync.compare("", _drive(tmp_path, b"a")).state is sync.SyncState.NO_SOURCE
    assert sync.compare(src, _drive(tmp_path, b"a")).state is sync.SyncState.SOURCE_MISSING
    src.write_bytes(b"a")
    st = _drive(tmp_path, b"a")
    assert sync.compare(src, st).state is sync.SyncState.IN_SYNC
    src.write_bytes(b"b")
    os.utime(st.databases[0], (time.time() - 100, time.time() - 100))
    assert sync.compare(src, st).state is sync.SyncState.SOURCE_NEWER
    os.utime(src, (time.time() - 500, time.time() - 500))
    assert sync.compare(src, st).state is sync.SyncState.DEVICE_NEWER


def test_storage_records_serial_field():
    s = storage.Storage(Path("/x"), storage.Confidence.DEVICE, False, None, [], "/dev/sda1", "100001")
    assert s.serial == "100001"


def test_firmware_cache_roundtrip():
    rels = firmware.releases_from_api("Miixpro/x", [_api("v1.5.2", "MiixKey_V1.5.2.bin", b"a")])
    firmware.save_cache(rels)
    loaded = firmware.load_cache()
    assert loaded == rels and loaded[0].version == (1, 5, 2)


def test_nrf_assets_parsed_separately():
    data = [_api("nrf-v1.4.2", "MiixKey_NRF_V1.4.2.zip", b"z"), _api("v1.5.2", "MiixKey_V1.5.2.bin", b"a")]
    nrf = firmware.releases_from_api("Miixpro/n", data, firmware.NRF_ASSET_RE)
    assert [r.asset_name for r in nrf] == ["MiixKey_NRF_V1.4.2.zip"]
    assert [r.asset_name for r in firmware.releases_from_api("Miixpro/n", data)] == ["MiixKey_V1.5.2.bin"]


def test_sync_both_changed_with_last_state(tmp_path):
    src = tmp_path / "Passwords.kdbx"
    src.write_bytes(b"base")
    st = _drive(tmp_path, b"base")
    last = {"src": backup.sha256(src), "dev": backup.sha256(st.databases[0])}
    src.write_bytes(b"local change")
    st.databases[0].write_bytes(b"device change")
    assert sync.compare(src, st, last).state is sync.SyncState.BOTH_CHANGED
    src.write_bytes(b"base")
    assert sync.compare(src, st, last).state is sync.SyncState.DEVICE_NEWER
