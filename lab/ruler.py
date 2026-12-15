"""An optical time ruler for a disposable clip in the Breeze Dark layout.

The user (or test operator) first brings the Clip Monitor to the front.
This reader can describe a visible ruler. It has no input or file access.
"""

from __future__ import annotations

import io
import os
import subprocess

import numpy as np
from PIL import Image, ImageOps

from aftertouch.types import Control, Frame, Rect, Refused, Role, Surface


def words(image: Image.Image) -> list[tuple[str, int, int]]:
    """Word centers in an English toolbar crop, in original pixel coordinates."""
    buf = io.BytesIO()
    gray = ImageOps.invert(image.convert("L"))
    gray.resize((2 * gray.width, 2 * gray.height)).save(buf, "PNG")
    try:
        tsv = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", "6", "tsv"],
            input=buf.getvalue(),
            capture_output=True,
            timeout=6,
            check=True,
            env={"PATH": os.environ["PATH"], "OMP_THREAD_LIMIT": "1"},
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused("Cannot read the visible toolbar") from e
    result = []
    for line in tsv.decode("utf-8", "replace").splitlines()[1:]:
        a = line.split("\t")
        if len(a) == 12 and a[0] == "5" and float(a[10]) > 65:
            x, y, w, h = map(int, a[6:10])
            result.append((a[11], (2 * x + w) // 4, (2 * y + h) // 4))
    return result


def band(image: Image.Image) -> Rect:
    """Find a single broad blue 12 px zone with a dark 12 px lane above it."""
    w, h = image.size
    patch = np.asarray(image.crop((w - 260, 0, w, h)))
    blue = (patch[:, :, 0] == 53) & (patch[:, :, 1] == 143) & (patch[:, :, 2] == 191)
    edges = np.flatnonzero(np.diff(np.r_[0, blue.sum(axis=1) > 220, 0]))
    runs = [int(i) for i, j in edges.reshape(-1, 2) if j - i == 12 and 180 < i < h - 100]
    if len(runs) != 1:
        raise Refused("No single full clip ruler")
    y = runs[0]
    # The first column is a light tick. Verify continuity and a separator
    # all the way to the left, not just a handful of samples in the video.
    row = np.asarray(image.crop((0, y, w, y + 1)), dtype=np.int16)[0]
    start = np.where(np.all(row == [76, 78, 81], axis=1))[0]
    if not start.size:
        raise Refused("No clip monitor boundary")
    a = int(start[-1] + 1)
    if not (400 < w - a < w * 0.75 and np.mean((row[a:, 2] - row[a:, 0]) > 50) > 0.95):
        raise Refused("Cannot establish the extent of the clip")
    return Rect(a, y - 12, w - a, 12)


def position(image: Image.Image, lane: Rect) -> int | None:
    """Require both the point and the widening sides of the white triangle."""
    x, y, w, h = lane.xywh
    area = np.asarray(image.crop((x, y, x + w, y + h)))
    # Fractional frame-to-pixel transforms can spread the tip over
    # adjacent pixels. Check the combined brightness and the whole wedge.
    strength = np.maximum(0, area[-1].min(axis=1).astype(int) - 20)
    tips = np.flatnonzero(strength > 10)
    # A half-opacity triangle indicates an outstanding seek in this
    # layout. Keep watching the same source. It supplies no position
    # and cannot satisfy a transition or authorize another click.
    waiting = 103 <= strength.sum() <= 128
    if not (
        1 <= tips.size <= 2
        and tips[-1] - tips[0] <= 1
        and (waiting or 207 <= strength.sum() <= 250)
    ):
        raise Refused("Missing or ambiguous playhead")
    u = int(strength.argmax())
    white = area.min(axis=2) > (75 if waiting else 115)
    for height in (1, 4, 8, 11):
        row = white[-height - 1]
        first, last = max(0, u - height), min(w - 1, u + height)
        if (
            not row[first + 1 : last].all()
            or row[: max(0, first - 1)].any()
            or row[last + 2 :].any()
        ):
            raise Refused("Unexpected time ruler")
        if not last - first <= int(row.sum()) <= last - first + 2:
            raise Refused("Uncertain playhead width")
    if np.mean(area[1:, :, 0] < 40) < 0.93:
        raise Refused("The time ruler is covered")
    return None if waiting else u


def viewport(image: Image.Image, lane: Rect) -> Rect:
    # A letterboxed 16:9 preview. The visible gray edge ends at the lane.
    right = lane.x + lane.w
    edge = np.asarray(image.crop((right - 12, 0, right - 8, lane.y)))
    other = np.flatnonzero(np.any(edge != 83, axis=(1, 2)))
    if not other.size:
        raise Refused("No clip header")
    top = int(other[-1]) + 1
    h = lane.y - top
    w = round(h * 16 / 9)
    if not (30 <= top and h >= 160 and w + 32 < lane.w):
        raise Refused("Expected a wide clip monitor and a 16:9 project")
    return Rect(lane.x + (lane.w - w) // 2, top, w, h)


class ClipMonitor:
    """Confirm the heading optically once. Rebind the exact paint on every read."""

    def __init__(self):
        self.confirmed = None

    def read(self, surface: Surface, image: Image.Image) -> tuple[Control, ...]:
        if (
            surface.scale != 1
            or image.size != (surface.bounds.w, surface.bounds.h)
            or image.width < 780
        ):
            raise Refused("Clip monitor needs a large, unscaled desktop")
        lane = band(image)
        tip = position(image, lane)
        view = viewport(image, lane)
        header = image.crop((lane.x, view.y - 30, lane.x + 280, view.y))
        # Include the source line under the transport controls in the local
        # binding. The ruler can move, the source and heading must be stable.
        info = image.crop((lane.x, lane.y + 66, image.width, lane.y + 95))
        fingerprint = Frame.fingerprint(header.tobytes() + info.tobytes())
        if not self.confirmed:
            if [w for w, _, _ in words(header)][:2] != ["Clip", "Monitor"]:
                raise Refused("Bring the Clip Monitor to the front")
            self.confirmed = (surface, lane, view, fingerprint)
        if (surface, lane, view, fingerprint) != self.confirmed:
            raise Refused("The visible clip changed. Choose it again.")
        dx, dy = surface.bounds.x, surface.bounds.y
        rail = lane.offset(dx, dy)
        return (
            Control(
                "Playhead",
                Role.SCRUBBER,
                rail,
                tip,
                0,
                rail.w,
                ref=fingerprint,
                rail=(rail.x, rail.x + rail.w - 1),
                guard_regions=(
                    Rect(lane.x + dx, view.y + dy - 30, 280, 30),
                    Rect(lane.x + dx, lane.y + dy + 66, lane.w, 29),
                    # Ignore transient source name and timecode over the image.
                    Rect(view.x + dx, view.y + dy + 30, view.w, view.h - 60),
                ),
            ),
            Control("Preview", Role.LABEL, view.offset(dx, dy), ref=fingerprint),
        )
