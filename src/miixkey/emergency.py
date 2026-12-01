"""Printable emergency sheet: what is where, and what to do on loss or defect. Contains no secrets."""

from __future__ import annotations

import getpass
import html
import socket
import subprocess
import time
from pathlib import Path

from . import __version__, backup, inventory, ssh
from .settings import Settings
from .i18n import _


def _fingerprint(pub: Path) -> str:
    try:
        r = subprocess.run(["ssh-keygen", "-lf", str(pub)], capture_output=True, text=True, timeout=10)
        return r.stdout.split()[1] if r.returncode == 0 else "?"
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return "?"


def _e(text) -> str:
    return html.escape(str(text))


def build_html() -> str:
    st = Settings.load()
    recs = sorted(inventory.load().values(), key=lambda r: (r.device_serial, r.number))
    names = st.device_names
    serials = sorted({*names, *(r.device_serial for r in recs)})
    now = time.strftime("%d.%m.%Y")
    blank = "_" * 34

    def device_label(s: str) -> str:
        return _("{e_names_get_s_miixkey} (serial {e_s})").format(e_names_get_s_miixkey=_e(names.get(s, 'MiixKey')), e_s=_e(s))

    parts = [_("\n<h1>MiixKey – emergency sheet</h1>\n<p>Created on {now} for {e_getpass_getuser}@{e_socket_gethostname} with miixkey-linux {version}.\n<b>This sheet contains no passwords or PINs.</b> Keep it printed in a safe place\n(e.g. with the recovery codes) and create it again after changes.</p>\n<h2>Devices</h2><table>\n<tr><th>Device</th><th>Main firmware</th><th>NRF firmware</th></tr>").format(now=now, e_getpass_getuser=_e(getpass.getuser()), e_socket_gethostname=_e(socket.gethostname()), version=__version__)]
    for s in serials or [""]:
        parts.append(f"<tr><td>{device_label(s) if s else '–'}</td><td>{_e(st.firmware_installed or '?')}</td>"
                     f"<td>{_e(st.nrf_installed or '?')}</td></tr>")
    parts.append("</table>")

    # ------------------------------------------------------------------ where is what
    full = sorted(Path(st_dir).glob("*.miixbak")) if (st_dir := (backup.root_dir().parent / "full-backups")).exists() else []
    last_full = time.strftime("%d.%m.%Y", time.localtime(st.full_backup_last)) if st.full_backup_last else _("never")
    parts.append(_("\n<h2>Where is what?</h2><table>\n<tr><td>KeePassXC database</td><td>{e_st_kdbx_source_or}</td></tr>\n<tr><td>Automatic database backups</td><td>{e_backup_root_dir}</td></tr>\n<tr><td>Last full backup</td><td>{e_last_full}{e_full_1_if_full_else}</td></tr>\n<tr><td>Second copy of the full backup</td><td>{blank}</td></tr>\n<tr><td>Master password deposited at</td><td>{blank}</td></tr>\n<tr><td>FIDO/card PINs deposited at</td><td>{blank}</td></tr>\n<tr><td>Recovery codes of the accounts</td><td>{blank}</td></tr>\n<tr><td>Passphrase of the full backup at</td><td>{blank}</td></tr>\n<tr><td>Trusted person / emergency contact</td><td>{blank}</td></tr>\n</table>").format(e_st_kdbx_source_or=_e(st.kdbx_source or '–'), e_backup_root_dir=_e(backup.root_dir()), e_last_full=_e(last_full), e_full_1_if_full_else=(' – ' + _e(full[-1])) if full else '', blank=blank))

    # ------------------------------------------------------------------ cards
    parts.append(_("<h2>Cards (Smart Card → Select Card)</h2>"))
    if recs:
        parts.append(_("<table><tr><th>Device</th><th>Card</th><th>Passkeys</th><th>OpenPGP</th><th>PIV</th></tr>"))
        for r in recs:
            pk = f"{len(r.passkeys)}" if r.passkeys is not None else _("not recorded")
            parts.append(f"<tr><td>{_e(names.get(r.device_serial, r.device_serial))}</td>"
                         f"<td>{r.number} {_e(r.label)}</td><td>{_e(pk)}</td>"
                         f"<td>{_e('; '.join(r.openpgp_keys) or _('empty'))}</td><td>{_e('; '.join(r.piv_certs) or _('empty'))}</td></tr>")
        parts.append("</table>")
    else:
        parts.append(_("<p>Not recorded yet (page “Card inventory”).</p>"))

    # ------------------------------------------------------------------ passkeys
    accounts = sorted({pk for r in recs for pk in (r.passkeys or [])})
    single = {pk for pk, _x in inventory.single_device_passkeys(inventory.load())}
    parts.append(_("<h2>Accounts with a passkey on the MiixKey</h2>"))
    if accounts:
        parts.append(_("<table><tr><th>Account</th><th>Second key registered?</th></tr>"))
        for a in accounts:
            mark = _("☐ (only on one device!)") if a in single or len(serials) < 2 else "☐"
            parts.append(f"<tr><td>{_e(a)}</td><td>{mark}</td></tr>")
        parts.append("</table>")
    else:
        parts.append(_("<p>No list available – use “Read passkeys” in the card inventory. Accounts with a classic security key (2FA/U2F) never appear in a list – please add them by hand:</p><p>") + "<br>".join([blank * 2] * 4) + "</p>")

    # ------------------------------------------------------------------ ssh / linux
    keys = ssh.fido_keys()
    parts.append(_("<h2>SSH keys on the MiixKey</h2>"))
    if keys:
        parts.append(_("<table><tr><th>File</th><th>Comment</th><th>Fingerprint</th></tr>"))
        for k in keys:
            parts.append(f"<tr><td>{_e(k.path.name)}</td><td>{_e(k.comment)}</td>"
                         f"<td><code>{_e(_fingerprint(k.path))}</code></td></tr>")
        parts.append(_("</table><p>Added on (servers, GitLab, GitHub …): ") + blank * 2 + "</p>")
    else:
        parts.append("<p>Keine.</p>")
    try:
        from . import integration
        g = integration.git_status()
        p = integration.pam_status()
        parts.append(_("<h2>Linux</h2><p>Git signing: {aktiv__e_g_format_if_g_c} · sudo via MiixKey: {e_p_sudo} · login via MiixKey: {e_p_system} · registered keys (pam_u2f): {integration_u2f_register}</p>").format(aktiv__e_g_format_if_g_c=_("active (") + _e(g.format) + ')' if g.commit_sign else _('off'), e_p_sudo=_e(p['sudo']), e_p_system=_e(p['system']), integration_u2f_register=integration.u2f_registered()))
    except Exception:
        pass

    # ------------------------------------------------------------------ procedures
    parts.append(_("\n<h2>If lost or stolen</h2><ol>\n<li>Stay calm: without the device PIN the MiixKey is locked, and the database is encrypted as well.</li>\n<li>For every account above <b>remove</b> the passkey of the lost device (account settings → security),\n    sign in with a second key or a recovery code.</li>\n<li><b>Delete</b> the device's SSH keys on all servers/GitLab (fingerprints see above).</li>\n<li>Change the <b>master password</b> of the database (the file on the device is encrypted, but better safe than sorry).</li>\n<li>sudo/login: in the app “Linux integration → Undo everything”, then register a new device.</li>\n<li>Set up a replacement device: see below.</li></ol>\n<h2>If defective / replacement device</h2><ol>\n<li>New device: update the firmware, set the time zone.</li>\n<li>App → “Backup &amp; migration” → open the full backup → restore it to the device.</li>\n<li>Passkeys and keys generated on the card cannot be transferred: register again at every account,\n    create and add new SSH keys, enable Git signing again, register sudo again.</li></ol>\n<h2>Important notes</h2><ul>\n<li>Never run the FIDO reset while passkeys are needed – it deletes all passkeys.</li>\n<li>Registrations (passkeys, SSH, sudo) are per card; always use the same card every day.</li>\n<li>The duress PIN (if set up) deletes all other databases when entered.</li></ul>"))

    style = """<style>
body { font-family: sans-serif; font-size: 10pt; }
h1 { font-size: 18pt; margin-bottom: 2px; } h2 { font-size: 12pt; margin-top: 14px; border-bottom: 1px solid #999; }
table { border-collapse: collapse; width: 100%; } td, th { border: 1px solid #bbb; padding: 3px 5px; text-align: left; }
th { background: #eee; } code { font-size: 9pt; }
</style>"""
    body = "".join(parts).replace("<table>", '<table width="100%" cellspacing="0" cellpadding="4">')
    return f"<html><head><meta charset='utf-8'>{style}</head><body>{body}</body></html>"


def write_pdf(html_text: str, target: Path) -> Path:
    from PySide6.QtCore import QMarginsF, QSizeF
    from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument
    writer = QPdfWriter(str(target))
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                     QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter))
    writer.setResolution(96)        # lay out in screen units so point sizes map 1:1 to the page
    doc = QTextDocument()
    doc.documentLayout().setPaintDevice(writer)
    doc.setHtml(html_text.replace("<table>", '<table width="100%" cellspacing="0" cellpadding="4">'))
    doc.setPageSize(QSizeF(writer.width(), writer.height()))
    doc.print_(writer)
    return target
