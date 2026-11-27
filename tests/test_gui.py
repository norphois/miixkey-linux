import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")


@pytest.fixture(autouse=True)
def _no_hardware_no_dialogs(monkeypatch):
    """GUI tests must never see a real MiixKey (a plugged-in device would trigger the trust dialog)
    and must never block on a modal message box."""
    from PySide6.QtWidgets import QMessageBox
    from miixkey import device, storage
    from miixkey.gui import monitor as m
    monkeypatch.setattr(m, "take_snapshot", lambda: m.Snapshot())
    monkeypatch.setattr(device, "discover", lambda *a, **k: [])
    monkeypatch.setattr(storage, "find", lambda *a, **k: [])
    for name in ("question", "warning", "information", "critical"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.StandardButton.No))


def test_main_window_builds(tmp_path, monkeypatch):
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(k, str(tmp_path / k.lower()))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from miixkey.gui.app import MainWindow
    w = MainWindow(tray_only=True)
    assert w.tabs.count() == 24
    w.refresh(w.snap)
    w.monitor._timer.stop()
    w.close()


def test_lock_on_unplug_ignores_mode_switch(tmp_path, monkeypatch):
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(k, str(tmp_path / k.lower()))
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from miixkey import integration
    from miixkey.gui import monitor as m
    from miixkey.gui.app import MainWindow
    locked = []
    monkeypatch.setattr(integration, "lock_screen", lambda: locked.append(1) or True)
    w = MainWindow(tray_only=True)
    w.monitor._timer.stop()
    w.settings.lock_on_unplug = True
    monkeypatch.setattr(m, "take_snapshot", lambda: m.Snapshot(chameleon_ports=["/dev/ttyACM0"]))
    w._maybe_lock()
    assert locked == []                       # switched to Chameleon mode → no lock
    monkeypatch.setattr(m, "take_snapshot", lambda: m.Snapshot())
    w._maybe_lock()
    assert locked == [1]                      # really unplugged → lock
    w.close()



def test_ejected_storage_is_not_remounted(tmp_path, monkeypatch):
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(k, str(tmp_path / k.lower()))
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from miixkey.gui.app import MainWindow
    w = MainWindow(tray_only=True)
    w.monitor._timer.stop()
    mounted = []
    monkeypatch.setattr(w, "mount_storage", lambda part=None: mounted.append(part))
    w._ejected.add("/dev/sda1")
    w.on_storage_available("/dev/sda1")
    assert mounted == []
    w.on_disconnected()
    w.on_storage_available("/dev/sda1")
    assert mounted == ["/dev/sda1"]
    w.close()


def test_timezone_input_like_on_device():
    from miixkey.gui.app import normalize_tz
    assert normalize_tz("0100") == normalize_tz("+01:00") == normalize_tz("1") == "+0100"
    assert normalize_tz("-0930") == "-0930" and normalize_tz("") == ""
    for bad in ("abc", "2500", "+0115"):
        with pytest.raises(ValueError):
            normalize_tz(bad)


def test_kdbx_dialog_starts_at_existing_place(tmp_path, monkeypatch):
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(k, str(tmp_path / k.lower()))
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from miixkey.gui.app import MainWindow
    w = MainWindow(tray_only=True)
    w.monitor._timer.stop()
    (tmp_path / "docs").mkdir()
    w.settings.kdbx_source = str(tmp_path / "docs" / "gone.kdbx")          # file no longer exists
    assert w._kdbx_start_dir() == str(tmp_path / "docs")
    (tmp_path / "docs" / "real.kdbx").write_bytes(b"x")
    w.settings.kdbx_source = str(tmp_path / "docs" / "real.kdbx")
    assert w._kdbx_start_dir() == str(tmp_path / "docs" / "real.kdbx")
    w.settings.kdbx_source = str(tmp_path / "nowhere" / "x.kdbx")
    from pathlib import Path
    assert w._kdbx_start_dir() == str(Path.home())


def test_setup_manual_tick_does_not_crash(tmp_path, monkeypatch):
    """Ticking a manual setup step used to delete the checkbox inside its own toggled signal
    (refresh() replaced the scroll widget) → segfault. Must save the tick and survive."""
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(k, str(tmp_path / k.lower()))
    from PySide6.QtWidgets import QApplication, QCheckBox
    app = QApplication.instance() or QApplication([])
    from miixkey.gui.app import MainWindow
    from miixkey.gui.setup_tab import SetupTab
    w = MainWindow(tray_only=True)
    w.monitor._timer.stop()
    tab = next(w.tabs.widget(i) for i in range(w.tabs.count()) if isinstance(w.tabs.widget(i), SetupTab))
    boxes = [cb for cb in tab.area.widget().findChildren(QCheckBox) if cb.isEnabled() and not cb.isChecked()]
    assert boxes
    boxes[0].click()
    app.processEvents()
    assert any(w.settings.setup_done.values())
    after = [cb for cb in tab.area.widget().findChildren(QCheckBox) if cb.isEnabled() and cb.isChecked()]
    assert after                               # rebuilt view shows the tick
    w.close()
