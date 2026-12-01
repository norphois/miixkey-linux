import os

import pytest

from miixkey import wallpaper as wp

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def solid(r, g, b, a=255) -> bytes:
    return bytes([r, g, b, a]) * (wp.WIDTH * wp.HEIGHT)


def test_header_matches_vendor_layout():
    assert wp.header() == bytes([0x19, 0x12, 0, 0, 0xE0, 0x01, 0x80, 0x02, 0xC0, 0x03, 0, 0])


def test_encode_colors_little_endian():
    data = wp.rgba_to_bin(solid(255, 0, 0))
    assert len(data) == wp.FILE_BYTES
    assert data[12:14] == bytes([0x00, 0xF8])          # red = 0xF800 little-endian
    assert wp.rgba_to_bin(solid(0, 255, 0))[12:14] == bytes([0xE0, 0x07])
    assert wp.rgba_to_bin(solid(0, 0, 255))[12:14] == bytes([0x1F, 0x00])
    # alpha is composited over black (half-transparent white → mid grey)
    v = int.from_bytes(wp.rgba_to_bin(solid(255, 255, 255, 128))[12:14], "little")
    assert (v >> 11) == 128 >> 3


def test_inspect_and_decode_roundtrip():
    data = wp.rgba_to_bin(solid(255, 255, 255))
    assert wp.inspect(data).valid
    assert wp.bin_to_rgb888(data)[:3] == b"\xff\xff\xff"
    assert wp.inspect(data[:-2]).kind == "length"
    assert wp.inspect(b"\x00" * wp.PIXEL_BYTES).kind == "legacy"
    bad = bytearray(data)
    bad[1] = 0x10
    assert wp.inspect(bytes(bad)).kind == "format"


def test_dither_changes_only_within_one_step():
    flat = wp.rgba_to_bin(solid(100, 100, 100))
    dith = wp.rgba_to_bin(solid(100, 100, 100), dither=True)
    assert flat != dith
    for i in range(12, 12 + 64, 2):
        a = int.from_bytes(flat[i:i + 2], "little")
        b = int.from_bytes(dith[i:i + 2], "little")
        assert abs((a >> 11) - (b >> 11)) <= 1


def test_render_and_convert_image(tmp_path):
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    img = QImage(1000, 500, QImage.Format.Format_RGB32)    # landscape
    img.fill(QColor(0, 0, 255))
    for x in range(500):
        for y in range(500):
            img.setPixelColor(x, y, QColor(255, 0, 0))   # left half red
    path = tmp_path / "pic.png"
    img.save(str(path))
    # cover: fills the screen, centred → both colours visible, no black
    out = wp.render(QImage(str(path)), wp.Crop("cover"))
    assert (out.width(), out.height()) == (wp.WIDTH, wp.HEIGHT)
    assert out.pixelColor(0, 320).red() > 200 and out.pixelColor(479, 320).blue() > 200
    # contain: whole image, black bars top and bottom
    out = wp.render(QImage(str(path)), wp.Crop("contain"))
    assert out.pixelColor(240, 5).value() == 0
    # rotation 90°: landscape becomes portrait; red (left) ends up on top
    out = wp.render(QImage(str(path)), wp.Crop("contain", rotation=90))
    assert out.pixelColor(240, 100).red() > 200
    data = wp.convert_file(path)
    assert wp.inspect(data).valid


def test_deploy_backs_up(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    drive = tmp_path / "drive"
    drive.mkdir()
    (drive / wp.FILE_NAME).write_bytes(b"old")
    data = wp.rgba_to_bin(solid(1, 2, 3))
    target, backup = wp.deploy(data, drive)
    assert target.read_bytes() == data and backup.read_bytes() == b"old"
    with pytest.raises(wp.WallpaperError):
        wp.deploy(b"junk", drive)



def test_found_wallpaper_with_qr(tmp_path):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    card = wp.vcard("Max; Muster", "+41 79 000 00 00", "max@example.org")
    assert "FN:Max\\; Muster" in card and "TEL;TYPE=CELL:+41 79 000 00 00" in card
    img = wp.found_image("Gefunden?", ["Max Muster", "+41 79 000 00 00"], card)
    assert (img.width(), img.height()) == (wp.WIDTH, wp.HEIGHT)
    if wp.qr_matrix("x") is not None:   # QR area: white quiet zone near the bottom centre
        assert img.pixelColor(wp.WIDTH // 2 - 100, wp.HEIGHT - 45).lightness() in (0, 255)
    assert wp.inspect(wp.rgba_to_bin(wp.qimage_rgba(img))).valid
