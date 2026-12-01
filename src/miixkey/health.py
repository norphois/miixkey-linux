"""Cheap status checks (no device I/O) for the overview traffic lights and the setup assistant."""

from __future__ import annotations

import time
from dataclasses import dataclass

from . import backup, config, firmware, inventory, ssh, sync
from .i18n import _

GREEN, YELLOW, RED, GREY = "green", "yellow", "red", "grey"


@dataclass
class Light:
    key: str
    label: str
    level: str
    text: str
    page: str = ""          # attribute name of the page to open (e.g. "fullbackup_tab")


def local_offset() -> str:
    return time.strftime("%z")


_layout_cache: tuple[float, str] = (0.0, "")


def host_layout() -> str:
    """Computer keyboard layout, cached for a minute (localectl is a subprocess)."""
    global _layout_cache
    if time.monotonic() - _layout_cache[0] > 60:
        from . import kbdtest
        _layout_cache = (time.monotonic(), kbdtest.host_layout())
    return _layout_cache[1]


def lights(snap, st) -> list[Light]:
    out: list[Light] = []
    d = snap.device if snap else None
    s = snap.storage if snap else None
    if d:
        out.append(Light("device", _("Device"), GREEN, f"{st.device_names.get(d.serial, d.serial)} · {snap.mode}"))
    elif snap and snap.chameleon_ports:
        out.append(Light("device", _("Device"), YELLOW, _("Chameleon mode (USB on the NRF)"), "chameleon_tab"))
    else:
        out.append(Light("device", _("Device"), GREY, _("not connected")))

    cur = local_offset()
    if not st.device_timezone:
        out.append(Light("tz", _("Time zone"), YELLOW, _("not entered (computer {cur})").format(cur=cur), "overview"))
    elif st.device_timezone != cur:
        out.append(Light("tz", _("Time zone"), RED, _("Device {st_device_timezone}, computer {cur} – change it on the device").format(st_device_timezone=st.device_timezone, cur=cur),
                         "overview"))
    else:
        out.append(Light("tz", _("Time zone"), GREEN, f"{cur}"))

    if s:
        try:
            data = config.read_config(s.config_path) if s.config_present else b""
            bad_cfg = s.config_present and not config.is_valid_layout(data)
            pending = config.has_pending_password(data) if data else False
        except (OSError, config.ConfigError):
            bad_cfg, pending = True, False
        from . import importers
        try:
            temp_rows = len(importers.read_temp_csv(s.temp_csv))
        except (OSError, ValueError):
            temp_rows = 0
        if bad_cfg or len(s.databases) > 1:
            out.append(Light("db", _("Database"), RED, _("Configuration invalid or several databases"),
                             "selftest_tab"))
        elif not s.databases:
            out.append(Light("db", _("Database"), YELLOW, _("no database on the device"), "entries_tab"))
        elif temp_rows:
            out.append(Light("db", _("Database"), YELLOW, _("Take over {temp_rows} entries created on the device").format(temp_rows=temp_rows),
                             "entries_tab"))
        elif pending:
            out.append(Light("db", _("Database"), YELLOW, _("Import password is still on the drive – eject"),
                             "overview"))
        else:
            state = sync.compare(st.kdbx_source, s, st.sync_state.get(s.serial or "unbekannt"))
            level = {sync.SyncState.IN_SYNC: GREEN, sync.SyncState.NO_SOURCE: GREEN}.get(state.state, YELLOW)
            text = s.databases[0].name + ("" if state.state is sync.SyncState.NO_SOURCE
                                          else f" · KeePassXC: {state.state.value}")
            out.append(Light("db", _("Database"), level, text, "" if level == GREEN else "sync_tab"))
    else:
        out.append(Light("db", _("Database"), GREY, _("USB mode for details")))

    items = backup.list_backups(d.serial) if d else []
    if d and items:
        age = (time.time() - items[0].created) / 86400
        out.append(Light("backup", _("Backup"), GREEN if age < 30 else YELLOW, _("last one {age:.0f} days ago").format(age=age),
                         "backup_page"))
    elif d:
        out.append(Light("backup", _("Backup"), YELLOW, _("none yet – turn on USB mode"), "backup_page"))

    if st.full_backup_last:
        age = (time.time() - st.full_backup_last) / 86400
        limit = st.backup_reminder_days or 9999
        out.append(Light("full", _("Full backup"), GREEN if age < limit else YELLOW, _("{age:.0f} days ago").format(age=age),
                         "fullbackup_tab"))
    else:
        out.append(Light("full", _("Full backup"), RED, _("never created"), "fullbackup_tab"))

    host = host_layout()
    from .kbdtest import layout_name
    pw_layout = layout_name(st.keyboard_password_layout) if st.keyboard_password_layout else ""
    sc_layout = layout_name(st.keyboard_script_layout) if st.keyboard_script_layout else ""
    scripts_only = bool(st.keyboard_tested and not pw_layout and sc_layout)
    if scripts_only:
        out.append(Light("keyboard", _("Keyboard"), YELLOW, _("Scripts: {sc_layout} · passwords not tested yet (test via the password entry)").format(sc_layout=sc_layout), "kbd_tab"))
    elif not st.keyboard_tested:
        out.append(Light("keyboard", _("Keyboard"), YELLOW, _("not tested yet – does the device type correctly here?"),
                         "kbd_tab"))
    elif st.keyboard_test_layout and host and st.keyboard_test_layout != host:
        out.append(Light("keyboard", _("Keyboard"), YELLOW, _("Computer layout is now {host}, tested with {st_keyboard_test_layout} – repeat the test").format(host=host, st_keyboard_test_layout=st.keyboard_test_layout), "kbd_tab"))
    elif st.bad_chars:
        n = len(st.bad_chars)
        out.append(Light("keyboard", _("Keyboard"), RED if any(c.isalnum() for c in st.bad_chars) else YELLOW,
                         _("{n} characters arrive wrongly ({st_bad_chars_12}{if_n_12_else}) – check the layout on the device").format(n=n, st_bad_chars_12=st.bad_chars[:12], if_n_12_else='…' if n > 12 else ''), "kbd_tab"))
    else:
        out.append(Light("keyboard", _("Keyboard"), GREEN, _("Device types correctly (computer: {host_or})").format(host_or=host or '?')))
    kb = out[-1]
    if kb.key == "keyboard" and pw_layout and kb.text and not scripts_only:
        layouts = _("Passwords: {pw_layout}").format(pw_layout=pw_layout) + (_(" · Scripts: {sc_layout}").format(sc_layout=sc_layout) if sc_layout else "")
        kb.text = layouts + " · " + kb.text
    elif kb.key == "keyboard" and st.keyboard_tested and st.keyboard_device_layout and not pw_layout \
            and not sc_layout and kb.level != GREEN:
        kb.text = _("Device types like {layout_name_st_keyboard_} · ").format(layout_name_st_keyboard_=layout_name(st.keyboard_device_layout)) + kb.text

    rels = firmware.load_cache()
    if not rels:
        out.append(Light("fw", _("Firmware"), GREY, _("no release information"), "firmware_page"))
    elif not st.firmware_installed:
        out.append(Light("fw", _("Firmware"), YELLOW, _("enter the installed version"), "firmware_page"))
    elif firmware.is_newer(rels[0], st.firmware_installed):
        out.append(Light("fw", _("Firmware"), YELLOW, _("{st_firmware_installed} → {rels_0_version_str} available").format(st_firmware_installed=st.firmware_installed, rels_0_version_str=rels[0].version_str),
                         "firmware_page"))
    else:
        out.append(Light("fw", _("Firmware"), GREEN, _("{st_firmware_installed} up to date").format(st_firmware_installed=st.firmware_installed)))
    return out


# ------------------------------------------------------------------ setup assistant
@dataclass
class Step:
    key: str
    title: str
    text: str
    page: str
    auto: bool | None        # True/False = detected; None = only the user can confirm
    optional: bool = False


def setup_steps(snap, st) -> list[Step]:
    d = snap.device if snap else None
    serial = d.serial if d else ""
    rels = firmware.load_cache()
    fw_ok = bool(st.firmware_installed) and not (rels and firmware.is_newer(rels[0], st.firmware_installed))
    recs = inventory.load()
    has_card = any(r.device_serial == serial for r in recs.values()) if serial else None
    try:
        from . import integration
        u2f = integration.u2f_registered() > 0
    except Exception:
        u2f = False
    return [
        Step("firmware", _("Firmware up to date"), _("Enter the version (device: Settings → About) or update."),
             "firmware_page", fw_ok),
        Step("timezone", _("Time zone"), _("On the device Settings → System → Timezone and enter it on the overview."),
             "overview", st.device_timezone == local_offset()),
        Step("name", _("Device name"), _("Give it a name on the overview."), "overview",
             bool(serial and serial in st.device_names) if serial else None),
        Step("keyboard", _("Keyboard test"), _("Check whether the device types all characters correctly; set the layout on the device accordingly."), "kbd_tab", bool(st.keyboard_tested)),
        Step("fido_pin", _("FIDO PIN set and written down"), _("Is set with the first passkey in the browser; enter where the note is kept on the emergency sheet."), "fido_page", None),
        Step("card_pins", _("OpenPGP/PIV PINs changed"), _("Replace the factory defaults (123456 / 12345678)."),
             "card_page", None, optional=True),
        Step("kdbx", _("KeePassXC file linked"), _("Choose your main database."), "sync_tab", bool(st.kdbx_source)),
        Step("database", _("Database on the device"), _("Upload or merge; then eject the drive."),
             "sync_tab", bool(st.sync_state.get(serial)) if serial else None),
        Step("inventory", _("Card(s) recorded in the inventory"), _("Select your everyday card on the device and record it."),
             "inventory_tab", has_card),
        Step("ssh", _("SSH key"), _("Create a FIDO key and add it on servers/GitLab."),
             "ssh_tab", bool(ssh.fido_keys()), optional=True),
        Step("sudo", "sudo per MiixKey", _("Register, enable, test."), "integration_tab", u2f,
             optional=True),
        Step("second_key", _("Second key / recovery codes"), _("Store a second passkey or codes for important accounts."), "twofa_tab", None),
        Step("full_backup", _("Full backup"), _("Create an encrypted backup and keep it in a second place."), "fullbackup_tab", bool(st.full_backup_last)),
        Step("sheet", _("Emergency sheet"), _("Create, fill in, keep safe."), "fullbackup_tab",
             bool(st.emergency_sheet_created)),
    ]


def step_done(step: Step, st) -> bool:
    return bool(step.auto) or bool(st.setup_done.get(step.key))
