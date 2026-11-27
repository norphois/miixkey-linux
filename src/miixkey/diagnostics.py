"""Self-test: check every MiixKey subsystem and produce a shareable report (no secrets).

Every check is read-only. No PIN is ever sent; FIDO and card PIN counters are
read with commands that do not consume retries.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, config, device, firmware, limits, storage, sync, timesync
from .settings import Settings
from .i18n import _

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
ICONS = {OK: "✅", WARN: "⚠️", FAIL: "❌", SKIP: "➖"}


@dataclass
class Check:
    area: str
    name: str
    status: str
    detail: str = ""
    hint: str = ""


@dataclass
class Report:
    created: float
    checks: list[Check] = field(default_factory=list)

    def add(self, *a, **kw) -> Check:
        c = Check(*a, **kw)
        self.checks.append(c)
        return c

    @property
    def summary(self) -> dict[str, int]:
        out = {OK: 0, WARN: 0, FAIL: 0, SKIP: 0}
        for c in self.checks:
            out[c.status] += 1
        return out

    def as_text(self, anonymize: bool = True, serials: list[str] | None = None) -> str:
        lines = [f"MiixKey-Diagnose · miixkey-linux {__version__} · "
                 f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(self.created))}",
                 f"System: {platform.freedesktop_os_release().get('PRETTY_NAME', platform.system())} · "
                 f"Kernel {platform.release()}", ""]
        area = None
        for c in self.checks:
            if c.area != area:
                area = c.area
                lines.append(f"[{area}]")
            text = f"  {ICONS[c.status]} {c.name}: {c.detail}"
            if c.hint and c.status in (WARN, FAIL):
                text += f"  → {c.hint}"
            lines.append(text)
        s = self.summary
        lines += ["", _("Summary: {s_ok} ok, {s_warn} warnings, {s_fail} errors, {s_skip} skipped").format(s_ok=s[OK], s_warn=s[WARN], s_fail=s[FAIL], s_skip=s[SKIP])]
        out = "\n".join(lines)
        if anonymize:
            for serial in serials or []:
                if serial:
                    out = out.replace(serial, "•" * len(serial))
            out = out.replace(str(Path.home()), "~")
        return out


def _run(cmd: list[str], timeout: float = 10) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def run_checks(include_network: bool = True) -> Report:
    rep = Report(time.time())
    st = Settings.load()

    # ------------------------------------------------------------ installation
    a = "Installation"
    rpm = _run(["rpm", "-q", "miixkey"])
    rep.add(a, _("Package"), OK if rpm and rpm.returncode == 0 else WARN,
            rpm.stdout.strip() if rpm and rpm.returncode == 0 else _("not installed as RPM ({version})").format(version=__version__),
            _("run ./install.sh"))
    rules = Path("/usr/lib/udev/rules.d/70-miixkey.rules")
    rep.add(a, _("udev rule (time sync, Chameleon)"), OK if rules.exists() else WARN,
            _("present") if rules.exists() else _("missing"), _("run ./install.sh"))
    plist = next(iter(Path("/usr/lib64/pcsc/drivers").glob("ifd-ccid.bundle/Contents/Info.plist")), None) \
        if Path("/usr/lib64/pcsc/drivers").exists() else None
    ccid_ok = bool(plist and "0x303A" in plist.read_text(errors="replace"))
    rep.add(a, _("CCID driver knows the MiixKey"), OK if ccid_ok else WARN,
            _("registered") if ccid_ok else _("not registered"), _("run ./install.sh"))
    pcscd = _run(["systemctl", "is-active", "pcscd.socket"])
    rep.add(a, _("pcscd (smart card service)"), OK if pcscd and pcscd.stdout.strip() == "active" else WARN,
            pcscd.stdout.strip() if pcscd else _("unknown"), "sudo systemctl enable --now pcscd.socket")

    # ------------------------------------------------------------------ device
    a = _("Device")
    devs = device.discover()
    dev = next((d for d in devs if d.recognized), devs[0] if devs else None)
    from . import chameleon
    cham = chameleon.find_ports()
    if not dev and cham:
        rep.add(a, _("Connection"), WARN, _("Chameleon mode (USB on the NRF chip)"),
                _("Turn off “Switch USB to NRF” for the remaining checks"))
    elif not dev:
        rep.add(a, _("Connection"), FAIL, _("no MiixKey found"), _("Plug in and unlock"))
    else:
        rep.add(a, _("Connection"), OK if dev.recognized else WARN,
                _("{dev_manufacturer} {dev_product} {dev_usb_id}, serial number {dev_serial}").format(dev_manufacturer=dev.manufacturer, dev_product=dev.product, dev_usb_id=dev.usb_id, dev_serial=dev.serial))
        mode = _("USB mode") if dev.block_devices and not dev.net_interfaces else _("Normal mode")
        rep.add(a, _("Mode"), OK, mode)

    # ------------------------------------------------------------- time sync
    a = _("Time")
    if dev and dev.net_interfaces:
        ip = timesync.interface_ipv4(dev.net_interfaces[0])
        rep.add(a, _("USB network"), OK if ip and ip.startswith("172.16.8.") else WARN,
                f"{dev.net_interfaces[0]} {ip or _('without address')}", _("Check NetworkManager"))
    else:
        rep.add(a, _("USB network"), SKIP, _("only in normal mode"))
    log = _run(["journalctl", "-u", "miixkey-timesync", "-n", "20", "--no-pager", "-o", "cat"])
    sent = [line for line in (log.stdout.splitlines() if log else []) if _("Time sent") in line]
    rep.add(a, _("Automatic time sync"), OK if sent else WARN,
            "zuletzt erfolgreich" if sent else _("no successful transfer in the log yet"),
            _("Re-plug the device in normal mode"))
    cur = time.strftime("%z")
    if not st.device_timezone:
        rep.add(a, _("Time zone on the device"), WARN, _("not entered"),
                _("On the device set Settings → System → Timezone to {cur} and enter it in the app").format(cur=cur))
    else:
        rep.add(a, _("Time zone on the device"), OK if st.device_timezone == cur else WARN,
                _("Device {st_device_timezone}, computer {cur}").format(st_device_timezone=st.device_timezone, cur=cur), _("Change it to {cur} on the device").format(cur=cur))

    # ------------------------------------------------------------------- FIDO
    a = "FIDO2 / Passkeys"
    if dev and dev.net_interfaces is not None and not (dev.block_devices and not dev.net_interfaces):
        try:
            from . import fido
            i = fido.info()
            rep.add(a, _("Reachable"), OK, f"{', '.join(i.versions)}, Firmware {i.firmware_version}")
            if not i.pin_set:
                rep.add(a, "PIN", WARN, _("no PIN set"), _("Set a PIN (e.g. with the first passkey in the browser)"))
            else:
                r = i.pin_retries
                rep.add(a, _("PIN attempts left"), OK if r and r >= 6 else WARN if r and r > 3 else FAIL,
                        _("{r} of 8").format(r=r), _("Caution: at 0 FIDO is blocked, unblocking only by deleting"))
        except Exception as exc:
            rep.add(a, _("Reachable"), FAIL, str(exc))
    else:
        rep.add(a, _("Reachable"), SKIP, _("only in normal mode"))

    # -------------------------------------------------------------- smartcard
    a = _("Smart card")
    try:
        from . import card
        ov = card.read_overview()
        if ov.openpgp:
            o = ov.openpgp
            keys = sum(1 for k in o.keys if k.fingerprint)
            rep.add(a, "OpenPGP", OK, _("Card {o_serial}, {keys}/3 keys").format(o_serial=o.serial, keys=keys))
            rep.add(a, _("OpenPGP PIN attempts"), OK if o.pin_retries >= 2 and o.admin_retries >= 2 else WARN,
                    f"PIN {o.pin_retries}, Admin {o.admin_retries}")
        if ov.piv:
            certs = sum(1 for c in ov.piv.certs if c.present)
            rep.add(a, "PIV", OK, _("{certs}/4 certificates, PIN attempts {ov_piv_pin_retries}").format(certs=certs, ov_piv_pin_retries=ov.piv.pin_retries))
    except Exception as exc:
        msg = str(exc)
        rep.add(a, _("Card reader"), SKIP if _("Normal mode") in msg or _("in use") in msg else WARN, msg)

    # ---------------------------------------------------------------- storage
    a = _("Drive and database")
    stg = next((s for s in storage.find(devs) if s.confidence is storage.Confidence.DEVICE), None)
    if not stg:
        rep.add(a, _("Drive"), SKIP, _("not mounted (only in USB mode)"))
    else:
        usage = shutil.disk_usage(stg.root)
        rep.add(a, _("Drive"), OK if usage.free > 8 << 20 else WARN,
                _("{stg_root}, {usage_free_20} MiB free of {usage_total_20} MiB").format(stg_root=stg.root, usage_free_20=usage.free >> 20, usage_total_20=usage.total >> 20))
        if not stg.config_present:
            rep.add(a, limits.CONFIG_FILE_NAME, FAIL, _("missing"), _("“Database to device” in the app creates it again"))
        else:
            data = config.read_config(stg.config_path)
            if not config.is_valid_layout(data):
                rep.add(a, limits.CONFIG_FILE_NAME, FAIL, _("invalid format (→ “wrong password”)"),
                        "miixkey set-password --reset-config")
            elif config.has_pending_password(data):
                rep.add(a, limits.CONFIG_FILE_NAME, WARN, _("The import password is still in plain text on the drive"),
                        _("Eject the drive and leave USB mode so that the device imports it"))
            else:
                rep.add(a, limits.CONFIG_FILE_NAME, OK, _("valid, no password stored"))
        n = len(stg.databases)
        rep.add(a, _("Databases"), OK if n == 1 else WARN if n == 0 else FAIL,
                ", ".join(p.name for p in stg.databases) or _("none"),
                _("The firmware supports exactly one database"))
        for db in stg.databases:
            size = db.stat().st_size
            rep.add(a, _("Size {db_name}").format(db_name=db.name), OK if size <= limits.MAX_FILE_BYTES else FAIL,
                    _("{size_1024} KiB (limit 4 MiB)").format(size_1024=size // 1024))
        for name, db in stg.mode_databases.items():
            rep.add(a, _(limits.MODE_DATABASES[name]), OK, _("{db_name} present ({db_stat_st_size_1024} KiB)").format(db_name=db.name, db_stat_st_size_1024=db.stat().st_size // 1024))
        try:
            from . import importers
            rows = len(importers.read_temp_csv(stg.temp_csv))
        except (OSError, ValueError):
            rows = 0
        if rows:
            rep.add(a, _("Entries newly created on the device"), WARN, _("{rows} in {limits_temp_csv_name} (plain text!)").format(rows=rows, limits_temp_csv_name=limits.TEMP_CSV_NAME),
                    _("In the app “Take over entries from device” – then temp.csv is emptied"))
        stray = [p.name for p in stg.root.iterdir() if p.name.startswith((".Trash", ".Trashes"))]
        if stray:
            rep.add(a, _("Recycle bin folders"), WARN, ", ".join(stray),
                    _("May contain deleted databases/passwords – empty them"))
        st_sync = sync.compare(st.kdbx_source, stg)
        rep.add(a, _("KeePassXC sync"),
                OK if st_sync.state is sync.SyncState.IN_SYNC else
                SKIP if st_sync.state is sync.SyncState.NO_SOURCE else WARN, st_sync.state.value)

    # ---------------------------------------------------------------- backups
    a = "Backups"
    from . import backup
    serial = dev.serial if dev else ""
    items = backup.list_backups(serial) if serial else []
    if items:
        age_days = (time.time() - items[0].created) / 86400
        rep.add(a, _("Last backup"), OK if age_days < 30 else WARN,
                _("{age_days:.0f} days ago, {len_items} versions").format(age_days=age_days, len_items=len(items)), _("Enable USB mode → automatic backup"))
    else:
        rep.add(a, _("Last backup"), WARN if serial else SKIP, _("none present") if serial else _("Device unknown"),
                _("Enable USB mode → automatic backup"))

    if st.full_backup_last:
        days = (time.time() - st.full_backup_last) / 86400
        limit = st.backup_reminder_days or 9999
        rep.add(a, _("Full backup"), OK if days < limit else WARN, _("{days:.0f} days ago").format(days=days),
                _("“Backup & migration” → create backup"))
    else:
        rep.add(a, _("Full backup"), WARN, _("none created yet"), _("“Backup & migration” → create backup"))

    # --------------------------------------------------------------- firmware
    a = "Firmware"
    for kind, label, installed in (("main", _("Main firmware (ESP32-P4)"), st.firmware_installed),
                                   ("nrf", "NRF-Firmware (Chameleon/BT/NFC)", st.nrf_installed)):
        rels = firmware.load_cache(kind)
        if include_network:
            try:
                rels = firmware.fetch_releases(kind)
                firmware.save_cache(rels, kind)
            except Exception:
                pass
        if not rels:
            rep.add(a, label, SKIP, _("no release information"))
        elif not installed:
            rep.add(a, label, WARN, _("installed version unknown, latest {rels_0_version_str}").format(rels_0_version_str=rels[0].version_str),
                    _("Enter the version in the app (device: Settings → About)"))
        else:
            newer = firmware.is_newer(rels[0], installed)
            rep.add(a, label, WARN if newer else OK,
                    f"{installed}" + (_(" → {rels_0_version_str} available").format(rels_0_version_str=rels[0].version_str) if newer else _(" (up to date)")))
    return rep


def serials_for_anonymizing() -> list[str]:
    return [d.serial for d in device.discover() if d.serial]


def default_report_path() -> Path:
    base = Path(os.environ.get("XDG_DOCUMENTS_DIR") or Path.home())
    return base / f"miixkey-diagnose-{time.strftime('%Y%m%d-%H%M%S')}.txt"
