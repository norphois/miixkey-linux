"""Entry editor (with import) and password check, sharing one open database session."""

from __future__ import annotations

import os

import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QSplitter, QTableWidget,
    QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .. import backup, config, limits
from .lazy import lazy, release_memory
from ..i18n import _

importers = lazy("miixkey.importers")
pwcheck = lazy("miixkey.pwcheck")
vault = lazy("miixkey.vault")
from . import tasks


# ============================================================================ session
from .style import FlowLayout
class VaultSession(QObject):
    """The one database currently opened for editing (device copy or KeePassXC file)."""
    changed = Signal()

    def __init__(self, window):
        super().__init__()
        self.win = window
        self.kp = None
        self.path: Path | None = None
        self.pw: str | None = None
        self.on_device = False
        self.dirty = False
        self.pending_temp: Path | None = None      # temp.csv to empty after the next successful save

    @property
    def is_open(self) -> bool:
        return self.kp is not None

    def label(self) -> str:
        if not self.is_open:
            return _("No database open")
        where = _("Device") if self.on_device else _("File")
        return f"{where}: {self.path.name}" + (_("  •  unsaved changes") if self.dirty else "")

    def open(self, path: Path, on_device: bool) -> None:
        path = Path(path).expanduser().resolve()      # a symlinked KeePassXC file is saved in place
        if self.dirty and QMessageBox.question(self.win, _("Unsaved"), _("Discard changes?")) \
                != QMessageBox.StandardButton.Yes:
            return

        def done(kp, pw):
            self.kp, self.path, self.pw, self.on_device, self.dirty = kp, path, pw, on_device, False
            self.changed.emit()

        self.win.run_with_password(path, _("Open database"), lambda pw: vault.open_vault(path, pw), done)

    def open_device(self) -> None:
        s = self.win.need_storage()
        if s and s.single_database:
            self.open(s.single_database, True)

    def open_source(self) -> None:
        """Always let the user choose (the configured sync file is preselected)."""
        path = self.win.pick_keepassxc_file()
        if path is not None:
            self.open(path, False)

    def mark(self) -> None:
        self.dirty = True
        self.changed.emit()

    def save(self, on_saved=None) -> None:
        if not self.is_open:
            return
        vault.normalize_tree(self.kp.tree)     # new entries get their full shape before the check (save does it too)
        rep = vault.report(self.kp, file_bytes=0)
        blockers = [b for b in rep.blockers if b != rep.profile_blocker or self.on_device]
        if self.on_device and blockers and QMessageBox.warning(
                self.win, _("Not compatible with the device"), _("The database violates device limits:\n\n- ")
                + "\n- ".join(blockers[:8]) + _("\n\nSave anyway?"),
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Save:
            return
        s = self.win.snap.storage
        kp, path, pw, on_device = self.kp, self.path, self.pw, self.on_device
        if on_device and s:
            try:
                config.check_target(s.root)
            except config.ConfigError as exc:
                self.win.error(_("Not saved"), str(exc))
                return

        def work():
            if on_device and s:
                backup.backup_file(path, s.serial, self.win.settings.backup_keep)
            else:
                path.with_name(path.name + time.strftime(".%Y%m%d-%H%M%S.bak")).write_bytes(path.read_bytes())
            kp.save()                                   # writes + fsyncs file and directory
            if on_device and s:
                config.set_password(s.root, pw, reset_invalid=True)
                os.sync()                               # nothing may stay in the cache when USB mode ends
            vault.open_vault(path, pw)                  # read-back check: the saved file must open again
            return True

        def done(_x):
            self.win.idle()
            self.dirty = False
            if self.pending_temp is not None:
                try:
                    importers.clear_temp_csv(self.pending_temp)
                except OSError as exc:
                    self.win.error("temp.csv", _("Could not empty temp.csv: {exc}").format(exc=exc))
                self.pending_temp = None
            self.changed.emit()
            self.win.notify(_("Saved"), path.name + (_(" – eject the drive so that the device imports it")
                                                        if on_device else ""))
            self.win.monitor.poll()
            if on_saved:
                on_saved()

        self.win.busy(_("Saving…"))
        tasks.run(work, done, lambda m: (self.win.idle(), self.win.error(_("Save"), m)))

    def close(self) -> None:
        self.kp = self.pw = self.path = None
        self.dirty = False
        self.pending_temp = None
        release_memory()
        self.changed.emit()


# ====================================================================== entries editor
class LimitField(QWidget):
    """A line edit with a live UTF-8 byte counter against a firmware limit."""

    def __init__(self, limit: int, password: bool = False):
        super().__init__()
        self.limit = limit
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        if password:
            self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        lay.addWidget(self.edit, 1)
        self.counter = QLabel()
        self.counter.setMinimumWidth(70)
        lay.addWidget(self.counter)
        self.edit.textChanged.connect(self._count)

    def _count(self, text: str) -> None:
        n = vault.utf8_len(text)
        over = n > self.limit
        self.counter.setText(f"{'⚠ ' if over else ''}{n}/{self.limit}")
        self.counter.setStyleSheet("color: #c0392b; font-weight: bold;" if over else "color: palette(mid);")
        self.counter.setToolTip(_("UTF-8 bytes (umlauts count double) / firmware limit"))


class EntriesTab(QWidget):
    def __init__(self, window, session: VaultSession):
        super().__init__()
        self.win, self.s = window, session
        self.current = None
        self._loading = False
        lay = QVBoxLayout(self)
        from .style import primary
        self.lbl = QLabel()
        self.lbl.setObjectName("tileTitle")
        lay.addWidget(self.lbl)
        top = FlowLayout()
        for attr, text, icon, slot in (
                ("b_device", _("Open from device"), "drive-removable-media", session.open_device),
                ("b_source", _("Open KeePassXC file"), "document-open", session.open_source)):
            b = QPushButton(QIcon.fromTheme(icon), text)
            b.clicked.connect(slot)
            top.addWidget(b)
            setattr(self, attr, b)
        top.addStretch()
        for attr, text, icon, slot in (
                ("b_import", _("Import…"), "document-import", self.import_file),
                ("b_temp", _("Take over from device"), "go-down", self.import_temp),
                ("b_close", _("Close"), "window-close", self.close_db),
                ("b_save", _("Save"), "document-save", session.save)):
            b = QPushButton(QIcon.fromTheme(icon), text)
            b.clicked.connect(slot)
            top.addWidget(b)
            setattr(self, attr, b)
        primary(self.b_save)
        lay.addLayout(top)

        split = QSplitter()
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText(_("Search…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.fill)
        ll.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([_("Entry"), _("User")])
        self.tree.currentItemChanged.connect(self.select)
        ll.addWidget(self.tree)
        r = FlowLayout()
        self.b_new = QPushButton(QIcon.fromTheme("list-add"), _("New"))
        self.b_new.clicked.connect(self.new_entry)
        self.b_del = QPushButton(QIcon.fromTheme("edit-delete"), _("Delete"))
        self.b_del.clicked.connect(self.delete_entry)
        r.addWidget(self.b_new)
        r.addWidget(self.b_del)
        r.addStretch()
        ll.addLayout(r)
        split.addWidget(left)

        right = QWidget()
        form = QFormLayout(right)
        self.f_title = LimitField(limits.MAX_TITLE_BYTES)
        self.f_user = LimitField(limits.MAX_USERNAME_BYTES)
        self.f_pw = LimitField(limits.MAX_PASSWORD_BYTES, password=True)
        self.f_url = LimitField(limits.MAX_URL_BYTES)
        self.f_otp = QLineEdit()
        self.f_otp.setPlaceholderText(_("otpauth://totp/…  or Base32 secret"))
        self.f_notes = QPlainTextEdit()
        pwrow = QHBoxLayout()
        pwrow.addWidget(self.f_pw, 1)
        self.b_show = QPushButton(QIcon.fromTheme("view-visible"), "")
        self.b_show.setCheckable(True)
        self.b_show.setToolTip(_("Show"))
        self.b_show.toggled.connect(lambda on: self.f_pw.edit.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        self.b_gen = QPushButton(QIcon.fromTheme("roll"), _("Generate"))
        self.b_gen.clicked.connect(self.generate)
        self.sp_len = QSpinBox()
        self.sp_len.setRange(8, 64)
        self.sp_len.setValue(20)
        self.sp_len.setToolTip(_("Length of the generated password"))
        pwrow.addWidget(self.b_show)
        pwrow.addWidget(self.sp_len)
        pwrow.addWidget(self.b_gen)
        form.addRow(_("Title:"), self.f_title)
        form.addRow(_("User name:"), self.f_user)
        form.addRow(_("Password:"), pwrow)
        form.addRow("URL:", self.f_url)
        otp_row = QHBoxLayout()
        otp_row.addWidget(self.f_otp, 1)
        self.b_qr = QPushButton(QIcon.fromTheme("view-barcode-qr"), _("From QR code…"))
        self.b_qr.setToolTip(_("Read the website's QR code (screenshot/file or clipboard)"))
        self.b_qr.clicked.connect(self.totp_from_qr)
        otp_row.addWidget(self.b_qr)
        form.addRow("TOTP:", otp_row)
        form.addRow(_("Notes:"), self.f_notes)
        hint = QLabel(_("The generator avoids characters the device may type wrongly depending on the keyboard layout (´ ` ^ ¨ ~) and confusable ones (0/O, 1/l/I). Red counters = firmware limit exceeded."))
        hint.setWordWrap(True)
        form.addRow(hint)
        split.addWidget(right)
        split.setSizes([330, 600])
        lay.addWidget(split, 1)

        for f in (self.f_title.edit, self.f_user.edit, self.f_pw.edit, self.f_url.edit, self.f_otp):
            f.textEdited.connect(self.apply)
        self.f_notes.textChanged.connect(self.apply)
        session.changed.connect(self.refresh)
        self.refresh()

    # --------------------------------------------------------------- view
    def refresh(self) -> None:
        self.lbl.setText(f"<b>{self.s.label()}</b>")
        on = self.s.is_open
        self.b_save.setEnabled(on and self.s.dirty)
        self.b_import.setEnabled(on)
        n = self.temp_count()
        self.b_temp.setEnabled(on and n > 0)
        self.b_temp.setText(_("Take over from device ({n})").format(n=n) if n else _("Take over from device"))
        self.b_temp.setToolTip(_("Take over entries created on the MiixKey under “New” (temp.csv, plain text); temp.csv is emptied after saving"))
        self.b_close.setEnabled(on)
        self.b_new.setEnabled(on)
        self.fill()

    def fill(self) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        self.tree.blockSignals(False)
        if not self.s.is_open:
            self._enable_form(False)
            return
        q = self.search.text().lower()
        kp = self.s.kp
        bin_uuid = kp.recyclebin_group.uuid if kp.recyclebin_group else None

        def add_group(g, parent):
            item = QTreeWidgetItem([g.name or "(Wurzel)", ""])
            item.setIcon(0, QIcon.fromTheme("folder"))
            item.setData(0, Qt.ItemDataRole.UserRole, ("g", g))
            n = 0
            for sg in g.subgroups:
                if sg.uuid != bin_uuid:
                    n += add_group(sg, item)
            for e in g.entries:
                text = f"{e.title} {e.username} {e.url}".lower()
                if q and q not in text:
                    continue
                ei = QTreeWidgetItem([e.title or _("(untitled)"), e.username or ""])
                over = any(vault.utf8_len(v) > lim for v, lim in (
                    (e.title, limits.MAX_TITLE_BYTES), (e.username, limits.MAX_USERNAME_BYTES),
                    (e.password, limits.MAX_PASSWORD_BYTES), (e.url, limits.MAX_URL_BYTES)))
                ei.setIcon(0, QIcon.fromTheme("dialog-warning" if over else "password-copy"))
                ei.setData(0, Qt.ItemDataRole.UserRole, ("e", e))
                item.addChild(ei)
                n += 1
            if parent is None:
                self.tree.addTopLevelItem(item)
            elif n or not q:
                parent.addChild(item)
            return n

        add_group(kp.root_group, None)
        self.tree.expandAll()
        self.tree.resizeColumnToContents(0)

    def _enable_form(self, on: bool) -> None:
        for w in (self.f_title, self.f_user, self.f_pw, self.f_url, self.f_otp, self.f_notes, self.b_gen,
                  self.b_show, self.sp_len, self.b_del, self.b_qr):
            w.setEnabled(on)

    def select(self, item, _prev) -> None:
        kind, obj = item.data(0, Qt.ItemDataRole.UserRole) if item else (None, None)
        self.current = obj if kind == "e" else None
        self._loading = True
        e = self.current
        self.f_title.edit.setText(e.title or "" if e else "")
        self.f_user.edit.setText(e.username or "" if e else "")
        self.f_pw.edit.setText(e.password or "" if e else "")
        self.f_url.edit.setText(e.url or "" if e else "")
        self.f_otp.setText(e.otp or "" if e else "")
        self.f_notes.setPlainText(e.notes or "" if e else "")
        self._loading = False
        self._enable_form(e is not None)

    # -------------------------------------------------------------- edits
    def apply(self, *_x):
        e = self.current
        if self._loading or e is None:
            return
        otp = self.f_otp.text().strip()
        if otp and not otp.startswith("otpauth://"):
            otp = f"otpauth://totp/{(self.f_title.edit.text() or 'MiixKey').replace(':', ' ')}?secret=" \
                  + otp.replace(" ", "").upper()
        new = {"title": self.f_title.edit.text(), "username": self.f_user.edit.text(),
               "password": self.f_pw.edit.text(), "url": self.f_url.edit.text(),
               "notes": self.f_notes.toPlainText(), "otp": otp}
        old = {k: getattr(e, k) or "" for k in new}
        if new == old:
            return
        if not getattr(self, "_history_saved", None) is e:
            e.save_history()
            self._history_saved = e
        for k, v in new.items():
            if v != old[k]:
                setattr(e, k, v or None if k in ("url", "notes", "otp") else v)
        e.touch(modify=True)
        item = self.tree.currentItem()
        if item:
            item.setText(0, e.title or _("(untitled)"))
            item.setText(1, e.username or "")
        self.s.mark()

    def generate(self) -> None:
        if self.current is None:
            return
        self.f_pw.edit.setText(pwcheck.generate(self.sp_len.value(), exclude=self.win.settings.bad_chars))
        self.apply()

    def totp_from_qr(self) -> None:
        from PySide6.QtWidgets import QApplication
        from .. import qrimport
        if self.current is None:
            return
        try:
            img = QApplication.clipboard().image()
            if not img.isNull() and QMessageBox.question(
                    self, "QR-Code", _("Use the image from the clipboard?\n(No = choose a file)")) \
                    == QMessageBox.StandardButton.Yes:
                codes = qrimport.decode_qimage(img)
            else:
                f, _x = QFileDialog.getOpenFileName(self, _("QR code image"), str(Path.home() / _("Images")),
                                                   _("Images (*.png *.jpg *.jpeg *.webp *.bmp)"))
                if not f:
                    return
                codes = qrimport.decode_file(Path(f))
            uri = qrimport.pick_totp(codes)
        except (qrimport.QrError, ValueError, OSError) as exc:
            self.win.error("QR-Code", str(exc))
            return
        self.f_otp.setText(uri)
        self.apply()
        from .. import totp
        code = totp.parse_uri(uri).code()
        QMessageBox.information(self, _("TOTP added"),
                                _("Current code for confirmation on the website: {code_3} {code_32}\n\nDon't forget: Save. The screenshot contains the secret – please delete it.").format(code_3=code[:3], code_32=code[3:]))

    def new_entry(self) -> None:
        item = self.tree.currentItem()
        group = self.s.kp.root_group
        if item:
            kind, obj = item.data(0, Qt.ItemDataRole.UserRole)
            group = obj if kind == "g" else obj.group
        e = self.s.kp.add_entry(group, _("New entry"), "", pwcheck.generate(20, exclude=self.win.settings.bad_chars),
                                force_creation=True)
        self.s.mark()
        self.fill()
        for it in self.tree.findItems(_("New entry"), Qt.MatchFlag.MatchRecursive):
            if it.data(0, Qt.ItemDataRole.UserRole)[1] is e or it.data(0, Qt.ItemDataRole.UserRole)[1].uuid == e.uuid:
                self.tree.setCurrentItem(it)
                break
        self.f_title.edit.setFocus()
        self.f_title.edit.selectAll()

    def delete_entry(self) -> None:
        e = self.current
        if e is None:
            return
        if QMessageBox.question(self, _("Delete"), _("Move “{e_title}” to the recycle bin of the database?").format(e_title=e.title)) \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            self.s.kp.trash_entry(e)
        except Exception:
            self.s.kp.delete_entry(e)
        self.current = None
        self.s.mark()
        self.fill()

    def close_db(self) -> None:
        if self.s.dirty and QMessageBox.question(self, _("Unsaved"), _("Discard changes?")) \
                != QMessageBox.StandardButton.Yes:
            return
        self.s.close()

    # ------------------------------------------------------------- import
    def temp_count(self) -> int:
        s = self.win.snap.storage if hasattr(self.win, "monitor") else None
        if not s:
            return 0
        try:
            return len(importers.read_temp_csv(s.temp_csv))
        except (OSError, ValueError):
            return 0

    def import_temp(self) -> None:
        s = self.win.snap.storage
        if not s or not self.s.is_open:
            return
        res = importers.import_temp(self.s.kp, s.temp_csv)
        self.s.pending_temp = s.temp_csv
        self.s.mark()
        QMessageBox.information(self, _("Taken over from the device"),
                                _("{res_imported} entries taken over into the folder “Vom MiixKey …” ({res_duplicates} duplicates skipped).\n\nSave now – afterwards temp.csv with the plain-text passwords is emptied on the device.").format(res_imported=res.imported, res_duplicates=res.duplicates))

    def import_file(self) -> None:
        f, _x = QFileDialog.getOpenFileName(
            self, _("Import passwords"), str(Path.home() / "Downloads"),
            _("Exports (*.csv *.json);;Bitwarden JSON (*.json);;CSV (*.csv)"))
        if not f:
            return
        try:
            fmt, recs = importers.load(Path(f))
        except (ValueError, OSError) as exc:
            self.win.error("Import", str(exc))
            return
        if QMessageBox.question(self, _("Import entries"), _("{len_recs} entries in the format “{fmt}” found.\nImport them into a new folder of the open database?").format(len_recs=len(recs), fmt=fmt)) \
                != QMessageBox.StandardButton.Yes:
            return
        res = importers.import_records(self.s.kp, recs, fmt)
        self.s.mark()
        msg = [_("{res_imported} imported").format(res_imported=res.imported), _("{res_duplicates} duplicates skipped").format(res_duplicates=res.duplicates)]
        if res.skipped_empty:
            msg.append(_("{res_skipped_empty} empty ones skipped").format(res_skipped_empty=res.skipped_empty))
        if res.shortened:
            msg.append(_("{len_res_shortened} titles shortened").format(len_res_shortened=len(res.shortened)))
        details = ""
        if res.too_long:
            details = _("\n\nToo long for the device (please shorten):\n- ") + "\n- ".join(res.too_long[:20])
        QMessageBox.information(self, "Import", ", ".join(msg) + "." + details +
                                _("\n\nDon't forget: Save. The export file contains plain-text passwords – please delete it securely afterwards."))


# ======================================================================== pw check
class PwCheckTab(QWidget):
    def __init__(self, window, session: VaultSession):
        super().__init__()
        self.win, self.s = window, session
        lay = QVBoxLayout(self)
        self.lbl = QLabel()
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl)
        row = FlowLayout()
        self.b_run = QPushButton(QIcon.fromTheme("security-medium"), _("Check"))
        self.b_run.clicked.connect(self.run)
        self.b_hibp = QPushButton(QIcon.fromTheme("network-connect"), _("Check for data breaches (HIBP)…"))
        self.b_hibp.clicked.connect(self.run_hibp)
        b_open = QPushButton(QIcon.fromTheme("document-open"), _("Open database…"))
        b_open.clicked.connect(lambda: self.win.tabs.setCurrentWidget(self.win.entries_tab))
        for b in (self.b_run, self.b_hibp, b_open):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        self.progress = QProgressBar()
        self.progress.hide()
        lay.addWidget(self.progress)
        self.tbl = QTableWidget(0, 4)
        self.tbl.setHorizontalHeaderLabels(["", _("Entry"), _("Problem"), _("Details")])
        self.tbl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl.cellDoubleClicked.connect(self.goto)
        lay.addWidget(self.tbl, 1)
        note = QLabel(_("The check runs locally. “Check for data breaches” asks Have I Been Pwned using k-anonymity: only the first 5 characters of the SHA-1 hash leave the computer, never the password. Double-click opens the entry in the editor."))
        note.setWordWrap(True)
        lay.addWidget(note)
        self.findings: list[pwcheck.Finding] = []
        session.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        self.b_run.setEnabled(self.s.is_open)
        self.b_hibp.setEnabled(self.s.is_open)
        if not self.s.is_open:
            self.lbl.setText(_("First open a database under “Entries” (device or KeePassXC file)."))
        elif not self.findings:
            self.lbl.setText(_("<b>{self_s_label}</b> – start “Check”.").format(self_s_label=self.s.label()))

    def show_findings(self, findings: list[pwcheck.Finding], total: int) -> None:
        self.findings = findings
        icons = {3: "🔴", 2: "🟠", 1: "🟡"}
        self.tbl.setRowCount(len(findings))
        for r, f in enumerate(findings):
            for c, v in enumerate((icons[f.severity], f.title + (f"  ({f.group})" if f.group else ""), f.kind,
                                   f.detail)):
                self.tbl.setItem(r, c, QTableWidgetItem(v))
        self.tbl.resizeColumnsToContents()
        kinds = {}
        for f in findings:
            kinds[f.kind] = kinds.get(f.kind, 0) + 1
        affected = len({f.title for f in findings})
        score = max(0, 100 - round(100 * affected / max(total, 1)))
        self.lbl.setText(_("<b>{total} entries checked · score {score}/100</b> · ").format(total=total, score=score)
                         + (" · ".join(f"{k}: {n}" for k, n in sorted(kinds.items())) or _("no problems 🎉")))

    def run(self) -> None:
        rep = pwcheck.analyze(self.s.kp, bad_chars=self.win.settings.bad_chars)
        self.show_findings(rep.findings, rep.total)

    def run_hibp(self) -> None:
        if QMessageBox.question(self, _("Check for data breaches"),
                                _("For every password the first 5 characters of its SHA-1 hash are sent to api.pwnedpasswords.com (k-anonymity, with padding). The password itself does not leave the computer. Continue?")) != QMessageBox.StandardButton.Yes:
            return
        kp = self.s.kp
        base = pwcheck.analyze(kp, bad_chars=self.win.settings.bad_chars)
        self.progress.show()

        def done(leaked):
            self.progress.hide()
            self.show_findings(sorted(leaked + base.findings, key=lambda f: (-f.severity, f.kind, f.title.lower())),
                      base.total)

        tasks.run(lambda prog: pwcheck.check_hibp(kp, progress=prog), done,
                  lambda m: (self.progress.hide(), self.win.error("HIBP", m)),
                  lambda a, b: (self.progress.setMaximum(b), self.progress.setValue(a)))

    def goto(self, row: int, _col: int) -> None:
        f = self.findings[row]
        self.win.tabs.setCurrentWidget(self.win.entries_tab)
        self.win.entries_tab.search.setText(f.title)
