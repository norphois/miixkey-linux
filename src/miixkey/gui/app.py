"""MiixKey main window and system tray (PySide6, follows the KDE/Breeze theme)."""

from __future__ import annotations

import html
import os
import subprocess
import sys
import time
from html import escape as html_escape
from pathlib import Path

from PySide6.QtCore import QUrl, Qt, QTimer
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QToolButton,
    QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QSpinBox, QSystemTrayIcon, QTableWidget, QTableWidgetItem,
    QTextBrowser, QVBoxLayout, QWidget,
)

from ..secrets import PasswordStore
from .. import __version__, backup, config, firmware, limits, sync, timesync
from .lazy import lazy, release_memory
from ..i18n import _

deploy = lazy("miixkey.deploy")
vault = lazy("miixkey.vault")
from ..settings import Settings, config_dir
from . import desktop, tasks
from .chameleon_tab import ChameleonTab
from .vault_tabs import EntriesTab, PwCheckTab, VaultSession
from .device_tabs import FullBackupTab, InventoryTab, SelfTestTab
from .ducky_tab import DuckyTab
from .nav import SideNav
from .ssh_tab import SshTab
from .integration_tab import IntegrationTab
from .extra_tabs import ModesTab, WalletTab, card_actions
from .check_tabs import KeyboardTestTab, TwoFaTab
from .setup_tab import SetupTab, open_page
from .wallpaper_tab import WallpaperTab
from .monitor import DeviceMonitor, Snapshot
from .style import QSS, card, chip_style, dot, link_button, primary

APP_ID = "miixkey-gui"
from .style import FlowLayout
ICON_PATH = Path(__file__).with_name("icon.svg")


def app_icon() -> QIcon:
    icon = QIcon.fromTheme("miixkey")
    return icon if not icon.isNull() else QIcon(str(ICON_PATH))


def normalize_tz(text: str) -> str:
    """'0100', '+0100', '+01:00', '1', '+1', '-0930' → '+0100' / '-0930' ('' stays '')."""
    import re
    s = text.strip().replace(":", "").replace("UTC", "").replace("GMT", "").strip()
    if not s:
        return ""
    m = re.fullmatch(r"([+-]?)(\d{1,4})", s)
    if not m:
        raise ValueError(text)
    sign, digits = m.group(1) or "+", m.group(2)
    hhmm = digits.zfill(2) + "00" if len(digits) <= 2 else digits.zfill(4)
    hours, minutes = int(hhmm[:2]), int(hhmm[2:])
    if hours > 14 or minutes not in (0, 30, 45):
        raise ValueError(text)
    return f"{sign}{hhmm}"


def local_offset() -> str:
    return time.strftime("%z")


def ask_password(parent, title: str, text: str = _("KDBX master password:")) -> str | None:
    pw, ok = QInputDialog.getText(parent, title, text, QLineEdit.EchoMode.Password)
    return pw if ok and pw else None


def human_size(n: int) -> str:
    return f"{n / 1024:.1f} KiB" if n < 1 << 20 else f"{n / (1 << 20):.1f} MiB"


class MainWindow(QMainWindow):
    def __init__(self, tray_only: bool = False):
        super().__init__()
        self.settings = Settings.load()
        self.pw = PasswordStore(self.settings.password_memory, self.settings.password_idle_minutes * 60)
        self.releases: list[firmware.Release] = []
        self.fw_file: Path | None = None
        self._dst_warned_for = ""
        self._ejected: set[str] = set()   # partitions the user ejected: no auto-mount until unplug
        self._declined: set[str] = set()  # serials the user did not confirm as own device (this session)
        self._quitting = False

        self.setWindowTitle("MiixKey")
        self.setWindowIcon(app_icon())
        self.resize(1120, 820)
        self.setMinimumSize(860, 600)           # below this, pages with a preview become unusable

        self.tabs = SideNav(app_icon=app_icon())
        self.setCentralWidget(self.tabs)
        nav = self.tabs
        nav.addGroup(_("Device"))
        self.overview = self._build_device_tab()
        nav.addTab(self.overview, _("Overview"), "computer", _("Everything important about your MiixKey at a glance."), title=_("My MiixKey"))
        self.setup_tab = SetupTab(self)
        nav.addTab(self.setup_tab, _("Setup"), "tools-wizard", _("Step by step to a fully set-up device – also after a reset."))
        self.selftest_tab = SelfTestTab(self)
        nav.addTab(self.selftest_tab, _("Self-test"), "checkmark", _("Checks all functions and shows what needs to be done."))
        nav.addGroup(_("Passwords"))
        self.session = VaultSession(self)
        self.entries_tab = EntriesTab(self, self.session)
        nav.addTab(self.entries_tab, _("Entries"), "document-edit", _("View, edit and import passwords on the device or in KeePassXC."), title=_("Passwords"))
        nav.addTab(self._build_db_tab(), _("Check database"), "document-encrypted", _("Checks whether a password file works on the MiixKey and uploads it."))
        self.sync_tab = self._build_sync_tab()
        nav.addTab(self.sync_tab, _("KeePassXC sync"), "folder-sync", _("Keeps your KeePassXC file and the MiixKey in sync."), title=_("Sync with KeePassXC"))
        nav.addTab(self._build_totp_tab(), _("TOTP codes"), "chronometer", _("Current codes for two-factor sign-in – double-click copies."), title=_("One-time codes (TOTP)"))
        self.modes_tab = ModesTab(self)
        nav.addTab(self.modes_tab, _("Emergency & duress"), "emblem-important", _("Access for trusted people in an emergency and protection if you are forced to unlock."), title=_("Emergency and duress mode"))
        self.pwcheck_tab = PwCheckTab(self, self.session)
        nav.addTab(self.pwcheck_tab, _("Password check"), "security-medium", _("Finds weak, duplicate and already leaked passwords."))
        self.twofa_tab = TwoFaTab(self, self.session)
        nav.addTab(self.twofa_tab, _("2FA recommendations"), "security-high", _("Where you can protect your accounts even better with the MiixKey."))
        nav.addGroup(_("Security key"))
        self.fido_page = self._build_fido_tab()
        nav.addTab(self.fido_page, "Passkeys (FIDO2)", "security-high", _("View passkeys on the MiixKey and manage the FIDO PIN."), title="Passkeys")
        self.inventory_tab = InventoryTab(self)
        nav.addTab(self.inventory_tab, _("Card inventory"), "view-list-details", _("Which of the MiixKey's five cards contains what."))
        self.card_page = self._build_card_tab()
        nav.addTab(self.card_page, "OpenPGP & PIV", "auth-sim", _("Keys for e-mail encryption, signatures and smart card login."))
        self.ssh_tab = SshTab(self)
        nav.addTab(self.ssh_tab, "SSH", "network-connect", _("Access servers, GitLab and GitHub securely with the MiixKey."), title=_("SSH access"))
        self.wallet_tab = WalletTab(self)
        nav.addTab(self.wallet_tab, "Wallet (Jade)", "wallet-open", _("Use the built-in Jade wallet with suitable programs."), title="Bitcoin-Wallet")
        self.chameleon_tab = ChameleonTab(self)
        nav.addTab(self.chameleon_tab, "Chameleon (NFC/RFID)", "network-wireless", _("View NFC and RFID cards and open the Chameleon client."), title="Chameleon")
        nav.addGroup(_("Content"))
        self.ducky_tab = DuckyTab(self)
        nav.addTab(self.ducky_tab, _("Scripts"), "text-x-script", _("Sequences the MiixKey types as a keyboard at the push of a button."), title=_("Keyboard scripts"))
        self.wallpaper_tab = WallpaperTab(self)
        nav.addTab(self.wallpaper_tab, _("Wallpaper"), "preferences-desktop-wallpaper", _("Your own image for the MiixKey's display – also with a found-it contact."), title=_("Wallpaper"))
        nav.addGroup(_("System"))
        self.integration_tab = IntegrationTab(self)
        nav.addTab(self.integration_tab, _("Linux integration"), "preferences-system", _("sudo by touch, screen lock when unplugging and signed Git commits."))
        self.kbd_tab = KeyboardTestTab(self)
        nav.addTab(self.kbd_tab, _("Keyboard test"), "input-keyboard", _("Checks whether the MiixKey types all characters correctly on this computer."))
        nav.addGroup(_("Maintenance"))
        self.backup_page = self._build_backup_tab()
        nav.addTab(self.backup_page, _("Backups"), "backup", _("Automatic backups of your password file – restore with one click."))
        self.fullbackup_tab = FullBackupTab(self)
        nav.addTab(self.fullbackup_tab, _("Backup & migration"), "document-save-all", _("Back up everything encrypted, move to a new device, print the emergency sheet."))
        self.firmware_page = self._build_fw_tab()
        nav.addTab(self.firmware_page, "Firmware", "system-software-update", _("Find new firmware, verify it and put it on the device."))
        nav.addTab(self._build_settings_tab(), _("Settings"), "configure", _("Automatic tasks, password memory and autostart."))
        self.tabs.footer.setText(f"Version {__version__}")
        self.tabs.footer.setToolTip(_("Program version {version} (unofficial Linux tool)").format(version=__version__))

        self._build_tray()

        self.monitor = DeviceMonitor(parent=self)
        self.monitor.changed.connect(self.refresh)
        self.monitor.connected.connect(lambda d: self.notify(
            _("MiixKey connected"), self.settings.device_names.get(d.serial) or _("Serial number {d_serial}").format(d_serial=d.serial)))
        self.monitor.connected.connect(lambda d: QTimer.singleShot(1500, self.load_fido_info))
        self.monitor.storage_mounted.connect(self.on_storage_mounted)
        self.monitor.storage_unmounted_available.connect(self.on_storage_available)
        self.monitor.link_ready.connect(self.on_link_ready)
        self.monitor.chameleon_connected.connect(self.on_chameleon)
        self.monitor.disconnected.connect(self.on_disconnected)
        self._lock_timer = QTimer(self)
        self._lock_timer.setSingleShot(True)
        self._lock_timer.timeout.connect(self._maybe_lock)
        self.monitor.poll()
        self.refresh(self.monitor.snapshot)

        self.releases = firmware.load_cache()
        self._show_fw()
        self._mark_primary_actions()

        self._pw_purge = QTimer(self)
        self._pw_purge.timeout.connect(self.pw.purge_expired)
        self._pw_purge.start(30 * 1000)

        self._trim = QTimer(self)
        self._trim.timeout.connect(release_memory)
        self._trim.start(3600 * 1000)

        self._hourly = QTimer(self)
        self._hourly.timeout.connect(self.periodic_checks)
        self._hourly.start(3600 * 1000)
        QTimer.singleShot(3000, self.periodic_checks)

        if not tray_only or not self.has_tray:
            self.show()
        if not self.has_tray:
            self.statusBar().showMessage(_("No system tray found – MiixKey runs only while its window is open. On GNOME enable the “AppIndicator and KStatusNotifierItem Support” extension to keep it in the background."), 30000)

    # ------------------------------------------------------------------ helpers
    @property
    def snap(self) -> Snapshot:
        return self.monitor.snapshot

    def notify(self, title: str, text: str, critical: bool = False) -> None:
        icon = QSystemTrayIcon.MessageIcon.Warning if critical else QSystemTrayIcon.MessageIcon.Information
        if self.has_tray:
            self.tray.showMessage(title, text, icon, 8000)
        elif not self.isActiveWindow():
            desktop.notify(title, text, critical)      # e.g. GNOME without tray extension
        self.statusBar().showMessage(f"{title}: {text}", 10000)

    def error(self, title: str, text: str) -> None:
        QMessageBox.warning(self, title, text)

    def need_storage(self):
        s = self.snap.storage
        if not s:
            self.error(_("No drive"), _("The MiixKey drive is not mounted.\nEnable USB mode on the device."))
        return s

    def run_with_password(self, path: Path, title: str, work, done, fail_title: str | None = None,
                          busy_text: str = _("Decrypting…")) -> None:
        """Get the master password (remembered or asked), run work(pw) in the background.

        A remembered password that turns out wrong is forgotten and the user is asked again.
        """
        pw = self.pw.get(path)
        remembered = pw is not None
        if pw is None:
            pw = ask_password(self, title, _("Master password of {path_path_name}:").format(path_path_name=Path(path).name))
            if not pw:
                return

        def ok(res):
            self.idle()
            self.pw.put(path, pw)
            done(res, pw)

        def fail(msg):
            self.idle()
            if msg == _("Wrong password"):
                self.pw.forget(path)
                if remembered:
                    self.statusBar().showMessage(_("Remembered password is not valid (any more)"), 8000)
                    self.run_with_password(path, title, work, done, fail_title, busy_text)
                    return
            self.error(fail_title or title, msg)

        self.busy(busy_text)
        tasks.run(lambda: work(pw), ok, fail)

    def busy(self, text: str) -> None:
        self.statusBar().showMessage(text)
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)

    def idle(self, text: str = "") -> None:
        QApplication.restoreOverrideCursor()
        if text:
            self.statusBar().showMessage(text, 10000)
        else:
            self.statusBar().clearMessage()

    # --------------------------------------------------------------- device tab
    def _build_device_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        # --------------------------------------------------------------- hero card
        hero = QFrame()
        hero.setObjectName("hero")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(20, 18, 20, 18)
        hl.setSpacing(18)
        self.hero_icon = QLabel()
        self.hero_icon.setPixmap(app_icon().pixmap(72, 72))
        hl.addWidget(self.hero_icon, 0, Qt.AlignmentFlag.AlignTop)
        mid = QVBoxLayout()
        mid.setSpacing(6)
        self.ed_devname = QLineEdit()
        self.ed_devname.setObjectName("heroName")
        self.ed_devname.setPlaceholderText(_("MiixKey – give it a name"))
        self.ed_devname.setToolTip(_("Click to give the device a name"))
        self.ed_devname.editingFinished.connect(self.save_devname)
        mid.addWidget(self.ed_devname)
        chips = FlowLayout()
        self.lbl_state = QLabel()
        self.lbl_state.setObjectName("chip")
        chips.addWidget(self.lbl_state)
        self.lbl_mode = QLabel()
        self.lbl_mode.setObjectName("muted")
        chips.addWidget(self.lbl_mode)
        chips.addStretch()
        mid.addLayout(chips)
        actions = FlowLayout()
        actions.setSpacing(8)
        self.btn_time = QPushButton(QIcon.fromTheme("chronometer"), _("Set time"))
        self.btn_time.clicked.connect(lambda: self.send_time(None, manual=True))
        self.btn_mount = primary(QPushButton(QIcon.fromTheme("drive-removable-media"), _("Open drive")))
        self.btn_mount.setToolTip(_("Mount the MiixKey's drive (USB mode must be active on the device)"))
        self.btn_mount.clicked.connect(self.mount_storage)
        self.btn_eject = primary(QPushButton(QIcon.fromTheme("media-eject"), _("Eject safely")))
        self.btn_eject.clicked.connect(self.eject_storage)
        self.btn_files = QPushButton(QIcon.fromTheme("system-file-manager"), _("Show files"))
        self.btn_files.clicked.connect(lambda: self.snap.storage and QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.snap.storage.root))))
        for b in (self.btn_eject, self.btn_mount, self.btn_time, self.btn_files):
            actions.addWidget(b)
        actions.addStretch()
        mid.addLayout(actions)
        hl.addLayout(mid, 1)
        lay.addWidget(hero)

        # -------------------------------------------------------- setup progress
        self.setup_banner = QFrame()
        self.setup_banner.setObjectName("card")
        sb = QHBoxLayout(self.setup_banner)
        sb.setContentsMargins(14, 10, 14, 10)
        ic = QLabel()
        ic.setPixmap(QIcon.fromTheme("tools-wizard").pixmap(24, 24))
        sb.addWidget(ic)
        self.lbl_setup = QLabel()
        sb.addWidget(self.lbl_setup, 1)
        go = primary(QPushButton(_("Continue setup")))
        go.clicked.connect(lambda: open_page(self, "setup_tab"))
        sb.addWidget(go)
        lay.addWidget(self.setup_banner)

        # ------------------------------------------------------------ health tiles
        head = QLabel(_("Status"))
        head.setObjectName("tileTitle")
        lay.addWidget(head)
        tiles = QWidget()
        self.health_grid = QGridLayout(tiles)
        self.health_grid.setContentsMargins(0, 0, 0, 0)
        self.health_grid.setSpacing(10)
        for c in range(3):
            self.health_grid.setColumnStretch(c, 1)
        self._health_rows: dict[str, tuple] = {}
        lay.addWidget(tiles)

        # ---------------------------------------------------------------- timezone
        tz, tzl = card(QVBoxLayout)
        t = QLabel(_("Time zone on the device"))
        t.setObjectName("tileTitle")
        tzl.addWidget(t)
        r = QHBoxLayout()
        r.addWidget(QLabel(_("Set on the device:")))
        self.ed_tz = QLineEdit(self.settings.device_timezone)
        self.ed_tz.setPlaceholderText("+0100")
        self.ed_tz.setMaximumWidth(90)
        r.addWidget(self.ed_tz)
        btn = QPushButton(_("Apply"))
        btn.clicked.connect(self.save_tz)
        r.addWidget(btn)
        r.addStretch()
        tzl.addLayout(r)
        self.lbl_tz = QLabel()
        self.lbl_tz.setWordWrap(True)
        self.lbl_tz.setObjectName("muted")
        tzl.addWidget(self.lbl_tz)
        lay.addWidget(tz)

        # ---------------------------------------------------------- tech details
        self.btn_details = QToolButton()
        self.btn_details.setObjectName("detailsToggle")
        self.btn_details.setText(_("Technical details"))
        self.btn_details.setCheckable(True)
        self.btn_details.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_details.setArrowType(Qt.ArrowType.RightArrow)
        lay.addWidget(self.btn_details)
        details, form = card(QFormLayout)
        self.lbl_serial = QLabel()
        self.lbl_net = QLabel()
        self.lbl_drive = QLabel()
        for lab in (self.lbl_serial, self.lbl_net, self.lbl_drive):
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow(_("Serial number / USB ID:"), self.lbl_serial)
        form.addRow(_("USB network:"), self.lbl_net)
        form.addRow(_("Drive:"), self.lbl_drive)
        details.setVisible(False)
        self.btn_details.toggled.connect(lambda on: (details.setVisible(on), self.btn_details.setArrowType(
            Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)))
        lay.addWidget(details)
        lay.addStretch()
        return w

    def _mark_primary_actions(self) -> None:
        """Highlight the one main action of each page in the accent colour."""
        targets = [
            getattr(self, "btn_merge", None), getattr(self, "btn_check", None), getattr(self, "btn_backup", None),
            getattr(self, "btn_pk_list", None), getattr(self, "btn_fw_dl", None),
            getattr(self.selftest_tab, "b_run", None) if hasattr(self.selftest_tab, "b_run") else None,
            getattr(self.fullbackup_tab, "b_create", None), getattr(self.wallpaper_tab, "btn_deploy", None),
            getattr(self.pwcheck_tab, "b_run", None), getattr(self.twofa_tab, "b_run", None),
            getattr(self.kbd_tab, "b_script", None), getattr(self.ducky_tab, "b_save", None),
            getattr(self, "btn_totp_dev", None), getattr(self, "btn_card_read", None),
        ]
        for b in targets:
            if b is not None:
                primary(b)

    def save_devname(self) -> None:
        d = self.snap.device
        if not d:
            return
        name = self.ed_devname.text().strip()
        if name:
            self.settings.device_names[d.serial] = name
        else:
            self.settings.device_names.pop(d.serial, None)
        self.settings.save()
        self.inventory_tab.refresh()

    def save_tz(self) -> None:
        try:
            val = normalize_tz(self.ed_tz.text())
        except ValueError:
            self.error(_("Time zone"), _("Please enter it as on the device, e.g. 0100, +0100 or -0930"))
            return
        self.ed_tz.setText(val)
        self.settings.device_timezone = val
        self.settings.save()
        self._dst_warned_for = ""
        self.refresh(self.snap)

    def refresh(self, snap: Snapshot) -> None:
        d = snap.device
        s = snap.storage
        if d:
            level, state = ("green", _("Connected")) if d.recognized else ("yellow", _("Unknown device"))
        elif snap.chameleon_ports:
            level, state = "yellow", _("Chameleon mode")
        else:
            level, state = "grey", _("Not connected")
        self.lbl_state.setText(state)
        self.lbl_state.setStyleSheet(chip_style(level))
        name = self.settings.device_names.get(d.serial, "MiixKey") if d else "MiixKey"
        self.tabs.set_status(f"{name} · {state.lower() if not d else snap.mode}", level)
        self.lbl_serial.setText(f"{d.serial}  ({d.usb_id})" if d else "–")
        if d and not self.ed_devname.hasFocus():
            self.ed_devname.setText(self.settings.device_names.get(d.serial, ""))
        self.ed_devname.setEnabled(bool(d))
        self.lbl_mode.setText({_("not connected"): _("Please plug in and unlock the MiixKey.")}.get(
            snap.mode, snap.mode))
        self.lbl_net.setText(", ".join(f"{i}: {ip or _('no address')}" for i, ip in snap.net.items()) or "–")
        if s:
            dbs = ", ".join(p.name for p in s.databases) or _("no database")
            self.lbl_drive.setText(f"{s.root}  ({dbs})")
        elif snap.unmounted:
            self.lbl_drive.setText(_("{join_snap_unmounted} (not mounted)").format(join_snap_unmounted=', '.join(snap.unmounted)))
        else:
            self.lbl_drive.setText("–")
        self.btn_time.setVisible(bool(snap.net))
        self.btn_mount.setVisible(bool(snap.unmounted))
        self.btn_eject.setVisible(bool(s))
        self.btn_files.setVisible(bool(s))

        cur = local_offset()
        dev_tz = self.settings.device_timezone
        if not dev_tz:
            self.lbl_tz.setText(_("On the device set Settings → System → Timezone to <b>{cur}</b> (factory default +0800) and enter it here – otherwise the clock is wrong.").format(cur=cur))
        elif dev_tz != cur:
            self.lbl_tz.setText(_("⚠ The computer is now on <b>{cur}</b>, the device is set to {dev_tz} (daylight saving time?). Change it on the device and adjust it here.").format(cur=cur, dev_tz=dev_tz))
        else:
            self.lbl_tz.setText(_("Matches the computer ({cur}). The time is set automatically when plugging in.").format(cur=cur))

        # one failing section (e.g. an unreadable file on a damaged drive) must not freeze the rest
        for step in (lambda: self._refresh_health(snap), self._refresh_db_tab, self._refresh_sync,
                     self._refresh_backups, self._refresh_fw_buttons, self._refresh_tray):
            try:
                step()
            except Exception:                     # noqa: BLE001 – log and continue
                import traceback
                traceback.print_exc()
        self.ducky_tab.refresh()
        self.wallpaper_tab.refresh()
        self.chameleon_tab.set_connected(bool(snap.chameleon_ports))
        self.modes_tab.refresh()
        self.wallet_tab.refresh()
        self.kbd_tab.refresh()

    def _refresh_health(self, snap) -> None:
        from .. import health
        try:
            # the device itself is shown by the hero card above – no duplicate tile
            items = [x for x in health.lights(snap, self.settings) if x.key != "device"]
        except Exception as exc:          # never break the overview
            items = [health.Light("err", _("Status"), health.GREY, _("cannot be determined: {exc}").format(exc=exc))]
        self._health_pages = getattr(self, "_health_pages", {})
        for light in items:
            row = self._health_rows.get(light.key)
            if row is None:
                tile = QFrame()
                tile.setObjectName("tile")
                tl = QVBoxLayout(tile)
                tl.setContentsMargins(12, 10, 12, 10)
                tl.setSpacing(4)
                top = QHBoxLayout()
                dot_lbl, title = QLabel(), QLabel()
                title.setObjectName("tileTitle")
                top.addWidget(dot_lbl)
                top.addWidget(title, 1)
                tl.addLayout(top)
                text = QLabel()
                text.setObjectName("tileText")
                text.setWordWrap(True)
                text.setTextFormat(Qt.TextFormat.PlainText)     # may contain < > from the keyboard test
                tl.addWidget(text)
                btn = link_button(_("Fix →"))
                btn.clicked.connect(lambda _x=False, k=light.key: open_page(self, self._health_pages.get(k, "")))
                tl.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
                tl.addStretch()
                n = len(self._health_rows)
                self.health_grid.addWidget(tile, n // 3, n % 3)
                row = self._health_rows[light.key] = (tile, dot_lbl, title, text, btn)
            tile, dot_lbl, title, text, btn = row
            dot_lbl.setText(dot(light.level, 13))
            title.setText(light.label)
            text.setText(light.text)
            self._health_pages[light.key] = light.page
            btn.setVisible(bool(light.page) and light.page != "overview" and light.level != health.GREEN)
            tile.setVisible(True)
        current = {light.key for light in items}
        for key, widgets in self._health_rows.items():
            if key not in current:
                widgets[0].setVisible(False)
        steps = health.setup_steps(snap, self.settings)
        required = [st for st in steps if not st.optional]
        done = sum(1 for st in required if health.step_done(st, self.settings))
        self.setup_banner.setVisible(done < len(required))
        self.lbl_setup.setText(_("<b>Setup:</b> {done} of {len_required} steps done").format(done=done, len_required=len(required)))
        if hasattr(self, "setup_tab"):
            self.setup_tab.refresh()

    def send_time(self, iface: str | None, manual: bool = False) -> None:
        def done(res):
            i, ip, ts = res
            msg = _("Time sent ({time_strftime_h_m_s_time})").format(time_strftime_h_m_s_time=time.strftime('%H:%M:%S', time.localtime(ts)))
            self.statusBar().showMessage(msg, 10000)
            if manual:
                self.notify("MiixKey", msg)

        tasks.run(lambda: timesync.send(iface, wait=30), done,
                  lambda m: self.notify(_("Time sync failed"), m, critical=True))

    def on_disconnected(self) -> None:
        self._ejected.clear()
        if self.settings.lock_on_unplug:
            self._lock_timer.start(self.settings.lock_delay * 1000)

    def _maybe_lock(self) -> None:
        self.monitor.poll()
        if self.snap.devices or self.snap.chameleon_ports:
            return                      # it was only a mode switch (USB mode / Chameleon)
        from .. import integration
        self.lock_all()
        integration.lock_screen()

    def on_chameleon(self, port: str) -> None:
        self.notify(_("Chameleon connected"), _("USB is switched to the NRF chip – reading slots."))
        QTimer.singleShot(1500, self.chameleon_tab.read)

    def on_link_ready(self, iface: str, ip: str) -> None:
        if self.settings.auto_timesync:
            QTimer.singleShot(2000, lambda: self.send_time(iface))

    def mount_storage(self, part: str | None = None) -> None:
        targets = [part] if part else self.snap.unmounted
        for p in targets:
            r = subprocess.run(["udisksctl", "mount", "-b", p, "--no-user-interaction"],
                               capture_output=True, text=True)
            if r.returncode != 0 and part is None:
                self.error(_("Mount failed"), r.stderr.strip())
        QTimer.singleShot(300, self.monitor.poll)

    def eject_storage(self) -> None:
        s = self.snap.storage
        if not s:
            return
        os.sync()
        self._ejected.add(s.source)
        r = subprocess.run(["udisksctl", "unmount", "-b", s.source, "--no-user-interaction"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            self.error(_("Eject failed"), r.stderr.strip() or r.stdout.strip())
        else:
            self.notify("MiixKey", _("Drive ejected – USB mode can be left on the device."))
        QTimer.singleShot(300, self.monitor.poll)

    def on_storage_available(self, part: str) -> None:
        if part in self._ejected:
            return
        if self.settings.auto_mount:
            self.mount_storage(part)

    def confirm_device(self, s) -> bool:
        """Trust-on-first-use: the user confirms a new serial before it ever gets the master password."""
        if not s.serial or self.settings.is_trusted(s.serial):
            return bool(s.serial)
        if s.serial in self._declined:
            return False
        r = QMessageBox.question(
            self, _("New MiixKey"),
            _("A MiixKey with the serial number <b>{html_escape_s_serial}</b> was connected.<br><br>Is this <b>your own device</b>? The number is shown on the device under <i>Settings → About</i>.<br><br>Only a confirmed device receives your database password when saving. A foreign or counterfeit device could otherwise read it.").format(html_escape_s_serial=html.escape(s.serial)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if r == QMessageBox.StandardButton.Yes:
            self.settings.trust(s.serial)
            return True
        self._declined.add(s.serial)
        return False

    def on_storage_mounted(self, s) -> None:
        trusted = self.confirm_device(s)
        if s.read_only:
            self.notify(_("MiixKey drive is read-only"),
                        _("Linux mounted the drive read-only because of file system errors. Fix it under “Backups” → “Repair drive…”."), critical=True)
        QTimer.singleShot(4000, lambda: self.backup_reminder(force=False))
        if self.settings.auto_backup and s.databases and trusted:   # never collect data of a foreign device
            try:
                made = backup.backup_storage(s, s.serial, self.settings.backup_keep)
                if made:
                    self.notify(_("Database backup created"), ", ".join(b.original_name for b in made))
            except OSError as exc:
                self.notify(_("Backup failed"), str(exc), critical=True)
        try:
            from .. import importers
            pending = len(importers.read_temp_csv(s.temp_csv))
        except (OSError, ValueError):
            pending = 0
        if pending:
            self.notify(_("{pending} new entries on the device").format(pending=pending),
                        _("Fetch them into the database under “Entries” → “Take over from device” (temp.csv is plain text)."))
        st = sync.compare(self.settings.kdbx_source, s, self.settings.sync_state.get(s.serial or "unbekannt"))
        if st.state is sync.SyncState.SOURCE_NEWER:
            self.notify(_("KeePassXC database is newer"),
                        _("Transfer it to the device in the “KeePassXC” tab."))
        elif st.state is sync.SyncState.DEVICE_NEWER:
            self.notify(_("Device database differs"), _("Check under “KeePassXC sync”."))
        elif st.state is sync.SyncState.BOTH_CHANGED:
            self.notify(_("Both sides changed"), _("Merge them under “KeePassXC sync”."))
        self._refresh_backups()

    # ------------------------------------------------------------------ DB tab
    def _build_db_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.lbl_db = QLabel()
        lay.addWidget(self.lbl_db)
        row = FlowLayout()
        self.btn_check = QPushButton(QIcon.fromTheme("dialog-ok-apply"), _("Check device database…"))
        self.btn_check.clicked.connect(lambda: self.check_db(None))
        btn_check_file = QPushButton(QIcon.fromTheme("document-open"), _("Check file…"))
        btn_check_file.clicked.connect(self.check_file)
        self.btn_deploy = QPushButton(QIcon.fromTheme("document-send"), _("Database to device…"))
        self.btn_deploy.clicked.connect(self.deploy_file)
        self.btn_create = QPushButton(QIcon.fromTheme("document-new"), _("New database on device…"))
        self.btn_create.clicked.connect(self.create_on_device)
        for b in (self.btn_check, btn_check_file, self.btn_deploy, self.btn_create):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        self.db_out = QPlainTextEdit()
        self.db_out.setReadOnly(True)
        lay.addWidget(self.db_out)
        hint = QLabel(_("You edit entries in KeePassXC. Files from KeePassXC work unchanged on the device as long as KDBX 4, ChaCha20 (or AES), AES-KDF ≤ 100 000 rounds and “Compression” off are set."))
        hint.setWordWrap(True)
        lay.addWidget(hint)
        return w

    def _refresh_db_tab(self) -> None:
        s = self.snap.storage
        if not s:
            self.lbl_db.setText(_("Drive not mounted (enable USB mode on the device)."))
        else:
            dbs = ", ".join(f"{p.name} ({human_size(p.stat().st_size)})" for p in s.databases) or _("none")
            pending = ""
            try:
                if s.config_present and config.has_pending_password(config.read_config(s.config_path)):
                    pending = _("  ·  ⏳ import password stored (the device has not imported yet)")
            except (OSError, config.ConfigError):
                pass
            self.lbl_db.setText(_("Device: {dbs}{pending}").format(dbs=dbs, pending=pending))
        self.btn_check.setEnabled(bool(s and s.single_database))
        self.btn_deploy.setEnabled(bool(s))
        self.btn_create.setEnabled(bool(s and not s.databases))
        self.btn_totp_dev.setEnabled(bool(s and s.single_database))

    def _show_report(self, path: Path, rep: vault.Report, overlong) -> None:
        lines = [_("File:    {path}").format(path=path), _("Profile: {rep_profile_value}").format(rep_profile_value=rep.profile.value),
                 f"Format:  KDBX {rep.version[0]}.{rep.version[1]}, {rep.cipher}, "
                 + _("compression {state}").format(state=_("on") if rep.compression else _("off"))
                 + f", {rep.kdf} {rep.kdf_rounds or ''}",
                 _("Content: {rep_entries} entries, {rep_groups} folders, {human_size_rep_file_byte}").format(rep_entries=rep.entries, rep_groups=rep.groups, human_size_rep_file_byte=human_size(rep.file_bytes)), ""]
        lines += [_("WARNING: {x}").format(x=x) for x in rep.warnings]
        lines += [f"PROBLEM: {x}" for x in rep.blockers]
        lines.append(_("✅ compatible with the device") if rep.compatible else f"❌ {len(rep.blockers)} Problem(e)")
        self.db_out.setPlainText("\n".join(lines))

    def check_db(self, path: Path | None) -> None:
        s = self.snap.storage
        path = path or (s.single_database if s else None)
        if not path:
            return
        on_device = bool(s and path.parent == s.root)

        def work(pw):
            kp = vault.open_vault(path, pw)
            return kp, vault.report(kp), vault.overlong_titles(kp)

        def done(res, pw):
            kp, rep, overlong = res
            self._show_report(path, rep, overlong)
            if overlong and len(overlong) == len(rep.blockers):
                if QMessageBox.question(self, _("Shorten titles"),
                                        _("{len_overlong} titles are longer than {limits_max_title_bytes} bytes. Shorten them automatically (a backup is made)?").format(len_overlong=len(overlong), limits_max_title_bytes=limits.MAX_TITLE_BYTES)) == QMessageBox.StandardButton.Yes:
                    self.repair_titles(kp, path, pw, on_device)

        self.run_with_password(path, _("Check database"), work, done, _("Check failed"))

    def repair_titles(self, kp, path: Path, pw: str, on_device: bool) -> None:
        s = self.snap.storage

        def work():
            if on_device and s:
                backup.backup_file(path, s.serial, self.settings.backup_keep)
            else:
                path.with_name(path.name + time.strftime(".%Y%m%d-%H%M%S.bak")).write_bytes(path.read_bytes())
            n = vault.repair_titles(kp)
            kp.save()
            if on_device and s:
                config.set_password(s.root, pw)
            return n

        tasks.run(work, lambda n: (self.notify(_("Titles shortened"), _("{n} entries").format(n=n)), self.check_db(path)),
                  lambda m: self.error(_("Shortening failed"), m))

    def check_file(self) -> None:
        f, _x = QFileDialog.getOpenFileName(self, _("Check KDBX file"), str(Path.home()), "KeePass (*.kdbx)")
        if f:
            self.check_db(Path(f))

    def deploy_file(self, path: Path | None = None) -> None:
        s = self.need_storage()
        if not s:
            return
        if not path:
            f, _x = QFileDialog.getOpenFileName(self, _("Database to device"), str(Path.home()), "KeePass (*.kdbx)")
            if not f:
                return
            path = Path(f)
        if s.databases and QMessageBox.question(
                self, _("Replace?"), _("There is {join_p_name_for_p_in_s_d} on the device.\nReplace it? (The old file is backed up first.)").format(join_p_name_for_p_in_s_d=', '.join(p.name for p in s.databases))) != QMessageBox.StandardButton.Yes:
            return
        reset = False
        try:
            reset = s.config_present and not config.is_valid_layout(config.read_config(s.config_path))
        except (OSError, config.ConfigError):
            reset = True

        def work(pw):
            return deploy.deploy(s, path, pw, replace=True, reset_config=reset or not s.config_present,
                                 serial=s.serial, keep=self.settings.backup_keep)

        def done(target, _pw):
            os.sync()
            src = self.settings.kdbx_source and Path(self.settings.kdbx_source).expanduser()
            if src and src.exists() and src.resolve() == path.resolve():
                sync.record(self.settings, s.serial, src, target)
            msg = _("{target_name} – eject the drive, then the device imports the database.").format(target_name=target.name)
            try:
                if vault.read_header(path).version != (4, 0):
                    msg += " " + _("Transferred as a compatible KDBX 4.0 copy – your file stays unchanged.")
            except (OSError, ValueError):
                pass
            self.notify(_("Database transferred"), msg)
            self.monitor.poll()

        self.run_with_password(path, _("Database to device"), work, done, _("Transfer failed"),
                               _("Transferring…"))

    def create_on_device(self) -> None:
        s = self.need_storage()
        if not s:
            return
        name, ok = QInputDialog.getText(self, _("New database"), _("File name:"), text="MiixKey.kdbx")
        if not ok or not name:
            return
        if not name.lower().endswith(".kdbx"):
            name += ".kdbx"
        pw = ask_password(self, _("New database"), _("New master password:"))
        if not pw or ask_password(self, _("New database"), _("Repeat:")) != pw:
            if pw:
                self.error(_("New database"), _("Passwords do not match"))
            return

        def work():
            vault.create(s.root / name, pw)
            config.set_password(s.root, pw, reset_invalid=True)
            self.pw.put(s.root / name, pw)

        tasks.run(work, lambda _x: (self.notify(_("Database created"), name), self.monitor.poll()),
                  lambda m: self.error(_("Creating failed"), m))

    # ---------------------------------------------------------------- TOTP tab
    TOTP_AUTOLOCK_S = 300
    CLIPBOARD_CLEAR_S = 30

    def _build_totp_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        row = FlowLayout()
        self.btn_totp_dev = QPushButton(QIcon.fromTheme("drive-removable-media"), _("Open device database…"))
        self.btn_totp_dev.clicked.connect(lambda: self.open_totp(None))
        b2 = QPushButton(QIcon.fromTheme("document-open"), _("Open KeePassXC file…"))
        b2.clicked.connect(lambda: self.open_totp("pick"))
        self.btn_totp_lock = QPushButton(QIcon.fromTheme("object-locked"), _("Lock"))
        self.btn_totp_lock.clicked.connect(self.lock_totp)
        self.btn_totp_lock.setEnabled(False)
        for b in (self.btn_totp_dev, b2, self.btn_totp_lock):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        self.tbl_totp = QTableWidget(0, 4)
        self.tbl_totp.setHorizontalHeaderLabels([_("Code"), _("Time left"), _("Entry"), _("User")])
        self.tbl_totp.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl_totp.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_totp.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_totp.cellDoubleClicked.connect(self.copy_totp)
        f = self.tbl_totp.font()
        f.setFamily("monospace")
        self.tbl_totp.setFont(f)
        lay.addWidget(self.tbl_totp)
        self.lbl_totp = QLabel(_("Double-click copies the code; the clipboard is cleared after {self_clipboard_clear_s} s. It locks automatically after {self_totp_autolock_s_60} minutes.").format(self_clipboard_clear_s=self.CLIPBOARD_CLEAR_S, self_totp_autolock_s_60=self.TOTP_AUTOLOCK_S // 60))
        self.lbl_totp.setWordWrap(True)
        lay.addWidget(self.lbl_totp)
        self.totp_entries = []
        self._totp_timer = QTimer(self)
        self._totp_timer.timeout.connect(self._tick_totp)
        self._totp_lock_timer = QTimer(self)
        self._totp_lock_timer.setSingleShot(True)
        self._totp_lock_timer.timeout.connect(self.lock_totp)
        return w

    def open_totp(self, path) -> None:
        from .. import totp
        if path == "pick":
            path = self.pick_keepassxc_file()
            if path is None:
                return
        if path is None:
            s = self.need_storage()
            if not s or not s.single_database:
                return
            path = s.single_database
        def done(entries, _pw):
            self.totp_entries = entries
            self.tbl_totp.setRowCount(len(entries))
            for r, e in enumerate(entries):
                self.tbl_totp.setItem(r, 2, QTableWidgetItem(e.title + (f"  ({e.group})" if e.group else "")))
                self.tbl_totp.setItem(r, 3, QTableWidgetItem(e.username))
            self._tick_totp()
            self._totp_timer.start(1000)
            self._totp_lock_timer.start(self.TOTP_AUTOLOCK_S * 1000)
            self.btn_totp_lock.setEnabled(True)
            if not entries:
                self.statusBar().showMessage(_("No entries with TOTP found"), 8000)

        self.run_with_password(path, "TOTP", lambda pw: totp.entries_with_totp(vault.open_vault(path, pw)),
                               done)

    def _tick_totp(self) -> None:
        for r, e in enumerate(self.totp_entries):
            code = e.spec.code()
            shown = f"{code[:3]} {code[3:]}" if len(code) == 6 else code
            self.tbl_totp.setItem(r, 0, QTableWidgetItem(shown))
            rem = e.spec.remaining()
            item = QTableWidgetItem(f"{rem:>2} s")
            if rem <= 5:
                item.setForeground(Qt.GlobalColor.red)
            self.tbl_totp.setItem(r, 1, item)

    def copy_totp(self, row: int, _col: int = 0) -> None:
        if row >= len(self.totp_entries):
            return
        code = self.totp_entries[row].spec.code()
        cb = QApplication.clipboard()
        from PySide6.QtCore import QMimeData
        mime = QMimeData()
        mime.setText(code)
        # KDE Klipper (and other password-aware clipboard managers) do not keep secrets in their history
        mime.setData("x-kde-passwordManagerHint", b"secret")
        cb.setMimeData(mime)
        self._totp_lock_timer.start(self.TOTP_AUTOLOCK_S * 1000)
        self.statusBar().showMessage(_("Code for {self_totp_entries_row_ti} copied").format(self_totp_entries_row_ti=self.totp_entries[row].title), 5000)
        QTimer.singleShot(self.CLIPBOARD_CLEAR_S * 1000,
                          lambda: cb.text() == code and cb.clear())

    def lock_totp(self) -> None:
        self._totp_timer.stop()
        self._totp_lock_timer.stop()
        self.totp_entries = []
        self.tbl_totp.setRowCount(0)
        self.btn_totp_lock.setEnabled(False)

    # ---------------------------------------------------------------- sync tab
    def _build_sync_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        info = QLabel(_("Choose your KeePassXC database. When the MiixKey is mounted they are compared and you are told if one side is newer. Nothing is transferred without confirmation."))
        info.setWordWrap(True)
        lay.addWidget(info)
        row = QHBoxLayout()
        self.ed_src = QLineEdit(self.settings.kdbx_source)
        self.ed_src.setPlaceholderText(_("~/Documents/Passwords.kdbx"))
        self.ed_src.editingFinished.connect(self.save_source)
        browse = QPushButton(QIcon.fromTheme("document-open"), _("Choose…"))
        browse.clicked.connect(self.pick_source)
        row.addWidget(self.ed_src)
        row.addWidget(browse)
        lay.addLayout(row)
        self.lbl_sync = QLabel()
        self.lbl_sync.setWordWrap(True)
        lay.addWidget(self.lbl_sync)
        row = FlowLayout()
        self.btn_push = QPushButton(QIcon.fromTheme("go-up"), _("KeePassXC → device…"))
        self.btn_push.clicked.connect(lambda: self.deploy_file(Path(self.settings.kdbx_source).expanduser()))
        self.btn_pull = QPushButton(QIcon.fromTheme("go-down"), _("Device → KeePassXC…"))
        self.btn_pull.clicked.connect(self.pull_from_device)
        self.btn_merge = QPushButton(QIcon.fromTheme("merge"), _("Merge…"))
        self.btn_merge.setToolTip(_("Combine the changes of both sides – nothing gets lost"))
        self.btn_merge.clicked.connect(self.merge_sync)
        self.btn_kpxc = QPushButton(QIcon.fromTheme("keepassxc"), _("Open in KeePassXC"))
        self.btn_kpxc.clicked.connect(self.open_in_keepassxc)
        for b in (self.btn_push, self.btn_merge, self.btn_pull, self.btn_kpxc):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        lay.addStretch()
        return w

    def pick_source(self) -> None:
        f, _x = QFileDialog.getOpenFileName(self, _("KeePassXC database"), self._kdbx_start_dir(), "KeePass (*.kdbx)")
        if f:
            self.ed_src.setText(f)
            self.save_source()

    def _kdbx_start_dir(self) -> str:
        """Where the file dialog opens: the configured file (if it still exists), else its folder, else home."""
        src = Path(self.settings.kdbx_source).expanduser() if self.settings.kdbx_source else None
        if src and src.is_file():
            return str(src)
        if src and src.parent.is_dir():
            return str(src.parent)
        return str(Path.home())

    def pick_keepassxc_file(self, parent=None) -> Path | None:
        """Choose any KDBX file. Offers to make it the KeePassXC file used for the sync."""
        f, _x = QFileDialog.getOpenFileName(parent or self, _("Open KeePassXC file"), self._kdbx_start_dir(),
                                            "KeePass (*.kdbx)")
        if not f:
            return None
        chosen = Path(f)
        cur = Path(self.settings.kdbx_source).expanduser() if self.settings.kdbx_source else None
        if cur is None or not cur.exists():
            self.ed_src.setText(str(chosen))          # nothing usable configured yet: take it over
            self.save_source()
            self.statusBar().showMessage(_("{name} is now the KeePassXC file for the sync").format(name=chosen.name),
                                         8000)
        elif chosen.resolve() != cur.resolve() and QMessageBox.question(
                parent or self, _("KeePassXC file"),
                _("Use {new} from now on for the KeePassXC sync (instead of {old})?").format(
                    new=chosen.name, old=cur.name)) == QMessageBox.StandardButton.Yes:
            self.ed_src.setText(str(chosen))
            self.save_source()
        return chosen

    def save_source(self) -> None:
        self.settings.kdbx_source = self.ed_src.text().strip()
        self.settings.save()
        self._refresh_sync()

    def _refresh_sync(self) -> None:
        s = self.snap.storage
        src = self.settings.kdbx_source
        if not s:
            st = sync.compare(src, None) if not src else None
            self.lbl_sync.setText(st.state.value if st else _("Status: device drive not mounted."))
            self.btn_push.setEnabled(False)
            self.btn_pull.setEnabled(False)
            self.btn_merge.setEnabled(False)
        else:
            st = sync.compare(src, s, self.settings.sync_state.get(s.serial or "unbekannt"))
            icon = {"IN_SYNC": "✅", "SOURCE_NEWER": "⬆", "DEVICE_NEWER": "⬇", "BOTH_CHANGED": "🔀"}.get(
                st.state.name, "ℹ")
            self.lbl_sync.setText(f"Status: {icon} {st.state.value}")
            self.btn_push.setEnabled(bool(src) and st.state not in (sync.SyncState.IN_SYNC,
                                                                    sync.SyncState.SOURCE_MISSING))
            self.btn_pull.setEnabled(st.state in (sync.SyncState.DEVICE_NEWER, sync.SyncState.SOURCE_NEWER,
                                                  sync.SyncState.BOTH_CHANGED))
            self.btn_merge.setEnabled(st.state in (sync.SyncState.DEVICE_NEWER, sync.SyncState.SOURCE_NEWER,
                                                   sync.SyncState.BOTH_CHANGED))
        self.btn_kpxc.setEnabled(bool(src))

    def merge_sync(self) -> None:
        """Two-step merge: compute and show a preview first, write only after confirmation."""
        from .. import merge
        s = self.need_storage()
        if not s or not s.single_database or not self.settings.kdbx_source:
            return
        src = Path(self.settings.kdbx_source).expanduser().resolve()   # write behind symlinks, not over them
        dev = s.single_database

        def prepare(pw):
            local = vault.open_vault(src, pw)
            try:
                device_kp = vault.open_vault(dev, pw)
            except Exception as exc:
                if type(exc).__name__ == "CredentialsError":
                    raise ValueError(_("The device database has a different master password than the KeePassXC file. Please align them first (e.g. in KeePassXC).")) from exc
                raise
            # what the device would get from the local file (reverse direction, for the preview)
            reverse = merge.merge_into(vault.open_vault(dev, pw), vault.open_vault(src, pw))
            res = merge.merge_into(local, device_kp)
            return local, res, reverse

        def preview(data, pw):
            local, res, reverse = data
            if not self.confirm_merge(src.name, res, reverse):
                self.statusBar().showMessage(_("Merge cancelled – nothing changed"), 8000)
                return

            def commit():
                src.with_name(src.name + time.strftime(".%Y%m%d-%H%M%S.bak")).write_bytes(src.read_bytes())
                if res.changed:
                    local.save()
                target = deploy.deploy(s, src, pw, replace=True, reset_config=True, serial=s.serial,
                                       keep=self.settings.backup_keep)
                sync.record(self.settings, s.serial, src, target)
                return res

            def done(r):
                self.idle()
                os.sync()
                self.notify(_("Merged"), r.summary() + _(" – eject the drive so that the device imports it."))
                self.monitor.poll()
                if not self.session.dirty:
                    self.session.close()

            self.busy(_("Merging…"))
            tasks.run(commit, done, lambda m: (self.idle(), self.error(_("Merge failed"), m)))

        self.run_with_password(src, _("Merge"), prepare, preview, _("Merge failed"),
                               _("Calculating preview…"))

    def confirm_merge(self, name: str, to_local, to_device) -> bool:
        """Show both directions of a merge and ask for confirmation."""
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser

        def section(title, r) -> str:
            if not r.changed:
                return _("<h3>{title}</h3><p>no changes</p>").format(title=title)
            rows = [_("<li>➕ <b>{x}</b> (new)</li>").format(x=html_escape(x)) for x in r.added]
            rows += [f"<li>✏️ <b>{html_escape(x)}</b>: {html_escape(', '.join(r.changed_fields.get(x, [])))}</li>"
                     for x in r.updated]
            rows += [_("<li>🗑 <b>{html_escape_x}</b> (deleted)</li>").format(html_escape_x=html_escape(x)) for x in r.deleted]
            rows += [_("<li>📁 folder <b>{html_escape_x}</b> (new)</li>").format(html_escape_x=html_escape(x)) for x in r.groups_added]
            if r.attachments_skipped:
                rows.append(_("<li>📎 attachments skipped for: {html_escape_join_r_attac}</li>").format(html_escape_join_r_attac=html_escape(', '.join(r.attachments_skipped))))
            return f"<h3>{title}</h3><ul>{''.join(rows)}</ul>"

        dlg = QDialog(self)
        dlg.setWindowTitle(_("Preview: merge"))
        dlg.resize(620, 520)
        v = QVBoxLayout(dlg)
        view = QTextBrowser()
        view.setHtml(section(_("In {html_escape_name} (taken over from the device)").format(html_escape_name=html_escape(name)), to_local)
                     + section(_("On the device (taken over from KeePassXC)"), to_device)
                     + _("<p>Older versions of changed entries stay in the history. Both files are backed up first; afterwards both are identical.</p>"))
        v.addWidget(view)
        bb = QDialogButtonBox()
        bb.addButton(_("Merge"), QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        return dlg.exec() == QDialog.DialogCode.Accepted

    def pull_from_device(self) -> None:
        s = self.need_storage()
        if not s or not s.single_database or not self.settings.kdbx_source:
            return
        src = Path(self.settings.kdbx_source).expanduser().resolve()
        if QMessageBox.question(self, _("Device → KeePassXC"),
                                _("Replace {src_name} with the database from the device?\nThe previous file is backed up next to it as .bak.").format(src_name=src.name)) != QMessageBox.StandardButton.Yes:
            return
        if src.exists():
            src.with_name(src.name + time.strftime(".%Y%m%d-%H%M%S.bak")).write_bytes(src.read_bytes())
        config.atomic_write(src, s.single_database.read_bytes())
        sync.record(self.settings, s.serial, src, s.single_database)
        self.notify(_("Applied"), _("{name} updated").format(name=src.name))
        self._refresh_sync()

    def open_in_keepassxc(self) -> None:
        src = os.path.expanduser(self.settings.kdbx_source)
        try:
            subprocess.Popen(["keepassxc", src])
        except FileNotFoundError:
            QDesktopServices.openUrl(QUrl.fromLocalFile(src))

    # -------------------------------------------------------------- backup tab
    def _build_backup_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.tbl = QTableWidget(0, 3)
        self.tbl.setHorizontalHeaderLabels([_("Date"), _("File"), _("Size")])
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.tbl)
        row = FlowLayout()
        self.btn_backup = QPushButton(QIcon.fromTheme("document-save"), _("Back up now"))
        self.btn_backup.clicked.connect(self.backup_now)
        self.btn_restore = QPushButton(QIcon.fromTheme("edit-undo"), _("Restore to device…"))
        self.btn_restore.clicked.connect(self.restore_backup)
        btn_open = QPushButton(QIcon.fromTheme("folder-open"), _("Open folder"))
        btn_open.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(backup.device_dir(self._serial())))))
        self.btn_repair = QPushButton(QIcon.fromTheme("drive-removable-media"), _("Repair drive…"))
        self.btn_repair.clicked.connect(self.repair_storage)
        for b in (self.btn_backup, self.btn_restore, self.btn_repair, btn_open):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        self.lbl_backup_hint = QLabel()
        self.lbl_backup_hint.setWordWrap(True)
        lay.addWidget(self.lbl_backup_hint)
        return w

    def _serial(self) -> str:
        d = self.snap.device
        if d:
            return d.serial
        base = backup.root_dir()
        dirs = sorted((p for p in base.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
        return dirs[0].name if dirs else ""

    def _refresh_backups(self) -> None:
        items = backup.list_backups(self._serial())
        self.tbl.setRowCount(len(items))
        for i, b in enumerate(items):
            for col, text in enumerate((time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(b.created)),
                                        b.original_name, human_size(b.size))):
                it = QTableWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, str(b.path))
                self.tbl.setItem(i, col, it)
        self.tbl.resizeColumnToContents(0)
        s = self.snap.storage
        ro = bool(s and s.read_only)
        self.btn_backup.setEnabled(bool(s))
        self.btn_restore.setEnabled(bool(s) and not ro)
        self.btn_repair.setVisible(ro)
        if not s:
            hint = (_("To restore, enable <b>USB mode</b> on the MiixKey – the drive then appears here automatically."))
        elif ro:
            hint = (_("⚠ The drive is mounted <b>read-only</b>: Linux found file system errors (usually after an interrupted write). First <b>“Repair drive…”</b>, then a backup can be restored. Passkeys and cards are not on the drive."))
        else:
            hint = (_("Choose a backup → “Restore to device…”. Then eject first, then leave USB mode."))
        self.lbl_backup_hint.setText(hint)

    def backup_now(self) -> None:
        s = self.need_storage()
        if not s:
            return
        made = backup.backup_storage(s, s.serial, self.settings.backup_keep)
        self.notify(_("Backup"), _("created") if made else _("unchanged – no new backup needed"))
        self._refresh_backups()

    def repair_storage(self) -> None:
        """Unmount the drive and let fsck.fat fix it (as root via pkexec, after confirmation)."""
        s = self.need_storage()
        if not s or not s.source:
            return
        import re
        if not re.fullmatch(r"/dev/sd[a-z]{1,2}[0-9]{1,2}", s.source):
            self.error(_("Repair drive"), _("Unexpected device: {s_source}").format(s_source=s.source))
            return
        if QMessageBox.question(
                self, _("Repair drive"),
                _("The MiixKey drive ({s_source}) is unmounted and repaired with “fsck.fat”. Damaged files (e.g. the broken database) are truncated or removed – restore a backup afterwards.\n\nPasskeys, cards and firmware are not affected.\n\nThis needs the administrator password. Continue?").format(s_source=s.source)) != QMessageBox.StandardButton.Yes:
            return
        source = s.source
        os.sync()
        self._ejected.add(source)
        r = subprocess.run(["udisksctl", "unmount", "-b", source, "--no-user-interaction"],
                           capture_output=True, text=True)
        if r.returncode != 0 and "not mounted" not in (r.stderr + r.stdout).lower():
            self._ejected.discard(source)
            self.error(_("Unmount failed"), (r.stderr or r.stdout).strip())
            return

        def work():
            return subprocess.run(["pkexec", "/usr/sbin/fsck.fat", "-a", "-w", "-v", source],
                                  capture_output=True, text=True)

        def done(res):
            self.idle()
            self._ejected.discard(source)
            out = (res.stdout + res.stderr).strip()
            # fsck exit codes: 0 = clean, 1 = errors corrected; anything else is a failure
            if res.returncode in (0, 1):
                self.notify(_("Drive repaired"), _("Mounting again – then restore a backup."))
                self.mount_storage(source)
            else:
                self.error(_("Repair failed"), out[-2000:] or f"Exit-Code {res.returncode}")
            QTimer.singleShot(500, self.monitor.poll)

        self.busy(_("Repairing drive…"))
        tasks.run(work, done, lambda m: (self.idle(), self._ejected.discard(source),
                                         self.error(_("Repair"), m)))

    def restore_backup(self) -> None:
        row = self.tbl.currentRow()
        if row < 0:
            self.error(_("Backup"), _("Please choose a backup first."))
            return
        path = Path(self.tbl.item(row, 0).data(Qt.ItemDataRole.UserRole))
        self.deploy_file(path)

    # --------------------------------------------------------------- FIDO tab
    def _build_fido_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.lbl_fido = QLabel("–")
        self.lbl_fido.setWordWrap(True)
        self.lbl_fido.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.lbl_fido)
        self.tbl_pk = QTableWidget(0, 2)
        self.tbl_pk.setHorizontalHeaderLabels(["Website (RP)", _("User")])
        self.tbl_pk.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl_pk.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_pk.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_pk.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_pk.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.tbl_pk)
        row = FlowLayout()
        b = QPushButton(QIcon.fromTheme("view-refresh"), _("Device info"))
        b.clicked.connect(self.load_fido_info)
        self.btn_pk_list = QPushButton(QIcon.fromTheme("view-list-details"), _("Show passkeys…"))
        self.btn_pk_list.clicked.connect(self.list_passkeys)
        self.btn_pk_del = QPushButton(QIcon.fromTheme("edit-delete"), _("Delete selected passkey…"))
        self.btn_pk_del.clicked.connect(self.delete_passkey)
        self.btn_pk_del.setEnabled(False)
        self.btn_pin = QPushButton(QIcon.fromTheme("lock"), _("Change PIN…"))
        self.btn_pin.clicked.connect(self.change_fido_pin)
        for x in (b, self.btn_pk_list, self.btn_pk_del, self.btn_pin):
            row.addWidget(x)
        row.addStretch()
        lay.addLayout(row)
        note = QLabel(_("<b>Note:</b> the MiixKey has 5 cards, each with its own passkeys (and its own PIN). Only the card selected on the device is shown (Smart Card → Select Card). Non-discoverable credentials (classic “security key”/U2F) are never stored on the device and therefore appear in no list.<br>The PIN is sent exactly once, only on your input, and never stored. With 3 or fewer remaining attempts the program sends no more PINs. A FIDO reset (deletes all passkeys) is deliberately not built in."))
        note.setWordWrap(True)
        lay.addWidget(note)
        self.passkeys = []
        return w

    def load_fido_info(self) -> None:
        from .. import fido

        def done(i):
            e = html.escape                     # every value here comes from the (possibly forged) device
            pin = (_("set, <b>{e_str_i_pin_retries}</b> attempts left").format(e_str_i_pin_retries=e(str(i.pin_retries))) if i.pin_set else _("not set"))
            self.lbl_fido.setText(
                _("<b>{e_str_i_product}</b> · {e_join_map_str_i_version} · firmware {e_str_i_firmware_version}<br>PIN: {pin} · minimum length {e_str_i_min_pin_length} · transports: {e_join_map_str_i_transpo}<br><small>AAGUID {e_str_i_aaguid}</small>").format(e_str_i_product=e(str(i.product)), e_join_map_str_i_version=e(', '.join(map(str, i.versions))), e_str_i_firmware_version=e(str(i.firmware_version)), pin=pin, e_str_i_min_pin_length=e(str(i.min_pin_length)), e_join_map_str_i_transpo=e(', '.join(map(str, i.transports))), e_str_i_aaguid=e(str(i.aaguid))))
            low = i.pin_retries is not None and i.pin_retries <= fido.MIN_RETRIES_FOR_USE
            self._fido_pin_set = bool(i.pin_set)
            self.btn_pk_list.setEnabled(i.pin_set and not low)
            self.btn_pk_list.setToolTip("" if i.pin_set else
                                        _("Without a FIDO PIN the MiixKey stores no passkeys – set a PIN first."))
            # after a reset there is no PIN: offer to set one (changing needs an existing PIN)
            self.btn_pin.setText(_("Change PIN…") if i.pin_set else _("Set PIN…"))
            self.btn_pin.setEnabled(not low)

        tasks.run(fido.info, done, lambda m: self.lbl_fido.setText(_("FIDO not reachable: {m}").format(m=m)))

    def _fido_pin(self, title: str) -> str | None:
        pin, ok = QInputDialog.getText(self, title, _("FIDO PIN of the MiixKey:"), QLineEdit.EchoMode.Password)
        return pin if ok and pin else None

    def list_passkeys(self) -> None:
        from .. import fido
        pin = self._fido_pin(_("Show passkeys"))
        if not pin:
            return

        def done(inv):
            self.idle()
            self.passkeys = inv.passkeys
            self.tbl_pk.setRowCount(len(inv.passkeys))
            for r, pk in enumerate(inv.passkeys):
                self.tbl_pk.setItem(r, 0, QTableWidgetItem(pk.rp_id + (f" ({pk.rp_name})" if pk.rp_name else "")))
                user = pk.user_name or pk.user_display_name or "–"
                if pk.user_display_name and pk.user_display_name != pk.user_name:
                    user += f" ({pk.user_display_name})"
                self.tbl_pk.setItem(r, 1, QTableWidgetItem(user))
            rem = inv.remaining if inv.remaining is not None else "?"
            self.statusBar().showMessage(_("{inv_existing} passkeys on the selected card, room for {rem} more").format(inv_existing=inv.existing, rem=rem), 15000)
            self.btn_pk_del.setEnabled(bool(inv.passkeys))
            self.load_fido_info()

        def fail(m):
            self.idle()
            self.error("Passkeys", m)
            self.load_fido_info()

        self.busy(_("Reading passkeys…"))
        tasks.run(lambda: fido.list_passkeys(pin), done, fail)

    def delete_passkey(self) -> None:
        from .. import fido
        r = self.tbl_pk.currentRow()
        if r < 0 or r >= len(self.passkeys):
            self.error(_("Delete passkey"), _("Please select a passkey first."))
            return
        pk = self.passkeys[r]
        if QMessageBox.warning(
                self, _("Delete passkey permanently"),
                _("Delete the passkey for <b>{pk_rp_id}</b> ({pk_user_name_or_pk_user_}) permanently?<br><br>This cannot be undone. Without another way to sign in you lose access to this account.").format(pk_rp_id=pk.rp_id, pk_user_name_or_pk_user_=pk.user_name or pk.user_display_name),
                QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Discard,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Discard:
            return
        typed, ok = QInputDialog.getText(self, _("Confirm"), _("Type “{pk_rp_id}” to confirm:").format(pk_rp_id=pk.rp_id))
        if not ok or typed.strip() != pk.rp_id:
            return
        pin = self._fido_pin(_("Delete passkey"))
        if not pin:
            return
        tasks.run(lambda: fido.delete_passkey(pin, pk),
                  lambda _x: (self.notify(_("Passkey deleted"), pk.rp_id), self.tbl_pk.removeRow(r),
                             self.passkeys.pop(r), self.load_fido_info()),
                  lambda m: (self.error(_("Deletion failed"), m), self.load_fido_info()))

    def set_fido_pin(self) -> None:
        """First PIN after a reset (or on a new card). Sent only once, on the user's input."""
        from .. import fido
        title = _("Set PIN")
        new, ok = QInputDialog.getText(
            self, title, _("New FIDO PIN for the card selected on the device (at least 4 characters, ideally 6–8 "
                           "digits). Write it down – after 8 wrong entries FIDO is blocked:"),
            QLineEdit.EchoMode.Password)
        if not ok or not new:
            return
        again, ok = QInputDialog.getText(self, title, _("Repeat new PIN:"), QLineEdit.EchoMode.Password)
        if not ok or again != new:
            self.error(title, _("The new PINs do not match – nothing was sent."))
            return
        tasks.run(lambda: fido.set_pin(new),
                  lambda _x: (self.notify(_("FIDO PIN set"), _("New PIN is active")), self.load_fido_info()),
                  lambda m: (self.error(_("Setting the PIN failed"), m), self.load_fido_info()))

    def change_fido_pin(self) -> None:
        from .. import fido
        if not getattr(self, "_fido_pin_set", True):
            self.set_fido_pin()
            return
        old = self._fido_pin(_("Change PIN"))
        if not old:
            return
        new, ok = QInputDialog.getText(self, _("Change PIN"), _("New PIN:"), QLineEdit.EchoMode.Password)
        if not ok or not new:
            return
        again, ok = QInputDialog.getText(self, _("Change PIN"), _("Repeat new PIN:"), QLineEdit.EchoMode.Password)
        if not ok or again != new:
            self.error(_("Change PIN"), _("The new PINs do not match – nothing was sent."))
            return
        tasks.run(lambda: fido.change_pin(old, new),
                  lambda _x: (self.notify(_("FIDO PIN changed"), _("New PIN is active")), self.load_fido_info()),
                  lambda m: (self.error(_("Changing the PIN failed"), m), self.load_fido_info()))

    # ---------------------------------------------------------- smartcard tab
    def _build_card_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.card_out = QPlainTextEdit()
        self.card_out.setReadOnly(True)
        font = self.card_out.font()
        font.setFamily("monospace")
        font.setStyleHint(font.StyleHint.Monospace)
        self.card_out.setFont(font)
        self.card_out.setPlaceholderText(_("“Read card” shows the OpenPGP keys and PIV certificates of the card selected on the device."))
        lay.addWidget(self.card_out)
        row = FlowLayout()
        b = QPushButton(QIcon.fromTheme("view-refresh"), _("Read card"))
        b.clicked.connect(self.read_card)
        self.btn_card_read = b
        row.addWidget(b)
        b2 = QPushButton(QIcon.fromTheme("kleopatra"), _("Open in Kleopatra"))
        b2.clicked.connect(lambda: self._launch(["kleopatra"]))
        row.addWidget(b2)
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(card_actions(self))
        note = QLabel(_("“Read card” is read-only. The MiixKey has 5 cards (Smart Card → Select Card); the selected one is shown. Factory defaults per manufacturer – please change them: OpenPGP PIN 123456 / admin 12345678; PIV PIN 123456 / PUK 12345678 / default management key."))
        note.setWordWrap(True)
        lay.addWidget(note)
        return w

    def _launch(self, cmd: list[str]) -> None:
        try:
            subprocess.Popen(cmd)
        except FileNotFoundError:
            self.error(_("Not installed"), _("{cmd_0} is not installed (sudo dnf install {cmd_0}).").format(cmd_0=cmd[0]))

    def read_card(self, release_gpg: bool = False) -> None:
        from .. import card
        from ..cli import format_card

        def fail(m):
            self.idle()
            self.card_out.setPlainText(_("Error: {m}").format(m=m))
            if "scdaemon" in m and not release_gpg and QMessageBox.question(
                    self, _("Card in use"),
                    _("The GnuPG card daemon (scdaemon) holds the MiixKey.\n\nStop it briefly and read again? GnuPG restarts it by itself when needed; a cached card PIN has to be entered again afterwards.")) == QMessageBox.StandardButton.Yes:
                self.read_card(release_gpg=True)

        self.busy(_("Reading smart card…"))
        tasks.run(lambda: card.read_overview(release_gpg=release_gpg),
                  lambda ov: (self.idle(), self.card_out.setPlainText(format_card(ov))), fail)

    # ------------------------------------------------------------ firmware tab
    def _build_fw_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        form = QFormLayout()
        self.ed_fw = QLineEdit(self.settings.firmware_installed)
        self.ed_fw.setPlaceholderText(_("e.g. 1.5.2 (device: Settings → About)"))
        self.ed_fw.editingFinished.connect(self.save_fw_version)
        form.addRow(_("Installed:"), self.ed_fw)
        self.lbl_fw_latest = QLabel("–")
        form.addRow(_("Latest:"), self.lbl_fw_latest)
        lay.addLayout(form)
        self.fw_notes = QTextBrowser()
        self.fw_notes.setOpenExternalLinks(False)       # release notes come from the internet:
        self.fw_notes.setOpenLinks(False)               # only https links, opened explicitly
        self.fw_notes.anchorClicked.connect(
            lambda url: url.scheme() == "https" and QDesktopServices.openUrl(url))
        lay.addWidget(self.fw_notes)
        self.fw_progress = QProgressBar()
        self.fw_progress.hide()
        lay.addWidget(self.fw_progress)
        row = FlowLayout()
        b = QPushButton(QIcon.fromTheme("view-refresh"), _("Check for updates"))
        b.clicked.connect(lambda: self.check_firmware(interactive=True))
        self.btn_fw_dl = QPushButton(QIcon.fromTheme("download"), _("Download and verify"))
        self.btn_fw_dl.clicked.connect(self.download_firmware)
        self.btn_fw_copy = QPushButton(QIcon.fromTheme("document-send"), _("Copy to device…"))
        self.btn_fw_copy.clicked.connect(self.copy_firmware)
        for x in (b, self.btn_fw_dl, self.btn_fw_copy):
            row.addWidget(x)
        row.addStretch()
        lay.addLayout(row)
        warn = QLabel(
            _("<b>Procedure:</b> download the firmware (SHA-256 is verified) → USB mode → copy to the device (the database is backed up first) → eject the drive → on the device <i>Settings → About → Firmware Update</i>.<br><b>Caution:</b> only ESP32-P4 main firmware, never NRF firmware. Do not disconnect during the update. Whether an update keeps passkeys/smart card data is not documented – important accounts should have a second passkey or recovery codes."))
        warn.setWordWrap(True)
        lay.addWidget(warn)
        return w

    def save_fw_version(self) -> None:
        v = self.ed_fw.text().strip()
        if v:
            try:
                firmware.parse_version(v)
            except ValueError:
                self.error("Firmware", _("Enter the version in the format 1.5.2"))
                return
        self.settings.firmware_installed = v
        self.settings.save()
        self._show_fw()

    def check_firmware(self, interactive: bool = False) -> None:
        def done(rels):
            self.releases = rels
            firmware.save_cache(rels)
            self.settings.firmware_last_check = time.time()
            self.settings.save()
            self._show_fw()
            latest = rels[0]
            if firmware.is_newer(latest, self.settings.firmware_installed) and self.settings.firmware_installed:
                self.notify(_("New MiixKey firmware"), _("Version {latest_version_str} is available").format(latest_version_str=latest.version_str))
            elif interactive:
                self.statusBar().showMessage(_("Firmware is up to date"), 8000)

        tasks.run(firmware.fetch_releases, done,
                  lambda m: interactive and self.error(_("Firmware search failed"), m))

    def _show_fw(self) -> None:
        if not self.releases:
            return
        latest = self.releases[0]
        newer = firmware.is_newer(latest, self.settings.firmware_installed)
        state = _("🆕 Update available") if newer else _("✅ up to date")
        self.lbl_fw_latest.setText(_("{version} from {date}").format(version=latest.version_str, date=latest.published)
                                    + f"  ·  {state}")
        self.fw_notes.setMarkdown(firmware.whats_new(self.releases, self.settings.firmware_installed))
        self._refresh_fw_buttons()

    def _refresh_fw_buttons(self) -> None:
        latest = self.releases[0] if self.releases else None
        self.btn_fw_dl.setEnabled(bool(latest))
        ready = bool(latest and self.fw_file and firmware.verify(self.fw_file, latest))
        self.btn_fw_copy.setEnabled(ready and bool(self.snap.storage))

    def download_firmware(self) -> None:
        latest = self.releases[0]
        self.fw_progress.show()
        self.fw_progress.setMaximum(max(latest.size, 1))

        def done(p):
            self.fw_file = p
            self.fw_progress.hide()
            self.notify(_("Firmware ready"), _("{p_name} downloaded, SHA-256 verified").format(p_name=p.name))
            self._refresh_fw_buttons()

        tasks.run(lambda prog: firmware.download(latest, progress=prog), done,
                  lambda m: (self.fw_progress.hide(), self.error(_("Download failed"), m)),
                  lambda a, b: self.fw_progress.setValue(a))

    def copy_firmware(self) -> None:
        s = self.need_storage()
        latest = self.releases[0] if self.releases else None
        if not s or not latest or not self.fw_file:
            return
        if QMessageBox.warning(
                self, _("Firmware to device"),
                _("Copy MiixKey_V{latest_version_str} to the device?\n\nThen eject the drive and start Settings → About → Firmware Update on the device. Do not disconnect the device during the update.").format(latest_version_str=latest.version_str),
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Ok:
            return

        def work():
            backup.backup_storage(s, s.serial, self.settings.backup_keep)
            return firmware.copy_to_storage(self.fw_file, latest, s.root)

        tasks.run(work, lambda t: self.notify(_("Firmware copied"), _("{t_name} verified – now eject and start the update on the device").format(t_name=t.name)),
                  lambda m: self.error(_("Copying failed"), m))

    # ------------------------------------------------------------ settings tab
    def _language_changed(self, _i: int) -> None:
        self.settings.language = self.cmb_lang.currentData() or ""
        self.settings.save()
        QMessageBox.information(self, _("Language"), _("The new language is used after restarting the app."))

    def _build_settings_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        st = self.settings
        self.cb = {}
        for key, text in (("auto_mount", _("Mount the drive automatically")),
                          ("auto_backup", _("Back up the device database automatically when mounted")),
                          ("auto_timesync", _("Send the time automatically when connecting")),
                          ("firmware_check", _("Check for new firmware daily (GitHub)"))):
            c = QCheckBox(text)
            c.setChecked(getattr(st, key))
            c.toggled.connect(lambda v, k=key: self._set(k, v))
            lay.addWidget(c)
            self.cb[key] = c
        row = FlowLayout()
        row.addWidget(QLabel(_("Number of backups to keep:")))
        sp = QSpinBox()
        sp.setRange(1, 1000)
        sp.setValue(st.backup_keep)
        sp.valueChanged.connect(lambda v: self._set("backup_keep", v))
        row.addWidget(sp)
        row.addStretch()
        lay.addLayout(row)
        lrow = FlowLayout()
        lrow.addWidget(QLabel(_("Language:")))
        self.cmb_lang = QComboBox()
        from .. import i18n
        self.cmb_lang.addItem(_("Like the system"), "")
        for code in i18n.SUPPORTED:
            self.cmb_lang.addItem(i18n.NAMES[code], code)
        self.cmb_lang.setCurrentIndex(max(0, self.cmb_lang.findData(st.language)))
        self.cmb_lang.currentIndexChanged.connect(self._language_changed)
        lrow.addWidget(self.cmb_lang)
        lrow.addStretch()
        lay.addLayout(lrow)
        pwbox = QGroupBox(_("Remember master password"))
        pl = QFormLayout(pwbox)
        self.cmb_pw = QComboBox()
        self.cmb_pw.addItem(_("Never – ask every time"), "never")
        self.cmb_pw.addItem(_("For the session (memory only)"), "session")
        self.cmb_pw.addItem(_("Store in the system keyring (permanent)"), "wallet")
        self.cmb_pw.setCurrentIndex(max(self.cmb_pw.findData(st.password_memory), 0))
        if not PasswordStore.wallet_available():
            self.cmb_pw.model().item(2).setEnabled(False)
        self.cmb_pw.currentIndexChanged.connect(self._set_pw_mode)
        pl.addRow(_("Mode:"), self.cmb_pw)
        sp_idle = QSpinBox()
        sp_idle.setRange(1, 480)
        sp_idle.setSuffix(" min")
        sp_idle.setValue(st.password_idle_minutes)
        sp_idle.valueChanged.connect(self._set_pw_idle)
        pl.addRow(_("Forget after inactivity:"), sp_idle)
        hint = QLabel(_("“Session”: forgotten after the inactivity time, via “Lock” in the tray menu and on exit. “Keyring”: stays stored while your keyring is unlocked – more convenient, but every program of your session with keyring access could read it."))
        hint.setWordWrap(True)
        pl.addRow(hint)
        lay.addWidget(pwbox)
        self.cb_autostart = QCheckBox(_("Start in the system tray at login"))
        self.cb_autostart.setChecked(autostart_path().exists())
        self.cb_autostart.toggled.connect(set_autostart)
        lay.addWidget(self.cb_autostart)
        lay.addStretch()
        paths = QLabel(_("Settings: {config_dir}<br>Backups: {backup_root_dir}").format(config_dir=config_dir(), backup_root_dir=backup.root_dir()))
        paths.setObjectName("muted")
        paths.setWordWrap(True)
        paths.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(paths)
        return w

    def _set_pw_mode(self, _idx: int) -> None:
        mode = self.cmb_pw.currentData()
        if mode == "wallet" and QMessageBox.question(
                self, _("Store in the wallet?"),
                _("Store master passwords permanently in the system keyring (KDE Wallet / GNOME Keyring)?\n\nThey are then protected by your login or keyring password. Anyone with access to your unlocked session can read them.")) \
                != QMessageBox.StandardButton.Yes:
            self.cmb_pw.setCurrentIndex(self.cmb_pw.findData(self.pw.mode))
            return
        self.pw.set_mode(mode)
        self._set("password_memory", mode)

    def _set_pw_idle(self, minutes: int) -> None:
        self.pw.idle = minutes * 60
        self._set("password_idle_minutes", minutes)

    def _set(self, key: str, value) -> None:
        setattr(self.settings, key, value)
        self.settings.save()

    # -------------------------------------------------------------------- tray
    def _build_tray(self) -> None:
        # Plain GNOME has no tray: then the window is the app (closing it quits) and
        # notifications go to the desktop's notification service instead.
        self.has_tray = desktop.tray_available()
        self.tray = QSystemTrayIcon(app_icon(), self)
        menu = QMenu()
        menu.addAction(_("Open"), self.show_window)
        self.act_time = menu.addAction(_("Send time"), lambda: self.send_time(None, manual=True))
        self.act_backup = menu.addAction(_("Back up now"), self.backup_now)
        self.act_eject = menu.addAction(_("Eject drive"), self.eject_storage)
        menu.addAction(_("Lock (forget passwords)"), self.lock_all)
        menu.addSeparator()
        menu.addAction(_("Quit"), self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_clicked)
        if self.has_tray:
            self.tray.show()

    def _refresh_tray(self) -> None:
        d = self.snap.device
        self.tray.setToolTip(f"MiixKey – {self.snap.mode}" + (f" ({d.serial})" if d else ""))
        self.act_time.setEnabled(bool(self.snap.net))
        self.act_backup.setEnabled(bool(self.snap.storage))
        self.act_eject.setEnabled(bool(self.snap.storage))

    def _tray_clicked(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.hide() if self.isVisible() else self.show_window()

    def show_window(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:
        self.lock_totp()
        if not self._quitting and self.has_tray:
            self.hide()
            event.ignore()
        else:
            event.accept()
            if not self._quitting:
                self.quit()                    # no tray: nothing would be left to reopen the window

    def lock_all(self) -> None:
        self.pw.lock()
        if not self.session.dirty:
            self.session.close()
        release_memory()
        self.lock_totp()
        self.statusBar().showMessage(_("Locked – remembered passwords removed from memory"), 8000)

    def quit(self) -> None:
        self.pw.lock()
        self._quitting = True
        QApplication.quit()

    # -------------------------------------------------------- periodic checks
    def backup_reminder(self, force: bool = False) -> None:
        days = self.settings.backup_reminder_days
        if not days:
            return
        age = time.time() - (self.settings.full_backup_last or 0)
        if age < days * 86400 or (not force and time.time() - self.settings.backup_reminded < 86400):
            return
        self.settings.backup_reminded = time.time()
        self.settings.save()
        last = (_("never") if not self.settings.full_backup_last else
                _("{age_86400:.0f} days ago").format(age_86400=age // 86400))
        self.notify(_("Full backup due"), _("Last backup: {last}. USB mode → “Backup & migration”.").format(last=last))

    def periodic_checks(self) -> None:
        cur, dev = local_offset(), self.settings.device_timezone
        if dev and dev != cur and self._dst_warned_for != cur:
            self._dst_warned_for = cur
            self.notify(_("Adjust the MiixKey's time zone"),
                        _("Computer now {cur}, device {dev}: change Settings → System → Timezone on the device.").format(cur=cur, dev=dev))
        self.backup_reminder()
        stale = time.time() - self.settings.firmware_last_check > 6 * 3600
        if self.settings.firmware_check and (stale or not self.releases):
            self.check_firmware()
            self.chameleon_tab.check_nrf(interactive=False)
        self.refresh(self.snap)


def autostart_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "autostart" / "miixkey.desktop"


def set_autostart(enabled: bool) -> None:
    p = autostart_path()
    if enabled:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("[Desktop Entry]\nType=Application\nName=MiixKey\nExec=miixkey gui --tray\n"
                     "Icon=miixkey\nX-GNOME-Autostart-enabled=true\nNoDisplay=true\n", encoding="utf-8")
    else:
        p.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    argv = argv or sys.argv
    app = QApplication(argv)
    app.setApplicationName("MiixKey")
    app.setDesktopFileName("miixkey")
    app.setWindowIcon(app_icon())
    app.setStyleSheet(QSS)
    app.setQuitOnLastWindowClosed(False)
    from .. import i18n
    i18n.qt_translators(app)                  # standard buttons (Yes/No/Cancel…) in the app language

    # single instance: a second start just shows the running window
    runtime = os.environ.get("XDG_RUNTIME_DIR") or ""
    name = os.path.join(runtime, APP_ID) if runtime and os.path.isdir(runtime) else APP_ID
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(b"show")
        sock.waitForBytesWritten(300)
        return 0
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    server.listen(name)

    win = MainWindow(tray_only="--tray" in argv)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), win.show_window()))
    if not win.settings.autostart_initialized and win.has_tray:   # without tray: no hidden background start
        win.settings.autostart_initialized = True
        win.settings.save()
        win.cb_autostart.setChecked(True)   # toggled signal writes the autostart file
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
