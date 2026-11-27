"""MiixKey "Ducky" scripts: list, read, check, write, import/export.

Scripts live in the ``Ducky`` folder of the USB drive (.txt or .dd, ≤ 256 KiB)
and are executed on the device (Script menu), which types them as a USB keyboard.
The checker follows the command and key list of the official MiixKey guide.
"""

from __future__ import annotations

import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from .i18n import _

MAX_SCRIPT_BYTES = 256 * 1024
MAX_DELAY_MS = 60 * 60 * 1000
EXTENSIONS = (".txt", ".dd")
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}

MODIFIERS = {"WINDOWS", "GUI", "COMMAND", "RWINDOWS", "RGUI", "RCOMMAND", "APP", "MENU", "SHIFT", "RSHIFT",
             "ALT", "OPTION", "RALT", "ROPTION", "CONTROL", "CTRL", "RCTRL"}
KEYS = {
    "DOWNARROW", "DOWN", "LEFTARROW", "LEFT", "RIGHTARROW", "RIGHT", "UPARROW", "UP",
    "BREAK", "PAUSE", "CAPSLOCK", "DELETE", "END", "ESC", "ESCAPE", "HOME", "INSERT", "NUMLOCK",
    "PAGEUP", "PAGEDOWN", "PRINTSCREEN", "SCROLLLOCK", "TAB", "BACKSPACE", "ENTER", "SPACE",
    "MINUS", "EQUAL", "BRACKET_LEFT", "BRACKET_RIGHT", "BACKSLASH", "SEMICOLON", "APOSTROPHE", "GRAVE",
    "COMMA", "PERIOD", "SLASH",
    "KEYPAD_DIVIDE", "KEYPAD_MULTIPLY", "KEYPAD_SUBTRACT", "KEYPAD_ADD", "KEYPAD_ENTER", "KEYPAD_DECIMAL",
    *(f"KEYPAD_{i}" for i in range(10)),
    "EXECUTE", "HELP", "SELECT", "STOP", "AGAIN", "UNDO", "CUT", "COPY", "PASTE", "FIND", "MUTE",
    "VOLUME_UP", "VOLUME_DOWN",
    *(chr(c) for c in range(ord("A"), ord("Z") + 1)), *(str(i) for i in range(10)),
    *(f"F{i}" for i in range(1, 25)),
}
SIMPLE_COMMANDS = {"ENTER", "RESET", "RANDOM_LOWERCASE_LETTER", "RANDOM_UPPERCASE_LETTER", "RANDOM_NUMBER",
                   "RANDOM_SPECIAL", "RANDOM_CHAR"}
TEXT_COMMANDS = {"STRING", "STRINGLN"}
NUMBER_COMMANDS = {"DELAY", "DEFAULT_DELAY", "DEFAULTDELAY"}
DEAD_KEYS = set("´`^¨")
ALL_WORDS = MODIFIERS | KEYS | SIMPLE_COMMANDS | TEXT_COMMANDS | NUMBER_COMMANDS | {"REM"}


ERROR, WARNING, INFO = "error", "warning", "info"


def level_name(level: str) -> str:
    from .i18n import _
    return {ERROR: _("Error"), WARNING: _("Warning"), INFO: _("Note")}.get(level, level)


class ScriptError(Exception):
    pass


@dataclass
class Script:
    path: Path
    size: int
    modified: float

    @property
    def name(self) -> str:
        return self.path.name


@dataclass
class Issue:
    line: int
    level: str      # ERROR | WARNING | INFO (codes; level_name() for display)
    message: str


def validate_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise ScriptError(_("The name must not be empty"))
    if "/" in name or "\\" in name or any(c in '<>:"|?*' or ord(c) < 32 for c in name):
        raise ScriptError(_("The name contains invalid characters"))
    if name.endswith((" ", ".")):
        raise ScriptError(_("The name must not end with a space or a dot"))
    if not name.lower().endswith(EXTENSIONS):
        name += ".txt"
    if Path(name).stem.upper() in RESERVED:
        raise ScriptError(_("Reserved file name"))
    return name


def list_scripts(directory: Path) -> list[Script]:
    out = []
    try:
        for p in directory.iterdir():
            if p.is_file() and p.suffix.lower() in EXTENSIONS and not p.name.startswith("."):
                st = p.stat()
                out.append(Script(p, st.st_size, st.st_mtime))
    except OSError:
        pass
    return sorted(out, key=lambda s: s.name.lower())


def read_script(path: Path) -> str:
    if path.stat().st_size > MAX_SCRIPT_BYTES:
        raise ScriptError(_("Script is larger than 256 KiB"))
    return path.read_bytes().decode("utf-8", errors="replace")


def fix_stringln(text: str) -> str:
    """Replace STRINGLN by STRING + ENTER.

    Firmware 1.5.x treats "STRINGLN x" like STRING with the wrong offset: it types "N x" and no Enter
    (seen on a real device). STRING + ENTER gives the documented result.
    """
    out = []
    for line in text.split("\n"):
        stripped = line.lstrip()
        cmd, sep, arg = stripped.partition(" ")
        if cmd.upper() == "STRINGLN":
            indent = line[:len(line) - len(stripped)]
            if arg:
                out.append(f"{indent}STRING {arg}")
            out.append(f"{indent}ENTER")
        else:
            out.append(line)
    return "\n".join(out)


def write_script(directory: Path, name: str, text: str, overwrite: bool = False) -> Path:
    name = validate_name(name)
    data = fix_stringln(text.replace("\r\n", "\n")).encode("utf-8")
    if len(data) > MAX_SCRIPT_BYTES:
        raise ScriptError(_("Script is larger than 256 KiB"))
    directory.mkdir(exist_ok=True)
    target = directory / name
    if target.exists() and not overwrite:
        raise ScriptError(_("{name} already exists").format(name=name))
    from .config import atomic_write       # random temp name, O_EXCL, fsync of file and directory
    atomic_write(target, data)
    if target.read_bytes() != data:
        raise ScriptError(_("Verification after writing failed – please try again"))
    return target


def delete_script(path: Path) -> None:
    if path.suffix.lower() not in EXTENSIONS:
        raise ScriptError(_("Only .txt and .dd scripts can be deleted"))
    path.unlink()


def export_scripts(scripts: list[Path], target_dir: Path) -> list[Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for p in scripts:
        dest = target_dir / p.name
        if dest.exists():
            dest = target_dir / f"{p.stem}-{time.strftime('%Y%m%d-%H%M%S')}{p.suffix}"
        shutil.copy2(p, dest)
        out.append(dest)
    return out


def lint(text: str) -> list[Issue]:
    issues: list[Issue] = []
    total_delay = 0
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        cmd, _x, arg = line.partition(" ")
        word = cmd.upper()
        if word == "REM":
            continue
        if word in TEXT_COMMANDS:
            if word == "STRINGLN":
                issues.append(Issue(no, INFO, _("STRINGLN types “N ” and no Enter on the device – it is replaced by STRING + ENTER automatically when saving")))
            if not arg:
                issues.append(Issue(no, WARNING, _("{word} without text").format(word=word)))
            if any(ord(c) > 127 for c in arg):
                issues.append(Issue(no, WARNING, _("Non-ASCII characters (e.g. umlauts) are skipped by the device")))
            if DEAD_KEYS & set(arg):
                issues.append(Issue(no, WARNING, _("The characters ´ ` ^ ¨ may be typed wrongly depending on the keyboard layout")))
            continue
        if word in NUMBER_COMMANDS:
            value = arg.split()[0] if arg.split() else ""
            if not value.isdigit():
                issues.append(Issue(no, ERROR, _("{word} expects a number").format(word=word)))
                continue
            ms = int(value) * (10 if word != "DELAY" else 1)
            if ms > MAX_DELAY_MS:
                issues.append(Issue(no, ERROR, _("Delay longer than 1 hour ({ms} ms)").format(ms=ms)))
            if word == "DELAY":
                total_delay += ms
            continue
        if word in SIMPLE_COMMANDS and not arg:
            continue
        # key combination: every token must be a known key or modifier
        tokens = re.sub(r"\s+REM\s.*$", "", line, flags=re.I).split()
        unknown = [t for t in tokens if t.upper() not in MODIFIERS | KEYS]
        if unknown:
            issues.append(Issue(no, ERROR, _("Unknown command or key: {join_unknown}").format(join_unknown=' '.join(unknown))))
    if total_delay > 10 * 60 * 1000:
        issues.append(Issue(0, WARNING, _("Sum of all DELAYs: {s} s").format(s=total_delay // 1000)))
    return issues


def credential_hint(text: str) -> bool:
    """True if STRING lines look like they contain a password (shown as a privacy hint)."""
    return bool(re.search(r"(?im)^\s*(STRING|STRINGLN)\s+.*(pass|pw|kennwort|secret|token)", text)) or \
        bool(re.search(r"(?im)^\s*REM.*(passwort|password)", text))
