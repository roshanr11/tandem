"""Trusted optical checks and a one-canvas, four-key practice grant."""

from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from aftertouch.desktop.x11 import XDesktop
from aftertouch.navigation import ARROWS, Navigation
from aftertouch.policy import Grant
from aftertouch.types import Control, Frame, Op, Point, Rect, Refused, Role, Surface

from .environment import process

GOALS = tuple(
    f"{verb} the {color}beacon"
    for verb in ("reach", "sail to", "go to", "take me to")
    for color in ("", "gold ")
)
LITERALS = frozenset(
    form.format(direction)
    for form in ("{}", "go {}", "move {}", "one step {}", "press {} arrow")
    for direction in ARROWS
)

VOICE = (
    "sail to the beacon",
    "reach the beacon",
    "go to the gold beacon",
    "show me the next move",
    "move right",
    "move left",
    "move up",
    "move down",
    "go faster",
    "go slower",
)


@dataclass(frozen=True)
class Chart:
    surface: Surface


@asynccontextmanager
async def open_chart(seed: int, *, journal: Path | None = None, staged=False):
    async with process(
        sys.executable,
        "-m",
        "lab.passage",
        "--seed",
        str(seed),
        *(["--staged"] if staged else []),
        *(["--audit", str(journal)] if journal else []),
    ) as surface:
        if surface.app != "Night Passage" or surface.document != "Night Passage":
            raise Refused("Select the practice chart")
        yield Chart(surface)


class Coast:
    """Locate the single continuous blue frame on the independent game window."""

    def read(self, surface: Surface, image: Image.Image) -> tuple[Control]:
        if image.size != (surface.bounds.w, surface.bounds.h) or surface.scale != 1:
            raise Refused("Use a 1x practice display")
        # Locate the long edges cheaply on a single channel. Check the
        # perimeter in all three channels and reject partial borders.
        channel = np.asarray(image.getchannel("R")) == 67
        rows = np.flatnonzero(channel.sum(axis=1) >= 500)
        cols = np.flatnonzero(channel.sum(axis=0) >= 350)
        if len(rows) != 4 or len(cols) != 4:
            raise Refused("No complete chart frame")
        left, a, b, r = map(int, cols)
        t, i, j, d = map(int, rows)
        w, h = b - a - 1, j - i - 1
        if (
            (a, r, i, d) != (left + 1, b + 1, t + 1, j + 1)
            or w * 7 != h * 10
            or w % 10
            or not 500 <= w <= 900
        ):
            raise Refused("Unexpected chart size")
        strips = [
            (left, t, r + 1, t + 2),
            (left, d - 1, r + 1, d + 1),
            (left, t, left + 2, d + 1),
            (r - 1, t, r + 1, d + 1),
        ]
        for box in strips:
            if image.crop(box).getextrema() != ((67, 67), (135, 135), (145, 145)):
                raise Refused("Chart edge changed")
        rect = Rect(a + 1, i + 1, w, h).offset(surface.bounds.x, surface.bounds.y)
        # This keyboard-only application has one focusable view. The OS
        # focus of the selected top-level window is checked separately.
        return (Control("Chart", Role.CANVAS, rect, focused=True, ref="visible chart"),)


@dataclass(frozen=True)
class Positions:
    boat: Point
    beacon: Point
    reefs: frozenset[Point]


def positions(frame: Frame) -> Positions | None:
    canvas = frame.find("Chart", Role.CANVAS)
    if not canvas or not frame.surface.bounds.encloses(canvas.rect) or frame.surface.scale != 1:
        return None
    x, y = frame.surface.local((canvas.rect.x, canvas.rect.y))
    step = canvas.rect.w // 10
    if not (step >= 50 and (10 * step, 7 * step) == (canvas.rect.w, canvas.rect.h)):
        return None
    # Match interiors of flat fills in the full-resolution source. The
    # gold border remains visible even when the boat reaches the light.
    crop = frame.image.crop((x, y, x + 10 * step, y + 7 * step))
    palette = np.asarray(crop.convert("RGBA")).view("<u4").reshape(7, step, 10, step)

    def locate(color, minimum):
        value = int.from_bytes(bytes.fromhex(color + "ff"), "little")
        occupied = (palette == value).sum(axis=(1, 3)) >= minimum
        return frozenset((int(c), int(r)) for r, c in np.argwhere(occupied))

    boat = locate("f9fff0", 62)
    beacon = locate("ffca50", 70)
    rocks = locate("b3a4f7", 70)
    if (
        len(boat) != 1
        or len(beacon) != 1
        or boat != locate("ff786a", 33)
        or (boat | beacon) & rocks
        or not rocks
    ):
        return None
    return Positions(next(iter(boat)), next(iter(beacon)), rocks)


def caption(frame: Frame, point: Point):
    seen = positions(frame)
    board = frame.find("Chart", Role.CANVAS)
    if not seen or not board or not board.rect.contains(point):
        return None
    size = board.rect.w // 10
    x = (point[0] - board.rect.x) // size
    y = (point[1] - board.rect.y) // size
    offset = (x - seen.boat[0], y - seen.boat[1])
    key = {(0, -1): "Up", (0, 1): "Down", (1, 0): "Right", (-1, 0): "Left"}.get(offset)
    if not key or (x, y) in seen.reefs:
        return None
    return f"{key} to {chr(65 + x)}{y + 1}"


def destination(goal: str, frame: Frame):
    seen = positions(frame)
    return bool(goal in GOALS and seen and seen.boat == seen.beacon)


def expected_move(before: Frame, proposal, control):
    if control != before.find("Chart", Role.CANVAS) or proposal.op != Op.CHORD:
        return None
    current = positions(before)
    if not current:
        return None
    x, y = current.boat
    target = {
        ("up",): (x, y - 1),
        ("down",): (x, y + 1),
        ("left",): (x - 1, y),
        ("right",): (x + 1, y),
    }.get(proposal.keys)
    if not target or target in current.reefs or not (0 <= target[0] < 10 and 0 <= target[1] < 7):
        return None
    end = Positions(target, current.beacon, current.reefs)
    return lambda f: f.focused and control == f.find("Chart") and positions(f) == end


async def chart_desktop(surface: Surface):
    desktop = XDesktop([surface], pixel_only=True, visual=Coast())
    try:
        async with asyncio.timeout(3):
            while True:
                try:
                    start = await asyncio.to_thread(desktop.capture, surface)
                    if positions(start):
                        break
                except Refused:
                    pass
                await asyncio.sleep(0.06)
        anchor = start.find("Chart", Role.CANVAS)
        if not anchor:
            raise Refused("Select a visible chart")
        path = Navigation(anchor, LITERALS.union(GOALS), destination, limit=24, caption=caption)
        return desktop, Grant(
            surface,
            disposable=True,
            navigation=True,
            control=True,
            search=path,
            shortcuts=frozenset((d,) for d in ARROWS),
        )
    except BaseException:
        desktop.close()
        raise
