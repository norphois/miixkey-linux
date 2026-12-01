"""Self-test, card inventory and full backup / migration pages."""

from __future__ import annotations

import os
import time
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QFont, QIcon
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .. import diagnostics, inventory
from .lazy import lazy
from ..i18n import _

fullbackup = lazy("miixkey.fullbackup")
from . import tasks


def mono() -> QFont:
    f = QFont("monospace")
    f.setStyleHint(QFont.StyleHint.Monospace)
    return f


# ======================================================================= self-test
from .style import FlowLayout

def documents_dir() -> Path:
    """The user's documents folder in their language (XDG), else the home folder."""
    import subprocess
    try:
        d = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        d = ""
    return Path(d) if d and Path(d).is_dir() and Path(d) != Path.home() else Path.home()

class SelfTestTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.report: diagnostics.Report | None = None
        lay = QVBoxLayout(self)
        intro = QLabel(_("Checks all functions of the MiixKey and of this computer – read-only, without PIN. For complete results run it once in normal mode and once in USB mode."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([_("Test item"), _("Result"), _("Recommendation")])
        self.tree.setColumnWidth(0, 300)
        self.tree.setColumnWidth(1, 380)
        self.tree.setRootIsDecorated(False)
        lay.addWidget(self.tree, 1)
        self.lbl = QLabel()
        lay.addWidget(self.lbl)
        row = FlowLayout()
        b = QPushButton(QIcon.fromTheme("system-run"), _("Start self-test"))
        b.clicked.connect(self.run)
        self.b_run = b
        self.cb_net = QCheckBox(_("Check firmware online"))
        self.cb_net.setChecked(True)
        self.cb_anon = QCheckBox(_("Hide the serial number in the report"))
        self.cb_anon.setChecked(True)
        self.b_copy = QPushButton(QIcon.fromTheme("edit-copy"), _("Copy report"))
        self.b_copy.clicked.connect(self.copy)
        self.b_save = QPushButton(QIcon.fromTheme("document-save-as"), _("Save report…"))
        self.b_save.clicked.connect(self.save)
        for x in (b, self.cb_net, self.cb_anon, self.b_copy, self.b_save):
            row.addWidget(x)
        row.addStretch()
        lay.addLayout(row)
        self._enable(False)

    def _enable(self, on: bool) -> None:
        self.b_copy.setEnabled(on)
        self.b_save.setEnabled(on)

    def run(self) -> None:
        net = self.cb_net.isChecked()

        def done(rep: diagnostics.Report):
            self.win.idle()
            self.report = rep
            self.tree.clear()
            area_item = None
            for c in rep.checks:
                if area_item is None or area_item.text(0) != c.area:
                    area_item = QTreeWidgetItem([c.area])
                    f = area_item.font(0)
                    f.setBold(True)
                    area_item.setFont(0, f)
                    area_item.setFirstColumnSpanned(True)
                    self.tree.addTopLevelItem(area_item)
                it = QTreeWidgetItem([f"   {diagnostics.ICONS[c.status]}  {c.name}", c.detail,
                                      c.hint if c.status in (diagnostics.WARN, diagnostics.FAIL) else ""])
                it.setToolTip(1, c.detail)
                it.setToolTip(2, c.hint)
                self.tree.addTopLevelItem(it)
            s = rep.summary
            self.lbl.setText(_("<b>{s_ok} ok</b> · {s_warn} warnings · {s_fail} errors · {s_skip} skipped").format(s_ok=s['ok'], s_warn=s['warn'], s_fail=s['fail'], s_skip=s['skip']))
            self._enable(True)

        self.win.busy(_("Self-test running…"))
        tasks.run(lambda: diagnostics.run_checks(net), done,
                  lambda m: (self.win.idle(), self.win.error(_("Self-test"), m)))

    def _text(self) -> str:
        return self.report.as_text(self.cb_anon.isChecked(), diagnostics.serials_for_anonymizing())

    def copy(self) -> None:
        QApplication.clipboard().setText(self._text())
        self.win.statusBar().showMessage(_("Report copied"), 5000)

    def save(self) -> None:
        f, _x = QFileDialog.getSaveFileName(self, _("Save report"), str(diagnostics.default_report_path()),
                                           "Text (*.txt)")
        if f:
            Path(f).write_text(self._text(), encoding="utf-8")
            self.win.statusBar().showMessage(_("Saved: {f}").format(f=f), 6000)


# ======================================================================= inventory
class InventoryTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        lay = QVBoxLayout(self)
        intro = QLabel(_("The MiixKey has 5 cards, each with its own passkeys, OpenPGP and PIV keys. Select a card on the device (<i>Smart Card → Select Card</i>), then its number here and “Record active card”. Only <b>what</b> is where is stored – no keys, no PINs. The passkey list is only read with your FIDO PIN (optional)."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        row = QHBoxLayout()
        row.addWidget(QLabel(_("Card no.:")))
        self.sp = QSpinBox()
        self.sp.setRange(1, inventory.CARDS)
        row.addWidget(self.sp)
        self.ed_label = QLineEdit()
        self.ed_label.setPlaceholderText(_("Label, e.g. “Private” or “Work”"))
        row.addWidget(self.ed_label, 1)
        self.cb_pk = QCheckBox(_("Also read passkeys (FIDO PIN)"))
        row.addWidget(self.cb_pk)
        b = QPushButton(QIcon.fromTheme("document-scan"), _("Record active card"))
        b.clicked.connect(self.capture)
        row.addWidget(b)
        lay.addLayout(row)
        self.lbl_active = QLabel()
        lay.addWidget(self.lbl_active)
        self.tbl = QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels([_("Device"), _("Card"), "Passkeys", "OpenPGP", "PIV", _("Recorded")])
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setWordWrap(True)
        lay.addWidget(self.tbl, 1)
        self.lbl_single = QLabel()
        self.lbl_single.setWordWrap(True)
        lay.addWidget(self.lbl_single)
        row = FlowLayout()
        b2 = QPushButton(QIcon.fromTheme("view-refresh"), _("Detect active card"))
        b2.clicked.connect(self.identify)
        row.addWidget(b2)
        row.addStretch()
        lay.addLayout(row)
        self.refresh()

    def _serial(self) -> str | None:
        d = self.win.snap.device if hasattr(self.win, "monitor") else None
        return d.serial if d else None

    def refresh(self) -> None:
        recs = sorted(inventory.load().values(), key=lambda r: (r.device_serial, r.number))
        names = self.win.settings.device_names
        self.tbl.setRowCount(len(recs))
        for i, r in enumerate(recs):
            if r.passkeys is not None:
                pk = f"{len(r.passkeys)}: " + ", ".join(r.passkeys) if r.passkeys else _("none")
            else:
                pk = _("not read")
            vals = [names.get(r.device_serial, r.device_serial), f"{r.number} {r.label}".strip(), pk,
                    "; ".join(r.openpgp_keys) or (_("empty (card {r_openpgp_serial})").format(r_openpgp_serial=r.openpgp_serial) if r.openpgp_serial else "–"),
                    "; ".join(r.piv_certs) or _("empty"),
                    time.strftime("%Y-%m-%d", time.localtime(r.updated)) if r.updated else "–"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setToolTip(v)
                self.tbl.setItem(i, c, it)
        self.tbl.resizeRowsToContents()
        single = inventory.single_device_passkeys(inventory.load())
        devices = {r.device_serial for r in recs}
        if len(devices) >= 2 and single:
            self.lbl_single.setText(_("⚠ <b>Registered on one device only</b> (add a second passkey): ")
                                    + ", ".join(f"{pk} [{names.get(d, d)}]" for pk, d in single))
        elif len(devices) < 2:
            self.lbl_single.setText(_("Tip: with a second MiixKey (or another key) as spare, this page shows which accounts have a passkey on only one device."))
        else:
            self.lbl_single.setText(_("✅ All recorded passkeys exist on at least two devices."))

    def identify(self) -> None:
        from .. import card
        serial = self._serial()
        if not serial:
            self.win.error(_("Inventory"), _("No MiixKey connected in normal mode."))
            return

        def done(ov):
            rec = inventory.identify(inventory.load(), serial, ov.openpgp.serial if ov.openpgp else "")
            if rec:
                self.sp.setValue(rec.number)
                self.ed_label.setText(rec.label)
                self.lbl_active.setText(_("Active card detected: <b>no. {rec_number} {rec_label}</b>").format(rec_number=rec.number, rec_label=rec.label))
            else:
                self.lbl_active.setText(_("Active card not recorded yet – choose a number and record it."))

        tasks.run(lambda: card.read_overview(release_gpg=True), done,
                  lambda m: self.lbl_active.setText(_("Card not readable: {m}").format(m=m)))

    def capture(self) -> None:
        serial = self._serial()
        if not serial:
            self.win.error(_("Inventory"), _("No MiixKey connected in normal mode."))
            return
        pin = None
        if self.cb_pk.isChecked():
            pin, ok = QInputDialog.getText(self, _("Read passkeys"), _("FIDO PIN of the active card:"),
                                           QLineEdit.EchoMode.Password)
            if not ok or not pin:
                return
        number, label = self.sp.value(), self.ed_label.text().strip()

        def done(rec):
            self.win.idle()
            self.lbl_active.setText(_("Card no. {rec_number} recorded.").format(rec_number=rec.number))
            self.refresh()

        self.win.busy(_("Reading active card…"))
        tasks.run(lambda: inventory.capture(serial, number, label, pin), done,
                  lambda m: (self.win.idle(), self.win.error(_("Inventory"), m)))


# ================================================================== full backup
class FullBackupTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.loaded: tuple[fullbackup.Manifest, dict[str, bytes]] | None = None
        lay = QVBoxLayout(self)

        box = QGroupBox(_("Create full backup"))
        bl = QVBoxLayout(box)
        t = QLabel(_("Backs up database, scripts, wallpaper, settings and card inventory into an <b>encrypted</b> file (AES-256, passphrase). Passkeys and keys generated on the card can never be backed up – but the backup contains the list of passkey accounts for the migration."))
        t.setWordWrap(True)
        bl.addWidget(t)
        r = FlowLayout()
        self.b_create = QPushButton(QIcon.fromTheme("document-save"), _("Create backup…"))
        self.b_create.clicked.connect(self.create)
        r.addWidget(self.b_create)
        b_dir = QPushButton(QIcon.fromTheme("folder-open"), _("Open backup folder"))
        b_dir.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(fullbackup.default_dir()))))
        r.addWidget(b_dir)
        b_sheet = QPushButton(QIcon.fromTheme("document-print"), _("Emergency sheet…"))
        b_sheet.setToolTip(_("Printable overview without secrets: what is where, what to do if lost/defective"))
        b_sheet.clicked.connect(self.emergency_sheet)
        r.addWidget(b_sheet)
        r.addStretch()
        bl.addLayout(r)
        rem = QHBoxLayout()
        rem.addWidget(QLabel(_("Remind me when the last full backup is older than")))
        self.sp_rem = QSpinBox()
        self.sp_rem.setRange(0, 365)
        self.sp_rem.setSuffix(_(" days"))
        self.sp_rem.setSpecialValueText(_("never"))
        self.sp_rem.setValue(self.win.settings.backup_reminder_days)
        self.sp_rem.valueChanged.connect(lambda v: self.win._set("backup_reminder_days", v))
        rem.addWidget(self.sp_rem)
        self.lbl_last = QLabel()
        rem.addWidget(self.lbl_last, 1)
        bl.addLayout(rem)
        lay.addWidget(box)
        self._show_last()

        box2 = QGroupBox(_("Restore / move to a replacement device"))
        b2 = QVBoxLayout(box2)
        r = FlowLayout()
        b_open = QPushButton(QIcon.fromTheme("document-open"), _("Open backup…"))
        b_open.clicked.connect(self.open)
        r.addWidget(b_open)
        self.cb_db = QCheckBox(_("Database"))
        self.cb_sc = QCheckBox(_("Scripts"))
        self.cb_wp = QCheckBox("Wallpaper")
        for c in (self.cb_db, self.cb_sc, self.cb_wp):
            c.setChecked(True)
            r.addWidget(c)
        self.b_restore = QPushButton(QIcon.fromTheme("document-send"), _("Restore to the connected device…"))
        self.b_restore.clicked.connect(self.restore)
        self.b_restore.setEnabled(False)
        r.addWidget(self.b_restore)
        r.addStretch()
        b2.addLayout(r)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setFont(mono())
        self.out.setPlainText(fullbackup.MIGRATION_CHECKLIST)
        b2.addWidget(self.out, 1)
        lay.addWidget(box2, 1)

    def _show_last(self) -> None:
        t = self.win.settings.full_backup_last
        self.lbl_last.setText(_("  · last one: ") + (time.strftime("%d.%m.%Y", time.localtime(t)) if t else _("none yet")))

    def emergency_sheet(self) -> None:
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser
        from .. import emergency
        html_text = emergency.build_html()
        dlg = QDialog(self)
        dlg.setWindowTitle(_("Emergency sheet"))
        dlg.resize(820, 900)
        v = QVBoxLayout(dlg)
        view = QTextBrowser()
        view.setHtml(html_text)
        v.addWidget(view)
        bb = QDialogButtonBox()
        b_pdf = bb.addButton(_("Save as PDF…"), QDialogButtonBox.ButtonRole.ActionRole)
        b_print = bb.addButton(_("Print…"), QDialogButtonBox.ButtonRole.ActionRole)
        bb.addButton(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)

        def save_pdf():
            target = documents_dir()
            f, _x = QFileDialog.getSaveFileName(dlg, _("Save emergency sheet"),
                                               str(target / _("MiixKey-emergency-sheet-{time_strftime_y_m_d}.pdf").format(time_strftime_y_m_d=time.strftime('%Y%m%d'))),
                                               "PDF (*.pdf)")
            if f:
                emergency.write_pdf(html_text, Path(f))
                self.win.settings.emergency_sheet_created = True
                self.win.settings.save()
                self.win.notify(_("Emergency sheet saved"), Path(f).name)

        def do_print():
            from PySide6.QtPrintSupport import QPrintDialog, QPrinter
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            if QPrintDialog(printer, dlg).exec():
                view.document().print_(printer)
                self.win.settings.emergency_sheet_created = True
                self.win.settings.save()

        b_pdf.clicked.connect(save_pdf)
        b_print.clicked.connect(do_print)
        dlg.exec()

    def _passphrase(self, title: str, confirm: bool) -> str | None:
        p, ok = QInputDialog.getText(self, title, _("Passphrase (at least {fullbackup_min_passphras} characters):").format(fullbackup_min_passphras=fullbackup.MIN_PASSPHRASE),
                                     QLineEdit.EchoMode.Password)
        if not ok or not p:
            return None
        if confirm:
            p2, ok = QInputDialog.getText(self, title, _("Repeat passphrase:"), QLineEdit.EchoMode.Password)
            if not ok or p2 != p:
                self.win.error(title, _("Passphrases do not match."))
                return None
        return p

    def create(self) -> None:
        s = self.win.need_storage()
        if not s:
            return
        p = self._passphrase(_("Create backup"), True)
        if not p:
            return
        name = self.win.settings.device_names.get(s.serial, s.serial) or "miixkey"
        target = fullbackup.default_dir() / f"miixkey-{name}-{time.strftime('%Y%m%d-%H%M%S')}.miixbak"
        f, _x = QFileDialog.getSaveFileName(self, _("Save backup"), str(target), _("MiixKey backup (*.miixbak)"))
        if not f:
            return

        def done(path):
            self.win.idle()
            self.win.settings.full_backup_last = time.time()
            self.win.settings.save()
            self._show_last()
            self.win.notify(_("Backup created"), Path(path).name)
            self.out.setPlainText(_("Saved: {path}\n\nTip: keep it in a second place as well (e.g. encrypted cloud storage, USB stick in a safe).\n\n").format(path=path)
                                  + fullbackup.MIGRATION_CHECKLIST)

        self.win.busy(_("Creating backup…"))
        tasks.run(lambda: fullbackup.write(fullbackup.create(s.root, s.serial, p), Path(f)), done,
                  lambda m: (self.win.idle(), self.win.error(_("Backup"), m)))

    def open(self) -> None:
        f, _x = QFileDialog.getOpenFileName(self, _("Open backup"), str(fullbackup.default_dir()),
                                           _("MiixKey backup (*.miixbak)"))
        if not f:
            return
        p = self._passphrase(_("Open backup"), False)
        if not p:
            return

        def done(res):
            self.win.idle()
            self.loaded = res
            m, files = res
            dbs = [n for n in files if n.startswith("database/")]
            scripts = [n for n in files if n.startswith("Ducky/")]
            lines = [_("Backup from {time_strftime_y_m_d_h_m_} (device {self_win_settings_device}, firmware {m_firmware_or}, NRF {m_nrf_firmware_or})").format(time_strftime_y_m_d_h_m_=time.strftime('%Y-%m-%d %H:%M', time.localtime(m.created)), self_win_settings_device=self.win.settings.device_names.get(m.device_serial, m.device_serial), m_firmware_or=m.firmware or '?', m_nrf_firmware_or=m.nrf_firmware or '?'),
                     _("Database: {join_path_d_name_for_d_i}").format(join_path_d_name_for_d_i=', '.join(Path(d).name for d in dbs) or '–'),
                     _("Scripts: {len_scripts}").format(len_scripts=len(scripts)), "Wallpaper: " + (_("yes") if "wallpaper.bin" in files else _("no")), "",
                     _("Passkey accounts (register again on the new device):")]
            lines += [f"  ☐ {a}" for a in m.passkey_accounts] or [_("  (none recorded – use the card inventory)")]
            lines += ["", fullbackup.MIGRATION_CHECKLIST]
            self.out.setPlainText("\n".join(lines))
            self.b_restore.setEnabled(True)

        self.win.busy(_("Decrypting backup…"))
        tasks.run(lambda: fullbackup.open_backup(Path(f).read_bytes(), p), done,
                  lambda m: (self.win.idle(), self.win.error(_("Open backup"), m)))

    def restore(self) -> None:
        s = self.win.need_storage()
        if not s or not self.loaded:
            return
        m, files = self.loaded
        if QMessageBox.question(self, _("Restore"),
                                _("Write the selected contents to the connected device? The existing database and wallpaper are backed up first, existing scripts are not overwritten.")) \
                != QMessageBox.StandardButton.Yes:
            return
        done = fullbackup.restore_items(files, s.root, self.cb_sc.isChecked(), self.cb_wp.isChecked())
        self.win.statusBar().showMessage(_("{len_done} file(s) restored").format(len_done=len(done)), 8000)
        from .. import limits
        all_dbs = [n for n in files if n.startswith("database/")]
        main = [n for n in all_dbs if Path(n).name.lower() not in limits.MODE_DATABASES]
        modes = [n for n in all_dbs if Path(n).name.lower() in limits.MODE_DATABASES]
        if self.cb_db.isChecked() and all_dbs:
            restore_dir = fullbackup.default_dir() / "restore"
            restore_dir.mkdir(mode=0o700, exist_ok=True)
            for old in restore_dir.iterdir():
                old.unlink()
            for n in modes:                   # never as main DB – they need their own password and mode
                (restore_dir / Path(n).name).write_bytes(files[n])
                os.chmod(restore_dir / Path(n).name, 0o600)
            if modes:
                QMessageBox.information(self, _("Mode databases"),
                                        _("The backup contains ") + ", ".join(Path(n).name for n in modes) +
                                        _(".\nThey are in {restore_dir} and can be uploaded with their own password on the page “Emergency & duress mode”.").format(restore_dir=restore_dir))
            if len(main) == 1:
                tmp = restore_dir / Path(main[0]).name
                tmp.write_bytes(files[main[0]])
                os.chmod(tmp, 0o600)
                self.win.deploy_file(tmp)     # asks for the master password, backs up, writes config
            elif len(main) > 1:
                self.win.error(_("Restore backup"), _("The backup contains several main databases – please upload the right one from {restore_dir} yourself.").format(restore_dir=restore_dir))
                for n in main:
                    (restore_dir / Path(n).name).write_bytes(files[n])
        self.win.monitor.poll()
