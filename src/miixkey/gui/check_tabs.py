"""Keyboard layout test and 2FA/passkey recommendation pages."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QIcon
from PySide6.QtWidgets import (
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .. import ducky, kbdtest, limits, twofa
from . import tasks
from ..i18n import _


class KeyboardTestTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        lay = QVBoxLayout(self)
        self.lbl_host = QLabel()
        self.lbl_host.setWordWrap(True)
        self.lbl_host.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.lbl_host)

        pw_box = QGroupBox(_("Test via a password entry (recommended – checks exactly how passwords are typed)"))
        pl = QVBoxLayout(pw_box)
        s1 = QLabel(_("<ol><li>USB mode → “Create test entry” (the device database is opened, entry “{kbdtest_test_entry_title}” is added, verified and the drive is ejected automatically) → leave USB mode.</li><li>On the MiixKey: Passwords → <i>{kbdtest_test_entry_title}</i> → send password – click into the test field below first.</li><li>Click “Evaluate”. Afterwards remove the entry again.</li></ol>").format(kbdtest_test_entry_title=kbdtest.TEST_ENTRY_TITLE))
        s1.setWordWrap(True)
        s1.setTextFormat(Qt.TextFormat.RichText)
        pl.addWidget(s1)
        r1 = FlowLayout()
        self.b_entry = QPushButton(QIcon.fromTheme("list-add"), _("Create test entry"))
        self.b_entry.clicked.connect(lambda: self.test_entry(add=True))
        self.b_entry_rm = QPushButton(QIcon.fromTheme("list-remove"), _("Remove test entry"))
        self.b_entry_rm.clicked.connect(lambda: self.test_entry(add=False))
        r1.addWidget(self.b_entry)
        r1.addWidget(self.b_entry_rm)
        pl.addLayout(r1)
        lay.addWidget(pw_box)

        sc_box = QGroupBox(_("Test via a script (alternative)"))
        sl = QVBoxLayout(sc_box)
        s2 = QLabel(_("USB mode → “Test script to device” → eject → click into the test field → on the MiixKey <i>Script → miixkey-keyboard-test</i>. Note: scripts may type differently than passwords."))
        s2.setWordWrap(True)
        s2.setTextFormat(Qt.TextFormat.RichText)
        sl.addWidget(s2)
        r2 = FlowLayout()
        self.b_script = QPushButton(QIcon.fromTheme("document-send"), _("Test script to device"))
        self.b_script.clicked.connect(self.write_script)
        r2.addWidget(self.b_script)
        sl.addLayout(r2)
        lay.addWidget(sc_box)

        self.field = QLineEdit()
        f = QFont("monospace")
        f.setStyleHint(QFont.StyleHint.Monospace)
        self.field.setFont(f)
        self.field.setPlaceholderText(_("Test field – click here, then send the password or start the script on the MiixKey …"))
        self.field.returnPressed.connect(self.evaluate)
        lay.addWidget(self.field)
        r3 = FlowLayout()
        b_eval = QPushButton(QIcon.fromTheme("dialog-ok-apply"), _("Evaluate"))
        b_eval.clicked.connect(self.evaluate)
        b_clear = QPushButton(QIcon.fromTheme("edit-clear"), _("Clear field"))
        b_clear.clicked.connect(self.field.clear)
        b_reset = QPushButton(QIcon.fromTheme("edit-clear-history"), _("Reset result"))
        b_reset.clicked.connect(self.reset_bad)
        for b in (b_eval, b_clear, b_reset):
            r3.addWidget(b)
        lay.addLayout(r3)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.result)
        self.tbl = QTableWidget(0, 2)
        self.tbl.setHorizontalHeaderLabels([_("Expected"), _("Arrived")])
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setFont(f)
        lay.addWidget(self.tbl, 1)
        self.refresh()

    def refresh(self) -> None:
        st = self.win.settings
        host = kbdtest.host_layout() or _("unknown")
        bad = st.bad_chars
        from html import escape
        pw = kbdtest.layout_name(st.keyboard_password_layout)
        sc = kbdtest.layout_name(st.keyboard_script_layout)
        sbad = st.script_bad_chars
        self.lbl_host.setText(
            _("Computer: <b>{escape_host}</b><br>The device types passwords like: <b>{escape_pw}</b> · problem characters: <code>{escape_bad_or_keine}</code><br>The device types scripts like: <b>{escape_sc}</b> · problem characters: <code>{escape_sbad_or_keine}</code><br><small>(derived from the tests – the device cannot be queried directly)</small>").format(escape_host=escape(host), escape_pw=escape(pw), escape_bad_or_keine=escape(bad) or _('none'), escape_sc=escape(sc), escape_sbad_or_keine=escape(sbad) or _('none')))
        m = getattr(self.win, "monitor", None)
        on = bool(m and m.snapshot.storage)
        self.b_script.setEnabled(on)
        self.b_entry.setEnabled(on)
        self.b_entry_rm.setEnabled(on)

    def test_entry(self, add: bool) -> None:
        """Add/remove the password-test entry in the device database (via the shared session)."""
        win, s = self.win, self.win.session
        st = win.need_storage()
        if not st or not st.single_database:
            return

        def apply() -> None:
            kp = s.kp
            existing = None
            for title in (kbdtest.TEST_ENTRY_TITLE, *kbdtest.LEGACY_TEST_ENTRY_TITLES):
                existing = existing or kp.find_entries(title=title, first=True)
            if add:
                if existing:
                    existing.password = kbdtest.PASSWORD_TEXT
                else:
                    kp.add_entry(kp.root_group, kbdtest.TEST_ENTRY_TITLE, "test", kbdtest.PASSWORD_TEXT,
                                 notes=_("From the keyboard test of the MiixKey app. Can be deleted."),
                                 force_creation=True)
            elif existing:
                kp.delete_entry(existing)
            else:
                win.statusBar().showMessage(_("No test entry present"), 6000)
                return
            s.mark()

            def saved() -> None:
                # eject right away – leaving USB mode before the data is on the device corrupts the database
                win.eject_storage()
                win.notify(_("Keyboard test"), (_("Test entry created") if add else _("Test entry removed"))
                           + _(", verified and drive ejected – now leave USB mode on the device."))

            s.save(on_saved=saved)

        if s.is_open and s.on_device and s.path == st.single_database.resolve():
            apply()
            return
        win.session.changed.connect(self._after_open)
        self._pending = apply
        s.open(st.single_database, True)

    def _after_open(self) -> None:
        try:
            self.win.session.changed.disconnect(self._after_open)
        except (RuntimeError, TypeError):
            pass
        fn, self._pending = getattr(self, "_pending", None), None
        if fn and self.win.session.is_open:
            fn()

    def write_script(self) -> None:
        s = self.win.need_storage()
        if not s:
            return
        try:
            p = ducky.write_script(s.script_directory or s.root / limits.SCRIPT_DIR_NAME, kbdtest.SCRIPT_NAME,
                                   kbdtest.script_text(), overwrite=True)
        except (OSError, ducky.ScriptError) as exc:
            self.win.error(_("Keyboard test"), str(exc))
            return
        if QMessageBox.question(self, _("Test script saved"),
                                _("{p_name} is on the device ({p_stat_st_size} bytes, verified).\n\nEject safely now? Then leave USB mode on the device.").format(p_name=p.name, p_stat_st_size=p.stat().st_size)) \
                == QMessageBox.StandardButton.Yes:
            self.win.eject_storage()
        else:
            self.win.notify(_("Important"), _("“Eject safely” before leaving USB mode – otherwise the file may arrive empty."))

    def evaluate(self) -> None:
        res = kbdtest.compare(self.field.text())
        hints = kbdtest.diagnose(res, kbdtest.host_layout())
        self.tbl.setRowCount(len(res.wrong))
        for r, (e, g) in enumerate(res.wrong):
            self.tbl.setItem(r, 0, QTableWidgetItem(repr(e)))
            self.tbl.setItem(r, 1, QTableWidgetItem(repr(g) if g else _("(missing)")))
        icon = "✅" if res.ok else "⚠️"
        self.result.setText(f"{icon} " + "<br><br>".join(hints))
        st, host = self.win.settings, kbdtest.host_layout()
        layout = kbdtest.infer_device_layout(res, host)
        bad = "" if res.ok else res.bad_chars
        if res.kind == "password":
            st.bad_chars, st.keyboard_password_layout = bad, layout    # bad_chars feed the password generator
        else:
            st.script_bad_chars, st.keyboard_script_layout = bad, layout
            if not st.keyboard_password_layout:                       # no password test yet: be cautious
                st.bad_chars = bad
        st.keyboard_tested = True
        st.keyboard_device_layout = layout
        st.keyboard_test_layout = host
        self.win.settings.save()
        self.refresh()
        if hasattr(self.win, "_refresh_health"):
            self.win._refresh_health(self.win.snap)

    def reset_bad(self) -> None:
        self.win.settings.bad_chars = ""
        self.win.settings.keyboard_tested = False
        self.win.settings.keyboard_device_layout = ""
        self.win.settings.keyboard_password_layout = ""
        self.win.settings.keyboard_script_layout = ""
        self.win.settings.script_bad_chars = ""
        self.tbl.setRowCount(0)
        self.result.clear()
        self.win.settings.save()
        self.refresh()


class TwoFaTab(QWidget):
    def __init__(self, window, session):
        super().__init__()
        self.win, self.s = window, session
        lay = QVBoxLayout(self)
        intro = QLabel(_("Shows where you can protect your accounts better with the MiixKey: passkey sign-in, security key or TOTP. For this the public lists of 2fa.directory and passkeys.directory are loaded (cached for 7 days); matching them with your entries happens only locally."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        row = QHBoxLayout()
        self.b_run = QPushButton(QIcon.fromTheme("security-high"), _("Find recommendations"))
        self.b_run.clicked.connect(self.run)
        row.addWidget(self.b_run)
        self.lbl = QLabel()
        row.addWidget(self.lbl, 1)
        lay.addLayout(row)
        self.tbl = QTableWidget(0, 3)
        self.tbl.setHorizontalHeaderLabels([_("Entry"), _("Service"), _("Recommendation")])
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl.cellDoubleClicked.connect(self.open_doc)
        lay.addWidget(self.tbl, 1)
        note = QLabel(_("Double-click opens the service's instructions. Passkeys apply per card of the MiixKey – and for important accounts always add a second key or recovery codes."))
        note.setWordWrap(True)
        lay.addWidget(note)
        self.items: list[twofa.Suggestion] = []
        session.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        self.b_run.setEnabled(self.s.is_open)
        if not self.s.is_open:
            self.lbl.setText(_("First open a database under “Entries”."))

    def run(self) -> None:
        kp = self.s.kp

        def done(items):
            self.win.idle()
            self.items = items
            self.tbl.setRowCount(len(items))
            for r, s in enumerate(items):
                for c, v in enumerate((s.title, s.service.name, " · ".join(s.actions))):
                    it = QTableWidgetItem(v)
                    it.setToolTip(v)
                    self.tbl.setItem(r, c, it)
            self.tbl.resizeColumnsToContents()
            pk = sum(1 for s in items if s.service.passkey_login)
            self.lbl.setText(_("{len_items} recommendations · {pk} services with passkey sign-in").format(len_items=len(items), pk=pk))

        self.win.busy(_("Loading directories…"))
        tasks.run(lambda: twofa.suggestions(kp, twofa.load_index()), done,
                  lambda m: (self.win.idle(), self.win.error(_("2FA directory"), m)))

    def open_doc(self, row: int, _col: int) -> None:
        doc = self.items[row].service.documentation
        if doc and doc.startswith("https://"):
            QDesktopServices.openUrl(QUrl(doc))
        else:
            QMessageBox.information(self, _("Instructions"), _("No instructions are available for this service."))
from .style import FlowLayout
