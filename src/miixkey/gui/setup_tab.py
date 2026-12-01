"""Setup assistant: a persistent checklist that jumps to the right page for every step."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from .. import health
from ..i18n import _


def open_page(window, page: str) -> None:
    w = getattr(window, page, None)
    if w is not None:
        window.tabs.setCurrentWidget(w)


class SetupTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        lay = QVBoxLayout(self)
        intro = QLabel(_("Detected steps are ticked automatically, tick the others yourself. “Open” jumps to the matching page."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        top = QHBoxLayout()
        self.progress = QProgressBar()
        top.addWidget(self.progress, 1)
        b = QPushButton(QIcon.fromTheme("view-refresh"), _("Check again"))
        b.clicked.connect(self.refresh)
        top.addWidget(b)
        r = QPushButton(QIcon.fromTheme("edit-clear-history"), _("Start over…"))
        r.clicked.connect(self.restart)
        top.addWidget(r)
        lay.addLayout(top)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        lay.addWidget(self.area, 1)
        self.refresh()

    def refresh(self) -> None:
        st = self.win.settings
        snap = self.win.snap if hasattr(self.win, "monitor") else None
        steps = health.setup_steps(snap, st)
        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setColumnStretch(1, 1)
        done = 0
        required = [s for s in steps if not s.optional]
        for row, s in enumerate(steps):
            ok = health.step_done(s, st)
            done += ok and not s.optional
            cb = QCheckBox()
            cb.setChecked(ok)
            if s.auto is not None and s.auto:
                cb.setEnabled(False)
                cb.setToolTip(_("Detected automatically"))
            else:
                cb.setToolTip(_("Tick yourself when done"))
                cb.toggled.connect(lambda v, k=s.key: self._mark(k, v))
            grid.addWidget(cb, row, 0, Qt.AlignmentFlag.AlignTop)
            title = f"<b>{s.title}</b>" + (" <i>(optional)</i>" if s.optional else "")
            lbl = QLabel(f"{'✅ ' if ok else ''}{title}<br><span style='color:palette(placeholder-text)'>"
                         f"{s.text}</span>")
            lbl.setWordWrap(True)
            lbl.setTextFormat(Qt.TextFormat.RichText)
            grid.addWidget(lbl, row, 1)
            go = QPushButton(_("Open"))
            go.clicked.connect(lambda _x=False, p=s.page: open_page(self.win, p))
            grid.addWidget(go, row, 2, Qt.AlignmentFlag.AlignTop)
        grid.setRowStretch(len(steps), 1)
        self.area.setWidget(inner)
        self.progress.setMaximum(len(required))
        self.progress.setValue(done)
        self.progress.setFormat(_("{done} of {len_required} required steps done").format(done=done, len_required=len(required)))

    def _mark(self, key: str, value: bool) -> None:
        self.win.settings.setup_done[key] = value
        self.win.settings.save()
        # Not refresh() directly: it replaces the scroll widget and thereby deletes the
        # checkbox whose toggled signal is still running → segfault. Rebuild afterwards.
        QTimer.singleShot(0, self.refresh)

    def restart(self) -> None:
        if QMessageBox.question(self, _("Start over"), _("Remove all ticks you set yourself? (Data and settings stay unchanged.)")) != QMessageBox.StandardButton.Yes:
            return
        st = self.win.settings
        st.setup_done = {}
        st.keyboard_tested = False
        st.emergency_sheet_created = False
        st.save()
        self.refresh()
