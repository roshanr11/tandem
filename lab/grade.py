"""Optical controls in Kdenlive's English, dark Effects workspace.

The initial view needs a single selected clip at its first frame, the
Video Equalizer and Exposure effects, and default values. Only the printed
numbers, slider rails, visible labels and the selected stack are examined.
There is no project file access, editor API, model or input here.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PySide6.QtGui import QFont

from aftertouch.desktop.pixels import _runs
from aftertouch.types import Control, Frame, NumberBox, Rect, Refused, Role, Surface

from .digits import Glyphs
from .ruler import words

BLUE = (53, 132, 174)
INACTIVE = (29, 56, 71)
NEUTRAL = (62, 65, 68)
THUMB = (41, 44, 48)


def crop(image, rect):
    return image.crop((rect.x, rect.y, rect.x + rect.w, rect.y + rect.h))


def one(items, message="No unique slider in this view"):
    found = list(items)
    if len(found) != 1:
        raise Refused(message)
    return found[0]


def tracks(pixels):
    # Derive the current track width, height and pitch from painted rails.
    # Reject a second matching stack even within the same window.
    mask = pixels[:, :, 0] == BLUE[0]
    mask &= pixels[:, :, 1] == BLUE[1]
    mask &= pixels[:, :, 2] == BLUE[2]
    runs = {}
    for top, bottom in _runs(mask.sum(axis=1) > 67):
        if bottom - top != 4:
            continue
        y = (bottom + top) // 2
        for x, stop in _runs(mask[y]):
            if stop - x > 66:
                runs.setdefault(x, []).append(y)
    groups = []
    for x, lines in runs.items():
        for i in range(len(lines) - 7):
            rows = lines[i : i + 8]
            pitch = rows[1] - rows[0]
            if not (28 <= pitch <= 40 and np.all(np.diff(rows) == pitch)):
                continue
            for start, pair in runs.items():
                if 15 < x - start < 65:
                    for j, y in enumerate(pair[:-1]):
                        # Without room for both rows the inspector can
                        # intercept a scroll as panel navigation.
                        if 126 <= y - rows[-1] <= 165 and pair[j + 1] - y == pitch:
                            groups.append((rows, x, y, start, pitch))
    return one(groups, "Show both full effects together")


def end_of_track(pixels, x, y):
    line = pixels[y, x:]
    left, right = one(
        (a, b) for a, b in _runs(np.all(line == NEUTRAL, axis=1)) if a < 520 and b - a > 200
    )
    if not 300 < right < 1500 or left < 25:
        raise Refused("The number field is too narrow")
    return right + x


@dataclass(frozen=True)
class Meter:
    name: str
    area: Rect
    left: int
    right: int
    low: float
    high: float
    tick: float
    wheel: bool

    @property
    def field(self):
        start = self.right + 5
        return Rect(start, self.area.y + 1, self.area.x + self.area.w - start - 1, self.area.h - 2)

    @property
    def readable(self):
        # At least twenty clear pixels on each side of a target. The typed
        # field accepts only digits for which we can also verify the rail.
        margin = (self.high - self.low) * 20 / (self.right - self.left - 14)
        return max(self.low + margin, 0), self.high - margin

    def read(self, strip, marks: Glyphs, numbers: Glyphs):
        # Both the sampled strip and full view include the label and
        # number. During motion the window origin may be nonzero.
        height, width = strip.shape[:2]
        y = height // 2
        x = self.left - self.area.x
        end = self.right - self.area.x
        zone = strip[:, : x - 5, 0]
        bg = int(zone[0, -1])
        if not 26 <= bg <= 42:
            raise Refused("Inspector appearance changed")
        text, _ = marks.read(zone, background=bg)
        if text != self.name:
            raise Refused("Slider label changed")
        center = strip[y, x:end]
        a, b = one((a, b) for a, b in _runs(np.all(center == THUMB, axis=1)) if 13 <= b - a <= 16)
        if (
            a < 15
            or b + 15 >= center.shape[0]
            or not any(np.all(center[2 : a - 4] == color) for color in (BLUE, INACTIVE))
            or not np.all(center[b + 4 : -2] == NEUTRAL)
        ):
            raise Refused("The visible scale is unclear")
        thumb = self.left + (a + b) / 2
        field = strip[y - 11 : y + 11, end + 8 : width - 4]
        active = np.all(field == (61, 174, 233), axis=2)
        selected = bool(active.sum() > 32)
        if selected:
            columns = _runs(active.any(axis=0))
            if not columns or len(columns) != 1:
                raise Refused("The numeric selection changed")
        token, caret = numbers.read(field[:, :, 0], background=61 if selected else 20, caret=True)
        if selected:
            # A partially selected suffix would append a digit to the
            # remaining prefix. Match the full text advance and all ink.
            start, end = columns[0]
            if (
                len(token) < 4
                or abs(end - start - numbers.advance[token]) > 1.1
                or np.any(field[:, :start, 0] > 125)
                or np.any(field[:, end:, 0] > 125)
                or not np.all(field[6:16, start:end, 0] >= 57)
            ):
                raise Refused("Select the entire number")
        draft = None
        if len(token) == 1:
            draft = int(token)
            fraction = (thumb - self.left - 7) / (self.right - self.left - 14)
            value = float(round(self.low + fraction * (self.high - self.low)))
        else:
            value = float(token)
        if not self.low <= value <= self.high:
            raise Refused("Outside the visible range")
        target = (
            self.left
            + 7
            + (self.right - self.left - 14) * (value - self.low) / (self.high - self.low)
        )
        if abs(thumb - target) > 1.75:
            raise Refused("Thumb and printed value disagree")
        return value, caret, selected, draft


def single_keyframe(strip):
    """The time ruler must show only one initial diamond at this scale."""
    if strip.ndim != 3 or strip.shape[0] != 9 or strip.shape[1] < 320:
        raise Refused("Show the whole keyframe ruler")
    row, column = np.indices(strip.shape[:2])
    diamond = abs(row - 4) + abs(column - 9) <= 4
    if not (
        np.all(strip[diamond] == (252, 252, 252))
        and np.all(strip[~diamond] == strip[0, 0])
        and np.max(strip[0, 0]) < 90
    ):
        raise Refused("Use only one starting keyframe")


def structure(view, areas):
    # Ignore the background tint that follows the active effect. Bind the
    # clip name, effect headers, visible controls and keyframe indicators.
    red = np.concatenate([np.asarray(crop(view, box))[:, :, 0].ravel() for box in areas])
    return red > 152, red < 136


class Inspector:
    def __init__(self, font: QFont):
        self.labels = Glyphs(font, ("Saturation", "Exposure"))
        self.dial = Glyphs(font, [f"{v / 100:.2f}" for v in range(0, 501, 5)])
        self.exact = Glyphs(font, ["0", "1", "2", "3", "0.000", "1.000", "2.000", "3.000"])
        self.bound = None

    def bind(self, surface: Surface, image):
        if self.bound or surface.app != "kdenlive" or surface.scale != 1:
            raise Refused("Select one Kdenlive window at standard scale")
        if image.size != (surface.bounds.w, surface.bounds.h):
            raise Refused("Unexpected capture size")
        pixels = np.asarray(image)
        rows, x, y, u, pitch = tracks(pixels)
        sy = rows[2]
        left, right = one(
            (a, b)
            for a, b in _runs(np.all(pixels[sy - 12] == pixels[sy - 12, x], axis=1))
            if a < x < b
        )
        if not (80 < x - left < 160 and 50 < u - left < 105):
            raise Refused("Expected labelled sliders")
        sr = end_of_track(pixels, x, sy)
        er = end_of_track(pixels, u, y)
        if sr + 5 != right or not 7 <= sr - er <= 21:
            raise Refused("Unexpected numeric fields")
        # The ends of both number boxes share a vertical edge.
        row = pixels[sy - 11]
        a, b = one((a, b) for a, b in _runs(np.all(row == (20, 22, 24), axis=1)) if a == right)
        if not 34 <= b - a <= 65:
            raise Refused("Number box width changed")
        width = b - left + 1
        self.sat = Meter(
            "Saturation", Rect(left, sy - pitch // 2, width, pitch), x, sr, 0, 5, 0.05, True
        )
        self.exp = Meter(
            "Exposure", Rect(left, y - pitch // 2, width, pitch), u, er, -3, 3, 1, False
        )
        self.diamond = Rect(left, y - 91, width, 9)
        self.guards = (
            Rect(left, rows[0] - 82, width, 63),
            Rect(left, rows[-1] + pitch // 2 + 6, width, y - rows[-1] - pitch - 8),
        )
        window = Rect(0, 0, *image.size)
        if any(not window.encloses(r) for r in (*self.guards, self.sat.area, self.exp.area)):
            raise Refused("Show both controls completely")
        upper, lower = (crop(image, b) for b in self.guards)
        first = " ".join(w for w, *_ in words(upper))
        second = " ".join(w for w, *_ in words(lower))
        if "Video Equalizer" not in first or "effects" not in first or "Exposure" not in second:
            raise Refused("Show the selected clip's Video Equalizer and Exposure")
        if "00:00:00:00" not in second:
            raise Refused("Go to the clip's first keyframe")
        self.ink, self.background = structure(image, self.guards)
        self.pattern = Frame.fingerprint(self.ink.tobytes())
        self.bound = surface
        controls = self.read(surface, image)
        if [c.value for c in controls] != [1.0, 0.0] or any(
            c.number.selected or c.number.draft is not None for c in controls
        ):
            self.bound = None
            raise Refused("Begin with neutral values and no unfinished edit")
        return controls

    def _strip(self, meter, strip):
        return meter.read(np.asarray(strip), self.labels, self.dial if meter.wheel else self.exact)

    def active(self, frame, control):
        # A focus switch to the trusted bar dims the rails. Those frames
        # are useful observations but cannot be used to type or scroll.
        meter = self.sat if control.name == "Saturation" else self.exp
        if frame.surface != self.bound or control.name != meter.name:
            return False
        return frame.image.getpixel((meter.left + 3, meter.area.center[1])) == BLUE

    def read_strip(self, strip, control):
        meter = self.sat if control.name == "Saturation" else self.exp
        value, _, selected, draft = self._strip(meter, strip)
        if selected or draft is not None:
            raise Refused("Still editing")
        return value

    def read(self, surface, image):
        if surface != self.bound:
            raise Refused("The video window changed")
        single_keyframe(np.asarray(crop(image, self.diamond)))
        ink, background = structure(image, self.guards)
        if np.any(ink & self.background) or np.any(background & self.ink):
            raise Refused("The selected clip, effect or keyframe changed")
        controls = []
        x, y = surface.bounds.x, surface.bounds.y
        for meter in (self.sat, self.exp):
            value, caret, selected, draft = self._strip(meter, crop(image, meter.area))
            controls.append(
                Control(
                    meter.name,
                    Role.SLIDER,
                    meter.area.offset(x, y),
                    value,
                    meter.low,
                    meter.high,
                    meter.tick,
                    ref=self.pattern,
                    rail=(meter.left + x + 7, meter.right + x - 7),
                    number=NumberBox(
                        meter.field.offset(x, y),
                        meter.wheel,
                        caret,
                        selected,
                        draft,
                        meter.readable,
                    ),
                    guard_regions=tuple(area.offset(x, y) for area in self.guards),
                )
            )
        if sum(c.number.selected or c.number.draft is not None for c in controls) > 1:
            raise Refused("Finish editing the active field")
        return tuple(controls)
