"""MiixKey custom wallpaper (firmware ≥ 1.4.1).

Format (as written by the vendor app for MiixKey v2): ``wallpaper.bin`` in the
drive root, LVGL v9 image, portrait 480×640, colour format RGB565 (0x12),
pixels little-endian, preceded by a 12-byte header:

    19 12 00 00 | width u16 | height u16 | stride u16 | 00 00

Alpha is composited over black. On the device: Settings → Custom Background,
then restart.
"""

from __future__ import annotations

import os
import shutil
import struct
import time
from dataclasses import dataclass
from pathlib import Path

from .settings import data_dir
from .i18n import _

WIDTH, HEIGHT = 480, 640
HEADER_BYTES = 12
PIXEL_BYTES = WIDTH * HEIGHT * 2
FILE_BYTES = HEADER_BYTES + PIXEL_BYTES
FILE_NAME = "wallpaper.bin"
MAGIC, CF_RGB565 = 0x19, 0x12

# 4×4 Bayer matrix, scaled to the RGB565 quantisation steps
_BAYER = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)


class WallpaperError(Exception):
    pass


@dataclass
class Crop:
    fit: str = "cover"         # "cover" fills the screen, "contain" shows the whole image
    rotation: int = 0          # 0, 90, 180, 270 (clockwise)
    zoom: float = 1.0          # relative to the fit scale
    center_x: float = 0.5      # 0..1, which part of the image is centred
    center_y: float = 0.5
    background: tuple[int, int, int] = (0, 0, 0)


def header() -> bytes:
    return struct.pack("<BBHHHHH", MAGIC, CF_RGB565, 0, WIDTH, HEIGHT, WIDTH * 2, 0)


def rgba_to_bin(rgba: bytes, dither: bool = False) -> bytes:
    """Encode exactly WIDTH×HEIGHT RGBA8888 pixels (row-major) to a wallpaper.bin."""
    if len(rgba) != WIDTH * HEIGHT * 4:
        raise WallpaperError(_("Expected {width}×{height} RGBA pixels").format(width=WIDTH, height=HEIGHT))
    out = bytearray(header())
    out.extend(b"\0" * PIXEL_BYTES)
    o = HEADER_BYTES
    i = 0
    for y in range(HEIGHT):
        brow = (y & 3) * 4
        for x in range(WIDTH):
            r, g, b, a = rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3]
            i += 4
            if a != 255:
                r = (r * a + 127) // 255
                g = (g * a + 127) // 255
                b = (b * a + 127) // 255
            if dither:
                t = _BAYER[brow + (x & 3)]
                r = min(255, r + (t >> 1))       # 5-bit step = 8 → threshold 0..7
                g = min(255, g + (t >> 2))       # 6-bit step = 4 → threshold 0..3
                b = min(255, b + (t >> 1))
            v = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
            out[o] = v & 0xFF
            out[o + 1] = v >> 8
            o += 2
    return bytes(out)


@dataclass
class Inspection:
    valid: bool
    kind: str
    message: str


def inspect(data: bytes) -> Inspection:
    if len(data) == PIXEL_BYTES and (not data or data[0] != MAGIC):
        return Inspection(False, "legacy", _("Old format without header (614 400 bytes) – please convert again"))
    if len(data) < HEADER_BYTES:
        return Inspection(False, "short", _("File too short"))
    magic, cf, flags, w, h, stride, reserved = struct.unpack("<BBHHHHH", data[:HEADER_BYTES])
    if magic != MAGIC or flags or reserved:
        return Inspection(False, "header", _("No valid LVGL header"))
    if cf != CF_RGB565:
        return Inspection(False, "format", _("Colour format 0x{cf:02X} instead of RGB565").format(cf=cf))
    if (w, h) != (WIDTH, HEIGHT):
        return Inspection(False, "size", _("{w}×{h} instead of {width}×{height} (portrait)").format(w=w, h=h, width=WIDTH, height=HEIGHT))
    if stride != WIDTH * 2:
        return Inspection(False, "stride", _("Wrong row length"))
    if len(data) != FILE_BYTES:
        return Inspection(False, "length", _("{len_data} bytes instead of {file_bytes}").format(len_data=len(data), file_bytes=FILE_BYTES))
    return Inspection(True, "v2", _("Valid MiixKey wallpaper (480×640, RGB565)"))


def bin_to_rgb888(data: bytes) -> bytes:
    """Decode a valid wallpaper.bin to RGB888 (for previews)."""
    if not inspect(data).valid:
        raise WallpaperError(inspect(data).message)
    px = memoryview(data)[HEADER_BYTES:]
    out = bytearray(WIDTH * HEIGHT * 3)
    j = 0
    for i in range(0, PIXEL_BYTES, 2):
        v = px[i] | (px[i + 1] << 8)
        r, g, b = (v >> 11) & 0x1F, (v >> 5) & 0x3F, v & 0x1F
        out[j] = (r << 3) | (r >> 2)
        out[j + 1] = (g << 2) | (g >> 4)
        out[j + 2] = (b << 3) | (b >> 2)
        j += 3
    return bytes(out)


# ---------------------------------------------------------------- image ops
def render(image, crop: Crop):
    """Return a WIDTH×HEIGHT QImage (RGBA8888) of `image` placed according to `crop`."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QTransform

    if image.isNull():
        raise WallpaperError(_("Image could not be read"))
    src = image
    if crop.rotation % 360:
        src = image.transformed(QTransform().rotate(crop.rotation % 360),
                                Qt.TransformationMode.SmoothTransformation)
    sw, sh = src.width(), src.height()
    contain = min(WIDTH / sw, HEIGHT / sh)
    cover = max(WIDTH / sw, HEIGHT / sh)
    scale = (cover if crop.fit == "cover" else contain) * max(crop.zoom, 0.05)
    dw, dh = sw * scale, sh * scale
    # position so that (center_x, center_y) of the image is in the middle of the screen,
    # but never leave black borders in cover mode when zoom ≥ 1
    x = WIDTH / 2 - crop.center_x * dw
    y = HEIGHT / 2 - crop.center_y * dh
    if crop.fit == "cover" and crop.zoom >= 1:
        x = min(0, max(WIDTH - dw, x))
        y = min(0, max(HEIGHT - dh, y))
    out = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGBA8888)
    out.fill(QColor(*crop.background))
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawImage(QRectF(QPointF(x, y), QPointF(x + dw, y + dh)), src)
    p.end()
    return out


def qimage_rgba(img) -> bytes:
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    if img.width() != WIDTH or img.height() != HEIGHT:
        raise WallpaperError(_("wrong image size"))
    bpl = img.bytesPerLine()
    raw = bytes(img.constBits())
    if bpl == WIDTH * 4:
        return raw[:WIDTH * HEIGHT * 4]
    return b"".join(raw[y * bpl:y * bpl + WIDTH * 4] for y in range(HEIGHT))


def preview_qimage(data: bytes):
    """QImage showing exactly what the device displays for this wallpaper.bin."""
    from PySide6.QtGui import QImage
    rgb = bin_to_rgb888(data)
    return QImage(rgb, WIDTH, HEIGHT, WIDTH * 3, QImage.Format.Format_RGB888).copy()


def convert_file(path: Path, crop: Crop | None = None, dither: bool = False) -> bytes:
    from PySide6.QtGui import QImage
    img = QImage(str(path))
    if img.isNull():
        raise WallpaperError(_("{path_name} is not a readable image").format(path_name=path.name))
    return rgba_to_bin(qimage_rgba(render(img, crop or Crop())), dither)


# ------------------------------------------------------------- device I/O
def backup_dir() -> Path:
    d = data_dir() / "backups" / "wallpaper"
    d.mkdir(parents=True, exist_ok=True)
    return d


def deploy(data: bytes, root: Path) -> tuple[Path, Path | None]:
    """Write wallpaper.bin to the drive (backing up a previous one). Returns (target, backup)."""
    if not inspect(data).valid:
        raise WallpaperError(inspect(data).message)
    target = root / FILE_NAME
    backup = None
    if target.exists():
        backup = backup_dir() / f"{time.strftime('%Y%m%d-%H%M%S')}-{FILE_NAME}"
        shutil.copy2(target, backup)
    from .config import atomic_write
    atomic_write(target, data)
    if target.read_bytes() != data:
        raise WallpaperError(_("Verification after writing failed"))
    return target, backup


# ---------------------------------------------------------------- gallery
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
USER_DIR_NAME = "MiixKey-Wallpapers"          # language-neutral: the folder must not move when the language changes
LEGACY_USER_DIR_NAMES = ("MiixKey-Hintergründe",)   # created by 0.20.x – still used if present
README_NAME = "README.txt"
README = _("Own backgrounds for the MiixKey\n===============================\n\nImages in this folder appear in the MiixKey app under “Wallpaper” → Templates\nand as background of the found-it template.\n\nIdeal: {width} × {height} pixels, portrait (aspect ratio 3:4).\n- Larger images with the same ratio work well too (e.g. 960 × 1280) – they\n  are scaled down. Other formats are cropped or fitted.\n- The display shows 16-bit colours (RGB565): strong colours and clear shapes\n  work best; for soft gradients enable “Dithering” in the app.\n- Formats: PNG, JPG, WebP, BMP, GIF.\n").format(width=WIDTH, height=HEIGHT)


def builtin_dir() -> Path:
    return Path(__file__).resolve().parent / "data" / "wallpapers"


def user_dir(create: bool = True) -> Path:
    """Folder the user can fill with own backgrounds (inside the XDG pictures folder)."""
    import subprocess
    base = ""
    try:
        base = subprocess.run(["xdg-user-dir", "PICTURES"], capture_output=True, text=True,
                              timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    root = Path(base) if base and Path(base) != Path.home() else Path.home() / _("Images")
    d = next((root / n for n in LEGACY_USER_DIR_NAMES if (root / n).is_dir()), root / USER_DIR_NAME)
    if create:
        try:
            d.mkdir(parents=True, exist_ok=True)
            readme = d / README_NAME
            if not readme.exists():
                readme.write_text(README, encoding="utf-8")
        except OSError:
            pass
    return d


@dataclass
class GalleryItem:
    path: Path
    title: str
    builtin: bool


BUILTIN_TITLES = {"polarlicht.png": _("Aurora"), "platine.png": _("Circuit board"), "kristall.png": _("Crystal")}


def gallery(user: Path | None = None) -> list[GalleryItem]:
    out = [GalleryItem(p, BUILTIN_TITLES.get(p.name, p.stem), True)
           for p in sorted(builtin_dir().iterdir(), key=lambda p: p.name.lower())
           if p.suffix.lower() in IMAGE_SUFFIXES]
    d = user if user is not None else user_dir()
    try:
        files = sorted((p for p in d.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
                        and not p.name.startswith(".")), key=lambda p: p.name.lower())
    except OSError:
        files = []
    out += [GalleryItem(p, p.stem, False) for p in files]
    return out


# ---------------------------------------------------------------- "found it?" wallpaper
def vcard(name: str, phone: str, email: str) -> str:
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", " ")
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{esc(name)}", f"N:{esc(name)};;;;"]
    if phone:
        lines.append(f"TEL;TYPE=CELL:{esc(phone)}")
    if email:
        lines.append(f"EMAIL:{esc(email)}")
    lines.append("END:VCARD")
    return "\n".join(lines)


def qr_matrix(text: str) -> list[list[bool]] | None:
    """QR modules via python3-qrcode (optional dependency); None if unavailable."""
    try:
        import qrcode
    except ImportError:
        return None
    qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(text)
    qr.make(fit=True)
    return qr.get_matrix()


def found_image(heading: str, lines: list[str], qr_text: str | None = None, base=None, dim: int = 190):
    """Render a 480×640 'If found, please contact' wallpaper as QImage."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter

    img = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGBA8888)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    if base is not None and not base.isNull():
        p.drawImage(0, 0, render(base, Crop("cover")))
        p.fillRect(img.rect(), QColor(0, 0, 0, max(0, min(255, dim))))
    else:
        g = QLinearGradient(0, 0, 0, HEIGHT)
        g.setColorAt(0, QColor("#16222a"))
        g.setColorAt(1, QColor("#3a6073"))
        p.fillRect(img.rect(), g)
    margin = 32
    f = QFont()
    f.setPixelSize(46)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#ffffff"))
    top = 70
    p.drawText(QRectF(margin, top, WIDTH - 2 * margin, 70), Qt.AlignmentFlag.AlignHCenter, heading)
    f.setPixelSize(24)
    f.setBold(False)
    p.setFont(f)
    y = top + 90
    for line in [x for x in lines if x.strip()]:
        rect = QRectF(margin, y, WIDTH - 2 * margin, 200)
        used = p.boundingRect(rect, Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap, line)
        p.drawText(rect, Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap, line)
        y += used.height() + 12
    matrix = qr_matrix(qr_text) if qr_text else None
    if matrix:
        n = len(matrix)
        size = min(220, HEIGHT - y - 40)
        if size >= n * 2:
            cell = size // n
            size = cell * n
            x0, y0 = (WIDTH - size) // 2, HEIGHT - size - 40
            p.fillRect(x0 - 8, y0 - 8, size + 16, size + 16, QColor("white"))
            for r, row in enumerate(matrix):
                for c, on in enumerate(row):
                    if on:
                        p.fillRect(x0 + c * cell, y0 + r * cell, cell, cell, QColor("black"))
    p.end()
    return img
