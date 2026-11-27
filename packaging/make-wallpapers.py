#!/usr/bin/env python3
"""Draw the built-in MiixKey wallpapers (480×640) into src/miixkey/data/wallpapers/.

Reproducible (fixed random seeds); run from the repository root:
    QT_QPA_PLATFORM=offscreen python3 packaging/make-wallpapers.py
Colours are chosen to survive the device's 16-bit (RGB565) display.
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPolygonF, QRadialGradient)

W, H = 480, 640
OUT = Path(__file__).resolve().parent.parent / "src" / "miixkey" / "data" / "wallpapers"


def canvas() -> tuple[QImage, QPainter]:
    img = QImage(W, H, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return img, p


def stars(p: QPainter, rnd: random.Random, n: int, max_y: float) -> None:
    for _ in range(n):
        x, y = rnd.uniform(0, W), rnd.uniform(0, max_y) ** 1.15 / max_y ** 0.15
        r = rnd.choice((0.6, 0.8, 1.0, 1.4))
        a = rnd.randint(110, 255)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, a))
        p.drawEllipse(QPointF(x, y), r, r)


def ridge(rnd: random.Random, base: float, amp: float, rough: float) -> QPainterPath:
    path = QPainterPath(QPointF(0, H))
    y = base
    pts = []
    x = 0.0
    while x <= W + 20:
        y = base - amp * (0.5 + 0.5 * math.sin(x / 70 + rnd.random())) - rnd.uniform(0, rough)
        pts.append(QPointF(x, y))
        x += rnd.uniform(18, 42)
    for pt in pts:
        path.lineTo(pt)
    path.lineTo(W, H)
    path.closeSubpath()
    return path


# ------------------------------------------------------------------ 1: Polarlicht
def aurora() -> QImage:
    rnd = random.Random(7)
    img, p = canvas()
    sky = QLinearGradient(0, 0, 0, H)
    sky.setColorAt(0.0, QColor("#020818"))
    sky.setColorAt(0.55, QColor("#0a2340"))
    sky.setColorAt(1.0, QColor("#0d3b4f"))
    p.fillRect(img.rect(), sky)
    stars(p, rnd, 170, H * 0.62)

    # aurora curtains: many thin translucent vertical strokes along wavy bands
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    for band, (col, y0, amp, phase) in enumerate(((QColor(40, 255, 160), 210, 60, 0.0),
                                                   (QColor(90, 200, 255), 170, 45, 1.7),
                                                   (QColor(190, 90, 255), 135, 35, 3.1))):
        for i in range(0, W + 1, 2):
            x = i
            y = y0 + amp * math.sin(x / 95 + phase) + 18 * math.sin(x / 31 + band)
            height = 120 + 70 * (0.5 + 0.5 * math.sin(x / 57 + phase * 2))
            g = QLinearGradient(x, y - height, x, y + 10)
            c = QColor(col)
            c.setAlpha(0)
            g.setColorAt(0, c)
            c.setAlpha(int(48 + 34 * (0.5 + 0.5 * math.sin(x / 13 + band))))
            g.setColorAt(0.85, c)
            c.setAlpha(0)
            g.setColorAt(1, c)
            p.setPen(QPen(QBrush(g), 2.2))
            p.drawLine(QPointF(x, y - height), QPointF(x, y + 10))
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    # mountains in three layers
    for base, amp, rough, col in ((470, 120, 40, "#0b2236"), (520, 90, 30, "#081a2a"), (575, 60, 18, "#04101b")):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(col))
        p.drawPath(ridge(rnd, base, amp, rough))
    # lake shimmer
    for _ in range(40):
        x, y = rnd.uniform(0, W), rnd.uniform(600, 636)
        p.setPen(QPen(QColor(80, 230, 180, rnd.randint(40, 110)), 1.2))
        p.drawLine(QPointF(x, y), QPointF(x + rnd.uniform(8, 30), y))
    p.end()
    return img


# ------------------------------------------------------------------ 2: Platine
def circuit() -> QImage:
    rnd = random.Random(42)
    img, p = canvas()
    bg = QRadialGradient(W / 2, H / 2 - 20, 420)
    bg.setColorAt(0, QColor("#0c2a22"))
    bg.setColorAt(1, QColor("#03100c"))
    p.fillRect(img.rect(), bg)
    # fine grid
    p.setPen(QPen(QColor(40, 120, 90, 40), 1))
    for x in range(0, W, 16):
        p.drawLine(x, 0, x, H)
    for y in range(0, H, 16):
        p.drawLine(0, y, W, y)

    cx, cy = W / 2, H / 2 - 20
    gold, cyan = QColor("#f2c14e"), QColor("#36e2c8")
    # traces from the edges towards the emblem, with 45° bends
    for i in range(46):
        side = rnd.choice("tblr")
        if side in "tb":
            x, y = rnd.randrange(16, W - 16, 16), (0 if side == "t" else H)
        else:
            x, y = (0 if side == "l" else W), rnd.randrange(16, H - 16, 16)
        pts = [QPointF(x, y)]
        for _ in range(rnd.randint(2, 4)):
            dx, dy = cx - x, cy - y
            dist = math.hypot(dx, dy)
            if dist < 120:
                break
            step = rnd.uniform(40, 110)
            if rnd.random() < 0.5:          # straight
                if abs(dx) > abs(dy):
                    x += math.copysign(step, dx)
                else:
                    y += math.copysign(step, dy)
            else:                            # diagonal
                x += math.copysign(step * 0.7, dx)
                y += math.copysign(step * 0.7, dy)
            pts.append(QPointF(x, y))
        col = gold if i % 3 else cyan
        glow = QColor(col)
        glow.setAlpha(50)
        p.setPen(QPen(glow, 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QPolygonF(pts))
        p.setPen(QPen(col, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QPolygonF(pts))
        end = pts[-1]
        p.setBrush(QColor("#03100c"))
        p.drawEllipse(end, 5, 5)
    # chips
    for _ in range(7):
        w, h = rnd.choice(((48, 32), (32, 48), (40, 40)))
        x, y = rnd.uniform(20, W - 70), rnd.choice((rnd.uniform(20, 160), rnd.uniform(460, H - 70)))
        p.setPen(QPen(QColor(120, 140, 130), 1.5))
        p.setBrush(QColor("#111a17"))
        p.drawRoundedRect(QRectF(x, y, w, h), 3, 3)
        p.setPen(QPen(QColor(180, 180, 170), 2))
        for k in range(4, int(w) - 2, 8):
            p.drawLine(QPointF(x + k, y - 4), QPointF(x + k, y))
            p.drawLine(QPointF(x + k, y + h), QPointF(x + k, y + h + 4))

    # emblem: glowing key in a ring
    halo = QRadialGradient(cx, cy, 150)
    halo.setColorAt(0, QColor(54, 226, 200, 90))
    halo.setColorAt(1, QColor(54, 226, 200, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(halo)
    p.drawEllipse(QPointF(cx, cy), 150, 150)
    p.setBrush(QColor("#03100c"))
    p.setPen(QPen(cyan, 4))
    p.drawEllipse(QPointF(cx, cy), 96, 96)
    key = QPainterPath()
    key.addEllipse(QPointF(cx - 34, cy), 26, 26)
    key.addRect(QRectF(cx - 10, cy - 7, 74, 14))
    key.addRect(QRectF(cx + 40, cy + 7, 10, 18))
    key.addRect(QRectF(cx + 56, cy + 7, 8, 12))
    hole = QPainterPath()
    hole.addEllipse(QPointF(cx - 34, cy), 10, 10)
    key = key.simplified().subtracted(hole)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gold)
    p.drawPath(key)
    p.end()
    return img


# ------------------------------------------------------------------ 3: Kristall (low poly)
def crystal() -> QImage:
    rnd = random.Random(2026)
    img, p = canvas()
    cols, rows = 9, 12
    cw, ch = W / cols, H / rows
    pts = [[QPointF(min(W, max(0, c * cw + (rnd.uniform(-0.38, 0.38) * cw if 0 < c < cols else 0))),
                    min(H, max(0, r * ch + (rnd.uniform(-0.38, 0.38) * ch if 0 < r < rows else 0))))
            for c in range(cols + 1)] for r in range(rows + 1)]
    stops = [(0.0, QColor("#1b0f3a")), (0.35, QColor("#5b1f73")), (0.65, QColor("#c2366a")),
             (0.85, QColor("#f0784a")), (1.0, QColor("#f7c56a"))]

    def colour(x: float, y: float) -> QColor:
        t = min(1.0, max(0.0, 0.75 * y / H + 0.25 * x / W))
        for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
            if t <= t1:
                f = (t - t0) / (t1 - t0)
                return QColor(int(c0.red() + (c1.red() - c0.red()) * f),
                              int(c0.green() + (c1.green() - c0.green()) * f),
                              int(c0.blue() + (c1.blue() - c0.blue()) * f))
        return stops[-1][1]

    light = (-0.6, -0.8)
    for r in range(rows):
        for c in range(cols):
            a, b, d, e = pts[r][c], pts[r][c + 1], pts[r + 1][c], pts[r + 1][c + 1]
            tris = ((a, b, e), (a, e, d)) if (r + c) % 2 else ((a, b, d), (b, e, d))
            for t in tris:
                mx = sum(q.x() for q in t) / 3
                my = sum(q.y() for q in t) / 3
                col = colour(mx, my)
                # facet shading from a fake light direction
                nx = (t[1].y() - t[0].y()) - (t[2].y() - t[0].y())
                ny = (t[2].x() - t[0].x()) - (t[1].x() - t[0].x())
                n = math.hypot(nx, ny) or 1
                shade = (nx * light[0] + ny * light[1]) / n
                col = col.lighter(int(100 + 18 * shade + rnd.uniform(-6, 6))) if shade >= 0 else \
                    col.darker(int(100 - 18 * shade + rnd.uniform(-6, 6)))
                p.setPen(QPen(col, 0.8))
                p.setBrush(col)
                p.drawPolygon(QPolygonF(list(t)))
    # a faceted gem in the middle
    gx, gy = W / 2, H * 0.42
    top = [QPointF(gx - 90, gy - 20), QPointF(gx - 45, gy - 62), QPointF(gx + 45, gy - 62),
           QPointF(gx + 90, gy - 20)]
    tip = QPointF(gx, gy + 110)
    facets = [((top[0], top[1], QPointF(gx - 30, gy - 20)), "#bfe9ff"),
              ((top[1], top[2], QPointF(gx + 30, gy - 20), QPointF(gx - 30, gy - 20)), "#e9f8ff"),
              ((top[2], top[3], QPointF(gx + 30, gy - 20)), "#9fd8f5"),
              ((top[0], QPointF(gx - 30, gy - 20), tip), "#6fb8e0"),
              ((QPointF(gx - 30, gy - 20), QPointF(gx + 30, gy - 20), tip), "#9ad3f0"),
              ((QPointF(gx + 30, gy - 20), top[3], tip), "#4f97c8")]
    glow = QRadialGradient(gx, gy, 190)
    glow.setColorAt(0, QColor(255, 240, 220, 90))
    glow.setColorAt(1, QColor(255, 240, 220, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(glow)
    p.drawEllipse(QPointF(gx, gy), 190, 190)
    for poly, col in facets:
        p.setPen(QPen(QColor(255, 255, 255, 160), 1.2))
        p.setBrush(QColor(col))
        p.drawPolygon(QPolygonF(list(poly)))
    p.end()
    return img


def main() -> int:
    QGuiApplication(sys.argv)
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("polarlicht.png", aurora), ("platine.png", circuit), ("kristall.png", crystal)):
        img = fn()
        assert img.width() == W and img.height() == H
        if not img.save(str(OUT / name), "PNG"):
            print("Fehler beim Speichern", name)
            return 1
        print(OUT / name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
