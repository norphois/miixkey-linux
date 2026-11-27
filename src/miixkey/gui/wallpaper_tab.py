"""Wallpaper page: choose an image, crop it, preview device colours, deploy wallpaper.bin."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QListView, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSlider, QVBoxLayout, QWidget,
)

from .. import wallpaper as wp
from . import tasks
from ..i18n import _

IMAGE_FILTER = _("Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff)")


class WallpaperTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.image: QImage | None = None
        self.source: Path | None = None
        self.crop = wp.Crop()
        self.result: bytes | None = None
        self.setAcceptDrops(True)

        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        self.preview = QLabel(_("Drag an image here\nor “Choose image…”"))
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(wp.WIDTH // 2 + 4, wp.HEIGHT // 2 + 4)
        self.preview.setStyleSheet("QLabel { background: #111; color: #aaa; border: 2px solid #444; "
                                   "border-radius: 10px; }")
        left.addWidget(self.preview)
        self.lbl_prev = QLabel(_("Preview in device colours (RGB565)"))
        self.lbl_prev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.lbl_prev)
        left.addStretch()
        lay.addLayout(left)

        right = QVBoxLayout()
        gal = QGroupBox(_("Templates"))
        gl = QVBoxLayout(gal)
        self.gallery = QListWidget()
        self.gallery.setViewMode(QListView.ViewMode.IconMode)
        self.gallery.setIconSize(QSize(72, 96))
        self.gallery.setGridSize(QSize(96, 124))
        self.gallery.setResizeMode(QListView.ResizeMode.Adjust)
        self.gallery.setMovement(QListView.Movement.Static)
        self.gallery.setWrapping(True)
        self.gallery.setFixedHeight(140)
        self.gallery.setToolTip(_("Click to use the image"))
        self.gallery.itemClicked.connect(lambda it: self.load(Path(it.data(Qt.ItemDataRole.UserRole))))
        gl.addWidget(self.gallery)
        grow = FlowLayout()
        b_dir = QPushButton(QIcon.fromTheme("folder-open"), _("Own folder…"))
        b_dir.setToolTip(str(wp.user_dir(create=False)))
        b_dir.clicked.connect(self.open_user_dir)
        b_ref = QPushButton(QIcon.fromTheme("view-refresh"), _("Refresh"))
        b_ref.clicked.connect(self.fill_gallery)
        grow.addWidget(b_dir)
        grow.addWidget(b_ref)
        grow.addStretch()
        gl.addLayout(grow)
        tip = QLabel(_("Ideal: <b>{wp_width} × {wp_height} pixels</b>, portrait (3:4) – or larger with the same ratio, e.g. 960 × 1280. Put your own images into the folder, then “Refresh”.").format(wp_width=wp.WIDTH, wp_height=wp.HEIGHT))
        tip.setWordWrap(True)
        gl.addWidget(tip)
        right.addWidget(gal)

        box = QGroupBox(_("Image"))
        form = QFormLayout(box)
        row = QHBoxLayout()
        b = QPushButton(QIcon.fromTheme("document-open"), _("Choose image…"))
        b.clicked.connect(self.pick)
        row.addWidget(b)
        self.lbl_file = QLabel("–")
        self.lbl_file.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.lbl_file, 1)
        form.addRow(row)
        self.cmb_fit = QComboBox()
        self.cmb_fit.addItem(_("Fill (crop)"), "cover")
        self.cmb_fit.addItem(_("Fit (whole image)"), "contain")
        self.cmb_fit.currentIndexChanged.connect(self._changed)
        form.addRow(_("Display:"), self.cmb_fit)
        rot = QHBoxLayout()            # inside a form row: a wrapping FlowLayout would overlap the next row
        for text, icon, delta in ((_("Left"), "object-rotate-left", -90), (_("Right"), "object-rotate-right", 90)):
            rb = QPushButton(QIcon.fromTheme(icon), text)
            rb.clicked.connect(lambda _x=False, d=delta: self._rotate(d))
            rot.addWidget(rb)
        rot.addStretch()
        form.addRow(_("Rotate:"), rot)
        self.sl_zoom = self._slider(25, 400, 100)
        form.addRow(_("Zoom:"), self.sl_zoom)
        self.sl_x = self._slider(0, 100, 50)
        form.addRow(_("Horizontal:"), self.sl_x)
        self.sl_y = self._slider(0, 100, 50)
        form.addRow(_("Vertical:"), self.sl_y)
        bg = QHBoxLayout()
        self.btn_bg = QPushButton(_("Black"))
        self.btn_bg.clicked.connect(self._pick_bg)
        bg.addWidget(self.btn_bg)
        bg.addStretch()
        form.addRow(_("Background:"), bg)
        self.cb_dither = QCheckBox(_("Dithering"))
        self.cb_dither.setToolTip(_("Dithering (smoother gradients on the 16-bit display)"))
        self.cb_dither.toggled.connect(self._changed)
        form.addRow(self.cb_dither)
        found = QPushButton(QIcon.fromTheme("contact-new"), _("Found-it template…"))
        found.setToolTip(_("Wallpaper with your contact details in case the MiixKey gets lost"))
        found.clicked.connect(self.found_template)
        form.addRow(found)
        reset = QPushButton(QIcon.fromTheme("edit-undo"), _("Reset"))
        reset.clicked.connect(self._reset)
        form.addRow(reset)
        right.addWidget(box)

        dev = QGroupBox(_("Device"))
        dl = QVBoxLayout(dev)
        self.lbl_dev = QLabel()
        self.lbl_dev.setWordWrap(True)
        dl.addWidget(self.lbl_dev)
        r2 = FlowLayout()
        self.btn_deploy = QPushButton(QIcon.fromTheme("document-send"), _("Transfer to device"))
        self.btn_deploy.clicked.connect(self.deploy)
        self.btn_save = QPushButton(QIcon.fromTheme("document-save-as"), _("Save as file…"))
        self.btn_save.clicked.connect(self.save_file)
        self.btn_show = QPushButton(QIcon.fromTheme("view-preview"), _("Show current"))
        self.btn_show.clicked.connect(self.show_device)
        for x in (self.btn_deploy, self.btn_save, self.btn_show):
            r2.addWidget(x)
        r2.addStretch()
        dl.addLayout(r2)
        hint = QLabel(_("Then enable <i>Settings → Custom Background</i> on the device and restart (firmware ≥ 1.4.1). An existing wallpaper is backed up first."))
        hint.setWordWrap(True)
        dl.addWidget(hint)
        right.addWidget(dev)
        right.addStretch()
        lay.addLayout(right, 1)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._render)
        self.refresh()
        QTimer.singleShot(0, self.fill_gallery)

    # ------------------------------------------------------------ gallery
    def fill_gallery(self) -> None:
        self.gallery.clear()
        for g in wp.gallery():
            img = QImage(str(g.path))
            if img.isNull():
                continue
            thumb = QPixmap.fromImage(img.scaled(72, 96, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                                 Qt.TransformationMode.SmoothTransformation)).copy(0, 0, 72, 96)
            it = QListWidgetItem(QIcon(thumb), g.title)
            it.setData(Qt.ItemDataRole.UserRole, str(g.path))
            it.setToolTip(f"{g.title} – {'mitgeliefert' if g.builtin else g.path}  ({img.width()}×{img.height()})")
            self.gallery.addItem(it)

    def open_user_dir(self) -> None:
        d = wp.user_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))
        self.win.statusBar().showMessage(_("Put your own images here: {d}").format(d=d), 10000)

    # ------------------------------------------------------------ helpers
    def _slider(self, lo: int, hi: int, val: int) -> QSlider:
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(lo, hi)
        s.setValue(val)
        s.valueChanged.connect(self._changed)
        return s

    def storage(self):
        monitor = getattr(self.win, "monitor", None)
        return monitor.snapshot.storage if monitor else None

    def refresh(self) -> None:
        s = self.storage()
        self.btn_deploy.setEnabled(bool(s and self.result))
        self.btn_save.setEnabled(bool(self.result))
        self.btn_show.setEnabled(bool(s and (s.root / wp.FILE_NAME).exists()))
        if not s:
            self.lbl_dev.setText(_("Drive not mounted – enable USB mode on the device."))
            return
        target = s.root / wp.FILE_NAME
        if target.exists():
            try:
                self.lbl_dev.setText(_("On the device: {wp_inspect_target_read_b}").format(wp_inspect_target_read_b=wp.inspect(target.read_bytes()).message))
            except OSError as exc:
                self.lbl_dev.setText(_("wallpaper.bin not readable: {exc}").format(exc=exc))
        else:
            self.lbl_dev.setText(_("There is no wallpaper.bin on the device yet."))

    def _changed(self, *_x):
        self.crop.fit = self.cmb_fit.currentData()
        self.crop.zoom = self.sl_zoom.value() / 100
        self.crop.center_x = self.sl_x.value() / 100
        self.crop.center_y = self.sl_y.value() / 100
        if self.image is not None:
            self._timer.start()

    def _rotate(self, delta: int) -> None:
        self.crop.rotation = (self.crop.rotation + delta) % 360
        self._changed()

    def _pick_bg(self) -> None:
        c = QColorDialog.getColor(QColor(*self.crop.background), self, _("Background colour"))
        if c.isValid():
            self.crop.background = (c.red(), c.green(), c.blue())
            self.btn_bg.setText(c.name())
            self._changed()

    def _reset(self) -> None:
        self.crop = wp.Crop()
        for s, v in ((self.sl_zoom, 100), (self.sl_x, 50), (self.sl_y, 50)):
            s.blockSignals(True)
            s.setValue(v)
            s.blockSignals(False)
        self.cmb_fit.setCurrentIndex(0)
        self.btn_bg.setText(_("Black"))
        self._changed()

    def _show(self, img: QImage) -> None:
        self.preview.setPixmap(QPixmap.fromImage(img).scaled(
            wp.WIDTH // 2, wp.HEIGHT // 2, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))

    # ------------------------------------------------------------ actions
    def load(self, path: Path) -> None:
        img = QImage(str(path))
        if img.isNull():
            self.win.error("Wallpaper", _("{path_name} is not a readable image.").format(path_name=path.name))
            return
        self.image, self.source = img, path
        self.lbl_file.setText(f"{path.name}  ({img.width()}×{img.height()})")
        self._changed()

    def pick(self) -> None:
        f, _x = QFileDialog.getOpenFileName(self, _("Choose image"), str(Path.home() / _("Images")), IMAGE_FILTER)
        if f:
            self.load(Path(f))

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls() or e.mimeData().hasImage():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            self.load(Path(e.mimeData().urls()[0].toLocalFile()))
        elif e.mimeData().hasImage():
            self.image, self.source = QImage(e.mimeData().imageData()), None
            self.lbl_file.setText(_("Pasted image ({self_image_width}×{self_image_height})").format(self_image_width=self.image.width(), self_image_height=self.image.height()))
            self._changed()

    def _render(self) -> None:
        if self.image is None:
            return
        try:
            rgba = wp.qimage_rgba(wp.render(self.image, self.crop))
            self.result = wp.rgba_to_bin(rgba, self.cb_dither.isChecked())
            self._show(wp.preview_qimage(self.result))
        except wp.WallpaperError as exc:
            self.win.error("Wallpaper", str(exc))
            self.result = None
        self.refresh()

    def found_template(self) -> None:
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout as Form, QLineEdit
        dlg = QDialog(self)
        dlg.setWindowTitle(_("Found-it wallpaper"))
        form = Form(dlg)
        ed = {k: QLineEdit(v) for k, v in (("heading", _("Found it?")), ("name", ""), ("phone", ""), ("email", ""),
                                            ("message", _("Please get in touch – reward guaranteed.")))}
        for k, label in (("heading", _("Heading:")), ("name", _("Name:")), ("phone", _("Phone:")),
                         ("email", _("E-mail:")), ("message", _("Message:"))):
            form.addRow(label, ed[k])
        cb_qr = QCheckBox(_("Show QR code with contact (vCard)"))
        cb_qr.setChecked(wp.qr_matrix("x") is not None)
        cb_qr.setEnabled(cb_qr.isChecked())
        cmb_bg = QComboBox()
        cmb_bg.addItem(_("Gradient (no image)"), None)
        if self.image is not None:
            cmb_bg.addItem(_("Current image"), "__current__")
        for g in wp.gallery():
            cmb_bg.addItem((_("Template: ") if g.builtin else _("Own: ")) + g.title, str(g.path))
        cmb_bg.addItem(_("Choose another image…"), "__pick__")
        if self.image is not None:
            cmb_bg.setCurrentIndex(1)
        picked: dict[str, QImage] = {}

        def bg_changed(_i: int) -> None:
            if cmb_bg.currentData() != "__pick__":
                return
            f, _x = QFileDialog.getOpenFileName(dlg, _("Choose background image"), str(wp.user_dir()), IMAGE_FILTER)
            img = QImage(f) if f else QImage()
            if img.isNull():
                cmb_bg.setCurrentIndex(0)
                return
            picked["img"] = img
            cmb_bg.blockSignals(True)
            cmb_bg.insertItem(cmb_bg.count() - 1, _("Chosen: ") + Path(f).name, "__picked__")
            cmb_bg.setCurrentIndex(cmb_bg.count() - 2)
            cmb_bg.blockSignals(False)

        cmb_bg.currentIndexChanged.connect(bg_changed)
        sl_dim = QSlider(Qt.Orientation.Horizontal)
        sl_dim.setRange(30, 95)
        sl_dim.setValue(75)
        sl_dim.setToolTip(_("How much the image is darkened – so that the text stays readable"))
        form.addRow(cb_qr)
        form.addRow(_("Background:"), cmb_bg)
        form.addRow(_("Darken:"), sl_dim)
        note = QLabel(_("The wallpaper is visible to anyone holding the device – only enter contact details you want to reveal for this (e.g. a separate e-mail address)."))
        note.setWordWrap(True)
        form.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = {k: e.text().strip() for k, e in ed.items()}
        if not (v["name"] or v["phone"] or v["email"]):
            self.win.error(_("Found it"), _("Please enter at least one contact detail."))
            return
        lines = [v["name"], v["phone"], v["email"], "", v["message"]]
        qr = wp.vcard(v["name"] or "MiixKey-Besitzer", v["phone"], v["email"]) if cb_qr.isChecked() else None
        data = cmb_bg.currentData()
        if data == "__current__":
            base = self.image
        elif data == "__picked__":
            base = picked.get("img")
        elif data:
            base = QImage(data)
        else:
            base = None
        img = wp.found_image(v["heading"], lines, qr, base, dim=int(sl_dim.value() * 255 / 100))
        self._reset()
        self.image, self.source = img, None
        self.lbl_file.setText(_("Found-it template"))
        self._changed()

    def deploy(self) -> None:
        s = self.storage()
        if not s or not self.result:
            return
        data = self.result

        def done(res):
            target, backup = res
            os.sync()
            self.win.notify(_("Wallpaper transferred"),
                            _("Enable Settings → Custom Background on the device and restart.")
                            + (_(" Old wallpaper backed up.") if backup else ""))
            self.refresh()

        tasks.run(lambda: wp.deploy(data, s.root), done, lambda m: self.win.error("Wallpaper", m))

    def save_file(self) -> None:
        if not self.result:
            return
        f, _x = QFileDialog.getSaveFileName(self, _("Save wallpaper.bin"), str(Path.home() / wp.FILE_NAME),
                                           "MiixKey-Wallpaper (*.bin)")
        if f:
            Path(f).write_bytes(self.result)
            self.win.statusBar().showMessage(_("Saved: {f}").format(f=f), 6000)

    def show_device(self) -> None:
        s = self.storage()
        if not s:
            return
        try:
            data = (s.root / wp.FILE_NAME).read_bytes()
            self._show(wp.preview_qimage(data))
            self.lbl_file.setText(_("Showing: current wallpaper.bin from the device"))
        except (OSError, wp.WallpaperError) as exc:
            QMessageBox.information(self, "Wallpaper", _("Cannot be shown: {exc}").format(exc=exc))
from .style import FlowLayout
