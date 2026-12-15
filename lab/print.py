"""A small original print rendered by the editor. No stock assets or network I/O."""

from __future__ import annotations

import math
import random

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPen, QPolygonF


def headland(seed: int) -> QImage:
    """Make an 8:5 screen print with deterministic water, textures and constellations."""
    rng = random.Random(seed)
    w, h = 960, 600
    image = QImage(w, h, QImage.Format.Format_RGB32)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    none = Qt.PenStyle.NoPen

    def poly(color, *points):
        p.setPen(none)
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(*xy) for xy in points]))

    def ellipse(color, x, y, rx, ry):
        p.setPen(none)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(x, y), rx, ry)

    def gradient(top, bottom, y0, y1):
        sky = QLinearGradient(0, y0, 0, y1)
        sky.setColorAt(0, QColor(top))
        sky.setColorAt(1, QColor(bottom))
        p.fillRect(QRectF(0, y0, w, y1 - y0), QBrush(sky))

    def streak(color, x, y, width, thick=2):
        p.setPen(QPen(QColor(color), thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x, y), QPointF(x + width, y))

    gradient("#cb6673", "#ffce88", 0, 338)
    sx, sy = 620 + rng.randrange(-35, 36), 211 + rng.randrange(-14, 15)
    ellipse("#50ffd583", sx, sy, 109, 109)
    ellipse("#fff3be", sx, sy, 94, 94)
    for x, y, width in (
        (10, 104, 332),
        (306, 156, 136),
        (747, 75, 203),
        (770, 210, 235),
        (190, 53, 172),
    ):
        for _ in range(16):
            start = rng.uniform(0, width * 0.65)
            streak(
                "#29fff6cf",
                x + start,
                rng.gauss(y, 4),
                rng.uniform(20, width - start),
                rng.uniform(1, 4),
            )
    for _ in range(7):
        x, y = rng.gauss(417, 46), rng.gauss(145, 27)
        s = rng.uniform(4, 12)
        poly(
            "#563c51",
            (x - s, y),
            (x - 2, y + 1),
            (x, y + 3),
            (x + 3, y),
            (x + s, y - 1),
            (x + 3, y + 2),
            (x, y + 6),
            (x - 3, y + 3),
        )

    # Distant headlands and their sun-facing planes.
    poly(
        "#e38973",
        (0, 264),
        (49, 221),
        (80, 229),
        (186, 194),
        (366, 267),
        (460, 286),
        (517, 311),
        (572, 315),
        (649, 310),
        (789, 263),
        (854, 265),
        (960, 214),
        (960, 340),
        (0, 340),
    )
    poly(
        "#ac6068",
        (0, 241),
        (77, 247),
        (153, 226),
        (207, 253),
        (262, 246),
        (350, 288),
        (404, 292),
        (481, 317),
        (559, 328),
        (724, 322),
        (824, 299),
        (873, 278),
        (916, 281),
        (960, 267),
        (960, 341),
        (0, 341),
    )
    poly(
        "#76516a",
        (0, 210),
        (201, 252),
        (227, 277),
        (310, 291),
        (342, 317),
        (405, 336),
        (490, 340),
        (815, 330),
        (880, 317),
        (926, 294),
        (960, 290),
        (960, 343),
        (0, 343),
    )
    gradient("#508495", "#163e57", 338, 600)
    for _ in range(850):
        x, y = rng.randrange(w), rng.uniform(339, 600)
        t = (y - 320) / 280
        streak(
            rng.choice(["#4480c4bf", "#38153552", "#367fc2ce", "#2484d4d8"]),
            x,
            y,
            rng.uniform(3, 58) * t + 4,
            0.6 + t * 2.5,
        )
    for _ in range(470):
        y = rng.uniform(339, 574)
        t = (y - 338) / 245
        x = rng.gauss(sx, 30 + 52 * t)
        streak(
            rng.choice(["#b4ffb587", "#aaffde92", "#e9fff7bd", "#80ff8a67"]),
            x,
            y,
            rng.uniform(3, 49) * (1 - t) + 2,
            rng.uniform(0.5, 3),
        )
    streak("#eeae81", 478, 339, 302, 2)
    # Rocky peninsula.
    poly(
        "#35435a",
        (0, 219),
        (94, 242),
        (158, 282),
        (236, 277),
        (267, 274),
        (336, 303),
        (359, 338),
        (395, 348),
        (450, 373),
        (468, 392),
        (505, 397),
        (510, 406),
        (0, 424),
    )
    poly(
        "#f79565",
        (219, 284),
        (267, 274),
        (336, 303),
        (359, 338),
        (410, 361),
        (344, 348),
        (302, 309),
        (252, 294),
    )
    poly("#bd5d51", (260, 287), (319, 308), (344, 348), (370, 356), (343, 370), (225, 307))
    poly(
        "#23364a",
        (0, 199),
        (155, 296),
        (245, 302),
        (305, 343),
        (325, 340),
        (354, 371),
        (424, 378),
        (463, 409),
        (518, 412),
        (540, 420),
        (367, 426),
        (0, 517),
    )
    for _ in range(90):
        x = rng.uniform(2, 345)
        y = 310 + x * 0.26 + rng.gauss(0, 11)
        s = rng.uniform(5, 26)
        poly(
            rng.choice(("#32475a", "#51445a", "#162d40")),
            (x, y),
            (x + s, y - 6),
            (x + s * 2, y + s),
            (x - 6, y + 2 * s),
        )
    for _ in range(26):
        streak("#5484c4bd", rng.gauss(455, 60), rng.gauss(435, 6), rng.uniform(12, 41), 2)
    # Light and keeper's house.
    cream, ink, red = "#ffdfaa", "#24384b", "#bf4936"
    poly(cream, (227, 276), (241, 166), (258, 166), (272, 278))
    poly("#a77273", (227, 276), (241, 166), (249, 166), (247, 277))
    poly(red, (233, 224), (236, 201), (264, 201), (267, 224))
    for y in (232, 250, 181):
        p.fillRect(249, y, 5, 10, QColor(ink))
    p.fillRect(236, 148, 26, 19, QColor(ink))
    p.fillRect(241, 151, 17, 13, QColor("#fff6b0"))
    p.fillRect(247, 150, 3, 14, QColor(ink))
    p.fillRect(231, 166, 36, 5, QColor(ink))
    poly(ink, (231, 148), (249, 135), (267, 148))
    streak(ink, 249, 135, 0, 4)
    p.fillRect(248, 127, 2, 12, QColor(ink))
    p.fillRect(188, 254, 44, 24, QColor(cream))
    poly(red, (179, 254), (197, 239), (223, 239), (238, 254))
    p.fillRect(196, 259, 9, 19, QColor(ink))
    p.fillRect(211, 259, 9, 9, QColor(ink))
    for _ in range(21):
        x = rng.randrange(0, 176)
        y = 233 + x * 0.33
        for j in range(3):
            poly(
                "#203548",
                (x - 11 - j * 3, y + j * 12),
                (x, y - 45 + j * 9),
                (x + 11 + j * 3, y + j * 12),
            )
    # A sail for scale.
    x, y = 756, 429
    poly("#ffe5ab", (x - 4, y - 66), (x - 4, y - 6), (x - 41, y - 6))
    poly("#f78759", (x, y - 49), (x, y - 6), (x + 21, y - 6))
    poly("#162d40", (x - 43, y - 3), (x + 26, y - 3), (x + 14, y + 6), (x - 36, y + 6))
    for i in range(9):
        streak("#adffb082", rng.gauss(x - 10, 9), y + 10 + i * 3, rng.uniform(4, 17))
    for x, y, s in ((855, 551, 1), (756, 597, 1.5), (84, 539, 2), (0, 584, 3), (334, 564, 1)):
        poly(
            "#142d40",
            (x - 77 * s, y),
            (x - 24 * s, y - 22 * s),
            (x + 4, y - 31 * s),
            (x + 64 * s, y - 7 * s),
            (x + 112 * s, y + 15 * s),
            (x - 64 * s, y + 18 * s),
        )
        poly(
            "#82606a",
            (x - 35 * s, y - 17 * s),
            (x, y - 32 * s),
            (x + 43 * s, y - 18 * s),
            (x + 14 * s, y - 21 * s),
        )
    for _ in range(80):
        x = rng.choice([rng.randrange(0, 210), rng.randrange(860, 960)])
        height = rng.randrange(14, 95)
        if x < 105:
            height += 78
        color = rng.choice(["#fa8258", "#e65a44", "#f0af55", "#fa9164"])
        p.setPen(QPen(QColor("#103241"), 2))
        p.drawLine(x, 600, x + 9, 600 - height)
        for j in range(rng.randrange(3, 7)):
            a = j * math.pi * 0.7
            ellipse(color, x + 9 + math.cos(a) * 4, 600 - height + math.sin(a) * 3, 3, 3)
    p.end()

    pixels = np.frombuffer(image.bits(), dtype=np.uint8).reshape(h, w, 4)
    grain = np.random.default_rng(seed).normal(0, 5, (h, w, 1))
    pixels[:, :, :3] = np.clip(pixels[:, :, :3] + grain, 0, 255).astype(np.uint8)
    return image
