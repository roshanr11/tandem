"""Night Passage. A standalone keyboard game and optional scorekeeper journal."""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

COLS, ROWS = 10, 7
KEYS = {
    Qt.Key.Key_Up: (0, -1, "up"),
    Qt.Key.Key_Down: (0, 1, "down"),
    Qt.Key.Key_Right: (1, 0, "right"),
    Qt.Key.Key_Left: (-1, 0, "left"),
}
OPEN = {(x, y) for y in range(ROWS) for x in range(COLS)}
GOLD = "#ffca50"
MIST = "#eaf9f6"


def layout(seed: int):
    """Rejection sample traversable charts with an interesting route."""
    rng = random.Random(seed)
    cells = sorted(OPEN)
    for _ in range(250):
        side = rng.randrange(2)
        boat = (side * 9, rng.randrange(7))
        beacon = ((1 - side) * 9, rng.randrange(7))
        reefs = set(rng.sample(cells, rng.randint(13, 21))) - {boat, beacon}
        distances = {boat: 0}
        q = deque([boat])
        while q:
            x, y = q.popleft()
            for dx, dy, _ in KEYS.values():
                pt = (x + dx, y + dy)
                if pt in OPEN and pt not in reefs and pt not in distances:
                    distances[pt] = distances[x, y] + 1
                    q.append(pt)
        if 9 <= distances.get(beacon, 0) <= 17:
            return boat, beacon, reefs
    raise RuntimeError("Couldn't draw a navigable chart")


def polygon(p, color, *points):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))


def ship(p):
    p.setPen(QPen(QColor("#8de4dd"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(-10, 17, 8, 17)
    p.drawLine(2, -20, 2, 5)
    polygon(p, "#92d6d3", (-19, 6), (19, 6), (11, 14), (-12, 14))
    polygon(p, "#f9fff0", (-17, 3), (-1, -18), (-1, 3))
    polygon(p, "#ff786a", (5, -12), (15, 3), (5, 3))
    polygon(p, "#ff786a", (1, -20), (1, -14), (12, -17))


def lighthouse(p, occupied=False):
    halo = QRadialGradient(0, 0, 33)
    halo.setColorAt(0, QColor("#68ffbf37"))
    halo.setColorAt(1, QColor("#00ffbf37"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(halo)
    p.drawEllipse(QPointF(), 33, 33)
    p.setPen(QPen(QColor(GOLD), 2.25))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(), 24, 24)
    if not occupied:
        polygon(p, GOLD, (0, -15), (11, 0), (0, 15), (-11, 0))
        polygon(p, "#fff1ac", (0, -15), (0, 0), (-11, 0))


def rock(p):
    p.setBrush(QColor("#435771"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(0, 11), 24, 6)
    polygon(p, "#8274b6", (-23, 10), (-8, -16), (-1, -18), (13, 11), (4, 14))
    polygon(p, "#b3a4f7", (-23, 10), (-8, -16), (-1, -18), (-6, 9))
    polygon(p, "#a092e1", (-3, 11), (10, -9), (14, -8), (22, 10), (14, 13))
    polygon(p, "#7767af", (14, -8), (22, 10), (14, 13))
    p.setBrush(QColor("#a79aea"))
    p.drawEllipse(QPointF(-19, -10), 2.4, 2.4)


def text(p, x, y, message, size=15, color=MIST, *, bold=False):
    font = QFont("DejaVu Sans")
    font.setPixelSize(size)
    if bold:
        font.setWeight(QFont.Weight.DemiBold)
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(x, y, message)


def draw_marker(p, center, scale, symbol, *extra):
    p.save()
    p.translate(*center)
    p.scale(scale, scale)
    symbol(p, *extra)
    p.restore()


def compass(p):
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#417579"), 1.7))
    p.drawEllipse(QPointF(), 19, 19)
    p.rotate(31)
    polygon(p, "#48cdba", (0, -24), (7, 0), (0, 24), (-7, 0))
    polygon(p, "#e7fff2", (0, -24), (7, 0), (-7, 0))


class Passage(QWidget):
    def __init__(self, seed: int, *, audit=None, staged=False):
        super().__init__()
        self.audit = audit
        self.setWindowTitle("Night Passage")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Night Passage")
        self.boat, self.beacon, self.reefs = layout(seed)
        rng = random.Random(seed + 701)
        self.tile = rng.choice((62, 66, 70) if staged else (62, 68, 72, 76))
        self.left = rng.randint(30, 45)
        self.top = rng.randint(90, 102)
        self.chart = QRectF(self.left, self.top, self.tile * COLS, self.tile * ROWS)
        self.setFixedSize(int(self.chart.right()) + self.left, int(self.chart.bottom()) + 65)
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(
            (screen.width() - self.width()) // 2 if staged else rng.randint(24, 510),
            25 if staged else rng.randint(22, 149),
        )
        self.trail = []
        self.error = False
        self.sea = []
        for _ in range(70):
            wave = QPainterPath()
            x = rng.uniform(self.left - 20, self.chart.right())
            y = rng.uniform(self.top, self.chart.bottom())
            wave.moveTo(x, y)
            for j in range(3):
                x += 6
                wave.quadTo(x - 3, y + (-3 if j % 2 else 3), x, y)
            self.sea.append(wave)
        self.log("start", reefs=sorted(self.reefs), goal=self.beacon)
        self.describe()

    def log(self, kind, **extra):
        if self.audit:
            row = dict(event=kind, ns=time.monotonic_ns(), boat=self.boat, **extra)
            with self.audit.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")

    def describe(self):
        def cell(coord):
            return f"{chr(65 + coord[0])}{coord[1] + 1}"

        x, y = self.boat
        directions = [
            name
            for dx, dy, name in KEYS.values()
            if (x + dx, y + dy) in OPEN and (x + dx, y + dy) not in self.reefs
        ]
        self.setAccessibleDescription(
            f"Boat at {cell(self.boat)}. Gold beacon at {cell(self.beacon)}. "
            + ("Arrived. " if self.boat == self.beacon else "")
            + "Available directions "
            + ", ".join(directions)
        )

    def keyPressEvent(self, event):
        if event.key() not in KEYS or event.modifiers() != Qt.KeyboardModifier.NoModifier:
            super().keyPressEvent(event)
            return
        dx, dy, name = KEYS[event.key()]
        next_cell = self.boat[0] + dx, self.boat[1] + dy
        self.error = next_cell not in OPEN or next_cell in self.reefs
        if not self.error:
            self.trail.append(self.boat)
            self.boat = next_cell
        self.log("blocked" if self.error else "move", key=name)
        self.describe()
        self.update()

    def center(self, cell):
        return self.left + (cell[0] + 0.5) * self.tile, self.top + (cell[1] + 0.5) * self.tile

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#0c202e"))
        draw_marker(p, (self.left + 19, 40), 0.9, compass)
        text(p, self.left + 54, 49, "Night Passage", 26, bold=True)
        text(p, self.width() - self.left - 98, 46, "MOVES", 12, "#98bdbf", bold=True)
        text(p, self.width() - self.left - 39, 48, f"{len(self.trail):02}", 21, bold=True)
        bg = QLinearGradient(self.chart.topLeft(), self.chart.bottomRight())
        bg.setColorAt(0, QColor("#19434e"))
        bg.setColorAt(1, QColor("#102b43"))
        p.fillRect(self.chart.adjusted(-2, -2, 2, 2), QColor("#438791"))
        p.fillRect(self.chart, bg)
        p.save()
        p.setClipRect(self.chart)
        p.setPen(QPen(QColor("#2f606e"), 1.3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for path in self.sea:
            p.drawPath(path)
        p.setPen(QPen(QColor("#34616a"), 1))
        for i in range(1, COLS):
            offset = self.left + i * self.tile
            p.drawLine(offset, self.top, offset, int(self.chart.bottom()))
        for i in range(1, ROWS):
            offset = self.top + i * self.tile
            p.drawLine(self.left, offset, int(self.chart.right()), offset)
        p.restore()
        for i in range(COLS):
            text(p, int(self.center((i, 0))[0]) - 5, self.top - 11, chr(65 + i), 12, "#98bdbf")
        for j in range(ROWS):
            text(p, self.left - 21, int(self.center((0, j))[1]) + 4, str(j + 1), 12, "#98bdbf")
        scale = self.tile / 70
        for pt in self.reefs:
            draw_marker(p, self.center(pt), scale, rock)
        for i, pt in enumerate(self.trail[-16:]):
            if pt not in (self.boat, self.beacon):
                p.setBrush(
                    QColor(109, 231, 211, 100 + int(150 * (i + 1) / min(16, len(self.trail))))
                )
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QPointF(*self.center(pt)), 4, 4)
        arrived = self.beacon == self.boat
        draw_marker(p, self.center(self.beacon), scale, lighthouse, arrived)
        draw_marker(p, self.center(self.boat), scale, ship)
        y = self.height() - 31
        if self.error:
            text(p, self.left, y + 5, "Blocked. Try a different heading.", 16, "#ffad9a", bold=True)
        elif arrived:
            text(p, self.left, y + 5, "Beacon reached", 16, GOLD, bold=True)
        else:
            text(p, self.left, y + 5, "Move with the arrow keys", 15, "#b1d1d5")
        draw_marker(p, (self.width() - self.left - 217, y), 0.52, rock)
        text(p, self.width() - self.left - 196, y + 5, "Reef", 14)
        draw_marker(p, (self.width() - self.left - 114, y), 0.5, lighthouse)
        text(p, self.width() - self.left - 90, y + 5, "Beacon", 14)
        p.end()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=5)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--staged", action="store_true")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Night Passage")
    view = Passage(**vars(parser.parse_args()))
    view.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
