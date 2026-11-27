"""Install/start Flatpak companion apps (per user, no root)."""

from __future__ import annotations

import subprocess

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget

from . import tasks
from ..i18n import _


def installed(app_id: str) -> bool:
    try:
        return subprocess.run(["flatpak", "info", app_id], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def install(app_id: str) -> bool:
    subprocess.run(["flatpak", "remote-add", "--user", "--if-not-exists", "flathub",
                    "https://dl.flathub.org/repo/flathub.flatpakrepo"], capture_output=True, timeout=120)
    r = subprocess.run(["flatpak", "install", "-y", "--user", "--noninteractive", "flathub", app_id],
                       capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        out = (r.stderr or r.stdout).strip().splitlines()
        raise RuntimeError(out[-1] if out else _("Installation failed"))
    return True


def run(app_id: str) -> None:
    subprocess.Popen(["flatpak", "run", app_id], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


class AppRow(QWidget):
    """'<name> – description  [Installieren…|Starten]' for one Flatpak app."""

    def __init__(self, window, app_id: str, name: str, description: str):
        super().__init__()
        self.win, self.app_id, self.name = window, app_id, name
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.lbl = QLabel(f"<b>{name}</b> – {description}")
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl, 1)
        self.btn = QPushButton()
        self.btn.clicked.connect(self.action)
        lay.addWidget(self.btn)
        self._installed = False
        self.refresh()

    def refresh(self) -> None:
        tasks.run(lambda: installed(self.app_id), self._state, lambda _m: self._state(False))

    def _state(self, ok: bool) -> None:
        self._installed = ok
        self.btn.setEnabled(True)
        self.btn.setText(_("Start") if ok else _("Install…"))
        self.btn.setIcon(QIcon.fromTheme("system-run" if ok else "download"))

    def action(self) -> None:
        if self._installed:
            run(self.app_id)
            return
        if QMessageBox.question(self, _("Install {self_name}").format(self_name=self.name),
                                _("Install {self_name} ({self_app_id}) from Flathub for your user?").format(self_name=self.name, self_app_id=self.app_id)) \
                != QMessageBox.StandardButton.Yes:
            return
        self.btn.setEnabled(False)
        self.btn.setText(_("Installing…"))
        tasks.run(lambda: install(self.app_id),
                  lambda _x: (self.win.notify(self.name, _("installed")), self.refresh()),
                  lambda m: (self.win.error(_("Installation failed"), m), self.refresh()))
