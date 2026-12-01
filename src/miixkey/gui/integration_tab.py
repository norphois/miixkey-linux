"""Linux integration page: lock on unplug, Git signing, sudo/login with the MiixKey."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox, QVBoxLayout,
    QWidget,
)

from .. import integration as it
from .. import ssh
from . import tasks
from .ssh_tab import open_terminal
from ..i18n import _


class IntegrationTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        st = window.settings
        lay = QVBoxLayout(self)

        # ------------------------------------------------------------ lock
        box = QGroupBox(_("Lock the screen when the MiixKey is unplugged"))
        bl = QHBoxLayout(box)
        self.cb_lock = QCheckBox(_("Active"))
        self.cb_lock.setChecked(st.lock_on_unplug)
        self.cb_lock.toggled.connect(lambda v: self.win._set("lock_on_unplug", v))
        bl.addWidget(self.cb_lock)
        bl.addWidget(QLabel(_("Delay:")))
        sp = QSpinBox()
        sp.setRange(2, 60)
        sp.setSuffix(" s")
        sp.setValue(st.lock_delay)
        sp.valueChanged.connect(lambda v: self.win._set("lock_delay", v))
        bl.addWidget(sp)
        info = QLabel(_("A mode change (USB mode, Chameleon) does not lock. Remembered passwords are forgotten as well."))
        info.setWordWrap(True)
        bl.addWidget(info, 1)
        lay.addWidget(box)

        # ------------------------------------------------------------- git
        g = QGroupBox(_("Sign Git commits"))
        gl = QVBoxLayout(g)
        self.lbl_git = QLabel()
        self.lbl_git.setWordWrap(True)
        gl.addWidget(self.lbl_git)
        self.cmb_git = QComboBox()
        self.cmb_git.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_git.setMinimumContentsLength(24)
        gl.addWidget(self.cmb_git)
        r = FlowLayout()
        b_on = QPushButton(QIcon.fromTheme("dialog-ok-apply"), _("Enable"))
        b_on.clicked.connect(self.git_enable)
        b_off = QPushButton(QIcon.fromTheme("dialog-cancel"), _("Turn off"))
        b_off.clicked.connect(self.git_disable)
        b_test = QPushButton(QIcon.fromTheme("system-run"), _("Test signature"))
        b_test.clicked.connect(self.git_test)
        for b in (b_on, b_off, b_test):
            r.addWidget(b)
        gl.addLayout(r)
        lay.addWidget(g)

        # ------------------------------------------------------------- pam
        p = QGroupBox(_("sudo and login with the MiixKey (pam_u2f)"))
        pl = QVBoxLayout(p)
        self.lbl_pam = QLabel()
        self.lbl_pam.setWordWrap(True)
        pl.addWidget(self.lbl_pam)
        r = FlowLayout()
        b_reg = QPushButton(QIcon.fromTheme("list-add"), _("1. Register MiixKey"))
        b_reg.clicked.connect(self.pam_register)
        r.addWidget(b_reg)
        self.cb_pin = QCheckBox(_("Also require the FIDO PIN"))
        self.cb_pin.setChecked(True)
        r.addWidget(self.cb_pin)
        self.b_sudo = QPushButton(QIcon.fromTheme("dialog-password"), _("2. Enable for sudo"))
        self.b_sudo.clicked.connect(lambda: self.pam_enable_sudo(*(["--pin"] if self.cb_pin.isChecked()
                                                                             else [])))
        r.addWidget(self.b_sudo)
        b_test = QPushButton(QIcon.fromTheme("utilities-terminal"), _("3. Test (terminal)"))
        b_test.clicked.connect(lambda: open_terminal(["sh", "-c", _("sudo -k; echo 'Touch the MiixKey…'; sudo -v && echo 'OK – sudo with MiixKey works'")]))
        r.addWidget(b_test)
        r.addStretch()
        pl.addLayout(r)
        r = FlowLayout()
        self.b_sys = QPushButton(QIcon.fromTheme("system-lock-screen"), _("Also login && screen lock…"))
        self.b_sys.clicked.connect(self.pam_system)
        b_off = QPushButton(QIcon.fromTheme("edit-undo"), _("Undo everything"))
        b_off.clicked.connect(self.pam_disable_all)
        r.addWidget(self.b_sys)
        r.addWidget(b_off)
        r.addStretch()
        pl.addLayout(r)
        warn = QLabel(_("The password always keeps working (the MiixKey is “sufficient”, not “required”). Tip: keep a second terminal with “sudo -s” open while setting up. Without PIN a touch is enough – whoever has the device and the computer could then get in without a password."))
        warn.setWordWrap(True)
        pl.addWidget(warn)
        timing = QLabel(_("Login and screen lock: unlocking by touch only works if the MiixKey was already plugged in and unlocked when the screen locked – the check starts at that moment and does not notice a key plugged in later. Then press Enter once with an empty field and touch the MiixKey (or use your password). After a login with the MiixKey alone, your wallet/keyring stays locked because no password was entered."))
        timing.setWordWrap(True)
        pl.addWidget(timing)
        lay.addWidget(p)
        lay.addStretch()
        self.refresh()

    # ---------------------------------------------------------------- git
    def refresh(self) -> None:
        g = it.git_status()
        if not it.git_available():
            self.lbl_git.setText(_("git is not installed (sudo dnf install git)."))
        elif g.commit_sign:
            self.lbl_git.setText(_("✅ Active: format <b>{g_format_or_openpgp}</b>, key {g_key}").format(g_format_or_openpgp=g.format or 'openpgp', g_key=g.key))
        else:
            self.lbl_git.setText(_("Off. Choose a MiixKey key – every commit then needs a confirmation on the device."))
        self.cmb_git.clear()
        for k in ssh.fido_keys():
            self.cmb_git.addItem(f"SSH-FIDO: {k.path.name} ({k.comment})", ("ssh", str(k.path)))
        self.cmb_git.addItem(_("OpenPGP signing key of the card"), ("openpgp", ""))
        st = it.pam_status()
        n = it.u2f_registered()
        text = {"off": _("off"), "on": _("active (touch)"), "pin": _("active (touch + PIN)")}
        system = {"on": _("active"), "off": _("off")}.get(st["system"], st["system"])
        self.lbl_pam.setText(_("Registered MiixKeys: <b>{n}</b> · sudo: <b>{text_st_sudo}</b> · login/lock: <b>{system}</b>").format(n=n, text_st_sudo=text[st['sudo']], system=system))
        self.b_sudo.setEnabled(n > 0)
        self.b_sys.setEnabled(n > 0)

    def git_enable(self) -> None:
        kind, path = self.cmb_git.currentData()
        cur = it.git_status()
        if cur.commit_sign and QMessageBox.question(
                self, "Git", _("A signature is already set up ({cur_format} {cur_key}). Replace it?").format(cur_format=cur.format, cur_key=cur.key)) \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            if kind == "ssh":
                it.enable_git_ssh(Path(path))
            else:
                fpr = it.card_signing_fingerprint()
                if not fpr:
                    raise it.IntegrationError(_("There is no OpenPGP signing key on the active card."))
                it.enable_git_openpgp(fpr)
        except it.IntegrationError as exc:
            self.win.error(_("Git signing"), str(exc))
            return
        self.refresh()
        self.win.notify(_("Git signing active"), _("Check with “Test signature”"))

    def git_disable(self) -> None:
        it.disable_git_signing()
        self.refresh()

    def git_test(self) -> None:
        self.win.busy(_("Signing a test commit – confirm on the MiixKey…"))
        tasks.run(it.test_git_signing, lambda m: (self.win.idle(), QMessageBox.information(self, "Git", m)),
                  lambda m: (self.win.idle(), self.win.error(_("Test signature"), m)))

    # ---------------------------------------------------------------- pam
    def pam_register(self) -> None:
        QMessageBox.information(self, _("Register MiixKey"),
                                _("Confirm on the MiixKey in a moment (touch). You can add more keys (e.g. a spare MiixKey) the same way afterwards."))
        self.win.busy(_("Waiting for confirmation on the MiixKey…"))
        tasks.run(it.register_u2f, lambda n: (self.win.idle(), self.refresh(),
                                              self.win.notify(_("Registered"), _("{n} keys for your user").format(n=n))),
                  lambda m: (self.win.idle(), self.win.error(_("Register"), m)))

    def pam_action(self, *args: str) -> None:
        tasks.run(lambda: it.pam_helper(*args), lambda _x: (self.refresh(), self.win.notify(
            "sudo", _("Set up – please check with “3. Test”"))),
                  lambda m: self.win.error("pam_u2f", m))

    def pam_enable_sudo(self, *extra: str) -> None:
        try:
            mapping = it.own_mapping()
        except it.IntegrationError as exc:
            self.win.error("sudo", str(exc))
            return
        self.pam_action("enable-sudo", *extra, "--mapping", mapping)

    def pam_system(self) -> None:
        if QMessageBox.warning(
                self, _("Login & screen lock"),
                _("This makes the MiixKey a system-wide alternative to the password: login screen, screen lock, sudo and administrator dialogs.\n\nCaution: system-wide a touch is enough (without PIN). Whoever has your MiixKey and your computer can log in. The password stays valid.\n\nIn addition the system-wide variant uses the key file in your home directory: whoever sits at your unlocked session for a moment could add their own key there. For sudo alone “2. Enable for sudo” is safer (the key file belongs to root).\n\nReally enable?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        self.pam_action("enable-system")

    def pam_disable_all(self) -> None:
        def work():
            it.pam_helper("disable-sudo")
            it.pam_helper("disable-system")
        tasks.run(work, lambda _x: (self.refresh(), self.win.notify("pam_u2f", _("Undone"))),
                  lambda m: self.win.error("pam_u2f", m))
from .style import FlowLayout
