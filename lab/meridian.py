"""Meridian, a small radial drawing program. Draw, animate and reopen SVGs.

The graphics process gets a blank document, no commands, preview or solution.
Strokes are ordinary editable SVG groups, including the brush that rotates.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

INK = "#11293A"
STOCK = "#FFF7DF"
RED = "#DC492B"
PANEL = "#142638"
GREEN = "#9DE7CD"
PALE = "#BCD0D6"
BRUSHES = ("Ring", "Index", "Scale", "Broad", "Fine", "Sweep")
SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)


def element(name, **props):
    return ET.Element(f"{{{SVG}}}{name}", {k.replace("_", "-"): str(v) for k, v in props.items()})


def stroke(tool, a, b):
    """Each shape is defined by an origin and one radial vector."""
    x, y = a
    dx, dy = b[0] - x, b[1] - y
    radius = math.hypot(dx, dy)
    if radius < 3 or tool not in BRUSHES:
        return None
    group = element("g", stroke=INK, fill="none", stroke_linecap="butt")
    if tool == "Ring":
        group.append(element("circle", cx=x, cy=y, r=round(radius, 3), stroke_width=9))
    elif tool in {"Index", "Scale"}:
        n, thick, length = (12, 13, 30) if tool == "Index" else (60, 3, 13)
        for i in range(n):
            angle = math.tau * i / n
            u = dx * math.cos(angle) - dy * math.sin(angle)
            v = dx * math.sin(angle) + dy * math.cos(angle)
            k = 1 - length / radius
            group.append(
                element(
                    "line",
                    x1=round(x + k * u, 3),
                    y1=round(y + k * v, 3),
                    x2=round(x + u, 3),
                    y2=round(y + v, 3),
                    stroke_width=thick,
                )
            )
    elif tool in ("Broad", "Fine"):
        if tool == "Fine":
            group.set("stroke", "#254C61")
        group.append(
            element(
                "line",
                x1=x,
                y1=y,
                x2=b[0],
                y2=b[1],
                stroke_width=17 if tool == "Broad" else 9,
                stroke_linecap="round",
            )
        )
    else:
        group.set("stroke", RED)
        group.append(
            element(
                "line",
                x1=round(x - 0.21 * dx, 3),
                y1=round(y - 0.21 * dy, 3),
                x2=b[0],
                y2=b[1],
                stroke_width=4,
            )
        )
        group.append(element("circle", cx=x, cy=y, r=13, fill=RED, stroke="none"))
        group.append(
            element(
                "circle",
                cx=round(x + 0.84 * dx, 3),
                cy=round(y + 0.84 * dy, 3),
                r=10,
                fill=RED,
                stroke="none",
            )
        )
        group.append(element("circle", cx=x, cy=y, r=4, fill=INK, stroke="none"))
        group.append(
            element(
                "animateTransform",
                attributeName="transform",
                type="rotate",
                **{"from": f"0 {x} {y}", "to": f"360 {x} {y}"},
                dur="60s",
                repeatCount="indefinite",
            )
        )
    return group


def document(size, groups):
    root = element("svg", width=size, height=size, viewBox=f"0 0 {size} {size}", version="1.1")
    root.append(element("rect", x=0, y=0, width=size, height=size, fill=STOCK))
    root.extend(groups)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def font(size, bold=False):
    face = QFont("DejaVu Sans")
    face.setPixelSize(size)
    face.setBold(bold)
    return face


class Artboard(QWidget):
    def __init__(self, parent, size):
        super().__init__(parent)
        self.hub = parent
        self.size_px = size
        self.setAccessibleName("Paper")
        self.setAccessibleDescription("Choose a brush and drag from its origin outwards")
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.svg = QSvgRenderer(self)
        self.svg.setFramesPerSecond(20)
        self.svg.repaintNeeded.connect(self.update)
        self.items = []
        self.pending = None
        self.start = None
        self.refresh()

    def refresh(self):
        # Pending ink is intentionally light. A frame sampled just after a
        # mouse-up was posted can still be showing a drag preview.
        if self.pending is not None:
            self.pending.set("opacity", "0.36")
        body = self.items + ([self.pending] if self.pending is not None else [])
        if not self.svg.load(document(self.size_px, body)):
            raise ValueError("Invalid vector document")
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.hub.tool:
            self.start = event.position().toPoint().toTuple()
            self.hub.record("begin", point=self.start)

    def mouseMoveEvent(self, event):
        if self.start is not None:
            end = event.position().toPoint().toTuple()
            self.pending = stroke(self.hub.tool, self.start, end)
            self.refresh()

    def mouseReleaseEvent(self, event):
        if self.start is not None and event.button() == Qt.MouseButton.LeftButton:
            end = event.position().toPoint().toTuple()
            shape = stroke(self.hub.tool, self.start, end)
            if shape is not None:
                self.items.append(shape)
                self.hub.record("stroke", tool=self.hub.tool, origin=self.start, end=end)
                self.hub.label("Edited")
            self.cancel()

    def cancel(self):
        self.pending = self.start = None
        self.refresh()

    def undo(self):
        if self.start is None and self.items:
            self.items.pop()
            self.refresh()
            self.hub.record("undo")
            self.hub.label("Edited")

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.svg.render(painter, QRectF(self.rect()))


class Tile(QPushButton):
    def __init__(self, name, parent):
        super().__init__(name, parent)
        self.setAccessibleName(name)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#254459"))
        p.drawRoundedRect(QRectF(self.rect()), 12, 12)
        p.setPen(QColor(STOCK))
        p.setFont(font(19, True))
        p.drawText(58, round(self.height() / 2 + 7), self.text())
        active = self.isChecked()
        tint = QColor(GREEN if active else "#527181")
        p.setPen(QPen(tint, 2))
        p.setBrush(tint if active else Qt.BrushStyle.NoBrush)
        mid = self.height() / 2
        p.drawEllipse(QPointF(self.width() - 22, mid), 6, 6)
        if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#F9C871"), 2))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 12, 12)
        p.translate(28, mid)
        p.setPen(QPen(QColor("#FFD06D"), 2.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.text() == "Ring":
            p.drawEllipse(QPointF(), 12, 12)
        elif self.text() in ("Index", "Scale"):
            n = 12 if self.text() == "Index" else 24
            if n == 24:
                p.setPen(QPen(QColor("#FFD06D"), 1.2))
            for _ in range(n):
                p.drawLine(0, -14, 0, -8 if n == 12 else -10)
                p.rotate(360 / n)
        elif self.text() == "Sweep":
            p.setPen(QPen(QColor("#FF886D"), 2))
            p.drawLine(-8, 10, 10, -12)
            p.setBrush(QColor("#FF886D"))
            p.drawEllipse(QPointF(6, -7), 3, 3)
        else:
            p.setPen(QPen(QColor("#FFD06D"), 7 if self.text() == "Broad" else 3))
            p.drawLine(-7, 9, 8, -9)


class Meridian(QWidget):
    def __init__(self, path, journal, seed):
        super().__init__()
        self.path, self.journal = path, journal
        self.file = self.last_saved = None
        self.tool = ""
        self.setWindowTitle("Meridian — Radial studies")
        self.setAccessibleName("Meridian")
        self.setStyleSheet(f"background:{PANEL};color:{STOCK}")
        self.keys = []
        rng = random.Random(seed)
        side = rng.choice([480, 512, 544])
        self.setFixedSize(side + 286, side + 180)
        self.move(45 + rng.randrange(16), 70 + rng.randrange(25))
        self.paper = Artboard(self, side)
        self.paper.move(28, 92)
        self.title = QLabel("Meridian", self)
        self.title.setGeometry(30, 17, 228, 54)
        self.title.setFont(font(34, True))
        self.sub = QLabel("RADIAL STUDIES", self)
        self.sub.setGeometry(232, 23, 220, 50)
        self.sub.setFont(font(14, True))
        self.sub.setStyleSheet(f"color:{PALE}")
        self.state = QLabel(self)
        self.state.setFont(font(14, True))
        self.state.setGeometry(side + 18, 22, 234, 52)
        self.state.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.state.setStyleSheet(f"color:{GREEN}")
        self.label("Blank")
        self.banner = QLabel("Brushes", self)
        self.banner.setGeometry(side + 52, 85, 184, 35)
        self.banner.setFont(font(20, True))
        h = (side - 48) // 6
        names = list(BRUSHES)
        # Change which row contains a tool, while keeping visual groups adjacent.
        pairs = [names[:1], names[1:3], names[3:5], names[-1:]]
        rng.shuffle(pairs)
        for i, name in enumerate(item for pair in pairs for item in pair):
            tile = Tile(name, self)
            tile.setGeometry(side + 52, 140 + i * h, 206, h - 10)
            tile.clicked.connect(lambda _, name=name: self.select(name))
        self.legend = QLabel("Choose a brush and drag from the centre outwards.", self)
        self.legend.setGeometry(29, side + 102, side + 224, 28)
        self.legend.setFont(font(16))
        self.hints = QLabel(
            "Ctrl Z    Undo last stroke       Ctrl S    Save SVG       F5    Reopen", self
        )
        self.hints.setGeometry(29, side + 135, side + 219, 23)
        self.hints.setFont(font(14, True))
        self.hints.setStyleSheet(f"color:{PALE}")
        for sequence, action in [
            ("Ctrl+Z", self.paper.undo),
            ("Ctrl+S", self.save),
            ("F5", self.reopen),
            ("Esc", self.paper.cancel),
        ]:
            key = QShortcut(QKeySequence(sequence), self)
            key.activated.connect(action)
            self.keys.append(key)

    def record(self, event, **details):
        with self.journal.open("a", encoding="utf-8") as output:
            item = dict(event=event, ns=time.monotonic_ns(), wall=time.time(), **details)
            output.write(json.dumps(item) + "\n")

    def select(self, tool):
        self.tool = tool
        self.record("tool", tool=tool)
        meanings = {
            "Ring": "Drag to set the radius of a circle.",
            "Index": "Drag one ray to make 12 bold divisions.",
            "Scale": "Drag one ray to make 60 fine divisions.",
            "Broad": "Drag to draw a broad line with a rounded cap.",
            "Fine": "Drag to draw a fine line with a rounded cap.",
            "Sweep": "Drag to draw a rotating ray. One turn each minute.",
        }
        self.legend.setText(meanings[tool])

    def label(self, status):
        self.state.setText(f"{status}    /    {len(self.paper.items):02} strokes")

    def save(self):
        if self.paper.start is not None:
            return
        body = document(self.paper.size_px, self.paper.items)
        try:
            if self.file is None:
                fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
                self.file = os.fdopen(fd, "r+b")
            elif self.saved() != self.last_saved:
                self.label("File changed")
                return
            self.file.seek(0)
            self.file.write(body)
            self.file.truncate()
            self.file.flush()
            self.last_saved = body
        except OSError:
            self.label("Save failed")
            return
        self.label("Saved")
        self.record("save")

    def saved(self):
        # Keep a descriptor for our own new file. Reject replacement or later
        # external edits, including new references to media in an altered SVG.
        current = os.fstat(self.file.fileno())
        if current.st_nlink != 1 or not os.path.samestat(current, self.path.lstat()):
            raise OSError("File replaced")
        self.file.seek(0)
        return self.file.read(len(self.last_saved) + 1)

    def reopen(self):
        if self.last_saved is None or self.paper.start is not None:
            return
        try:
            saved = self.saved()
            if saved != self.last_saved:
                self.label("File changed")
                return
        except OSError:
            self.label("Open failed")
            return
        root = ET.fromstring(saved)
        self.paper.items = root.findall(f"{{{SVG}}}g")
        self.paper.refresh()
        self.label("Reopened")
        self.record("open")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path", type=Path)
    ap.add_argument("journal", type=Path)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    if args.path.exists() or args.path.is_symlink() or args.journal.exists():
        raise SystemExit("Use a blank disposable file")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Meridian")
    editor = Meridian(**vars(args))
    editor.show()
    sys.exit(app.exec())
