"""Pigment, a standalone palette proof sheet with timed reflow.

Press F6 to start a new live proof. Every swatch writes a genuine selection
to the output file. There is deliberately no facility for choosing a target
from outside the GUI or for communicating with the assistant.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

PALETTE = {
    "Cobalt": "#214B93",
    "Fern": "#41765C",
    "Poppy": "#CF5233",
    "Plum": "#773F68",
    "Ochre": "#CD9325",
    "Lagoon": "#16787D",
}


class Tile(QPushButton):
    def __init__(self, owner, name):
        super().__init__(name, owner)
        self.owner = owner
        self.setAccessibleName(name)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(lambda: owner.pick(self))
        self.setFixedSize(241, 175)

    def paintEvent(self, e):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor("#B4B0A7"), 1))
            p.setBrush(QColor("#FFFFFF"))
            p.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 10, 10)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(PALETTE[self.text()]))
            p.drawRoundedRect(12, 12, 217, 104, 5, 5)
            p.setPen(QColor("#18201E"))
            p.setFont(QFont("DejaVu Sans", 13, QFont.Weight.Bold))
            p.drawText(17, 151, self.text())
            if self.isChecked():
                p.setPen(QPen(QColor("#243C31"), 4))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 10, 10)
                p.drawLine(194, 141, 201, 148)
                p.drawLine(201, 148, 216, 133)
        self.owner.painted(self)


class Proof(QWidget):
    def __init__(self, doc, audit, seed, shift, duplicate):
        super().__init__()
        self.doc = doc
        self.audit = audit
        self.shift = shift
        self.duplicate = duplicate
        self.stage = "initial"
        self.seen = set()
        self.setWindowTitle("Pigment — Proof sheet")
        self.setFixedSize(884, 625)
        self.move(278, 112)
        self.setStyleSheet('QWidget{background:#F7F5EF;color:#18201E;font: 16px "DejaVu Sans"}')
        self.title = QLabel("Pigment", self)
        self.title.setStyleSheet("font-size:31px;font-weight:700")
        self.title.setGeometry(51, 27, 258, 49)
        self.desc = QLabel("Choose one swatch for the print.", self)
        self.desc.setGeometry(53, 75, 667, 32)
        self.status = QLabel("Press F6 to begin", self)
        self.status.setGeometry(53, 535, 487, 51)
        self.clear_button = QPushButton("Clear", self)
        self.clear_button.setGeometry(592, 538, 241, 44)
        self.clear_button.setStyleSheet("border:1px solid #406754;border-radius:7px;color:#335E50")
        self.clear_button.clicked.connect(self.clear)
        self.clear_button.hide()
        self.status.setStyleSheet("color:#335E50;font-size:17px;font-weight:600")
        self.count = QLabel("PROOF   /   06", self)
        self.count.setGeometry(642, 27, 181, 51)
        self.count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.count.setStyleSheet("font-size:14px;letter-spacing:2px")
        self.rng = random.Random(seed)
        self.tiles = [Tile(self, name) for name in PALETTE]
        self.rng.shuffle(self.tiles)
        self.positions = [(50 + i % 3 * 271, 130 + i // 3 * 196) for i in range(6)]
        self.place()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.reflow)
        self.save(None)

    def log(self, kind, **values):
        with self.audit.open("a") as f:
            print(
                json.dumps(dict(ns=time.monotonic_ns(), kind=kind, stage=self.stage, **values)),
                file=f,
            )

    def place(self):
        self.seen.clear()
        for item, (x, y) in zip(self.tiles, self.positions, strict=True):
            item.move(x, y)
            item.update()

    def painted(self, tile):
        if tile not in self.seen:
            self.log("paint", name=tile.text(), x=tile.x(), y=tile.y())
            self.seen.add(tile)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_F6 and self.stage == "initial":
            self.stage = "ready"
            self.status.setText("Proof ready")
            self.place()
            self.log("begin")
            if self.shift:
                self.timer.start(self.shift)

    @Slot()
    def reflow(self):
        self.stage = "moved"
        offset = self.rng.randrange(1, len(self.tiles))
        self.tiles = self.tiles[offset:] + self.tiles[:offset]
        if self.duplicate:
            other = next(item for item in self.tiles if item.text() != self.duplicate)
            other.setText(self.duplicate)
            other.setAccessibleName(self.duplicate)
        self.status.setText("Palette updated")
        self.place()
        self.log("reflow")

    def save(self, selected):
        temp = self.doc.with_suffix(".tmp")
        temp.write_text(json.dumps({"pigment": selected, "ink": PALETTE.get(selected)}) + "\n")
        temp.replace(self.doc)

    @Slot()
    def clear(self):
        self.save(None)
        self.clear_button.hide()
        self.status.setText("Choose a swatch")
        for tile in self.tiles:
            tile.setChecked(False)
        self.log("cleared")

    def pick(self, item):
        self.log("selected", name=item.text(), x=item.x(), y=item.y())
        for tile in self.tiles:
            tile.setChecked(tile is item)
        self.save(item.text())
        self.status.setText(f"Saved   /   {item.text()}")
        self.clear_button.setText("Clear " + item.text())
        self.clear_button.show()
        self.log("saved", name=item.text())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document", type=Path)
    parser.add_argument("audit", type=Path)
    parser.add_argument("--seed", type=int, default=71)
    parser.add_argument("--shift", type=int, default=0)
    parser.add_argument("--duplicate", choices=tuple(PALETTE))
    args = parser.parse_args()
    app = QApplication([])
    app.setApplicationName("Pigment")
    window = Proof(args.document, args.audit, args.seed, args.shift, args.duplicate)
    window.show()
    window.activateWindow()
    sys.exit(app.exec())
