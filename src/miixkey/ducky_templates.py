"""Ready-made Ducky scripts for Windows, macOS and Linux (KDE).

Only ASCII is typed (the firmware skips other characters). Characters such as
$ | " \\ depend on the keyboard layout of the target computer – templates that
use them say so; run the keyboard test first.
"""

from __future__ import annotations

from dataclasses import dataclass
from .i18n import _

WIN, MAC, LINUX, ALL = "Windows", "macOS", "Linux (KDE)", _("all systems")
LAYOUT_NOTE = (_("Contains special characters – when saving choose “Adapted” if the target computer has the same layout as this one (otherwise “Native” for US computers)."))


@dataclass
class Template:
    key: str
    title: str
    system: str
    filename: str
    description: str
    body: str
    needs_layout: bool = False


def _ascii(text: str) -> str:
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue"), ("ß", "ss"),
                 ("“", '"'), ("”", '"'), ("„", '"'), ("’", "'"), ("–", "-"), ("…", "...")):
        text = text.replace(a, b)
    import unicodedata                      # é è à ç ò … (French/Italian) -> e e a c o
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if c.isascii())


def _script(title: str, lines: list[str]) -> str:
    return "\n".join([_("REM {ascii_title} (template from miixkey-linux)").format(ascii_title=_ascii(title)), *lines]) + "\n"


TIME_UNIX = 'echo -n "timestamp=$(date +%s)" | nc -u -w1 172.16.8.1 22'
TIME_WIN = ("powershell -NoProfile -Command \"$t=[int][DateTimeOffset]::UtcNow.ToUnixTimeSeconds();"
            "$m=[Text.Encoding]::ASCII.GetBytes('timestamp='+$t);$u=New-Object Net.Sockets.UdpClient;"
            "$u.Send($m,$m.Length,'172.16.8.1',22)|Out-Null;$u.Close()\"")

TEMPLATES: list[Template] = [
    Template("lock-win", _("Lock screen"), WIN, "lock-screen-windows.txt",
             _("Locks the Windows screen (Windows key + L)."),
             _script(_("Lock screen (Windows)"), ["GUI l"])),
    Template("lock-mac", _("Lock screen"), MAC, "lock-screen-macos.txt",
             _("Locks the Mac (Ctrl + Cmd + Q)."),
             _script(_("Lock screen (macOS)"), ["CTRL COMMAND q"])),
    Template("lock-kde", _("Lock screen"), LINUX, "lock-screen-linux.txt",
             _("Locks the screen in KDE Plasma (Meta + L)."),
             _script(_("Lock screen (KDE)"), ["GUI l"])),
    Template("term-win", _("Open terminal"), WIN, "terminal-windows.txt",
             _("Opens Windows Terminal via “Run”."),
             _script(_("Open terminal (Windows)"), ["GUI r", "DELAY 600", "STRING wt", "ENTER"])),
    Template("term-mac", _("Open terminal"), MAC, "terminal-macos.txt",
             _("Opens Terminal via Spotlight."),
             _script(_("Open terminal (macOS)"), ["COMMAND SPACE", "DELAY 600", "STRING terminal", "DELAY 400",
                                                 "ENTER"])),
    Template("term-kde", _("Open terminal"), LINUX, "terminal-linux.txt",
             _("Opens Konsole (Ctrl + Alt + T)."),
             _script(_("Open terminal (KDE)"), ["CTRL ALT t"])),
    Template("ps-run-win", _("Run a command in PowerShell"), WIN, "powershell-command-windows.txt",
             _("Opens PowerShell via “Run” and runs a command (example: computer name and Windows version) – adapt the command in the editor. The window stays open (-NoExit)."),
             _script(_("Run a command in PowerShell (Windows)"),
                     ["GUI r", "DELAY 700",
                      'STRING powershell -NoExit -Command "Get-ComputerInfo -Property CsName,OsName,OsVersion"',
                      "ENTER"]),
             needs_layout=True),
    Template("ps-admin-win", _("PowerShell as administrator"), WIN, "powershell-admin-windows.txt",
             _("Opens PowerShell with administrator rights (Ctrl + Shift + Enter in the “Run” dialog). You confirm the Windows prompt (User Account Control) yourself."),
             _script("PowerShell als Administrator (Windows)", ["GUI r", "DELAY 700", "STRING powershell",
                                                                 "CTRL SHIFT ENTER"])),
    Template("cmd-run-win", _("Run a command in the command prompt (cmd)"), WIN, "cmd-command-windows.txt",
             _("Opens cmd via “Run” and runs a command (example: network settings) – adapt it in the editor. The window stays open (/k)."),
             _script(_("Run a command in cmd (Windows)"), ["GUI r", "DELAY 700", "STRING cmd /k ipconfig /all",
                                                            "ENTER"]),
             needs_layout=True),
    Template("term-run-mac", _("Run a command in the terminal"), MAC, "terminal-command-macos.txt",
             _("Opens Terminal via Spotlight and runs a command (example: macOS version and uptime) – adapt it in the editor."),
             _script(_("Run a command in the terminal (macOS)"), ["COMMAND SPACE", "DELAY 600", "STRING terminal",
                                                               "DELAY 400", "ENTER", "DELAY 1500",
                                                               "STRING sw_vers && uptime", "ENTER"]),
             needs_layout=True),
    Template("term-run-kde", _("Run a command in the terminal"), LINUX, "terminal-command-linux.txt",
             _("Opens Konsole (Ctrl + Alt + T) and runs a command (example: system and uptime) – adapt it in the editor."),
             _script(_("Run a command in the terminal (KDE)"), ["CTRL ALT t", "DELAY 1500",
                                                             "STRING uname -a && uptime", "ENTER"]),
             needs_layout=True),
    Template("time-win", _("Set the MiixKey's time"), WIN, "set-time-windows.txt",
             _("For computers without the MiixKey app: sends the current time via PowerShell (command from the manufacturer's documentation). The MiixKey must be connected via USB in normal mode."),
             _script(_("Set time (Windows)"), ["GUI r", "DELAY 700", f"STRING {TIME_WIN}", "ENTER"]),
             needs_layout=True),
    Template("time-mac", _("Set the MiixKey's time"), MAC, "set-time-macos.txt",
             _("For Macs without the MiixKey app: opens Terminal and sends the time (command from the manufacturer's documentation)."),
             _script(_("Set time (macOS)"), ["COMMAND SPACE", "DELAY 600", "STRING terminal", "DELAY 400",
                                                 "ENTER", "DELAY 1500", f"STRING {TIME_UNIX}", "ENTER"]),
             needs_layout=True),
    Template("time-linux", _("Set the MiixKey's time"), LINUX, "set-time-linux.txt",
             _("For Linux computers without this app: opens Konsole and sends the time (needs “nc”)."),
             _script(_("Set time (Linux)"), ["CTRL ALT t", "DELAY 1500", f"STRING {TIME_UNIX}", "ENTER"]),
             needs_layout=True),
    Template("open-win", _("Open website"), WIN, "open-website-windows.txt",
             _("Opens a website in the default browser – adapt the address in the editor."),
             _script(_("Open website (Windows)"), ["GUI r", "DELAY 600", "STRING https://example.org", "ENTER"])),
    Template("open-mac", _("Open website"), MAC, "open-website-macos.txt",
             _("Opens a website via Spotlight – adapt the address in the editor."),
             _script(_("Open website (macOS)"), ["COMMAND SPACE", "DELAY 600", "STRING https://example.org",
                                                 "DELAY 400", "ENTER"])),
    Template("open-kde", _("Open program or website"), LINUX, "open-linux.txt",
             _("Starts a program or opens an address via KRunner (Alt + Space) – adapt it in the editor."),
             _script(_("Start program (KDE)"), ["ALT SPACE", "DELAY 600", "STRING https://example.org",
                                                "DELAY 400", "ENTER"])),
    Template("taskmgr-win", _("Task Manager"), WIN, "task-manager-windows.txt",
             _("Opens the Task Manager (Ctrl + Shift + Esc)."),
             _script(_("Task Manager (Windows)"), ["CTRL SHIFT ESC"])),
    Template("forcequit-mac", _("Force quit applications"), MAC, "force-quit-macos.txt",
             _("Opens “Force Quit Applications” (Cmd + Option + Esc)."),
             _script(_("Force quit applications (macOS)"), ["COMMAND OPTION ESC"])),
    Template("sysmon-kde", _("System monitor"), LINUX, "system-monitor-linux.txt",
             _("Opens the KDE process list (Ctrl + Esc)."),
             _script("Systemmonitor (KDE)", ["CTRL ESC"])),
    Template("shot-win", _("Screenshot (region)"), WIN, "screenshot-windows.txt",
             _("Starts the Snipping Tool for a region (Win + Shift + S)."),
             _script(_("Screenshot (Windows)"), ["GUI SHIFT s"])),
    Template("shot-mac", _("Screenshot (region)"), MAC, "screenshot-macos.txt",
             _("Screenshot of a region (Cmd + Shift + 4)."),
             _script(_("Screenshot (macOS)"), ["COMMAND SHIFT 4"])),
    Template("shot-kde", _("Screenshot"), LINUX, "screenshot-linux.txt",
             _("Starts Spectacle (Print key)."),
             _script(_("Screenshot (KDE)"), ["PRINTSCREEN"])),
    Template("desk-win", _("Show desktop"), WIN, "show-desktop-windows.txt",
             _("Minimises all windows (Win + D) – running it again brings them back."),
             _script(_("Show desktop (Windows)"), ["GUI d"])),
    Template("desk-kde", _("Show desktop"), LINUX, "show-desktop-linux.txt",
             _("Shows the desktop (Meta + D)."),
             _script(_("Show desktop (KDE)"), ["GUI d"])),
    Template("mute-teams", _("Mute microphone (Teams)"), ALL, "teams-mute.txt",
             _("Mutes/unmutes the microphone in Microsoft Teams (Windows/Linux: Ctrl + Shift + M). On a Mac change it to “COMMAND SHIFT m” in the editor."),
             _script(_("Teams microphone on/off"), ["CTRL SHIFT m"])),
    Template("mute-zoom", _("Mute microphone (Zoom)"), ALL, "zoom-mute.txt",
             _("Mutes/unmutes the microphone in Zoom (Windows/Linux: Alt + A). On a Mac change it to “COMMAND SHIFT a” in the editor."),
             _script(_("Zoom microphone on/off"), ["ALT a"])),
    Template("present", _("Start presentation"), ALL, "start-presentation.txt",
             _("Starts the presentation in PowerPoint (Windows) or LibreOffice Impress (F5)."),
             _script(_("Start presentation"), ["F5"])),
    Template("text", _("Text snippet"), ALL, "text-snippet.txt",
             _("Types several lines, e.g. an address or e-mail signature – adapt it in the editor (no umlauts: the firmware skips them)."),
             _script(_("Text snippet"), ["STRING " + _ascii(_("Jane Doe")), "ENTER", "STRING " + _ascii(_("Sample Street 1")),
                                         "ENTER", "STRING " + _ascii(_("12345 Sample Town"))])),
]


def ssh_key_template(pubkey_line: str, comment: str) -> Template:
    """Types the public SSH key – handy for server consoles without clipboard (VM, IPMI, rescue shell)."""
    return Template("ssh-pub", _("Type public SSH key"), ALL, "ssh-public-key.txt",
                    _("Types your public key ({comment}) – e.g. into a server console without clipboard. The public key is not a secret.").format(comment=comment),
                    _script(_("Type public SSH key"), [f"STRING {pubkey_line}"]))


def ssh_authorize_template(pubkey_line: str, comment: str) -> Template:
    """Adds the public key to ~/.ssh/authorized_keys in a shell that is already open on a server."""
    pubkey_line = "".join(c for c in pubkey_line if c not in "'\\\n\r`$")   # stays inside '…'
    cmd = ("mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '" + pubkey_line +
           "' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys")
    return Template("ssh-authorize", _("Add SSH key on a server"), ALL, "ssh-add-to-server.txt",
                    _("In a server console that is already open (Linux): adds your public key ({comment}) to ~/.ssh/authorized_keys. No Enter at the end – check it, then confirm yourself.").format(comment=comment),
                    _script(_("Add SSH key to authorized_keys"), [f"STRING {cmd}"]), needs_layout=True)


def by_system() -> dict[str, list[Template]]:
    out: dict[str, list[Template]] = {}
    for t in TEMPLATES:
        out.setdefault(t.system, []).append(t)
    return out
