"""Chameleon page: read-only slot overview, ChameleonUltraGUI launcher, NRF firmware."""

from __future__ import annotations

import subprocess

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import chameleon as ch
from .. import firmware
from . import tasks
from ..i18n import _


class ChameleonTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.nrf_releases = firmware.load_cache("nrf")
        self.nrf_file = None
        lay = QVBoxLayout(self)

        intro = QLabel(_("The Chameleon function is based on <b>ChameleonUltra</b> (NRF52840). This page only reads; editing and emulating cards and flashing the NRF firmware is done by the official client. Only use your own cards."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.howto = QLabel(
            _("<b>How to connect the Chameleon via USB</b> (on the MiixKey under <i>Settings → NRF Settings</i>):<ol style='margin-top:4px'><li>choose <b>NRF Mode → Chameleon</b> (not “NFC+BT”)</li><li>turn on <b>Switch USB to NRF</b> – <u>both</u> are needed</li><li>wait a moment (re-plug the cable if needed) – this page detects the Chameleon automatically</li></ol>While USB is connected to the NRF chip, drive, time sync, passkeys and smart card are not reachable. Afterwards turn <b>Switch USB to NRF</b> off again.<br><i>Without USB:</i> in “Chameleon” mode the ChameleonUltraGUI app also connects via Bluetooth."))
        self.howto.setWordWrap(True)
        self.howto.setTextFormat(Qt.TextFormat.RichText)
        self.howto.setStyleSheet("QLabel { border: 1px solid palette(mid); border-radius: 6px; padding: 8px; }")
        lay.addWidget(self.howto)

        box = QGroupBox(_("Slots (read-only)"))
        bl = QVBoxLayout(box)
        self.lbl_status = QLabel("–")
        self.lbl_status.setWordWrap(True)
        bl.addWidget(self.lbl_status)
        self.tbl = QTableWidget(ch.SLOTS, 3)
        self.tbl.setHorizontalHeaderLabels(["Slot", "HF 13,56 MHz", "LF 125 kHz"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        bl.addWidget(self.tbl)
        b = QPushButton(QIcon.fromTheme("view-refresh"), _("Read Chameleon"))
        b.clicked.connect(self.read)
        r = FlowLayout()
        r.addWidget(b)
        r.addStretch()
        bl.addLayout(r)
        lay.addWidget(box, 1)

        cl = QGroupBox("ChameleonUltraGUI (Flatpak)")
        cll = QHBoxLayout(cl)
        self.lbl_client = QLabel()
        cll.addWidget(self.lbl_client, 1)
        self.btn_client = QPushButton(QIcon.fromTheme("system-run"), _("Start"))
        self.btn_client.clicked.connect(self.client_action)
        cll.addWidget(self.btn_client)
        lay.addWidget(cl)

        nrf = QGroupBox("NRF-Firmware (Bluetooth, NFC, Chameleon)")
        nl = QVBoxLayout(nrf)
        row = QHBoxLayout()
        row.addWidget(QLabel(_("Installed:")))
        self.ed_nrf = QLineEdit(self.win.settings.nrf_installed)
        self.ed_nrf.setPlaceholderText(_("detected when reading"))
        self.ed_nrf.setMaximumWidth(160)
        self.ed_nrf.editingFinished.connect(self._save_nrf)
        row.addWidget(self.ed_nrf)
        self.lbl_nrf = QLabel("–")
        row.addWidget(self.lbl_nrf, 1)
        nl.addLayout(row)
        row = FlowLayout()
        b1 = QPushButton(QIcon.fromTheme("view-refresh"), _("Check for updates"))
        b1.clicked.connect(self.check_nrf)
        self.btn_nrf_dl = QPushButton(QIcon.fromTheme("download"), _("Download and verify"))
        self.btn_nrf_dl.clicked.connect(self.download_nrf)
        self.btn_nrf_show = QPushButton(QIcon.fromTheme("folder-open"), _("Show in file manager"))
        self.btn_nrf_show.clicked.connect(self.show_nrf)
        for x in (b1, self.btn_nrf_dl, self.btn_nrf_show):
            row.addWidget(x)
        row.addStretch()
        nl.addLayout(row)
        how = QLabel(_("Flashing: on the device <i>NRF Mode → Chameleon</i> and <i>Switch USB to NRF</i> → in the client <i>Settings → Flash Firmware Package via DFU</i> → choose the verified ZIP (do <b>not</b> rename or unpack it). Never flash the original ChameleonUltra firmware onto the MiixKey – it can damage the device."))
        how.setWordWrap(True)
        nl.addWidget(how)
        lay.addWidget(nrf)

        self._refresh_client()
        self._show_nrf()

    # ------------------------------------------------------------- slots
    def read(self) -> None:
        def done(st: ch.Status):
            self.win.idle()
            self.howto.setVisible(False)
            mode = {True: _("Reader mode"), False: _("Emulation"), None: "?"}[st.reader_mode]
            self.lbl_status.setText(_("Connected via {st_port} · firmware {st_version}").format(st_port=st.port, st_version=st.version)
                                    + (f" ({st.git})" if st.git else "")
                                    + _(" · mode: {mode} · active slot: ").format(mode=mode)
                                    + (str(st.active_slot + 1) if st.active_slot is not None else "?"))
            if st.nrf_version and st.nrf_version != self.win.settings.nrf_installed:
                self.ed_nrf.setText(st.nrf_version)
                self._save_nrf()
            for s in st.slots:
                mark = "▶ " if s.index == st.active_slot else ""
                self.tbl.setItem(s.index, 0, QTableWidgetItem(f"{mark}{s.index + 1}"))
                for col, name, nick, enabled in ((1, s.hf_name, s.hf_nick, s.hf_enabled),
                                                 (2, s.lf_name, s.lf_nick, s.lf_enabled)):
                    text = name + (f" – {nick}" if nick else "") + ("" if enabled or name == "–" else _(" (off)"))
                    item = QTableWidgetItem(text)
                    if not enabled:
                        item.setForeground(Qt.GlobalColor.gray)
                    self.tbl.setItem(s.index, col, item)

        def fail(m):
            self.win.idle()
            self.howto.setVisible(True)
            self.lbl_status.setText(_("Not connected: {m}").format(m=m))

        self.win.busy(_("Reading Chameleon…"))
        tasks.run(ch.read_status, done, fail)

    def set_connected(self, connected: bool) -> None:
        """Called by the window when a Chameleon port appears or disappears."""
        self.howto.setVisible(not connected)
        if not connected:
            self.lbl_status.setText(_("Not connected."))

    # ------------------------------------------------------------ client
    def _refresh_client(self) -> None:
        tasks.run(ch.client_installed, self._client_state, lambda m: self._client_state(False))

    def _client_state(self, installed: bool) -> None:
        self._installed = installed
        if installed:
            self.lbl_client.setText(_("Installed. Connects via USB or Bluetooth."))
            self.btn_client.setText(_("Start"))
            self.btn_client.setIcon(QIcon.fromTheme("system-run"))
        else:
            self.lbl_client.setText(_("Not installed. Installation via Flatpak (Flathub, only for your user, no root needed)."))
            self.btn_client.setText(_("Install…"))
            self.btn_client.setIcon(QIcon.fromTheme("download"))
        self.btn_client.setEnabled(True)

    def client_action(self) -> None:
        if getattr(self, "_installed", False):
            subprocess.Popen(["flatpak", "run", ch.FLATPAK_ID], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            return
        if QMessageBox.question(self, _("Install ChameleonUltraGUI"),
                                _("Install {ch_flatpak_id} from Flathub for your user?").format(ch_flatpak_id=ch.FLATPAK_ID)) \
                != QMessageBox.StandardButton.Yes:
            return
        self.btn_client.setEnabled(False)
        self.lbl_client.setText(_("Installing… (may take a few minutes)"))

        def work():
            subprocess.run(["flatpak", "remote-add", "--user", "--if-not-exists", "flathub",
                            "https://dl.flathub.org/repo/flathub.flatpakrepo"], capture_output=True, timeout=120)
            r = subprocess.run(["flatpak", "install", "-y", "--user", "--noninteractive", "flathub",
                                ch.FLATPAK_ID], capture_output=True, text=True, timeout=1800)
            if r.returncode != 0:
                raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout)
                                   else _("Installation failed"))
            return True

        tasks.run(work, lambda _x: (self.win.notify("ChameleonUltraGUI", _("installed")), self._refresh_client()),
                  lambda m: (self.win.error(_("Installation failed"), m), self._refresh_client()))

    # -------------------------------------------------------------- NRF
    def _save_nrf(self) -> None:
        v = self.ed_nrf.text().strip()
        if v:
            try:
                firmware.parse_version(v)
            except ValueError:
                self.win.error("NRF-Firmware", _("Enter the version in the format 1.4.2"))
                return
        self.win.settings.nrf_installed = v
        self.win.settings.save()
        self._show_nrf()

    def _show_nrf(self) -> None:
        latest = self.nrf_releases[0] if self.nrf_releases else None
        if latest:
            newer = firmware.is_newer(latest, self.win.settings.nrf_installed)
            self.lbl_nrf.setText(_("Latest: {version} from {date}").format(version=latest.version_str, date=latest.published) + "  ·  "
                                 + (_("🆕 Update available") if newer and self.win.settings.nrf_installed
                                    else _("✅ up to date") if not newer else ""))
        self.btn_nrf_dl.setEnabled(bool(latest))
        self.btn_nrf_show.setEnabled(bool(self.nrf_file))

    def check_nrf(self, interactive: bool = True) -> None:
        def done(rels):
            self.nrf_releases = rels
            firmware.save_cache(rels, "nrf")
            self._show_nrf()

        tasks.run(lambda: firmware.fetch_releases("nrf"), done,
                  lambda m: interactive and self.win.error("NRF-Firmware", m))

    def download_nrf(self) -> None:
        latest = self.nrf_releases[0]

        def done(p):
            self.nrf_file = p
            self._show_nrf()
            self.win.notify(_("NRF firmware ready"), _("{p_name} – SHA-256 verified").format(p_name=p.name))

        tasks.run(lambda: firmware.download(latest), done, lambda m: self.win.error("Download", m))

    def show_nrf(self) -> None:
        if self.nrf_file:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.nrf_file.parent)))
from .style import FlowLayout
