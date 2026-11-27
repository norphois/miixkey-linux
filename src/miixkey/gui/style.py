"""Visual style: palette-based (follows Breeze light/dark and the KDE accent colour)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

STATUS_COLORS = {"green": "#2e9d5b", "yellow": "#e0a100", "red": "#d1453b", "grey": "#8b949e"}

QSS = """
/* ---------------------------------------------------------------- sidebar */
QWidget#sidebarPanel { background: palette(window); }
QListWidget#sidebar { background: transparent; border: none; outline: 0; }
QListWidget#sidebar::item { border-radius: 6px; padding: 3px 8px; margin: 0px 8px; }
QListWidget#sidebar::item:hover:!selected { background: palette(midlight); }
QListWidget#sidebar::item:selected { background: palette(highlight); color: palette(highlighted-text); }
QListWidget#sidebar::item:disabled { background: transparent; color: palette(placeholder-text); }
QLabel#appName { font-size: 15pt; font-weight: 700; }
QListWidget#sidebar QScrollBar:vertical { background: transparent; width: 6px; margin: 2px; }
QListWidget#sidebar QScrollBar::handle:vertical { background: palette(mid); border-radius: 3px; min-height: 30px; }
QListWidget#sidebar QScrollBar::add-line, QListWidget#sidebar QScrollBar::sub-line { height: 0; }
QListWidget#sidebar QScrollBar::add-page, QListWidget#sidebar QScrollBar::sub-page { background: transparent; }
QLabel#appStatus { color: palette(placeholder-text); }

/* ------------------------------------------------------------ page header */
QWidget#pageHeader { background: transparent; }
QLabel#pageTitle { font-size: 17pt; font-weight: 700; }
QLabel#pageSubtitle { color: palette(placeholder-text); font-size: 10.5pt; }

/* ------------------------------------------------------------------ cards */
QGroupBox, QFrame#card, QFrame#tile, QFrame#hero {
    background: palette(base);
    border: 1px solid palette(midlight);
    border-radius: 10px;
}
QGroupBox { margin-top: 22px; padding: 14px 12px 12px 12px; }
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 4px; top: 2px; padding: 0 2px; color: palette(text);
}
QFrame#hero { border-radius: 14px; }
QLabel#heroTitle { font-size: 20pt; font-weight: 700; }
QLineEdit#heroName { font-size: 20pt; font-weight: 700; border: none; background: transparent; }
QLineEdit#heroName:focus { border-bottom: 2px solid palette(highlight); }
QLabel#chip { border-radius: 10px; padding: 3px 10px; font-weight: 600; }
QLabel#tileTitle { font-weight: 700; font-size: 11pt; }
QLabel#tileText { color: palette(text); }
QLabel#muted { color: palette(placeholder-text); }

/* ---------------------------------------------------------------- buttons */
QPushButton { padding: 5px 12px; }
QPushButton[primary="true"] {
    background: palette(highlight); color: palette(highlighted-text);
    border: 1px solid palette(highlight); border-radius: 6px; padding: 6px 14px; font-weight: 600;
}
QPushButton[primary="true"]:disabled { background: palette(midlight); color: palette(placeholder-text);
    border-color: palette(midlight); }
QPushButton[flat="true"] { border: none; background: transparent; color: palette(link); padding: 2px 4px; }
QPushButton[flat="true"]:hover { text-decoration: underline; }
QToolButton#detailsToggle { border: none; font-weight: 600; color: palette(placeholder-text); }
"""


def primary(btn: QPushButton) -> QPushButton:
    btn.setProperty("primary", True)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def link_button(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setProperty("flat", True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def card(layout_cls=QVBoxLayout) -> tuple[QFrame, object]:
    f = QFrame()
    f.setObjectName("card")
    lay = layout_cls(f)
    lay.setContentsMargins(14, 12, 14, 12)
    return f, lay


def dot(level: str, size: int = 12) -> str:
    color = STATUS_COLORS.get(level, STATUS_COLORS["grey"])
    return f"<span style='color:{color}; font-size:{size}pt'>●</span>"


def _rgba(hex_color: str, alpha: float) -> str:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r}, {g}, {b}, {alpha})"


def chip_style(level: str) -> str:
    color = STATUS_COLORS.get(level, STATUS_COLORS["grey"])
    return (f"QLabel#chip {{ background: {_rgba(color, 0.14)}; color: {color}; "
            f"border: 1px solid {_rgba(color, 0.45)}; }}")


class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str, icon: str):
        super().__init__()
        self.setObjectName("pageHeader")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 4)
        lay.setSpacing(14)
        ic = QLabel()
        ic.setPixmap(QIcon.fromTheme(icon).pixmap(40, 40))
        ic.setFixedSize(44, 44)
        lay.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("pageTitle")
        text.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setObjectName("pageSubtitle")
            s.setWordWrap(True)
            text.addWidget(s)
        lay.addLayout(text, 1)


# ------------------------------------------------------------------ flow layout
from PySide6.QtCore import QPoint, QRect, QSize  # noqa: E402
from PySide6.QtWidgets import QLayout  # noqa: E402


class FlowLayout(QLayout):
    """Lays widgets out left to right and wraps to the next line when the width runs out.

    API-compatible with the QHBoxLayout calls used for button rows (addStretch/addSpacing are ignored).
    """

    def __init__(self, parent=None, spacing: int = 6):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def addStretch(self, *_):
        pass

    def addSpacing(self, *_):
        pass

    def addWidget(self, w, *_args, **_kw):           # ignore stretch/alignment arguments
        super().addWidget(w)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = r.x(), r.y(), 0
        for item in self._items:
            if item.widget() is not None and not item.widget().isVisibleTo(item.widget().parentWidget()):
                continue
            hint = item.sizeHint()
            nx = x + hint.width() + self._spacing
            if nx - self._spacing > r.right() + 1 and line_h > 0:
                x, y = r.x(), y + line_h + self._spacing
                nx, line_h = x + hint.width() + self._spacing, 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x, line_h = nx, max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()
