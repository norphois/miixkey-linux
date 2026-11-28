"""Desktop-dependent helpers: system tray, notifications, terminal.

Works on KDE Plasma and GNOME (and other freedesktop desktops): nothing here assumes a
particular desktop; each helper detects what is actually available.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess

from PySide6.QtWidgets import QSystemTrayIcon

from ..i18n import _

# (program, arguments placed before the command, keeps the window open by itself)
TERMINALS: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    ("konsole", ("--hold", "-e"), True),           # KDE
    ("ptyxis", ("--new-window", "--"), False),      # GNOME, Fedora ≥ 41 default
    ("gnome-terminal", ("--",), False),             # GNOME, older releases
    ("kgx", ("--",), False),                        # GNOME Console
    ("xdg-terminal-exec", (), False),               # user's preferred terminal (freedesktop spec)
    ("xterm", ("-hold", "-e"), True),
)


def tray_available() -> bool:
    """False on plain GNOME (no tray without the AppIndicator extension)."""
    return QSystemTrayIcon.isSystemTrayAvailable()


def _hold(cmd: list[str]) -> tuple[list[str], str]:
    """Keep the terminal open after the command so its output (and errors) can be read."""
    prompt = _("Press Enter to close this window.")
    return ["sh", "-c", '"$@"; printf "\\n%s " "$MIIXKEY_PROMPT"; read _', "sh", *cmd], prompt


def terminal_command(cmd: list[str]) -> tuple[list[str], dict[str, str]] | None:
    """Command line that runs *cmd* in a terminal, plus extra environment; None without terminal."""
    for term, args, holds in TERMINALS:
        path = shutil.which(term)
        if not path:
            continue
        if holds:
            return [path, *args, *cmd], {}
        wrapped, prompt = _hold(cmd)
        return [path, *args, *wrapped], {"MIIXKEY_PROMPT": prompt}
    return None


def open_terminal(cmd: list[str]) -> bool:
    found = terminal_command(cmd)
    if not found:
        return False
    argv, extra = found
    subprocess.Popen(argv, start_new_session=True, env={**os.environ, **extra})
    return True


def _gvariant_str(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)       # JSON string syntax is valid GVariant text


def notify_command(title: str, text: str, critical: bool = False) -> list[str] | None:
    gdbus = shutil.which("gdbus")
    if not gdbus:
        return None
    urgency = 2 if critical else 1
    return [gdbus, "call", "--session", "--dest", "org.freedesktop.Notifications",
            "--object-path", "/org/freedesktop/Notifications",
            "--method", "org.freedesktop.Notifications.Notify",
            '"MiixKey"', "uint32 0", '"miixkey"', _gvariant_str(title), _gvariant_str(text), "@as []",
            f"{{'urgency': <byte {urgency}>, 'desktop-entry': <'miixkey'>}}", "int32 8000"]


def notify(title: str, text: str, critical: bool = False) -> bool:
    """Desktop notification (org.freedesktop.Notifications) – used when there is no tray icon."""
    cmd = notify_command(title, text, critical)
    if not cmd:
        return False
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return True
