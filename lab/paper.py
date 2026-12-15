"""Optical grounding and postconditions for a radial drawing surface."""

from __future__ import annotations

import math

import numpy as np
from PIL import Image

from aftertouch.types import Control, Frame, Op, Rect, Refused, Role

from .ruler import words


def _spans(mask):
    edges = np.flatnonzero(np.diff(np.r_[0, mask, 0]))
    return [(int(i), int(j)) for i, j in edges.reshape(-1, 2)]


def page(image):
    """Require one large, uninterrupted ivory square with visible edges."""
    g = np.asarray(image.getchannel("G"))
    p = g == 247
    # Clock hands can cover almost a whole row at quarter past or to
    # the hour. Use only the outside edges to establish the paper boundary.
    columns = np.flatnonzero(p.sum(axis=0) >= 400)
    rows = np.flatnonzero(p.sum(axis=1) >= 400)
    if not columns.size or not rows.size:
        raise Refused("Show one whole page")
    x, right = int(columns[0]), int(columns[-1]) + 1
    y, bottom = int(rows[0]), int(rows[-1]) + 1
    size = right - x
    if not (size == bottom - y and 400 <= size <= 600):
        raise Refused("Fit one square on screen")
    for box in (
        (x, y, right, y + 6),
        (x, bottom - 6, right, bottom),
        (x, y, x + 6, bottom),
        (right - 6, y, right, bottom),
    ):
        if image.crop(box).getcolors(1) != [(size * 6, (255, 247, 223))]:
            raise Refused("Page margin covered")
    return Rect(x, y, size, size)


def bar(image, board):
    """Identify a stack of equally sized blue brushes to the right of the work."""
    start = board.x + board.w
    raw = np.asarray(image.getchannel("G"))[:, start:]
    blue = raw == 68
    bands = [(a, b) for a, b in _spans(blue.sum(axis=1) > 62) if b - a > 36]
    if not 2 <= len(bands) <= 9:
        raise Refused("Show the brushes beside the page")
    # Use interior bounds, excluding rounded corners and any focus outline.
    regions = []
    for top, bottom in bands:
        cols = np.flatnonzero(blue[top + 6 : bottom - 6].sum(axis=0) > 12)
        if cols.size < 110:
            raise Refused("Brush name obscured")
        u, v = int(cols[0]), int(cols[-1]) + 1
        if not (180 <= v - u <= 240 and 40 <= bottom - top <= 90):
            raise Refused("Brush panel changed")
        mid = (top + bottom) // 2
        regions.append(Rect(start + (u + v) // 2 - 94, mid - 23, 188, 46))
    return regions


class PaperReader:
    def __init__(self):
        self.stamp = None
        self.names = ()

    def read(self, surface, image: Image.Image):
        sheet = page(image)
        items = bar(image, sheet)
        # Reuse the names only if every printed label still matches. Keep
        # the tool's independent status light out of the OCR strip.
        sample = Image.new("RGB", (116, 48 * len(items)), "#254459")
        for i, r in enumerate(items):
            x, y = r.center
            sample.paste(image.crop((x - 54, y - 21, x + 62, y + 21)), (0, i * 48 + 3))
        token = Frame.fingerprint(sample.tobytes())
        if self.stamp != token:
            ocr = words(sample)
            names = [name for name, x, y in ocr]
            if (
                len(names) != len(items)
                or len(set(names)) != len(items)
                or any(abs(24 + 48 * i - y) > 11 for i, (_, x, y) in enumerate(ocr))
            ):
                raise Refused("I couldn't read each brush once")
            self.stamp, self.names = token, names
        origin = surface.bounds.x, surface.bounds.y
        buttons = []
        for r, name in zip(items, self.names, strict=True):
            cx, cy = r.center
            color = image.getpixel((cx + 81, cy))
            if color not in ((157, 231, 205), (37, 68, 89)):
                raise Refused("Brush status unclear")
            buttons.append(
                Control(
                    name,
                    Role.BUTTON,
                    r.offset(*origin),
                    checked=color == (157, 231, 205),
                    ref=token + ":" + name,
                )
            )
        x0 = min(item.x for item in items)
        y0 = min(item.y for item in items)
        guard = Rect(x0, y0, max(r.x + r.w for r in items) - x0, max(r.y + r.h for r in items) - y0)
        paper = Control(
            "Paper",
            Role.CANVAS,
            sheet.offset(*origin),
            ref="ivory:" + token,
            guard_regions=(guard.offset(*origin),),
        )
        return paper, *buttons


def crop(frame, paper):
    x, y = frame.surface.local((paper.rect.x, paper.rect.y))
    return frame.image.crop((x, y, x + paper.rect.w, y + paper.rect.h))


def red(image):
    pixels = np.asarray(image)
    return (pixels[:, :, 0] > 165) & (pixels[:, :, 1] < 110) & (pixels[:, :, 2] < 90)


def vector(image: Image.Image, center):
    y, x = np.nonzero(red(image))
    if len(x) < 550:
        return None
    return math.atan2(float(y.mean() - center[1]), float(x.mean() - center[0]))


def contains_ink(image, tool, origin, end):
    """Independently sample the rim, divisions, or line. An arbitrary delta cannot pass."""
    x, y = origin
    dx, dy = end[0] - x, end[1] - y
    r = math.hypot(dx, dy)
    theta = math.atan2(dy, dx)
    if tool == "Sweep":
        seen = vector(image, origin)
        return seen is not None and math.cos(theta - seen) > 0.996
    if tool in ("Ring", "Index", "Scale"):
        count, offset = {"Ring": (43, 0), "Index": (12, 22), "Scale": (60, 6)}[tool]
        samples = [(r - offset, theta + k * math.tau / count) for k in range(count)]
    elif tool in ("Broad", "Fine"):
        samples = [(r * k / 20, theta) for k in range(3, 20)]
    else:
        return False
    for distance, angle in samples:
        i, j = round(x + distance * math.cos(angle)), round(y + distance * math.sin(angle))
        if not (0 <= i < image.width and 0 <= j < image.height):
            return False
        red_value, green, blue = image.getpixel((i, j))
        if tool == "Fine":
            if not (26 < red_value < 45 and 64 < green < 88 and 85 < blue < 110):
                return False
        elif not (red_value < 110 and green < 125 and blue < 140):
            return False
    return True


def verify(frame, p, c):
    if not c:
        return None
    if p.op == Op.CLICK and c.role == Role.BUTTON:
        return lambda f: bool(
            (current := f.find(c.name))
            and current.anchor == c.anchor
            and current.checked
            and [b for b in f.controls if b.checked] == [current]
        )
    if p.op != Op.DRAG or c.role != Role.CANVAS or not p.point or not p.end:
        return None
    tools = [b for b in frame.controls if b.checked]
    if len(tools) != 1:
        return None
    tool = tools[0]
    x, y = frame.surface.local((c.rect.x, c.rect.y))
    start, end = (p.point[0] - x, p.point[1] - y), (p.end[0] - x, p.end[1] - y)

    def satisfied(f):
        return (
            f.find(tool.name) == tool
            and f.find(c.name) == c
            and contains_ink(crop(f, c), tool.name, start, end)
        )

    return satisfied
