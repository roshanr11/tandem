"""Read a small, known family of printed UI values without shipping any font.

The operator supplies a Qt font and a finite vocabulary. Paint reference
glyphs locally and compare the whole ink region. No crop is persisted.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QImage, QPainter

from aftertouch.types import Refused


def extent(mask):
    y, x = np.nonzero(mask)
    if not x.size:
        raise Refused("No printed digits")
    return int(x.min()), int(y.min()), int(x.max() + 1), int(y.max() + 1)


def template(font, text):
    surface = QImage(360, 40, QImage.Format.Format_RGB32)
    surface.fill(Qt.GlobalColor.black)
    with QPainter(surface) as brush:
        brush.setFont(font)
        brush.setPen(Qt.GlobalColor.white)
        brush.drawText(QPointF(4, 28), text)
    channel = np.frombuffer(surface.bits(), np.uint8).reshape(40, 360, 4)[:, :, 2]
    left, top, right, bottom = extent(channel >= 112)
    if left <= 0 or right >= 360:
        raise Refused("Cannot fit the inspector font")
    return channel[top:bottom, left:right].copy()


class Glyphs:
    def __init__(self, font: QFont, vocabulary):
        self.spelling = tuple(vocabulary)
        self.targets = tuple(template(font, word) for word in self.spelling)
        metrics = QFontMetricsF(font)
        self.advance = {text: metrics.horizontalAdvance(text) for text in self.spelling}

    def read(self, red, *, background=20, caret=False) -> tuple[str, bool]:
        """Allow one blinking full-height cursor, with all other ink required."""
        norm = np.clip(
            (red.astype(np.int16) - background) * (255 / (252 - background)), 0, 255
        ).astype(np.int16)
        ink = norm >= 112
        lines = np.flatnonzero(ink.sum(axis=0) >= 12)
        if lines.size and (not caret or lines.size != 1):
            raise Refused("Unexpected selection in the number")
        if lines.size:
            ink[:, lines] = False
        left, top, right, bottom = extent(ink)
        actual = norm[top:bottom, :]
        viable = []
        for text, reference in zip(self.spelling, self.targets, strict=True):
            height, width = reference.shape
            if height != bottom - top or not (width - lines.size <= right - left <= width):
                continue
            # A cursor can occlude the last ink column of a single digit.
            for start in {left, right - width}:
                if start < 0 or start + width > red.shape[1]:
                    continue
                residual = np.abs(actual[:, start : start + width] - reference)
                if lines.size and start <= lines[0] < start + width:
                    residual[:, int(lines[0]) - start] = 0
                if residual.mean() <= 5 and residual.max() <= 75:
                    viable.append(text)
                    break
        if len(viable) != 1:
            raise Refused("The printed number is unfamiliar or ambiguous")
        return viable[0], bool(lines.size)
