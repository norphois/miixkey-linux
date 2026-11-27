"""Script tab: edit the MiixKey "Ducky" scripts on the USB drive."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QFileDialog, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from .. import ducky, kbdtest
from ..i18n import _


def _fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
    f = QTextCharFormat()
    f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.Weight.Bold)
    f.setFontItalic(italic)
    return f


class DuckyHighlighter(QSyntaxHighlighter):
    def __init__(self, doc):
        super().__init__(doc)
        self.f_comment = _fmt("#7f8c8d", italic=True)
        self.f_cmd = _fmt("#2980b9", bold=True)
        self.f_text = _fmt("#27ae60")
        self.f_num = _fmt("#d35400")
        self.f_key = _fmt("#8e44ad", bold=True)
        self.f_err = QTextCharFormat()
        self.f_err.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
        self.f_err.setUnderlineColor(QColor("#e74c3c"))

    def highlightBlock(self, text: str) -> None:
        stripped = text.lstrip()
        off = len(text) - len(stripped)
        cmd, _x, arg = stripped.partition(" ")
        word = cmd.upper()
        if word == "REM":
            self.setFormat(0, len(text), self.f_comment)
            return
        if word in ducky.TEXT_COMMANDS:
            self.setFormat(off, len(cmd), self.f_cmd)
            self.setFormat(off + len(cmd) + 1, len(arg), self.f_text)
            return
        if word in ducky.NUMBER_COMMANDS:
            self.setFormat(off, len(cmd), self.f_cmd)
            self.setFormat(off + len(cmd) + 1, len(arg), self.f_num)
            return
        for m in re.finditer(r"\S+", text):
            tok = m.group().upper()
            if tok in ducky.SIMPLE_COMMANDS:
                self.setFormat(m.start(), len(m.group()), self.f_cmd)
            elif tok in ducky.MODIFIERS or tok in ducky.KEYS:
                self.setFormat(m.start(), len(m.group()), self.f_key)
            else:
                self.setFormat(m.start(), len(m.group()), self.f_err)


class DuckyTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.current: Path | None = None
        self._dirty = False

        lay = QVBoxLayout(self)
        split = QSplitter()
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._select)
        ll.addWidget(self.list)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.editor = QPlainTextEdit()
        mono = QFont("monospace")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.editor.setFont(mono)
        self.editor.setPlaceholderText(_("REM Example\nGUI r\nDELAY 1000\nSTRING notepad\nENTER"))
        self.highlighter = DuckyHighlighter(self.editor.document())
        self.editor.textChanged.connect(self._changed)
        rl.addWidget(self.editor, 3)
        self.issues = QListWidget()
        self.issues.itemDoubleClicked.connect(self._goto_issue)
        rl.addWidget(self.issues, 1)
        split.addWidget(right)
        split.setSizes([220, 600])
        lay.addWidget(split)

        row = FlowLayout()
        self.b_new = QPushButton(QIcon.fromTheme("document-new"), _("New…"))
        self.b_new.clicked.connect(self.new_script)
        self.b_tpl = QPushButton(QIcon.fromTheme("document-new-from-template"), _("From template…"))
        self.b_tpl.clicked.connect(self.from_template)
        self.b_save = QPushButton(QIcon.fromTheme("document-save"), _("Save"))
        self.b_save.clicked.connect(self.save)
        self.b_del = QPushButton(QIcon.fromTheme("edit-delete"), _("Delete…"))
        self.b_del.clicked.connect(self.delete)
        self.b_imp = QPushButton(QIcon.fromTheme("document-import"), _("Import…"))
        self.b_imp.clicked.connect(self.import_files)
        self.b_exp = QPushButton(QIcon.fromTheme("document-export"), _("Export all…"))
        self.b_exp.clicked.connect(self.export_all)
        for b in (self.b_tpl, self.b_new, self.b_save, self.b_del, self.b_imp, self.b_exp):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        self.info = QLabel()
        self.info.setWordWrap(True)
        lay.addWidget(self.info)

        self._lint_timer = QTimer(self)
        self._lint_timer.setSingleShot(True)
        self._lint_timer.setInterval(400)
        self._lint_timer.timeout.connect(self._lint)
        self.refresh()

    # ------------------------------------------------------------ helpers
    def directory(self) -> Path | None:
        monitor = getattr(self.win, "monitor", None)
        s = monitor.snapshot.storage if monitor else None
        if not s:
            return None
        return s.script_directory or s.root / "Ducky"

    def refresh(self) -> None:
        d = self.directory()
        selected = self.current.name if self.current else None
        self.list.blockSignals(True)
        self.list.clear()
        if d:
            for sc in ducky.list_scripts(d):
                it = QListWidgetItem(sc.name)
                it.setData(Qt.ItemDataRole.UserRole, str(sc.path))
                self.list.addItem(it)
                if sc.name == selected:
                    self.list.setCurrentItem(it)
        self.list.blockSignals(False)
        on = d is not None
        for b in (self.b_new, self.b_tpl, self.b_imp, self.b_exp):
            b.setEnabled(on)
        self.b_save.setEnabled(on and self._dirty and self.current is not None)
        self.b_del.setEnabled(on and self.current is not None)
        self.editor.setReadOnly(not on)
        if not on:
            self.info.setText(_("Drive not mounted – enable USB mode on the device. Scripts are run on the device in the “Script” menu (the device types them as a keyboard)."))
        else:
            self.info.setText(_("{self_list_count} script(s) in {d}. Run on the device: menu “Script”. Tip: the keyboard layout of the target PC must match the device (Settings → Keyboard Layout).").format(self_list_count=self.list.count(), d=d))

    def _confirm_discard(self) -> bool:
        if not self._dirty:
            return True
        return QMessageBox.question(self, _("Unsaved changes"),
                                    _("Discard changes?")) == QMessageBox.StandardButton.Yes

    def _select(self, item, previous) -> None:
        if not self._confirm_discard():
            self.list.blockSignals(True)
            self.list.setCurrentItem(previous)
            self.list.blockSignals(False)
            return
        if not item:
            return
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        try:
            text = ducky.read_script(path)
        except (OSError, ducky.ScriptError) as exc:
            self.win.error(_("Script"), str(exc))
            return
        self.current = path
        from .. import layoutconv
        if layoutconv.is_converted(text):
            self.win.statusBar().showMessage(_("{path_name}: rewritten for the computer's layout – the original is shown").format(path_name=path.name), 8000)
            text = layoutconv.original(text)
        self.editor.blockSignals(True)
        self.editor.setPlainText(text)
        self.editor.blockSignals(False)
        self._dirty = False
        self._lint()
        self.refresh()

    def _changed(self) -> None:
        self._dirty = True
        self.b_save.setEnabled(self.current is not None)
        self._lint_timer.start()

    def _lint(self) -> None:
        text = self.editor.toPlainText()
        self.issues.clear()
        for i in ducky.lint(text):
            it = QListWidgetItem((_("Line %d: ") % i.line if i.line else "") + f"{ducky.level_name(i.level)}: {i.message}")
            it.setData(Qt.ItemDataRole.UserRole, i.line)
            it.setIcon(QIcon.fromTheme({ducky.ERROR: "dialog-error", ducky.INFO: "dialog-information"}.get(i.level, "dialog-warning")))
            self.issues.addItem(it)
        bad = set(getattr(self.win.settings, "script_bad_chars", ""))
        if bad:
            for no, raw in enumerate(text.splitlines(), 1):
                cmd, _x, arg = raw.strip().partition(" ")
                hit = sorted(bad & set(arg)) if cmd.upper() in ducky.TEXT_COMMANDS else []
                if hit:
                    lay = kbdtest.layout_name(self.win.settings.keyboard_script_layout)
                    it = QListWidgetItem(_("Line {no}: warning: {join_hit} arrives wrongly according to the keyboard test (the device types scripts like {lay}) – choose “Adapted” when saving").format(no=no, join_hit=' '.join(hit), lay=lay))
                    it.setData(Qt.ItemDataRole.UserRole, no)
                    it.setIcon(QIcon.fromTheme("dialog-warning"))
                    self.issues.addItem(it)
        if ducky.credential_hint(text):
            it = QListWidgetItem(_("Note: the script seems to contain a password. Scripts are stored as plain text on the drive."))
            it.setIcon(QIcon.fromTheme("dialog-information"))
            self.issues.addItem(it)
        if self.issues.count() == 0 and text.strip():
            self.issues.addItem(QListWidgetItem(QIcon.fromTheme("dialog-ok"), _("No problems found")))

    def _goto_issue(self, item) -> None:
        line = item.data(Qt.ItemDataRole.UserRole)
        if line:
            block = self.editor.document().findBlockByLineNumber(line - 1)
            cur = self.editor.textCursor()
            cur.setPosition(block.position())
            self.editor.setTextCursor(cur)
            self.editor.setFocus()

    # ------------------------------------------------------------ actions
    def new_script(self) -> None:
        d = self.directory()
        if not d or not self._confirm_discard():
            return
        name, ok = QInputDialog.getText(self, _("New script"), _("File name (.txt or .dd):"), text=_("script.txt"))
        if not ok:
            return
        try:
            path = ducky.write_script(d, name, _("REM New script\n"))
        except ducky.ScriptError as exc:
            self.win.error(_("New script"), str(exc))
            return
        self.current = path
        self._dirty = False
        self.win.monitor.poll()
        self.refresh()
        self._select(self.list.currentItem(), None)

    def from_template(self) -> None:
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel as L, QTreeWidget, QTreeWidgetItem
        from .. import ducky_templates as dt
        from .. import ssh
        d = self.directory()
        if not d or not self._confirm_discard():
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(_("Script from template"))
        dlg.resize(640, 460)
        v = QVBoxLayout(dlg)
        tree = QTreeWidget()
        tree.setHeaderHidden(True)
        groups = dt.by_system()
        keys = ssh.fido_keys()
        if keys:
            groups.setdefault(dt.ALL, []).insert(0, dt.ssh_authorize_template(keys[0].line, keys[0].comment))
            groups[dt.ALL].insert(0, dt.ssh_key_template(keys[0].line, keys[0].comment))
        for system in (dt.WIN, dt.MAC, dt.LINUX, dt.ALL):
            parent = QTreeWidgetItem([system])
            f = parent.font(0)
            f.setBold(True)
            parent.setFont(0, f)
            parent.setFlags(Qt.ItemFlag.ItemIsEnabled)
            tree.addTopLevelItem(parent)
            for t in groups.get(system, []):
                it = QTreeWidgetItem([t.title])
                it.setData(0, Qt.ItemDataRole.UserRole, t)
                parent.addChild(it)
        tree.expandAll()
        v.addWidget(tree, 1)
        desc = L(_("Choose a template – it is created as a new script and can be adapted afterwards."))
        desc.setWordWrap(True)
        v.addWidget(desc)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)

        def show(cur, _prev):
            t = cur.data(0, Qt.ItemDataRole.UserRole) if cur else None
            if t:
                desc.setText(f"<b>{t.title}</b> ({t.system}) – {t.description}"
                             + (f"<br><i>{dt.LAYOUT_NOTE}</i>" if t.needs_layout else ""))
            bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(t))

        tree.currentItemChanged.connect(show)
        bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        tree.itemDoubleClicked.connect(lambda it, _c: it.data(0, Qt.ItemDataRole.UserRole) and dlg.accept())
        if dlg.exec() != QDialog.DialogCode.Accepted or not tree.currentItem():
            return
        t = tree.currentItem().data(0, Qt.ItemDataRole.UserRole)
        if not t:
            return
        name, n = t.filename, 2
        while (d / name).exists():
            stem, ext = t.filename.rsplit(".", 1)
            name, n = f"{stem}-{n}.{ext}", n + 1
        data = self._for_device(t.body)
        if data is None:
            return
        try:
            self.current = ducky.write_script(d, name, data)
        except (OSError, ducky.ScriptError) as exc:
            self.win.error(_("Template"), str(exc))
            return
        self._dirty = False
        self.refresh()
        self._select(self.list.currentItem(), None)
        self.win.statusBar().showMessage(_("{name} created – “Eject safely” before leaving USB mode").format(name=name),
                                         10000)

    def _for_device(self, text: str) -> str | None:
        """Ask how to write the script: native (as typed by the device) or rewritten for this computer.

        Returns the text to write, or None if the user cancelled.
        """
        from .. import layoutconv
        st = self.win.settings
        dev_label = getattr(st, "keyboard_script_layout", "")
        if kbdtest.layout_code(dev_label) == kbdtest.LAYOUT_MATCH:
            return layoutconv.original(text)
        host = kbdtest.host_layout()
        source = layoutconv.device_script_layout(dev_label)
        try:
            conv = layoutconv.convert(text, source, host)
        except layoutconv.LayoutError as exc:
            self.win.statusBar().showMessage(_("Layout adaptation not possible ({exc}) – script stays unchanged").format(exc=exc),
                                             8000)
            return layoutconv.original(text)
        if not conv.changed:
            return layoutconv.original(text)
        lay_name = " ".join(layoutconv.split_layout(host)).strip()
        tested = (_("according to the script test the device types scripts like <b>{kbdtest_layout_name_dev_}</b>").format(kbdtest_layout_name_dev_=kbdtest.layout_name(dev_label))
                  if dev_label else
                  _("the script test has not been done yet – <b>US</b> is assumed (factory setting of the firmware)"))
        miss = ""
        if conv.unreachable:
            from html import escape
            miss = (_("<br><br>⚠ Not reachable on this layout (left unchanged and will arrive wrongly): <code>{escape_join_conv_unreach}</code>").format(escape_join_conv_unreach=escape(' '.join(conv.unreachable))))
        box = QMessageBox(self)
        box.setWindowTitle(_("Save script"))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(_("How should the script be saved?<br><br>This computer uses the layout <b>{lay_name_or}</b>, {tested}. Without adaptation <b>{conv_changed}</b> characters/keys would arrive wrongly (e.g. y↔z, umlauts instead of special characters).<ul><li><b>Adapted</b>: rewritten so that it arrives correctly on this layout (special characters via AltGr if needed). The original stays in the script as a comment and appears in the editor again when opened.</li><li><b>Native</b>: unchanged – right for computers with a US layout.</li></ul>").format(lay_name_or=lay_name or '?', tested=tested, conv_changed=conv.changed) + miss)
        b_custom = box.addButton(_("Adapted ({lay_name})").format(lay_name=lay_name), QMessageBox.ButtonRole.AcceptRole)
        b_native = box.addButton(_("Native ({source_upper})").format(source_upper=source.upper()), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(b_custom)
        box.exec()
        if box.clickedButton() is b_custom:
            return conv.text
        if box.clickedButton() is b_native:
            return layoutconv.original(text)
        return None

    def save(self) -> None:
        d = self.directory()
        if not d or not self.current:
            return
        errors = [i for i in ducky.lint(self.editor.toPlainText()) if i.level == ducky.ERROR]
        if errors and QMessageBox.question(
                self, _("Save anyway?"),
                _("The script contains {len_errors} errors. The device may skip or stop there.\nSave anyway?").format(len_errors=len(errors))) != QMessageBox.StandardButton.Yes:
            return
        data = self._for_device(self.editor.toPlainText())
        if data is None:
            return
        try:
            ducky.write_script(d, self.current.name, data, overwrite=True)
        except (OSError, ducky.ScriptError) as exc:
            self.win.error(_("Save"), str(exc))
            return
        self._dirty = False
        self.win.statusBar().showMessage(_("{self_current_name} saved – “Eject safely” before leaving USB mode").format(self_current_name=self.current.name), 8000)
        self.refresh()

    def delete(self) -> None:
        if not self.current:
            return
        if QMessageBox.question(self, _("Delete script"), _("Delete {self_current_name} from the device?\nTip: “Export all” first.").format(self_current_name=self.current.name)) != QMessageBox.StandardButton.Yes:
            return
        try:
            ducky.delete_script(self.current)
        except (OSError, ducky.ScriptError) as exc:
            self.win.error(_("Delete"), str(exc))
            return
        self.current = None
        self._dirty = False
        self.editor.clear()
        self.refresh()

    def import_files(self) -> None:
        d = self.directory()
        if not d:
            return
        files, _x = QFileDialog.getOpenFileNames(self, _("Import scripts"), str(Path.home()),
                                                _("Ducky scripts (*.txt *.dd)"))
        done = 0
        for f in files:
            p = Path(f)
            try:
                ducky.write_script(d, p.name, ducky.read_script(p))
                done += 1
            except (OSError, ducky.ScriptError) as exc:
                self.win.error("Import", f"{p.name}: {exc}")
        if done:
            self.win.statusBar().showMessage(_("{done} script(s) imported").format(done=done), 5000)
        self.refresh()

    def export_all(self) -> None:
        d = self.directory()
        if not d:
            return
        target = QFileDialog.getExistingDirectory(self, _("Export to"), str(Path.home()))
        if not target:
            return
        out = ducky.export_scripts([s.path for s in ducky.list_scripts(d)], Path(target))
        self.win.statusBar().showMessage(_("{len_out} script(s) exported to {target}").format(len_out=len(out), target=target), 8000)
from .style import FlowLayout
