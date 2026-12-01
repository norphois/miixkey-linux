import time

import pytest

from miixkey import health
from miixkey.gui import monitor as m
from miixkey.settings import Settings


@pytest.fixture(autouse=True)
def xdg(tmp_path, monkeypatch):
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(k, str(tmp_path / k.lower()))


def test_lights_without_device():
    st = Settings()
    ls = {light.key: light for light in health.lights(m.Snapshot(), st)}
    assert ls["device"].level == health.GREY
    assert ls["full"].level == health.RED and ls["full"].page == "fullbackup_tab"
    assert ls["tz"].level == health.YELLOW
    st.device_timezone = time.strftime("%z")
    st.full_backup_last = time.time()
    ls = {light.key: light for light in health.lights(m.Snapshot(), st)}
    assert ls["tz"].level == health.GREEN and ls["full"].level == health.GREEN


def test_setup_steps_progress():
    st = Settings()
    steps = health.setup_steps(m.Snapshot(), st)
    keys = [s.key for s in steps]
    assert keys[0] == "firmware" and "sheet" in keys and "full_backup" in keys
    manual = next(s for s in steps if s.key == "fido_pin")
    assert manual.auto is None and not health.step_done(manual, st)
    st.setup_done["fido_pin"] = True
    assert health.step_done(manual, st)
    st.full_backup_last = time.time()
    st.emergency_sheet_created = True
    done = {s.key for s in health.setup_steps(m.Snapshot(), st) if health.step_done(s, st)}
    assert {"full_backup", "sheet", "fido_pin"} <= done


def test_keyboard_light(monkeypatch):
    monkeypatch.setattr(health, "host_layout", lambda: "ch")
    st = Settings()
    get = lambda: {x.key: x for x in health.lights(m.Snapshot(), st)}["keyboard"]   # noqa: E731
    assert get().level == health.YELLOW and get().page == "kbd_tab"
    st.keyboard_tested, st.keyboard_test_layout = True, "ch"
    assert get().level == health.GREEN and "ch" in get().text
    st.bad_chars = "yzYZ"
    assert get().level == health.RED                       # letters wrong → passwords mistyped
    st.bad_chars = "^`"
    assert get().level == health.YELLOW
    st.bad_chars, st.keyboard_test_layout = "", "us"
    assert get().level == health.YELLOW and "wiederholen" in get().text
