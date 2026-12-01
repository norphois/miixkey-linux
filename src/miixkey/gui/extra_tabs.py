"""Emergency/duress mode databases, Jade wallet and OpenPGP/PIV actions."""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFileDialog, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from .. import backup
from . import tasks
from .lazy import lazy
from ..i18n import _

deploy = lazy("miixkey.deploy")
from .flatpak import AppRow
from .ssh_tab import open_terminal


# =========================================================================== modes
from .style import FlowLayout
MODE_INFO = {
    "emergency": ("emg.kdbx", _("Emergency mode"),
                  _("In case something happens to you: a trusted person enters the <b>emergency PIN</b> on the device. The device then waits (on USB power) for a configurable time, default <b>48 hours</b>, and only then opens <b>only</b> this database. You can cancel during the waiting time (switch the device off). Only put access data here that the person should get.")),
    "duress": ("drs.kdbx", _("Duress mode"),
               _("For situations under duress: if the <b>duress PIN</b> is entered on the device, <b>the device immediately deletes all other databases and the smart card data</b> and shows only this decoy database. <span style='color:#c0392b'><b>Irreversible</b> – even if entered by mistake.</span> Content: plausible but unimportant entries.")),
}
SETUP_STEPS = (_("<b>Setting up on the device</b> (per manufacturer, firmware ≥ 1.3.0):<ol><li>In normal mode set <i>Settings → MiixKey Mode</i> to the desired mode.</li><li>Restart (on USB: “Shutdown” in the main menu) and set the <b>PIN for this mode</b>.</li><li>Turn on <i>Settings → USB Mode</i> – then “Upload…” here (the app writes the file and the password into MiixKeyConfig.txt).</li><li>Eject the drive, USB mode off, <i>Reload Database</i>.</li><li>Back to normal mode (restart and unlock with the normal PIN).</li></ol>Each mode has its <b>own PIN and its own database password</b> – remember both well."))


class ModesTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        lay = QVBoxLayout(self)
        self.rows: dict[str, QLabel] = {}
        for mode, (fname, title, text) in MODE_INFO.items():
            box = QGroupBox(f"{title} – {fname}")
            bl = QVBoxLayout(box)
            info = QLabel(text)
            info.setWordWrap(True)
            info.setTextFormat(Qt.TextFormat.RichText)
            bl.addWidget(info)
            r = QHBoxLayout()
            st = QLabel()
            r.addWidget(st, 1)
            b = QPushButton(QIcon.fromTheme("document-send"), _("Upload…"))
            b.clicked.connect(lambda _x=False, m=mode: self.deploy(m))
            d = QPushButton(QIcon.fromTheme("edit-delete"), _("Remove…"))
            d.clicked.connect(lambda _x=False, m=mode: self.remove(m))
            r.addWidget(b)
            r.addWidget(d)
            bl.addLayout(r)
            if mode == "duress":
                g = QPushButton(QIcon.fromTheme("document-new"), _("Create decoy database…"))
                g.setToolTip(_("Generates a believable database with everyday accounts and random passwords – "
                               "no real data."))
                g.clicked.connect(self.create_decoy)
                r.insertWidget(1, g)
            self.rows[mode] = st
            setattr(self, f"b_{mode}", (b, d))
            lay.addWidget(box)
        steps = QLabel(SETUP_STEPS)
        steps.setWordWrap(True)
        steps.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(steps)
        lay.addStretch()
        self.refresh()

    def storage(self):
        m = getattr(self.win, "monitor", None)
        return m.snapshot.storage if m else None

    def refresh(self) -> None:
        s = self.storage()
        for mode, (fname, title, _t) in MODE_INFO.items():
            b, d = getattr(self, f"b_{mode}")
            if not s:
                self.rows[mode].setText(_("Drive not mounted (USB mode)."))
                b.setEnabled(False)
                d.setEnabled(False)
                continue
            p = s.mode_databases.get(fname)
            self.rows[mode].setText(_("✅ present ({p_stat_st_size_1024} KiB)").format(p_stat_st_size_1024=p.stat().st_size // 1024) if p else _("not set up"))
            b.setEnabled(True)
            d.setEnabled(bool(p))

    def create_decoy(self) -> None:
        """Generate a decoy database for the duress mode – and upload it if the drive is mounted."""
        import random
        from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QSpinBox
        from .. import decoy, vault
        from ..settings import data_dir
        dlg = QDialog(self)
        dlg.setWindowTitle(_("Create decoy database"))
        form = QFormLayout(dlg)
        intro = QLabel(_("Under duress only this database is visible. It is filled with everyday accounts "
                         "(e-mail, shopping, streaming, travel …), usernames of one person and random passwords – "
                         "a realistic mix, nothing real."))
        intro.setWordWrap(True)
        form.addRow(intro)
        sp = QSpinBox()
        sp.setRange(20, 1000)
        sp.setValue(random.SystemRandom().randint(180, 320))      # no "round" number that looks generated
        form.addRow(_("Number of entries:"), sp)
        ed_name = QLineEdit()
        ed_name.setPlaceholderText(_("optional, e.g. your name – looks more genuine"))
        form.addRow(_("Name:"), ed_name)
        ed_mail = QLineEdit()
        ed_mail.setPlaceholderText(_("optional – otherwise one is made up"))
        form.addRow(_("E-mail:"), ed_mail)
        pw1, pw2 = QLineEdit(), QLineEdit()
        for e in (pw1, pw2):
            e.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow(_("Password of the decoy database:"), pw1)
        form.addRow(_("Repeat:"), pw2)
        warn = QLabel(_("Use a password that differs from your real master password – you will set it on the "
                        "device together with the duress PIN."))
        warn.setWordWrap(True)
        form.addRow(warn)
        s = self.win.snap.storage
        cb_up = QCheckBox(_("Transfer it to the device right away"))
        cb_up.setChecked(s is not None)
        cb_up.setEnabled(s is not None)
        form.addRow(cb_up)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        pw = pw1.text()
        if pw != pw2.text():
            self.win.error(_("Create decoy database"), _("Passwords do not match"))
            return
        try:
            vault.validate_master_password(pw)
        except ValueError as exc:
            self.win.error(_("Create decoy database"), str(exc))
            return
        out_dir = data_dir() / "decoy"
        out_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = out_dir / f"drs-{time.strftime('%Y%m%d-%H%M%S')}.kdbx"
        count, name, mail, upload = sp.value(), ed_name.text().strip(), ed_mail.text().strip(), cb_up.isChecked()

        def work():
            return decoy.generate(target, pw, count, name=name, email=mail)

        def done(n):
            self.win.idle()
            if upload:
                self.deploy("duress", src=target, pw=pw)
            else:
                self.win.notify(_("Decoy database created"),
                                _("{n} entries in {path} – upload it later with “Upload…”.").format(n=n, path=target))

        self.win.busy(_("Creating decoy database…"))
        tasks.run(work, done, lambda m: (self.win.idle(), self.win.error(_("Create decoy database"), m)))

    def deploy(self, mode: str, src: Path | None = None, pw: str | None = None) -> None:
        s = self.win.need_storage()
        if not s:
            return
        fname, title, _t = MODE_INFO[mode]
        if mode == "duress":
            typed, ok = QInputDialog.getText(
                self, _("Duress mode"), _("The duress PIN deletes ALL other databases and the smart card data (passkeys!) on the device.\nType “{word}” to confirm:").format(word=_("DURESS")))
            if not ok or typed.strip() != _("DURESS"):
                return
        if src is None:
            f, _x = QFileDialog.getOpenFileName(self, _("Database for the {title}").format(title=title),
                                                str(Path.home()), "KeePass (*.kdbx)")
            if not f:
                return
            src = Path(f)
        if self.win.settings.kdbx_source and src.resolve() == Path(self.win.settings.kdbx_source).expanduser().resolve():
            if QMessageBox.warning(self, title, _("This is your main database. This mode should use its own, reduced database with its own password. Continue anyway?"),
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel) \
                    != QMessageBox.StandardButton.Yes:
                return

        def work(pw):
            return deploy.deploy(s, src, pw, replace=True, reset_config=True, serial=s.serial,
                                 keep=self.win.settings.backup_keep, mode=mode)

        def done(target, _pw):
            os.sync()
            self.win.notify(_("{title} prepared").format(title=title), _("{target_name} – eject the drive, USB mode off, “Reload Database” on the device.").format(target_name=target.name))
            self.win.monitor.poll()

        if pw is not None:                   # just generated: the password is known, no second prompt
            self.win.busy(_("Transferring…"))
            tasks.run(lambda: work(pw), lambda target: (self.win.idle(), done(target, pw)),
                      lambda m: (self.win.idle(), self.win.error(_("Upload failed"), m)))
            return
        self.win.run_with_password(src, _("{title}: database password").format(title=title), work, done, _("Upload failed"),
                                   _("Transferring…"))

    def remove(self, mode: str) -> None:
        s = self.win.need_storage()
        fname, title, _t = MODE_INFO[mode]
        p = s.mode_databases.get(fname) if s else None
        if not p:
            return
        if QMessageBox.question(self, _("Remove"), _("Remove {fname} ({title}) from the device? A backup is made first. If needed, also reset the mode on the device.").format(fname=fname, title=title)) \
                != QMessageBox.StandardButton.Yes:
            return
        backup.backup_file(p, s.serial, self.win.settings.backup_keep)
        p.unlink()
        os.sync()
        self.win.monitor.poll()


# =========================================================================== wallet
class WalletTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        lay = QVBoxLayout(self)
        intro = QLabel(
            _("The wallet function of the MiixKey is based on <b>Blockstream Jade</b> (Bitcoin/Liquid). It is used with Jade-compatible programs – this app deliberately rebuilds nothing. The private key never leaves the device; you confirm transactions on the display."))
        intro.setWordWrap(True)
        intro.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(intro)
        steps = QLabel(
            _("<b>How to connect</b><ol><li>Open <i>Jade</i> on the MiixKey – USB and Bluetooth switch to the wallet automatically (and back when leaving).</li><li>Start a program below and choose “Jade” as hardware wallet (USB).</li><li>Operation on the device: tap = confirm, long press = back to the MiixKey main menu.</li></ol>Write the <b>recovery words (seed)</b> only on paper/metal, never photograph them or type them on the PC. They are the only backup of the wallet – the full backup of this app does not contain them."))
        steps.setWordWrap(True)
        steps.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(steps)
        self.lbl = QLabel()
        lay.addWidget(self.lbl)
        box = QGroupBox(_("Programs (Flatpak, for your user)"))
        bl = QVBoxLayout(box)
        bl.addWidget(AppRow(window, "com.blockstream.Green", "Blockstream Green",
                            _("from the maker of the Jade firmware, simple, Bitcoin and Liquid")))
        bl.addWidget(AppRow(window, "org.electrum.electrum", "Electrum",
                            _("proven Bitcoin wallet with many options")))
        lay.addWidget(box)
        lay.addStretch()
        self.refresh()

    def refresh(self) -> None:
        # The Jade's USB identity is not documented; serial ports of MiixKey devices are listed.
        m = getattr(self.win, "monitor", None)
        cham = set(m.snapshot.chameleon_ports) if m else set()
        ports = [p for p in self._miixkey_ttys() if p not in cham]
        self.lbl.setText(_("Serial interface detected: ") + ", ".join(ports) if ports else
                         _("Status: no wallet connection detected (open “Jade” on the device)."))

    @staticmethod
    def _miixkey_ttys() -> list[str]:
        out = []
        for tty in sorted(Path("/sys/class/tty").glob("ttyACM*")):
            usb = (tty / "device").resolve().parent
            try:
                if (usb / "idVendor").read_text().strip().lower() == "303a":
                    out.append(f"/dev/{tty.name}")
            except OSError:
                continue
        return out


# ===================================================================== openpgp / piv
def card_actions(window) -> QGroupBox:
    """Buttons for OpenPGP/PIV management via GnuPG / yubico-piv-tool (interactive in a terminal)."""
    box = QGroupBox(_("Manage (via GnuPG or yubico-piv-tool in the terminal – PINs never pass through this app)"))
    lay = QVBoxLayout(box)
    row = FlowLayout()

    def term(cmd: list[str], hint: str = ""):
        if hint:
            QMessageBox.information(window, _("Note"), hint)
        if not open_terminal(cmd):
            window.error("Terminal", _("No terminal found. Command: ") + " ".join(cmd))

    for text, icon, cmd, hint in (
            (_("Change OpenPGP PINs"), "dialog-password", ["gpg", "--change-pin"],
             _("Menu: 1 = change PIN, 3 = change admin PIN, 4 = set reset code.\nFactory default: PIN 123456, admin PIN 12345678. Max. 3 failed attempts!")),
            (_("Edit card (name, URL, keys)"), "document-edit", ["gpg", "--card-edit"],
             _("Enter: “admin”, then e.g. “name”, “url”, “key-attr” (ECC/Curve25519 recommended), “generate” (overwrites keys on the card!), “quit”.")),
    ):
        b = QPushButton(QIcon.fromTheme(icon), text)
        b.clicked.connect(lambda _x=False, c=cmd, h=hint: term(c, h))
        row.addWidget(b)
    exp = QPushButton(QIcon.fromTheme("document-export"), _("Export public key…"))

    def export():
        from .. import integration
        fpr = integration.card_signing_fingerprint()
        if not fpr:
            window.error("Export", _("There is no OpenPGP signing key on the active card."))
            return
        import subprocess
        r = subprocess.run(["gpg", "--armor", "--export", fpr], capture_output=True, text=True)
        if not r.stdout.strip():
            window.error("Export", _("The public key is not in the keyring. Get it with “fetch” in “Edit card”; after generating it is there automatically."))
            return
        f, _x = QFileDialog.getSaveFileName(window, _("Save public key"),
                                           str(Path.home() / f"openpgp-{fpr[-16:]}.asc"), "OpenPGP (*.asc)")
        if f:
            Path(f).write_text(r.stdout, encoding="utf-8")
            window.statusBar().showMessage(_("Saved: {f}").format(f=f), 6000)

    exp.clicked.connect(export)
    row.addWidget(exp)
    row.addStretch()
    lay.addLayout(row)
    row2 = QHBoxLayout()
    piv = QPushButton(QIcon.fromTheme("dialog-password"), _("Change PIV PIN"))

    def piv_pin():
        if not shutil.which("yubico-piv-tool"):
            window.error("PIV", _("This needs yubico-piv-tool:\n  sudo dnf install yubico-piv-tool"))
            return
        term(["yubico-piv-tool", "-r", "miixpro", "-a", "change-pin"],
             _("Factory defaults per manufacturer: PIN 123456, PUK 12345678 and a default management key. Change all three before productive use (PUK: -a change-puk, key: -a set-mgm-key).\nMax. 3 failed attempts!"))

    piv.clicked.connect(piv_pin)
    row2.addWidget(piv)
    note = QLabel(_("Select the right card on the device before every action (Smart Card → Select Card)."))
    note.setWordWrap(True)
    row2.addWidget(note, 1)
    lay.addLayout(row2)
    return box
