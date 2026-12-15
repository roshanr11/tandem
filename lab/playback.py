"""A standalone player for synthetic 640 by 360 silent films at 25 fps."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget


class Screen(QWidget):
    def __init__(self, path: Path, journal: Path, width: int):
        super().__init__()
        self.setWindowTitle("Sun & Moon")
        self.setFixedSize(width, width * 9 // 16)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Sun and Moon")
        self.setAccessibleDescription("Press Space to start the film")
        self.move((1440 - width) // 2, 112)
        self.path = path
        self.journal = journal
        self.stream = None
        self.frame = -1
        self.shown = -1
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.image = None

    def keyPressEvent(self, event):
        if self.stream is None and event.key() == Qt.Key.Key_Space:
            self.stream = subprocess.Popen(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-threads",
                    "1",
                    "-i",
                    str(self.path),
                    "-filter_threads",
                    "1",
                    "-vf",
                    "scale=640:360",
                    "-an",
                    "-pix_fmt",
                    "rgb24",
                    "-threads",
                    "1",
                    "-f",
                    "rawvideo",
                    "pipe:1",
                ],
                stdout=subprocess.PIPE,
            )
            self.timer.start(40)
            return
        super().keyPressEvent(event)

    def record(self, kind):
        with self.journal.open("a", encoding="utf-8") as out:
            out.write(json.dumps(dict(event=kind, frame=self.frame, ns=time.monotonic_ns())) + "\n")

    def tick(self):
        data = self.stream.stdout.read(640 * 360 * 3)
        if len(data) != 640 * 360 * 3:
            self.timer.stop()
            self.stream.stdout.close()
            self.record("failed" if data or self.stream.wait(timeout=3) else "finished")
            return
        self.image = QImage(data, 640, 360, 640 * 3, QImage.Format.Format_RGB888).copy()
        self.frame += 1
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if self.image is None:
            p.fillRect(self.rect(), QColor("#131d36"))
            p.setFont(QFont("DejaVu Sans", 20))
            p.setPen(QColor("#ffdd81"))
            p.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, "Sun & Moon    ·    Space to play"
            )
        else:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(self.rect(), self.image)
        p.end()
        if self.shown != self.frame:
            self.shown = self.frame
            self.record("paint")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path", type=Path)
    ap.add_argument("journal", type=Path)
    ap.add_argument("--width", type=int, choices=(640, 800, 960), default=800)
    arguments = ap.parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Sun and Moon")
    viewer = Screen(**vars(arguments))
    viewer.show()
    sys.exit(app.exec())
