"""Grouped sidebar navigation (like KDE System Settings) with page headers and a QTabWidget-like API."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QFrame, QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QScrollArea, QStackedWidget, QVBoxLayout,
    QWidget,
)

from .style import PageHeader, dot

PAGE_ROLE = Qt.ItemDataRole.UserRole + 1


class SideNav(QWidget):
    def __init__(self, parent=None, app_icon: QIcon | None = None):
        super().__init__(parent)
        panel = QWidget()
        panel.setObjectName("sidebarPanel")
        panel.setFixedWidth(220)
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)

        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(16, 14, 12, 8)
        hl.setSpacing(10)
        logo = QLabel()
        if app_icon is not None:
            logo.setPixmap(app_icon.pixmap(36, 36))
        hl.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        title = QLabel("MiixKey")
        title.setObjectName("appName")
        self.status = QLabel()
        self.status.setObjectName("appStatus")
        self.status.setWordWrap(True)          # long mode names (e.g. French) must not be cut off
        names.addWidget(title)
        names.addWidget(self.status)
        hl.addLayout(names, 1)
        pl.addWidget(head)

        self.list = QListWidget()
        self.list.setObjectName("sidebar")
        self.list.setIconSize(QSize(18, 18))
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        pl.addWidget(self.list, 1)
        self.footer = QLabel()
        self.footer.setContentsMargins(16, 4, 8, 8)
        self.footer.setObjectName("appStatus")
        self.footer.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pl.addWidget(self.footer)

        self.stack = QStackedWidget()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(panel)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setFrameShadow(QFrame.Shadow.Plain)
        line.setStyleSheet("color: palette(midlight);")
        lay.addWidget(line)
        lay.addWidget(self.stack, 1)
        self._items: list[QListWidgetItem] = []
        self._pages: list[QWidget] = []          # the content widgets (not the wrappers)
        self.list.currentItemChanged.connect(self._on_item)

    def set_status(self, text: str, level: str) -> None:
        self.status.setText(f"{dot(level, 9)} {text}")

    def addGroup(self, title: str) -> None:
        it = QListWidgetItem(title.upper())
        f = QFont(self.list.font())
        f.setPointSizeF(f.pointSizeF() * 0.78)
        f.setBold(True)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 108)
        it.setFont(f)
        it.setFlags(Qt.ItemFlag.NoItemFlags)
        it.setSizeHint(QSize(0, 22 if self.list.count() else 16))
        self.list.addItem(it)

    def addTab(self, widget: QWidget, label: str, icon: str = "", subtitle: str = "",
               title: str | None = None) -> int:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(PageHeader(title or label, subtitle, icon or "applications-utilities"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(20, 8, 20, 16)
        # pages without their own cards get one, so content never floats on the window background
        if not widget.findChildren(QGroupBox) and not widget.findChildren(QFrame, "hero") \
                and not widget.findChildren(QFrame, "card"):
            frame = QFrame()
            frame.setObjectName("card")
            fl = QVBoxLayout(frame)
            fl.setContentsMargins(16, 14, 16, 14)
            fl.addWidget(widget)
            hl.addWidget(frame)
        else:
            hl.addWidget(widget)
        scroll.setWidget(holder)
        v.addWidget(scroll, 1)
        index = self.stack.addWidget(page)
        self._pages.append(widget)
        it = QListWidgetItem(QIcon.fromTheme(icon) if icon else QIcon(), label)
        it.setData(PAGE_ROLE, index)
        it.setSizeHint(QSize(0, 23))
        self.list.addItem(it)
        self._items.append(it)
        if index == 0:
            self.list.setCurrentItem(it)
        return index

    # QTabWidget-compatible bits used by the window
    def count(self) -> int:
        return self.stack.count()

    def currentIndex(self) -> int:
        return self.stack.currentIndex()

    def currentWidget(self) -> QWidget:
        return self._pages[self.stack.currentIndex()]

    def widget(self, index: int) -> QWidget:
        return self._pages[index]

    def setCurrentIndex(self, index: int) -> None:
        if 0 <= index < len(self._items):
            self.list.setCurrentItem(self._items[index])

    def setCurrentWidget(self, widget: QWidget) -> None:
        if widget in self._pages:
            self.setCurrentIndex(self._pages.index(widget))

    def _on_item(self, item, _prev) -> None:
        if item is not None and item.data(PAGE_ROLE) is not None:
            self.stack.setCurrentIndex(item.data(PAGE_ROLE))
