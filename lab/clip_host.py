"""Local verification for a bounded two-stage search. Never reads the underlying media."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import asynccontextmanager

import numpy as np
from PIL import Image

from aftertouch.desktop.x11 import XDesktop
from aftertouch.navigation import Navigation
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.types import Control, Frame, Op, Proposal, Rect, Role, Route

from .ruler import ClipMonitor


def expected_seek(before: Frame, proposal: Proposal, control: Control):
    """A matching position AND a new image must appear. No blind retry."""
    if proposal.op != Op.CLICK or control.role != Role.SCRUBBER or not proposal.point:
        return None
    destination = before.surface.to_screen(proposal.point)[0] - control.rect.x
    clip = before.find("Preview")
    if not clip or control.value is None or abs(control.value - destination) < 6:
        return None
    x, y = before.surface.local((clip.rect.x, clip.rect.y))
    box = (x + 6, y + 30, x + clip.rect.w - 6, y + clip.rect.h - 30)
    original = before.image.crop(box).tobytes()

    def seen(after: Frame):
        c = after.find(control.name)
        return bool(
            c
            and c.anchor == control.anchor
            and c.value is not None
            and c.rail == control.rail
            and abs(c.value - destination) <= 4
            and after.find("Preview") == clip
            and after.image.crop(box).tobytes() != original
        )

    return seen


def envelope(mask):
    """Check a wide rounded body above a narrower end, near one horizontal center."""
    xs = np.flatnonzero(mask.sum(axis=0) > 12)
    ys = np.flatnonzero(mask.sum(axis=1) > 10)
    if not (len(xs) >= 20 and len(ys) >= 24):
        return None
    width = xs[-1] - xs[0] + 1
    if width > 90 or width > len(xs) * 1.9 or len(ys) > 95:
        return None
    span = mask[ys, xs[0] : xs[-1] + 1].sum(axis=1)
    if (
        span.max() < width * 0.42
        or np.mean(span[-4:]) > np.mean(span[len(ys) // 4 : len(ys) // 2]) * 1.15
    ):
        return None
    return int((xs[0] + xs[-1]) // 2)


def verify_colors(picture: Image.Image, colors: frozenset[str]) -> bool:
    """An independent host check in RGB. Accept only simple separated subjects."""
    a = np.asarray(picture.resize((384, 216)), dtype=np.int16)[11:145]
    r, g, b = np.moveaxis(a, -1, 0)
    areas = {
        "pink": (r > 140) & (r > g + 73) & (b > g + 33) & (r > b + 15),
        "red": (r > 146) & (r > g + 83) & (r > b + 100) & (b < g + 23),
        "blue": (b > 145) & (b > r + 100) & (b > g + 61),
        "yellow": (r > 196) & (g > 140) & (g > b + 95) & (r > g + 16),
    }
    if not colors or not colors <= areas.keys():
        return False
    centers = [envelope(areas[k]) for k in colors]
    if None in centers:
        return False
    return len(centers) == 1 or (len(centers) == 2 and max(centers) - min(centers) > 63)


def visible_monitor(surface, lane):
    """Keep the monitor, complete source identity and left separator."""
    left = lane.rect.x - 2
    top = surface.bounds.y
    return Rect(left, top, lane.rect.w + 2, lane.rect.y - top + 98)


@asynccontextmanager
async def search(
    surface,
    lane,
    clip,
    planner,
    goals: Mapping[str, frozenset[str]],
    *,
    pace=0.105,
    planner_seconds=10,
    lease_seconds=24,
    monitor_only=True,
):
    def check(goal, frame):
        if goal not in goals or frame.find(clip.name) != clip:
            return False
        x, y = surface.local((clip.rect.x, clip.rect.y))
        picture = frame.image.crop((x, y, x + clip.rect.w, y + clip.rect.h))
        return verify_colors(picture, goals[goal])

    path = Navigation(lane, frozenset(goals), check, limit=20)
    grant = Grant(surface, control=True, navigation=True, disposable=True, search=path)
    settings = Settings(
        route=Route.PIXEL,
        fps=7,
        pace=pace,
        lease_seconds=lease_seconds,
        planner_seconds=planner_seconds,
    )
    area = visible_monitor(surface, lane) if monitor_only else None
    desktop = XDesktop([surface], pixel_only=True, visual=ClipMonitor(), region=area)
    async with Session(desktop, planner, settings, expectation=expected_seek) as session:
        first = await session.connect([grant])
        if first.find(lane.name) != lane or first.find(clip.name) != clip or not first.focused:
            raise ValueError("Select the clip and ruler again")
        yield session
