"""A keyboard-operable sketch preview and receipt, in a different window from the editor."""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from examples.station import STEPS

from .panel import DESK_FLAGS

TICK = "#99E8C5"
LIGHT = "#F7F3E8"
GRAY = "#C2D0D8"
GOLD = "#FFD587"
NIGHT = "#0D1B2B"


def text(parent, copy, x, y, w, h, size, color=LIGHT, bold=False):
    widget = QLabel(copy, parent)
    widget.setGeometry(x, y, w, h)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setStyleSheet(f"color:{color};background:transparent")
    font = QFont("DejaVu Sans")
    font.setPixelSize(size)
    font.setBold(bold)
    widget.setFont(font)
    return widget


class Reference(QWidget):
    """The live reference is always labelled, even when the editor is blank."""

    def __init__(self, parent, zone):
        super().__init__(parent)
        self.zone = zone
        self.setGeometry(22, 95, 410, 155)
        self.setAccessibleName("Clock preview")
        self.setAccessibleDescription("Live time reference. The saved drawing is separate.")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.timer.start(160)
        self.stamp = text(self, "", 184, 49, 212, 44, 29, LIGHT, True)
        text(self, "LIVE REFERENCE", 184, 21, 212, 21, 14, GOLD, True)
        sign = "+" if zone >= 0 else "−"
        suffix = f"{sign}{abs(zone) // 60:02}:{abs(zone) % 60:02}" if zone else ""
        text(self, "UTC" + suffix, 184, 98, 212, 25, 17, GRAY)

    def paintEvent(self, _):
        now = time.time() + self.zone * 60
        self.stamp.setText(time.strftime("%H:%M:%S", time.gmtime(now)))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#1E3445"))
        p.drawRoundedRect(QRectF(self.rect()), 18, 18)
        p.translate(82, 77)
        p.setBrush(QColor("#FFF7DF"))
        p.drawEllipse(QPointF(), 63, 63)
        for n in range(60):
            p.setPen(QPen(QColor(NIGHT), 1.2 if n % 5 else 3.8))
            p.drawLine(0, -57, 0, -53 if n % 5 else -49)
            p.rotate(6)
        for period, length, width, color in (
            (43200, 30, 6, NIGHT),
            (3600, 45, 3, "#245062"),
            (60, 41, 1.7, "#DC492B"),
        ):
            p.save()
            p.rotate(now % period * 360 / period)
            p.setPen(QPen(QColor(color), width))
            p.drawLine(0, 8 if period == 60 else 0, 0, -length)
            if period == 60:
                p.setBrush(QColor(color))
                p.drawEllipse(QPointF(0, -34), 2, 2)
                p.drawEllipse(QPointF(), 3.5, 3.5)
            p.restore()


class Folio(QWidget):
    """Each tick records a separately witnessed edit. Saving remains a separate decision."""

    def __init__(self, bounds, zone):
        super().__init__(None, DESK_FLAGS)
        self.setWindowTitle("Tandem — Clock preview")
        self.setGeometry(927, bounds.y, 454, bounds.h)
        self.setAccessibleName("Tandem sketch controls")
        self.setStyleSheet("""
            QWidget { background: #0D1B2B }
            QPushButton { background: #30465B;color:#F7F3E8;border-radius:10px;
              font: bold 16px "DejaVu Sans";border:3px solid transparent }
            QPushButton#go { background:#99E8C5;color:#0D1B2B }
            QPushButton#stop { background:#FFAD91;color:#30190C }
            QPushButton:focus { border:3px solid #EEAE3A }
            QPushButton:disabled { background:#273A49;color:#B4C6D2 }
        """)
        h = self.height()
        text(self, "AFTERTOUCH", 26, 17, 150, 28, 15, TICK, True)
        self.scope = text(self, "Capture off", 163, 17, 262, 28, 15, GRAY, True)
        self.scope.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        text(self, "Station clock", 23, 45, 389, 46, 29, LIGHT, True)
        self.dial = Reference(self, zone)
        self.heading = text(self, "Preview   /   No edits", 26, 266, 395, 26, 16, GOLD, True)
        self.rows = []
        gap = (h - 467) // 6
        for i, (_, title) in enumerate(STEPS):
            top = 298 + i * gap
            indicator = text(self, "", 26, top + 4, 21, 21, 16, NIGHT, True)
            indicator.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label = text(self, title, 63, top, 348, 29, 17, LIGHT)
            self.rows.append((indicator, label))
        self.explain = text(self, "", 25, h - 159, 403, 64, 15, GRAY)
        self.explain.setWordWrap(True)
        self.action = QPushButton(self)
        self.action.setGeometry(24, h - 88, 271, 46)
        self.leave = QPushButton("&Quit", self)
        self.leave.setGeometry(306, h - 88, 124, 46)
        self.keys = text(
            self, "Tab to move    ·    Alt + Q to leave", 24, h - 36, 419, 28, 13, GRAY
        )
        self.count = 0
        self.progress(0)
        self.state("preview")
        self.action.setFocus()

    def progress(self, n):
        self.count = n
        for i, (light, label) in enumerate(self.rows):
            done = i < n
            light.setStyleSheet(
                f"background:{TICK if done else '#203346'};color:{NIGHT if done else GRAY};border-radius:10px"
            )
            light.setText("✓" if done else "")
            light.setAccessibleName(("Verified " if done else "Pending ") + STEPS[i][1])
            label.setText(STEPS[i][1])
        if n:
            self.heading.setText(f"Verified on screen    {n} / 6")

    def state(self, phase, message=""):
        self.phase = phase
        label, tip, scope = {
            "preview": (
                "&Check blank page",
                "Read just the Meridian window. All processing stays on this computer. Microphone off.",
                "Capture off",
            ),
            "connecting": (
                "Checking…",
                "Reading the visible brushes and page.",
                "Viewing Meridian",
            ),
            "ready": (
                "&Draw six strokes",
                "Allow six tool choices and six drags on this blank page. The red hand will rotate.",
                "Viewing Meridian",
            ),
            "working": (
                "&Stop",
                "Drawing in Meridian. Move the pointer or press Escape twice to take control.",
                "Controlling Meridian",
            ),
            "done": (
                "Hide &preview",
                "Your turn. Use Ctrl + S in Meridian to save. The red hand rotates from its saved angle.",
                "Capture off",
            ),
            "held": ("Hide &preview", "Check the page for a partial stroke.", "Capture off"),
        }[phase]
        self.action.setObjectName("stop" if phase == "working" else "go")
        self.action.style().unpolish(self.action)
        self.action.style().polish(self.action)
        self.action.setText(label)
        self.action.setEnabled(phase != "connecting")
        self.scope.setText(scope)
        self.explain.setText(message or tip)
        self.keys.setText(
            "F2 or double Esc to stop    ·    Alt + Q to leave"
            if phase == "working"
            else "Tab to move    ·    Alt + Q to leave"
        )
        if phase == "done":
            self.heading.setText("Six verified strokes    /    Your turn")
        if phase == "held":
            self.heading.setText(f"Stopped   /   {self.count} of 6 verified")
