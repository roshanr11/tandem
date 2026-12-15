"""Trusted, narrow navigation on a disposable surface.

A search can examine one time ruler or use unmodified arrow keys on one
focused canvas. A planner receives ordinary Requests, never this binding.
The host verifies each transition and the goal separately.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from .types import Control, Frame, Op, Point, Proposal, Rect, Role

ARROWS = frozenset(("up", "down", "left", "right"))


@dataclass(frozen=True, slots=True)
class Navigation:
    anchor: Control
    requests: frozenset[str]
    complete: Callable[[str, Frame], bool]
    limit: int = 16
    # Wait for the viewport to follow a verified control transition.
    settle_seconds: float = 0.08
    # Optional trusted label for a visible, logical screen point.
    caption: Callable[[Frame, Point], str | None] | None = None

    def __post_init__(self):
        c = self.anchor
        if (
            not c.ref
            or not c.name
            or c.role not in (Role.SCRUBBER, Role.CANVAS)
            or not c.enabled
            or not self.requests
            or not all(0 < len(s) <= 180 and s.strip().casefold() == s for s in self.requests)
            or type(self.limit) is not int
            or not 1 <= self.limit <= 24
            or not 0.02 <= self.settle_seconds <= 0.75
        ):
            raise ValueError("Use an identified scrubber or canvas and a bounded request set")
        if c.role == Role.SCRUBBER and not (
            c.rect.w >= 80 and 3 <= c.rect.h <= 28 and c.value is not None
        ):
            raise ValueError("Select a narrow time ruler with a visible position")

    def locate(self, frame: Frame) -> Control | None:
        c = frame.find(self.anchor.name)
        if (
            not c
            or c.anchor != self.anchor.anchor
            or c.rail != self.anchor.rail
            or not frame.focused
            or not frame.surface.bounds.encloses(c.rect)
            or len(c.guard_regions) > 4
            or sum(r.w * r.h for r in c.guard_regions) > 1_000_000
            or any(not frame.surface.bounds.encloses(r) for r in c.guard_regions)
        ):
            return None
        if c.role == Role.SCRUBBER:
            return c if c.value is not None else None
        return c if c.focused and sum(1 for item in frame.controls if item.focused) == 1 else None

    def same_view(self, old: Frame, new: Frame) -> bool:
        """A static time cursor does not prove its picture stayed the same."""
        if old.surface != new.surface or not self.locate(old) or not self.locate(new):
            return False
        regions = self.anchor.guard_regions
        if self.anchor.role == Role.CANVAS:
            regions = (*regions, self.anchor.rect)
        return unchanged(old, new, regions)

    def literal(self, goal: str) -> str | None:
        """A directional command never grants a multi-step task."""
        if self.anchor.role != Role.CANVAS or goal not in self.requests:
            return None
        m = re.fullmatch(r"(?:(?:move|go|press|one step) )?(up|down|left|right)(?: arrow)?", goal)
        return m[1] if m else None

    def allows(self, frame: Frame, c: Control | None, p: Proposal, goal: str) -> bool:
        if goal not in self.requests or not c or self.locate(frame) != c:
            return False
        if c.role == Role.SCRUBBER:
            if p.op != Op.CLICK or p.target != c.name or p.point is None:
                return False
            x, y = frame.surface.to_screen(p.point)
            return c.rect.x + 3 <= x < c.rect.x + c.rect.w - 3 and y == c.rect.center[1]
        key = self.literal(goal)
        return (
            p.op == Op.CHORD
            and not p.target
            and len(p.keys) == 1
            and p.keys[0] in ARROWS
            and (key is None or p.keys == (key,))
        )


def unchanged(old: Frame, new: Frame, regions: tuple[Rect, ...]) -> bool:
    if old.surface != new.surface or any(not old.surface.bounds.encloses(r) for r in regions):
        return False
    for r in regions:
        x, y = old.surface.local((r.x, r.y))
        box = (x, y, x + round(r.w * old.surface.scale), y + round(r.h * old.surface.scale))
        if (
            box[2] > old.image.width
            or box[3] > old.image.height
            or old.image.size != new.image.size
        ):
            return False
        if old.image.crop(box).tobytes() != new.image.crop(box).tobytes():
            return False
    return True
