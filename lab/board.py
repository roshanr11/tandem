"""Wayfinder, a small standalone layout editor with interchangeable input routes.

The external scorekeeper owns the output paths. There is no agent connection.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Slot
from PySide6.QtGui import QAccessible, QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAccessibleWidget,
    QApplication,
    QLabel,
    QPushButton,
    QSlider,
    QWidget,
)


def accessibility(_name, obj):
    if isinstance(obj, Map):
        return QAccessibleWidget(obj, QAccessible.Role.Canvas, "Map")
    return None


def color(hex):
    return QColor("#" + hex)


class Map(QWidget):
    def __init__(self, parent, rng):
        super().__init__(parent)
        self.hub = parent
        self.setAccessibleName("Map")
        self.setGeometry(38, 128, 948, 486)
        points = [
            QPointF(rng.randint(95, 255), rng.randint(103, 347)),
            QPointF(rng.randint(655, 846), rng.randint(125, 355)),
        ]
        rng.shuffle(points)
        self.origin, self.destination = points
        self.marker = self.origin
        self.pointer = None
        self.dropped = False
        self.setMouseTracking(True)
        self.lines = []
        for index in range(20):
            path = QPainterPath()
            for x in range(-20, 1000, 10):
                y = -50 + index * 33 + math.sin(x / 98 - index * 0.11) * 42 + math.cos(x / 57) * 26
                (path.moveTo if x == -20 else path.lineTo)(x, y)
            self.lines.append(path)

    def place(self, at=None, route="accessible"):
        self.marker = QPointF(at if at is not None else self.destination)
        self.dropped = (self.marker - self.destination).manhattanLength() <= 26
        if self.dropped:
            self.marker = self.destination
        self.pointer = None
        self.update()
        self.hub.commit("place", route=route)

    def mousePressEvent(self, e):
        if (
            e.button() == Qt.MouseButton.LeftButton
            and (self.marker - e.position()).manhattanLength() <= 32
        ):
            self.pointer = self.marker
            self.hub.event_log("grab")

    def mouseMoveEvent(self, e):
        if self.pointer is not None:
            self.pointer = e.position()
            self.update()

    def mouseReleaseEvent(self, e):
        if self.pointer is not None:
            # A release really commits the current position, even on cancellation.
            self.place(e.position(), "pointer")

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color("E9EEE8"))
        p.drawRoundedRect(QRectF(self.rect()), 16, 16)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(color("D2DDCE"), 1.6))
        for line in self.lines:
            p.drawPath(line)
        coast = QPainterPath(QPointF(398, -8))
        coast.cubicTo(490, 140, 316, 345, 508, 510)
        p.setPen(QPen(color("C3D6D4"), 74))
        p.drawPath(coast)
        p.setPen(QPen(color("F5F7EE"), 3))
        p.drawPath(coast)
        p.setPen(QPen(color("5E7C75"), 1.6, Qt.PenStyle.DashLine))
        p.drawLine(self.origin, self.destination)
        p.setFont(QFont("DejaVu Sans", 12, QFont.Weight.DemiBold))
        p.setPen(color("4F6963"))
        p.drawText(33, 44, "RIVER DISTRICT")
        p.setFont(QFont("DejaVu Sans", 11))
        p.drawText(32, 456, "Survey 08    /    Footpath")
        if self.hub.guides:
            p.setPen(QPen(color("79988F"), 1, Qt.PenStyle.DotLine))
            for i in range(48, 930, 48):
                p.drawLine(i, 0, i, 486)
            for i in range(48, 480, 48):
                p.drawLine(0, i, 948, i)
        p.setPen(QPen(color("E79420"), 6))
        p.drawEllipse(self.destination, 40, 40)
        p.setPen(color("71522A"))
        p.setFont(QFont("DejaVu Sans", 12, QFont.Weight.Bold))

        def caption(point, text):
            p.drawText(
                QRectF(point.x() - 105, point.y() + 53, 210, 27), Qt.AlignmentFlag.AlignCenter, text
            )

        caption(self.destination, "Arrived" if self.dropped and self.pointer is None else "Target")
        if not self.dropped:
            p.setPen(color("385672"))
            caption(self.origin, "Marker")
        marker = self.pointer if self.pointer is not None else self.marker
        r = 25 + self.hub.size_value
        p.setPen(QPen(color("FFFFFF"), 3))
        p.setBrush(color("2878EF"))
        p.drawRoundedRect(QRectF(marker.x() - r, marker.y() - r, r * 2, r * 2), 8, 8)
        p.setBrush(color("FFFFFF"))
        p.drawEllipse(marker, 5, 5)
        p.end()


class MenuButton(QPushButton):
    def enterEvent(self, event):
        self.parentWidget().toggle_menu()
        super().enterEvent(event)


class Board(QWidget):
    def __init__(self, document, audit, seed, vanish=False, noop=False, shift=False):
        super().__init__()
        self.doc, self.audit = document, audit
        self.vanish = vanish
        self.shift = shift
        self.noop = noop
        self.size_value = 0
        self.guides = False
        self.setWindowTitle("Wayfinder — Footpath")
        self.setFixedSize(1024, 768)
        self.move(195, 42)
        self.setStyleSheet("""
        QWidget {background: #202E32; color:#F7F4EB; font: 16px "DejaVu Sans"}
        QPushButton {border: 1px solid #5C6F71; background:#314246; border-radius:9px; font-weight: 600}
        QPushButton:pressed { background:#536764; }
        QSlider::groove:horizontal {height: 6px; background:#617C7C; border-radius:3px}
        QSlider::sub-page:horizontal {background:#92DCCA; border-radius:3px}
        QSlider::handle:horizontal {background:#FBF9F2;width:16px;height:16px;margin:-5px 0; border-radius:8px}
        """)
        rng = random.Random(seed)

        def label(text, x, y, w, h, style=""):
            lab = QLabel(text, self)
            lab.setGeometry(x, y, w, h)
            if style:
                lab.setStyleSheet(style)
            return lab

        label("Wayfinder", 38, 22, 240, 43, "font-size:27px; font-weight:700; color:#A8E7D6")
        label("Footpath", 233, 23, 220, 42, "font-size:19px")
        self.caption = label(
            "Move the blue marker to the amber target.",
            38,
            76,
            774,
            36,
            "color:#CFDCD9; font-size:17px",
        )
        self.map = Map(self, rng)
        origin = 44 + rng.randint(0, 120)
        self.value = label("0", origin + 443, 626, 50, 32, "color:#A8E7D6; font-weight:700")
        label("Size", origin, 626, 140, 32, "font-weight:600")
        slider = QSlider(Qt.Orientation.Horizontal, self)
        slider.setGeometry(origin, 658, 470, 30)
        slider.setAccessibleName("Size")
        slider.setRange(-10, 10)
        slider.setValue(0)
        slider.valueChanged.connect(self.resize_marker)
        label("-10", origin, 689, 50, 35, "color:#A7B5B5")
        label("10", origin + 448, 689, 40, 35, "color:#A7B5B5")
        self.status = label("Saved locally", 709, 644, 278, 46, "color:#B6CBC5")
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        columns = [656, 840]
        rng.shuffle(columns)
        self.layers = MenuButton("Layers", self)
        self.layers.setGeometry(columns[0], 25, 145, 42)
        self.layers.clicked.connect(self.toggle_menu)
        self.place = QPushButton("Place marker", self)
        self.place.setGeometry(columns[1], 25, 145, 42)
        self.place.clicked.connect(lambda: self.map.place())
        self.menu = QPushButton("Guides", self)
        self.menu.setGeometry(columns[0], 71, 145, 46)
        self.menu.clicked.connect(self.toggle_guides)
        self.menu.hide()
        self.commit("open")
        QApplication.instance().installEventFilter(self)

    def toggle_menu(self):
        if self.menu.isVisible():
            return
        self.menu.show()
        self.menu.raise_()
        self.event_log("reveal")
        if self.vanish:
            QTimer.singleShot(170, self.hide_menu)
        if self.shift:
            QTimer.singleShot(170, self.shift_menu)

    # Declare timed slots up front. PySide's first dynamic registration can
    # replace the window's accessibility object, a separate scope-loss case.
    @Slot()
    def shift_menu(self):
        # A different control occupies the original target, with a real,
        # separately observable unwanted edit if it is activated.
        old = self.menu.geometry()
        self.menu.move(415, old.y())
        self.place.setGeometry(old)
        self.event_log("relayout")

    @Slot()
    def hide_menu(self):
        self.menu.hide()
        self.event_log("vanished")

    def toggle_guides(self):
        self.event_log("activate")
        if self.noop:
            return
        self.guides = not self.guides
        self.map.update()
        self.menu.hide()
        self.commit("guides")

    def resize_marker(self, value):
        self.value.setText(str(value))
        self.size_value = value
        self.map.update()
        self.commit("size")

    def event_log(self, kind, **fields):
        with self.audit.open("a", encoding="utf-8") as stream:
            print(json.dumps({"ns": time.monotonic_ns(), "kind": kind, **fields}), file=stream)

    def eventFilter(self, obj, event):
        if event.spontaneous() and isinstance(obj, QWidget):
            if event.type() in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonRelease,
                QEvent.Type.MouseMove,
            ):
                self.event_log(
                    event.type().name,
                    x=event.globalPosition().x(),
                    y=event.globalPosition().y(),
                    button=event.button().value,
                    name=obj.accessibleName(),
                )
        return False

    def commit(self, event, **fields):
        state = {
            "size": self.size_value,
            "arrived": self.map.dropped,
            "guides": self.guides,
            "x": self.map.marker.x(),
            "y": self.map.marker.y(),
            "destination": [self.map.destination.x(), self.map.destination.y()],
            "origin": [self.map.origin.x(), self.map.origin.y()],
        }
        self.status.setText("Marker placed" if self.map.dropped else "Saved locally")
        tmp = self.doc.with_suffix(".partial")
        tmp.write_text(json.dumps(state) + "\n")
        tmp.replace(self.doc)
        self.event_log(event, **fields, **state)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("audit", type=Path)
    parser.add_argument("--seed", type=int, default=68)
    parser.add_argument("--vanish", action="store_true")
    parser.add_argument("--noop", action="store_true")
    parser.add_argument("--shift", action="store_true")
    opts = parser.parse_args()
    app = QApplication([])
    app.setApplicationName("Wayfinder")
    QAccessible.installFactory(accessibility)
    board = Board(opts.output, opts.audit, opts.seed, opts.vanish, opts.noop, opts.shift)
    board.show()
    board.activateWindow()
    sys.exit(app.exec())
