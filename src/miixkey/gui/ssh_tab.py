"""SSH page: FIDO2 (ed25519-sk) keys and the OpenPGP authentication key via gpg-agent."""

from __future__ import annotations

import getpass
import shutil
import socket
import subprocess

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from .. import ssh
from . import tasks
from ..i18n import _


def open_terminal(cmd: list[str]) -> bool:
    for term, args in (("konsole", ["--hold", "-e"]), ("gnome-terminal", ["--"]), ("xterm", ["-hold", "-e"])):
        if shutil.which(term):
            subprocess.Popen([term, *args, *cmd], start_new_session=True)
            return True
    return False


class SshTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        lay = QVBoxLayout(self)

        # ---------------------------------------------------------- FIDO2
        fido = QGroupBox(_("FIDO2 key (ed25519-sk) – recommended"))
        fl = QVBoxLayout(fido)
        info = QLabel(_("The private key stays on the selected MiixKey card. You confirm every login on the device. The key is stored on the device (“resident”), so it can be restored on a new computer with “Import from device”."))
        info.setWordWrap(True)
        fl.addWidget(info)
        self.tbl = QTableWidget(0, 2)
        self.tbl.setHorizontalHeaderLabels([_("File"), _("Comment")])
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setMaximumHeight(130)
        fl.addWidget(self.tbl)
        row = FlowLayout()
        b_new = QPushButton(QIcon.fromTheme("list-add"), _("Create new key…"))
        b_new.clicked.connect(self.new_fido)
        b_copy = QPushButton(QIcon.fromTheme("edit-copy"), _("Copy public key"))
        b_copy.clicked.connect(self.copy_fido)
        b_inst = QPushButton(QIcon.fromTheme("network-server"), _("Install on server…"))
        b_inst.clicked.connect(self.install_fido)
        b_imp = QPushButton(QIcon.fromTheme("document-import"), _("Import from device…"))
        b_imp.clicked.connect(self.import_fido)
        for b in (b_new, b_copy, b_inst, b_imp):
            row.addWidget(b)
        row.addStretch()
        fl.addLayout(row)
        lay.addWidget(fido)

        # ---------------------------------------------------------- OpenPGP
        pgp = QGroupBox(_("OpenPGP authentication key via gpg-agent"))
        pl = QVBoxLayout(pgp)
        self.lbl_pgp = QLabel("–")
        self.lbl_pgp.setWordWrap(True)
        pl.addWidget(self.lbl_pgp)
        row = FlowLayout()
        b_stat = QPushButton(QIcon.fromTheme("view-refresh"), _("Check status"))
        b_stat.clicked.connect(self.refresh_pgp)
        self.b_enable = QPushButton(QIcon.fromTheme("dialog-ok-apply"), _("Enable SSH support in gpg-agent"))
        self.b_enable.clicked.connect(self.enable_pgp)
        b_pgpcopy = QPushButton(QIcon.fromTheme("edit-copy"), _("Copy public key"))
        b_pgpcopy.clicked.connect(self.copy_pgp)
        b_gen = QPushButton(QIcon.fromTheme("utilities-terminal"), _("Generate key on card…"))
        b_gen.clicked.connect(self.generate_pgp)
        for b in (b_stat, self.b_enable, b_pgpcopy, b_gen):
            row.addWidget(b)
        row.addStretch()
        pl.addLayout(row)
        form = QFormLayout()
        hrow = QHBoxLayout()
        self.ed_hosts = QLineEdit()
        self.ed_hosts.setPlaceholderText(_("e.g. server.example.org *.company.com (empty = nowhere)"))
        self.ed_hosts.setText(" ".join(self._current_hosts()))
        hrow.addWidget(self.ed_hosts)
        b_apply = QPushButton(QIcon.fromTheme("document-save"), _("Apply to ~/.ssh/config"))
        b_apply.clicked.connect(self.apply_hosts)
        hrow.addWidget(b_apply)
        form.addRow(_("These servers via gpg-agent:"), hrow)
        pl.addLayout(form)
        note = QLabel(_("Your normal ssh-agent and your existing keys stay unchanged. SSH uses gpg-agent only for the listed servers (block at the beginning of ~/.ssh/config, a backup is made first)."))
        note.setWordWrap(True)
        pl.addWidget(note)
        lay.addWidget(pgp)
        lay.addStretch()

        self.keys: list[ssh.PublicKey] = []
        self.pgp_keys: list[ssh.PublicKey] = []
        self.refresh()

    # ------------------------------------------------------------- FIDO
    def refresh(self) -> None:
        self.keys = ssh.fido_keys()
        self.tbl.setRowCount(len(self.keys))
        for r, k in enumerate(self.keys):
            self.tbl.setItem(r, 0, QTableWidgetItem(k.path.name if k.path else "–"))
            self.tbl.setItem(r, 1, QTableWidgetItem(k.comment))
        if self.keys:
            self.tbl.selectRow(0)

    def _selected(self) -> ssh.PublicKey | None:
        r = self.tbl.currentRow()
        if 0 <= r < len(self.keys):
            return self.keys[r]
        self.win.error("SSH", _("Please select a key first (or create one)."))
        return None

    def new_fido(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(_("Create FIDO2 SSH key"))
        form = QFormLayout(dlg)
        path = ssh.default_fido_path()
        ed_comment = QLineEdit(f"{getpass.getuser()}@{socket.gethostname()} MiixKey")
        ed_app = QLineEdit("ssh:miixkey")
        cb_verify = QCheckBox(_("Also require the FIDO PIN for every login"))
        form.addRow(_("File:"), QLabel(str(path)))
        form.addRow(_("Comment:"), ed_comment)
        form.addRow(_("Identifier on the device:"), ed_app)
        form.addRow(cb_verify)
        hint = QLabel(_("KDE will ask for the <b>FIDO PIN</b> in a moment (the PIN goes directly to OpenSSH, not to this program). Then <b>confirm</b> on the MiixKey. The key is stored on the currently selected card."))
        hint.setWordWrap(True)
        form.addRow(hint)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        comment, app, verify = ed_comment.text().strip(), ed_app.text().strip(), cb_verify.isChecked()

        def done(pk):
            self.win.idle()
            self.refresh()
            QApplication.clipboard().setText(pk.line)
            self.win.notify(_("SSH key created"), _("{pk_path_name} – public key copied").format(pk_path_name=pk.path.name))

        self.win.busy(_("Waiting for PIN and confirmation on the MiixKey…"))
        tasks.run(lambda: ssh.generate_fido_key(path, comment, app, verify), done,
                  lambda m: (self.win.idle(), self.win.error(_("Create key"), m)))

    def copy_fido(self) -> None:
        k = self._selected()
        if k:
            QApplication.clipboard().setText(k.line)
            self.win.statusBar().showMessage(_("Public key copied"), 5000)

    def install_fido(self) -> None:
        k = self._selected()
        if not k:
            return
        target, ok = QInputDialog.getText(self, _("Install on server"), _("Target (user@server):"))
        target = target.strip()
        if not ok or not target:
            return
        if any(c in target for c in " ;|&$`'\"\\\n"):
            self.win.error("SSH", _("Invalid target"))
            return
        if not open_terminal(["ssh-copy-id", "-i", str(k.path), target]):
            self.win.error("SSH", _("No terminal found. Command: ssh-copy-id -i {k_path} {target}").format(k_path=k.path, target=target))

    def import_fido(self) -> None:
        if QMessageBox.question(self, _("Import from device"),
                                _("Fetch the SSH keys stored on the selected card into a new folder under ~/.ssh? (the FIDO PIN is asked for)")) != QMessageBox.StandardButton.Yes:
            return

        def done(files):
            self.win.idle()
            names = ", ".join(f.name for f in files if not f.name.endswith(".pub")) or _("none")
            QMessageBox.information(self, _("Imported"),
                                    _("Saved in {files_0_parent_if_files_}:\n{names}\n\nTo use them, e.g. move to ~/.ssh/id_ed25519_sk or add them via IdentityFile.").format(files_0_parent_if_files_=files[0].parent if files else '~/.ssh', names=names))
            self.refresh()

        self.win.busy(_("Waiting for PIN on the MiixKey…"))
        tasks.run(ssh.import_resident_keys, done, lambda m: (self.win.idle(), self.win.error(_("Import"), m)))

    # ------------------------------------------------------------- OpenPGP
    def _current_hosts(self) -> list[str]:
        cfg = ssh.ssh_dir() / "config"
        try:
            return ssh.read_block(cfg.read_text(encoding="utf-8"))
        except OSError:
            return []

    def refresh_pgp(self) -> None:
        def work():
            fpr = ssh.card_auth_fingerprint()
            keys = ssh.gpg_ssh_keys() if ssh.gpg_ssh_enabled() else []
            return fpr, keys

        def done(res):
            fpr, keys = res
            self.pgp_keys = keys
            parts = [_("Auth key on the card: <b>{fpr}</b>").format(fpr=fpr) if fpr else
                     _("There is <b>no</b> OpenPGP authentication key on the selected card.")]
            parts.append(_("gpg-agent SSH support: ") + (_("✅ active") if ssh.gpg_ssh_enabled() else _("off")))
            if keys:
                parts.append(_("gpg-agent offers {len_keys} keys.").format(len_keys=len(keys)))
            self.lbl_pgp.setText("<br>".join(parts))
            self.b_enable.setEnabled(not ssh.gpg_ssh_enabled())

        tasks.run(work, done, lambda m: self.lbl_pgp.setText(_("Error: {m}").format(m=m)))

    def enable_pgp(self) -> None:
        try:
            ssh.enable_gpg_ssh()
        except Exception as exc:
            self.win.error("gpg-agent", str(exc))
            return
        self.refresh_pgp()

    def copy_pgp(self) -> None:
        card = [k for k in self.pgp_keys if "cardno:" in k.comment] or self.pgp_keys
        if not card:
            self.win.error("SSH", _("gpg-agent offers no card key. Check the status; if needed first generate a key on the card and enable SSH support."))
            return
        QApplication.clipboard().setText(card[0].line)
        self.win.statusBar().showMessage(_("Public key (OpenPGP) copied"), 5000)

    def generate_pgp(self) -> None:
        QMessageBox.information(
            self, _("Generate key on the card"),
            _("A terminal with “gpg --card-edit” opens. Enter there:\n\n  admin\n  key-attr     → choose ECC / Curve 25519 (for all three keys)\n  generate     → answer the questions\n  quit\n\nYou will be asked for the OpenPGP admin PIN (factory default 12345678) and the PIN (123456). Please change the default PINs with “passwd” first. Note: “generate” overwrites existing keys on the card."))
        if not open_terminal(["gpg", "--card-edit"]):
            self.win.error("SSH", _("No terminal found – please run “gpg --card-edit” yourself."))

    def apply_hosts(self) -> None:
        try:
            hosts = ssh.validate_hosts(self.ed_hosts.text())
            backup = ssh.write_config_hosts(hosts)
        except (ssh.SshError, OSError) as exc:
            self.win.error("~/.ssh/config", str(exc))
            return
        msg = _("Applied") + (f" (Backup: {backup.name})" if backup else _(" (no change needed)"))
        if hosts and not ssh.gpg_ssh_enabled():
            msg += _(" – please also enable SSH support in gpg-agent.")
        self.win.statusBar().showMessage(msg, 10000)
from .style import FlowLayout
