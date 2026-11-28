#!/usr/bin/env python3
"""Render screenshots of the main window into docs/screenshots/.

Safe to run anywhere: no device is detected, no network is used and HOME and settings live in
a temporary directory (your real settings and the MiixKey are never touched).
Run from the repository root:
    QT_QPA_PLATFORM=offscreen MIIXKEY_LANG=en .venv/bin/python packaging/make-screenshots.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "screenshots"
sys.path.insert(0, str(ROOT / "src"))

tmp = tempfile.mkdtemp(prefix="miixkey-shots-")
for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
    os.environ[k] = os.path.join(tmp, k.lower())
os.environ["HOME"] = tmp                    # no real ~/.ssh, ~/.gnupg … in the pictures
os.environ.setdefault("MIIXKEY_LANG", "en")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _no_network(*a, **k):
    raise OSError("network disabled while taking screenshots")


urllib.request.urlopen = _no_network

from PySide6.QtGui import QIcon                       # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from miixkey import device, storage                   # noqa: E402
from miixkey.gui import monitor                       # noqa: E402

monitor.take_snapshot = lambda: monitor.Snapshot()
device.discover = lambda *a, **k: []
storage.find = lambda *a, **k: []
from miixkey.gui import desktop                       # noqa: E402

desktop.tray_available = lambda: True               # pictures as on a desktop with tray (no GNOME hint)
for name in ("question", "warning", "information", "critical"):
    setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.StandardButton.No))

PAGES = {                      # file name -> MainWindow attribute of the page
    "overview": "overview",
    "setup": "setup_tab",
    "entries": "entries_tab",
    "passkeys": "fido_page",
    "wallpaper": "wallpaper_tab",
}


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    QIcon.setThemeSearchPaths([*QIcon.themeSearchPaths(), "/usr/share/icons"])
    QIcon.setThemeName("breeze")
    app.setStyle("Breeze")
    from miixkey.gui.style import QSS
    app.setStyleSheet(QSS)
    from miixkey.gui.app import MainWindow
    w = MainWindow(tray_only=True)
    w.monitor._timer.stop()
    w.resize(1280, 820)
    w.show()
    OUT.mkdir(parents=True, exist_ok=True)
    for fname, attr in PAGES.items():
        page = getattr(w, attr, None)
        if page is None:
            print(f"skip {fname}: no page {attr}")
            continue
        w.tabs.setCurrentWidget(page)
        for _ in range(5):
            app.processEvents()
        path = OUT / f"{fname}.png"
        w.grab().save(str(path))
        print(path.relative_to(ROOT))
    w.close()


if __name__ == "__main__":
    main()
