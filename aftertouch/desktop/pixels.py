"""A conservative optical grounder for labelled horizontal rails.

Discover long, paired horizontal edge runs interrupted by a thumb. Read the
printed name and range once per layout. Track the rendered thumb between frames.
This deliberately supports a small visual vocabulary. No toolkit, process
memory, private selectors, expected label list or fixture configuration.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps

from ..types import Control, Frame, Rect, Refused, Role, Surface


def _runs(mask):
    return np.flatnonzero(np.diff(np.r_[0, mask, 0])).reshape(-1, 2).tolist()


@dataclass(frozen=True)
class Rail:
    left: int
    right: int
    y: int

    def patches(self, gray):
        a, b, y = self.left, self.right, self.y
        return (
            gray.crop((a - 4, y - 47, min(a + 171, b - 55), y - 13)),
            gray.crop((a - 4, y + 10, a + 68, y + 37)),
            gray.crop((b - 69, y + 11, b + 5, y + 40)),
        )

    def signature(self, gray):
        return Frame.fingerprint(b"".join(p.tobytes() for p in self.patches(gray)))

    def thumb(self, gray):
        area = np.asarray(
            gray.crop((self.left, self.y - 12, self.right, self.y + 12)), dtype=np.int16
        )
        # Above and below the rail, only the thumb should protrude.
        background = int(np.median(area[0]))
        diff = np.abs(area - background) > 43
        runs = _runs(diff[7] & diff[-8])
        valid = [(a, b) for a, b in runs if 4 <= b - a <= 32]
        if len(valid) != 1:
            raise Refused("No unique visible slider thumb")
        first, last = valid[0]
        center = (first + last) // 2
        vertical = np.where(diff[:, center])[0]
        radius = round((int(vertical[-1]) - int(vertical[0]) + 1) / 2)
        if not 5 <= radius <= 12:
            raise Refused("Unexpected slider geometry")
        return center + self.left, radius


def _detect(gray):
    rows = np.asarray(gray, dtype=np.int16)
    delta = np.abs(rows[1:] - rows[:-1]) > 28
    candidates = {}
    for y in np.flatnonzero(delta.sum(axis=1) > 110).tolist():
        runs = [(a, b) for a, b in _runs(delta[y]) if b - a > 40]
        for (left, x), (u, right) in zip(runs, runs[1:], strict=False):
            if not (4 <= u - x <= 32 and right - left >= 145):
                continue
            key = (left, right)
            if key in candidates and 3 <= y - candidates[key] <= 10:
                rail = Rail(left - 1, right + 1, (y + candidates[key] + 1) // 2 + 1)
                try:
                    rail.thumb(gray)
                except Refused:
                    continue
                yield rail
            candidates[key] = y


def _ocr(rails, gray):
    if not rails or len(rails) > 15:
        raise Refused("No unambiguous group of slider rails")
    row_height = 144
    sheet = Image.new("L", (1100, len(rails) * row_height), 255)
    signs = []
    for j, r in enumerate(rails):
        for i, patch in enumerate(r.patches(gray)):
            if patch.getpixel((0, 0)) < 128:
                patch = ImageOps.invert(patch)
            high = ImageOps.autocontrast(patch)
            if i == 1:
                # Tesseract can drop an isolated minus sign. Check the ink too.
                ink = np.asarray(high) < 130
                spans = _runs(ink.any(0))
                signed = False
                if spans:
                    a, b = spans[0]
                    signed = bool(b - a >= 3 and ink[:, a:b].any(1).sum() <= 3)
                signs.append(signed)
            sheet.paste(
                high.resize((patch.width * 3, patch.height * 3)),
                ((20, 555, 805)[i], j * row_height + 20),
            )
    buf = io.BytesIO()
    sheet.save(buf, "PNG")
    try:
        proc = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", "6", "tsv"],
            input=buf.getvalue(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=True,
            env={"PATH": os.environ["PATH"], "OMP_THREAD_LIMIT": "1"},
        )
    except (OSError, subprocess.SubprocessError) as err:
        raise Refused("Tesseract required for optical labels") from err
    rows = [[[], [], []] for _ in rails]
    for line in proc.stdout.decode("utf-8", "replace").splitlines()[1:]:
        fields = line.split("\t")
        if len(fields) != 12 or fields[0] != "5":
            continue
        left, top = int(fields[6]), int(fields[7])
        idx = top // row_height
        col = int(left > 540) + int(left > 790)
        if idx >= len(rows) or float(fields[10]) < 35:
            raise Refused("Uncertain label or slider range")
        rows[idx][col].append(fields[11])
    for row, negative in zip(rows, signs, strict=True):
        name = " ".join(row[0])
        lo, hi = "".join(row[1]), "".join(row[2])
        if not name or not re.fullmatch(r"-?\d+", lo) or not hi.isdigit():
            raise Refused("Unreadable printed scale")
        low, high = int(lo), int(hi)
        if negative:
            low = -abs(low)
        if low >= high:
            raise Refused("Invalid optical scale")
        yield name, low, high


class PixelReader:
    def __init__(self):
        self.layout = {}

    def read(self, surface: Surface, image: Image.Image) -> tuple[Control, ...]:
        gray = image.convert("L")
        layout = self.layout.get(surface)
        if not layout or any(r.signature(gray) != fingerprint for r, fingerprint, _ in layout):
            rails = list(_detect(gray))
            layout = [
                (r, r.signature(gray), text)
                for r, text in zip(rails, _ocr(rails, gray), strict=True)
            ]
            self.layout = {surface: layout}
        controls = []
        for r, fingerprint, (name, low, high) in layout:
            thumb, radius = r.thumb(gray)
            left, right = r.left + radius, r.right - radius
            value = low + round((thumb - left) / (right - left) * (high - low))
            if not low <= value <= high:
                raise Refused("Thumb outside the valid scale")
            a, y = surface.to_screen((r.left, r.y))
            b, _ = surface.to_screen((r.right, r.y))
            start = surface.to_screen((left, r.y))[0]
            end = surface.to_screen((right, r.y))[0]
            controls.append(
                Control(
                    name,
                    Role.SLIDER,
                    Rect(a, y - radius - 3, b - a, 2 * radius + 6),
                    float(value),
                    low,
                    high,
                    ref=fingerprint,
                    rail=(start, end),
                )
            )
        return tuple(controls)


def read_thumb(image: Image.Image, control: Control) -> float:
    """Decode the center of a 24 px high control crop. No labels or other content."""
    if control.low is None or control.high is None:
        raise Refused("No range")
    thumb, radius = Rail(0, image.width, 12).thumb(image.convert("L"))
    track = image.width - 2 * radius
    if track <= 0 or control.high - control.low > track / 2:
        raise Refused("Too few pixels to resolve individual steps")
    value = control.low + round((thumb - radius) * (control.high - control.low) / track)
    if not control.low <= value <= control.high:
        raise Refused("Thumb outside visible range")
    return float(value)
