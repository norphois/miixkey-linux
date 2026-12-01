"""Command line interface: ``miixkey <command>``."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
from pathlib import Path

from . import __version__, backup, config, deploy, device, firmware, limits, storage, timesync, vault
from .settings import Settings
from .i18n import _


def _password(args, prompt=_("KDBX master password: "), confirm=False) -> str:
    env = os.environ.get("MIIXKEY_PASSWORD")
    if getattr(args, "password_stdin", False):
        return sys.stdin.readline().rstrip("\n")
    if env:
        return env
    pw = getpass.getpass(prompt)
    if confirm and getpass.getpass(_("Repeat: ")) != pw:
        sys.exit(_("Passwords do not match"))
    return pw


def _storage(args) -> storage.Storage:
    if getattr(args, "storage", None):
        return storage.make(Path(args.storage), storage.Confidence.LIKELY_LAYOUT)
    found = storage.find()
    if not found:
        sys.exit(_("No MiixKey drive found (plugged in and mounted in Dolphin?). Alternatively pass --storage PATH."))
    return found[0]


def cmd_status(args) -> int:
    devs = device.discover()
    if not devs:
        print(_("No MiixKey connected."))
    for d in devs:
        state = _("recognised") if d.recognized else _("unconfirmed")
        print(_("Device {d_usb_id}  {d_manufacturer} {d_product}  serial {d_serial_or}  [{state}]").format(d_usb_id=d.usb_id, d_manufacturer=d.manufacturer, d_product=d.product, d_serial_or=d.serial or '-', state=state))
        print(_("  USB:      bus {d_busnum} device {d_devnum}  ({d_sysfs_path_name})").format(d_busnum=d.busnum, d_devnum=d.devnum, d_sysfs_path_name=d.sysfs_path.name))
        for n in d.net_interfaces:
            print(_("  Network: {n}  IPv4 {timesync_interface_ipv4_}").format(n=n, timesync_interface_ipv4_=timesync.interface_ipv4(n) or '-'))
        for b in d.block_devices:
            print(_("  Storage: /dev/{b}  partitions: {join_device_partitions_o}").format(b=b, join_device_partitions_o=', '.join(device.partitions_of(b))))
    for s in storage.find(devs):
        print(_("Drive: {s_root}  ({s_confidence_value}{s_source_if_s_source_els})").format(s_root=s.root, s_confidence_value=s.confidence.value, s_source_if_s_source_els=', ' + s.source if s.source else ''))
        print(_("  {limits_config_file_name}: {ja_if_s_config_present_e}   scripts: {s_script_directory_name_}").format(limits_config_file_name=limits.CONFIG_FILE_NAME, ja_if_s_config_present_e=_('yes') if s.config_present else _('no'), s_script_directory_name_=s.script_directory.name if s.script_directory else '-'))
        if s.config_present:
            try:
                pending = config.has_pending_password(config.read_config(s.config_path))
                if pending:
                    print(_("  ! There is still a password in the configuration (import pending)"))
            except (OSError, config.ConfigError):
                pass
        for db in s.databases:
            print(_("  Database: {db_name}  ({db_stat_st_size} bytes)").format(db_name=db.name, db_stat_st_size=db.stat().st_size))
        for name, db in s.mode_databases.items():
            print(f"  {_(limits.MODE_DATABASES[name])}: {db.name}  ({db.stat().st_size} Bytes)")
        pending = _temp_rows(s)
        if pending:
            print(_("  ! {pending} entries newly created on the device in {limits_temp_csv_name} (plain text) – take them over with 'miixkey import-temp'").format(pending=pending, limits_temp_csv_name=limits.TEMP_CSV_NAME))
        if len(s.databases) > 1:
            print(_("  ! More than one database – the firmware supports only one"))
    return 0


def _temp_rows(s) -> int:
    from . import importers
    try:
        return len(importers.read_temp_csv(s.temp_csv))
    except (OSError, ValueError):
        return 0


def _print_report(rep: vault.Report) -> None:
    print(_("Profile:      {rep_profile_value}").format(rep_profile_value=rep.profile.value))
    print(f"Format:       KDBX {rep.version[0]}.{rep.version[1]}, {rep.cipher}, "
          + _("compression {state}, inner stream {stream}").format(
              state=_("on") if rep.compression else _("off"), stream=rep.inner_stream))
    print(f"KDF:          {rep.kdf}" + (_(", {rep_kdf_rounds} rounds").format(rep_kdf_rounds=rep.kdf_rounds) if rep.kdf_rounds else ""))
    print(_("Size:         {rep_file_bytes} bytes, {rep_entries} entries, {rep_groups} folders").format(rep_file_bytes=rep.file_bytes, rep_entries=rep.entries, rep_groups=rep.groups))
    for w in rep.warnings:
        print(_("WARNING:  {w}").format(w=w))
    for b in rep.blockers:
        print(f"PROBLEM:  {b}")
    print(_("=> compatible with the device") if rep.compatible else f"=> {len(rep.blockers)} Problem(e)")


def _find_db(args) -> Path:
    if args.file:
        return Path(args.file)
    s = _storage(args)
    if not s.single_database:
        sys.exit(_("There must be exactly one database on the drive; please specify the file"))
    return s.single_database


def cmd_check(args) -> int:
    path = _find_db(args)
    kp = vault.open_vault(path, _password(args), args.keyfile)
    rep = vault.report(kp)
    print(_("File:         {path}").format(path=path))
    _print_report(rep)
    for t in vault.overlong_titles(kp):
        print(_("  overlong title ({t_utf8_bytes} B): {t_title!r}").format(t_utf8_bytes=t.utf8_bytes, t_title=t.title))
    return 0 if rep.compatible else 1


def _save(kp, path: Path, output: str | None) -> Path:
    """Save in place with a backup. Backups never go onto the MiixKey drive (only one DB file belongs there)."""
    out = Path(output) if output else path
    if out == path:
        drive = next((s for s in storage.find() if path.parent == s.root), None)
        if drive or (path.parent / limits.CONFIG_FILE_NAME).exists():
            b = backup.backup_file(path, drive.serial if drive else "", Settings.load().backup_keep)
            print(f"Backup: {b.path if b else _('unchanged, the last backup is up to date')}")
        else:
            bak = path.with_name(path.name + f".{time.strftime('%Y%m%d-%H%M%S')}.bak")
            bak.write_bytes(path.read_bytes())
            print(f"Backup: {bak}")
    kp.save(str(out))
    return out


def _refresh_import_password(path: Path, pw: str) -> None:
    """A database changed on the MiixKey drive is only re-imported if the password is in the config."""
    if (path.parent / limits.CONFIG_FILE_NAME).exists() and path.name.lower() not in limits.MODE_DATABASES:
        try:
            config.check_target(path.parent)      # never next to a local copy or a foreign drive
        except config.ConfigError as exc:
            print(_("Import password not stored: {exc}").format(exc=exc))
            return
        config.set_password(path.parent, pw, reset_invalid=True)
        print(_("Import password stored in {limits_config_file_name} – eject the drive, leave USB mode.").format(limits_config_file_name=limits.CONFIG_FILE_NAME))


def cmd_repair_titles(args) -> int:
    path = _find_db(args)
    kp = vault.open_vault(path, _password(args), args.keyfile)
    issues = vault.overlong_titles(kp)
    if not issues:
        print(_("No overlong titles."))
        return 0
    replacements = {}
    for i in issues:
        suggestion = vault.truncate_utf8(i.title, limits.MAX_TITLE_BYTES)
        if args.yes:
            replacements[i.uuid] = suggestion
            continue
        print(f"\n{i.path + '/' if i.path else ''}{i.title}  ({i.utf8_bytes} Bytes)")
        new = input(_("New title [{suggestion}]: ").format(suggestion=suggestion)).strip() or suggestion
        replacements[i.uuid] = new
    n = vault.repair_titles(kp, replacements)
    out = _save(kp, path, args.output)
    _refresh_import_password(out, kp.password)
    print(_("{n} titles shortened, saved: {out}").format(n=n, out=out))
    return 0


def cmd_convert(args) -> int:
    path = Path(args.file)
    kp = vault.open_vault(path, _password(args), args.keyfile)
    if args.keyfile:
        sys.exit(_("The firmware does not support key files – please use a password only"))
    vault.validate_master_password(kp.password)
    vault.apply_v2_profile(kp, args.rounds)
    if args.repair_titles:
        vault.repair_titles(kp)
    out = _save(kp, path, args.output)
    _refresh_import_password(out, kp.password)
    rep = vault.report(vault.open_vault(out, kp.password))
    print(_("Saved: {out}").format(out=out))
    _print_report(rep)
    return 0 if rep.compatible else 1


def cmd_create(args) -> int:
    if args.on_device:
        s = _storage(args)
        if s.databases:
            sys.exit(_("There is already {s_databases_0_name} on the drive").format(s_databases_0_name=s.databases[0].name))
        path = s.root / (args.name or "MiixKey.kdbx")
    else:
        path = Path(args.file or "MiixKey.kdbx")
    if path.exists():
        sys.exit(_("{path} already exists").format(path=path))
    pw = _password(args, _("New master password: "), confirm=True)
    vault.create(path, pw, args.rounds)
    print(_("Created: {path}").format(path=path))
    if args.on_device:
        config.set_password(s.root, pw, reset_invalid=args.reset_config)
        print(_("Password for the import stored in {limits_config_file_name} (the device deletes it after reading).").format(limits_config_file_name=limits.CONFIG_FILE_NAME))
    return 0


def cmd_deploy(args) -> int:
    s = _storage(args)
    if args.mode == "duress" and not args.yes_duress:
        sys.exit(_("Duress mode: the duress PIN deletes all other databases and smart card data on the device. Pass --yes-duress to confirm."))
    target = deploy.deploy(s, Path(args.file), _password(args), args.name, mode=args.mode,
                           write_password=not args.no_password, replace=args.replace,
                           reset_config=args.reset_config, serial=s.serial)
    print(_("Copied to device: {target}").format(target=target))
    if not args.no_password:
        print(_("Password stored in {limits_config_file_name}; please eject the drive safely.").format(limits_config_file_name=limits.CONFIG_FILE_NAME))
    return 0


def cmd_header(args) -> int:
    """Show the format of a KDBX file and every firmware requirement – without the password."""
    h = vault.read_header(args.file)
    print(f"KDBX {h.version[0]}.{h.version[1]} · {h.cipher} · KDF {h.kdf} · {h.rounds or '–'} · "
          f"{'GZip' if h.compressed else '–'}")
    checks = vault.header_checks(h)
    for ok, txt in checks:
        print(("  ✓ " if ok else "  ✗ ") + txt)
    return 0 if all(ok for ok, _t in checks) else 1


def cmd_decoy(args) -> int:
    """Create a believable decoy database for the duress mode (random passwords, no real data)."""
    from . import decoy
    out = Path(args.file)
    if out.exists():
        sys.exit(_("{path} already exists").format(path=out))
    pw = _password(args, _("Password of the decoy database: "), confirm=True)
    n = decoy.generate(out, pw, args.count, name=args.name or "", email=args.email or "")
    print(_("Decoy database created") + f": {out} ({n})")
    return 0


def cmd_trust(args) -> int:
    """Confirm a connected MiixKey as the user's own device (needed before the password is written)."""
    from .settings import Settings
    st = Settings.load()
    devs = [s for s in storage.find() if s.confidence is storage.Confidence.DEVICE]
    if not devs:
        sys.exit(_("No MiixKey in USB mode found."))
    for s in devs:
        if st.is_trusted(s.serial):
            print(_("Serial number {s_serial}: already confirmed.").format(s_serial=s.serial))
            continue
        print(_("MiixKey with serial number {s_serial} at {s_root}").format(s_serial=s.serial, s_root=s.root))
        print(_("Compare the number with the device (Settings → About). Only your own MiixKey may receive the database password."))
        if input(_("Is this your device? [y/N] ")).strip().lower() in ("y", "yes", "j", "ja", "o", "oui", "s", "si", "sì"):
            st.trust(s.serial)
            print(_("Confirmed."))
    return 0


def cmd_set_password(args) -> int:
    s = _storage(args)
    if config.set_password(s.root, _password(args), reset_invalid=args.reset_config):
        print(_("Invalid configuration replaced by the firmware template."))
    print(_("Password written to {s_config_path}.").format(s_config_path=s.config_path))
    return 0


def cmd_timesync(args) -> int:
    try:
        iface, local, ts = timesync.send(args.iface, args.wait)
    except timesync.TimeSyncError as exc:
        print(_("Time sync failed: {exc}").format(exc=exc), file=sys.stderr)
        return 1
    print(_("Time sent via {iface} ({local}): timestamp={ts} ({time_strftime_y_m_d_h_m_})").format(iface=iface, local=local, ts=ts, time_strftime_y_m_d_h_m_=time.strftime('%Y-%m-%d %H:%M:%S %Z', time.localtime(ts))))
    offset = time.strftime("%z", time.localtime(ts))
    print(_("UTC is sent. The display is only right if Settings → System → Timezone on the device is set to {offset} (factory setting +0800). Adjust it when daylight saving time changes.").format(offset=offset))
    return 0


def cmd_backup(args) -> int:
    s = _storage(args)
    if args.list:
        for b in backup.list_backups(s.serial):
            print(f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(b.created))}  "
                  f"{b.size:>9} B  {b.original_name}  {b.path}")
        return 0
    made = backup.backup_storage(s, s.serial, Settings.load().backup_keep)
    print("\n".join(_("Backed up: {p}").format(p=b.path) for b in made) or _("Unchanged, no new backup needed."))
    return 0


def cmd_firmware(args) -> int:
    st = Settings.load()
    if args.installed:
        firmware.parse_version(args.installed)
        if args.nrf:
            st.nrf_installed = args.installed
        else:
            st.firmware_installed = args.installed
        st.save()
    kind = "nrf" if args.nrf else "main"
    rels = firmware.fetch_releases(kind)
    latest = rels[0]
    installed = st.nrf_installed if args.nrf else st.firmware_installed
    if args.nrf and args.action == "copy":
        sys.exit(_("The NRF firmware is not copied to the drive but flashed via DFU in ChameleonUltraGUI"))
    print(_("Installed (per settings): {installed_or_unbekannt}").format(installed_or_unbekannt=installed or _('unknown')))
    print(_("Latest firmware: {version} from {date} ({repo})").format(version=latest.version_str, date=latest.published, repo=latest.repo))
    if args.action == "check":
        print(_("=> update available") if firmware.is_newer(latest, installed) else _("=> up to date"))
        return 0
    path = firmware.download(latest, progress=None)
    print(_("Downloaded and SHA-256 verified: {path}").format(path=path))
    if args.action == "copy":
        s = _storage(args)
        b = backup.backup_storage(s, s.serial, st.backup_keep)
        if b:
            print(_("Database backed up first: {b_0_path}").format(b_0_path=b[0].path))
        target = firmware.copy_to_storage(path, latest, s.root)
        print(_("Copied to the device and verified: {target}").format(target=target))
        print(_("Now eject the drive and start Settings → About → Firmware Update on the device."))
    return 0


def cmd_gui(args) -> int:
    from .gui.app import main as gui_main
    return gui_main(["miixkey", *(["--tray"] if args.tray else [])])


def cmd_fido(args) -> int:
    from . import fido
    i = fido.info()
    print(f"FIDO:     {i.product}  ({', '.join(i.versions)}), Firmware {i.firmware_version}")
    print(f"AAGUID:   {i.aaguid}")
    print(f"PIN:      {_('set') if i.pin_set else _('not set')}"
          + (_(", {i_pin_retries} attempts left").format(i_pin_retries=i.pin_retries) if i.pin_retries is not None else ""))
    if args.action == "info":
        return 0
    if args.action == "list":
        inv = fido.list_passkeys(getpass.getpass("FIDO-PIN: "))
        print(_("\n{inv_existing} passkeys on the card selected on the device (1–5), room for {inv_remaining_if_inv_rem} more").format(inv_existing=inv.existing, inv_remaining_if_inv_rem=inv.remaining if inv.remaining is not None else '?'))
        for pk in inv.passkeys:
            print(f"  {pk.rp_id:<30} {pk.user_name or pk.user_display_name}")
        return 0
    if args.action == "inspect-ssh":
        rows = fido.inspect_ssh_credentials(getpass.getpass("FIDO-PIN: "))
        print(_("\n{len_rows} stored credentials on the selected card (structure only, no keys):").format(len_rows=len(rows)))
        for r in rows:
            print("  " + ", ".join(f"{k}={v}" for k, v in r.items()))
        return 0
    if args.action == "change-pin":
        old = getpass.getpass(_("Current FIDO PIN: "))
        new = getpass.getpass(_("New PIN: "))
        if getpass.getpass(_("Repeat new PIN: ")) != new:
            sys.exit(_("PINs do not match"))
        fido.change_pin(old, new)
        print(_("PIN changed."))
    return 0


def format_card(ov) -> str:
    """Plain-text rendering of a card.CardOverview (used by CLI and GUI)."""
    lines = [f"Leser:   {ov.reader}"]
    o = ov.openpgp
    if o:
        lines += ["", _("OpenPGP {o_version}  ·  serial number {o_serial} (manufacturer {o_manufacturer})").format(o_version=o.version, o_serial=o.serial, o_manufacturer=o.manufacturer)]
        if o.cardholder:
            lines.append(f"  Inhaber:        {o.cardholder}")
        if o.url:
            lines.append(f"  Public-Key-URL: {o.url}")
        for k in o.keys:
            state = _("{k_fingerprint}  (created {k_created_or})").format(k_fingerprint=k.fingerprint, k_created_or=k.created or '?') if k.fingerprint else _("no key")
            lines.append(f"  {k.role:<17}{k.algorithm:<28}{state}")
        lines.append(_("  PIN attempts:   user {o_pin_retries} · reset code {o_reset_retries} · admin {o_admin_retries}").format(o_pin_retries=o.pin_retries, o_reset_retries=o.reset_retries, o_admin_retries=o.admin_retries)
                     + (_("  ·  signatures: {o_signature_count}").format(o_signature_count=o.signature_count) if o.signature_count is not None else ""))
    p = ov.piv
    if p:
        lines += ["", "PIV" + (_("  ·  PIN attempts: {p_pin_retries}").format(p_pin_retries=p.pin_retries) if p.pin_retries is not None else "")]
        for c in p.certs:
            if c.present:
                lines.append(_("  {c_slot} {c_purpose:<24}{c_subject_or}  ({c_key_or}, valid until {c_not_after_or})").format(c_slot=c.slot, c_purpose=c.purpose, c_subject_or=c.subject or '?', c_key_or=c.key or '?', c_not_after_or=c.not_after or '?'))
            else:
                lines.append(_("  {c_slot} {c_purpose:<24}empty").format(c_slot=c.slot, c_purpose=c.purpose))
    lines += [_("Note: {e}").format(e=e) for e in ov.errors]
    return "\n".join(lines)


def cmd_card(args) -> int:
    from . import card
    try:
        ov = card.read_overview(release_gpg=args.release_gpg)
    except card.CardBusy as exc:
        print(_("Error: {exc} With --release-gpg it is stopped briefly (GnuPG restarts it when needed).").format(exc=exc), file=sys.stderr)
        return 1
    except card.CardError as exc:
        print(_("Error: {exc}").format(exc=exc), file=sys.stderr)
        return 1
    print(format_card(ov))
    print(_("\nShown is the card selected on the device (Smart Card → Select Card, 1–5)."))
    return 0


def cmd_totp(args) -> int:
    from . import totp
    path = _find_db(args)
    entries = totp.entries_with_totp(vault.open_vault(path, _password(args)))
    if not entries:
        print(_("No entries with TOTP found."))
        return 0
    for e in entries:
        code = e.spec.code()
        print(f"{code:>8}  ({e.spec.remaining():>2}s)  {e.title}" + (f"  [{e.username}]" if e.username else ""))
    return 0


def cmd_script(args) -> int:
    from . import ducky
    if args.action == "check" and args.name and Path(args.name).is_file():
        text = Path(args.name).read_text(encoding="utf-8", errors="replace")
    else:
        s = _storage(args)
        d = s.script_directory or s.root / "Ducky"
        if args.action == "list":
            for sc in ducky.list_scripts(d):
                print(f"{sc.size:>8} B  {time.strftime('%Y-%m-%d %H:%M', time.localtime(sc.modified))}  {sc.name}")
            return 0
        if args.action == "export":
            out = ducky.export_scripts([sc.path for sc in ducky.list_scripts(d)], Path(args.name or "."))
            print("\n".join(_("Exported: {p}").format(p=p) for p in out) or _("No scripts present."))
            return 0
        if not args.name:
            sys.exit(_("Please give a script name"))
        text = ducky.read_script(d / args.name)
        if args.action == "show":
            print(text)
            return 0
    issues = ducky.lint(text)
    for i in issues:
        print(f"{_('Line {n}: ').format(n=i.line) if i.line else ''}{ducky.level_name(i.level)}: {i.message}")
    print(_("No problems found.") if not issues else _("{len_issues} note(s)").format(len_issues=len(issues)))
    return 1 if any(i.level == ducky.ERROR for i in issues) else 0


def cmd_chameleon(args) -> int:
    from . import chameleon as ch
    try:
        st = ch.read_status(args.port)
    except ch.ChameleonError as exc:
        print(_("Error: {exc}").format(exc=exc), file=sys.stderr)
        return 1
    mode = {True: _("Reader mode"), False: _("Emulation"), None: "?"}[st.reader_mode]
    print(_("Port {st_port} · firmware {st_version} {st_git} · mode {mode}").format(st_port=st.port, st_version=st.version, st_git=st.git, mode=mode))
    if st.nrf_version:
        settings = Settings.load()
        if settings.nrf_installed != st.nrf_version:
            settings.nrf_installed = st.nrf_version
            settings.save()
        print(f"MiixKey-NRF-Firmware: {st.nrf_version}")
    for s in st.slots:
        mark = "▶" if s.index == st.active_slot else " "
        hf = s.hf_name + (f" ({s.hf_nick})" if s.hf_nick else "")
        lf = s.lf_name + (f" ({s.lf_nick})" if s.lf_nick else "")
        print(f" {mark} Slot {s.index + 1}:  HF {hf:<32} LF {lf}")
    return 0


def cmd_repair_db(args) -> int:
    """Bring all entries into the firmware-safe shape (backup first), then set the import password."""
    path = _find_db(args)
    pw = _password(args)
    kp = vault.open_vault(path, pw)
    bad = vault.shape_issues(kp)
    print(_("Incompletely structured entries: {len_bad}").format(len_bad=len(bad)) + (f" ({', '.join(bad[:8])})" if bad else ""))
    out = _save(kp, path, None)
    rep = vault.report(vault.open_vault(out, pw))
    print(_("Saved: {out}").format(out=out))
    _print_report(rep)
    s = None if args.file else _storage(args)
    if s and path.parent == s.root:
        config.set_password(s.root, pw, reset_invalid=True)
        print(_("Import password stored in {limits_config_file_name} – eject the drive, leave USB mode.").format(limits_config_file_name=limits.CONFIG_FILE_NAME))
    return 0 if rep.compatible else 1


def cmd_import_temp(args) -> int:
    """Move entries created on the device (temp.csv) into a database, then empty temp.csv."""
    from . import importers
    s = _storage(args)
    recs = importers.read_temp_csv(s.temp_csv)
    if not recs:
        print(_("No entries created on the device (temp.csv is empty)."))
        return 0
    path = Path(args.file) if args.file else _find_db(args)
    pw = _password(args)
    kp = vault.open_vault(path, pw)
    res = importers.import_temp(kp, s.temp_csv)
    out = _save(kp, path, None)
    if path.parent == s.root:
        config.set_password(s.root, pw, reset_invalid=True)
    importers.clear_temp_csv(s.temp_csv)
    print(_("{res_imported} entries taken over into {out_name} ({res_duplicates} duplicates). {limits_temp_csv_name} emptied on the device.").format(res_imported=res.imported, out_name=out.name, res_duplicates=res.duplicates, limits_temp_csv_name=limits.TEMP_CSV_NAME))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="miixkey", description=_("MiixKey v2 tool for Linux"))
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def reset_opt(sp):
        sp.add_argument("--reset-config", action="store_true",
                        help=_("Rewrite {limits_config_file_name} if its format is invalid (with backup)").format(limits_config_file_name=limits.CONFIG_FILE_NAME))

    def pw_opts(sp):
        sp.add_argument("--password-stdin", action="store_true",
                        help=_("Read the password from stdin (or set MIIXKEY_PASSWORD)"))

    sp = sub.add_parser("status", help=_("Show connected devices and drive"))
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("header", help=_("Check the format of a KDBX file without the password"))
    sp.add_argument("file")
    sp.set_defaults(func=cmd_header)

    sp = sub.add_parser("decoy", help=_("Create a decoy database for the duress mode"))
    sp.add_argument("file")
    sp.add_argument("--count", type=int, default=278)
    sp.add_argument("--name", help=_("optional, e.g. your name – looks more genuine"))
    sp.add_argument("--email")
    pw_opts(sp)
    sp.set_defaults(func=cmd_decoy)

    sp = sub.add_parser("trust", help=_("Confirm the connected MiixKey as your own device"))
    sp.set_defaults(func=cmd_trust)

    sp = sub.add_parser("timesync", help=_("Set the device's time"))
    sp.add_argument("--iface", help=_("Network interface (default: automatic)"))
    sp.add_argument("--wait", type=float, default=10, help=_("Seconds to wait for an IPv4 address"))
    sp.set_defaults(func=cmd_timesync)

    for name, func, hlp in (("check", cmd_check, _("Check a KDBX for device compatibility")),
                            ("repair-titles", cmd_repair_titles, _("Shorten overlong titles"))):
        sp = sub.add_parser(name, help=hlp)
        sp.add_argument("file", nargs="?", help=_("KDBX file (default: database on the device)"))
        sp.add_argument("--keyfile")
        sp.add_argument("--storage", help=_("Path to the MiixKey drive"))
        pw_opts(sp)
        if name == "repair-titles":
            sp.add_argument("-y", "--yes", action="store_true", help=_("Accept suggestions without asking"))
            sp.add_argument("-o", "--output", help=_("Save to another file"))
        sp.set_defaults(func=func)

    sp = sub.add_parser("repair-db", help=_("Bring entries into a device-safe form (e.g. after a crash on the device)"))
    sp.add_argument("file", nargs="?", help=_("KDBX file (default: database on the device)"))
    sp.add_argument("--storage")
    pw_opts(sp)
    sp.set_defaults(func=cmd_repair_db)

    sp = sub.add_parser("import-temp", help=_("Take over entries created on the device (temp.csv) into the database"))
    sp.add_argument("file", nargs="?", help=_("Target KDBX (default: database on the device)"))
    sp.add_argument("--storage")
    pw_opts(sp)
    sp.set_defaults(func=cmd_import_temp)

    sp = sub.add_parser("convert", help=_("Convert a KDBX into the firmware profile v2"))
    sp.add_argument("file")
    sp.add_argument("-o", "--output", help=_("Target file (default: overwrite with backup)"))
    sp.add_argument("--keyfile")
    sp.add_argument("--rounds", type=int, default=limits.DEFAULT_AES_KDF_ROUNDS)
    sp.add_argument("--repair-titles", action="store_true", help=_("Shorten overlong titles automatically"))
    pw_opts(sp)
    sp.set_defaults(func=cmd_convert)

    sp = sub.add_parser("create", help=_("Create a new database in the firmware profile"))
    sp.add_argument("file", nargs="?")
    sp.add_argument("--on-device", action="store_true", help=_("Create it directly on the MiixKey drive"))
    sp.add_argument("--name", help=_("File name on the device"))
    sp.add_argument("--storage")
    sp.add_argument("--rounds", type=int, default=limits.DEFAULT_AES_KDF_ROUNDS)
    pw_opts(sp)
    reset_opt(sp)
    sp.set_defaults(func=cmd_create)

    sp = sub.add_parser("deploy", help=_("Copy a checked KDBX to the device"))
    sp.add_argument("file")
    sp.add_argument("--name", help=_("File name on the device"))
    sp.add_argument("--storage")
    sp.add_argument("--replace", action="store_true", help=_("Replace the existing database (with backup)"))
    sp.add_argument("--mode", choices=["emergency", "duress"], default="",
                    help=_("Upload as emg.kdbx (emergency mode) or drs.kdbx (duress mode)"))
    sp.add_argument("--yes-duress", action="store_true", help=argparse.SUPPRESS)
    sp.add_argument("--no-password", action="store_true",
                    help=_("Do not write the password into {limits_config_file_name}").format(limits_config_file_name=limits.CONFIG_FILE_NAME))
    pw_opts(sp)
    reset_opt(sp)
    sp.set_defaults(func=cmd_deploy)

    sp = sub.add_parser("backup", help=_("Back up the device database (only if changed)"))
    sp.add_argument("--list", action="store_true", help=_("Show existing backups"))
    sp.add_argument("--storage")
    sp.set_defaults(func=cmd_backup)

    sp = sub.add_parser("firmware", help=_("Check/download/copy firmware updates from GitHub (Miixpro)"))
    sp.add_argument("action", choices=["check", "download", "copy"], nargs="?", default="check")
    sp.add_argument("--nrf", action="store_true", help=_("NRF52840 firmware (Chameleon/BT/NFC) instead of the main firmware"))
    sp.add_argument("--installed", help=_("Remember the installed version, e.g. 1.5.2 (device: Settings → About)"))
    sp.add_argument("--storage")
    sp.set_defaults(func=cmd_firmware)

    sp = sub.add_parser("fido", help=_("FIDO2: info, list passkeys, change PIN (no reset)"))
    sp.add_argument("action", choices=["info", "list", "change-pin", "inspect-ssh"], nargs="?", default="info")
    sp.set_defaults(func=cmd_fido)

    sp = sub.add_parser("totp", help=_("Show current TOTP codes from a database"))
    sp.add_argument("file", nargs="?", help=_("KDBX file (default: database on the device)"))
    sp.add_argument("--storage")
    pw_opts(sp)
    sp.set_defaults(func=cmd_totp)

    sp = sub.add_parser("script", help=_("Ducky scripts: list, show, check, export"))
    sp.add_argument("action", choices=["list", "show", "check", "export"], nargs="?", default="list")
    sp.add_argument("name", nargs="?", help=_("Script name or local file (check) or target folder (export)"))
    sp.add_argument("--storage")
    sp.set_defaults(func=cmd_script)

    sp = sub.add_parser("chameleon", help=_("Show Chameleon slots (read-only)"))
    sp.add_argument("--port", help=_("serial port, e.g. /dev/ttyACM0"))
    sp.set_defaults(func=cmd_chameleon)

    sp = sub.add_parser("card", help=_("Smart card overview: OpenPGP and PIV (read-only)"))
    sp.add_argument("--release-gpg", action="store_true",
                    help=_("Stop the GnuPG card daemon (scdaemon) if it holds the card"))
    sp.set_defaults(func=cmd_card)

    sp = sub.add_parser("gui", help=_("Start the graphical interface"))
    sp.add_argument("--tray", action="store_true", help=_("Start in the system tray only"))
    sp.set_defaults(func=cmd_gui)

    sp = sub.add_parser("set-password", help=_("Write the import password into {limits_config_file_name}").format(limits_config_file_name=limits.CONFIG_FILE_NAME))
    sp.add_argument("--storage")
    pw_opts(sp)
    reset_opt(sp)
    sp.set_defaults(func=cmd_set_password)
    return p


def main(argv: list[str] | None = None) -> int:
    from .settings import harden_permissions
    try:
        harden_permissions()
    except OSError:
        pass
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except (config.ConfigError, deploy.DeployError, firmware.FirmwareError, ValueError) as exc:
        print(_("Error: {exc}").format(exc=exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # pykeepass CredentialsError, fido.FidoError (lazy import)
        name = type(exc).__name__
        if name == "CredentialsError":
            print(_("Error: wrong password or key file"), file=sys.stderr)
            return 1
        if name == "FidoError":
            print(_("Error: {exc}").format(exc=exc), file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
