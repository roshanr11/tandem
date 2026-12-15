"""Navigate a visible square grid. This example needs no application connection."""

from __future__ import annotations

import asyncio
import re
from collections import deque
from dataclasses import dataclass, replace

import numpy as np
from PIL import Image

from aftertouch.adapters.base import Request
from aftertouch.adapters.rules import Rules
from aftertouch.steering import direct_request
from aftertouch.types import Frame, Op, Point, Proposal, Role

DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


@dataclass(frozen=True)
class Grid:
    size: Point
    ship: Point
    target: Point
    obstacles: frozenset[Point]

    def neighbor(self, pos: Point, heading: str) -> Point | None:
        dx, dy = DIRECTIONS[heading]
        x, y = pos[0] + dx, pos[1] + dy
        if 0 <= x < self.size[0] and 0 <= y < self.size[1] and (x, y) not in self.obstacles:
            return x, y
        return None

    def steer(self) -> str | None:
        """Return just the first direction of a shortest route. Never queue a path."""
        seen = {self.ship}
        frontier = deque([(self.ship, "")])
        while frontier:
            pos, first = frontier.popleft()
            if pos == self.target:
                return first
            for name in DIRECTIONS:
                pt = self.neighbor(pos, name)
                if pt is not None and pt not in seen:
                    frontier.append((pt, first or name))
                    seen.add(pt)
        return None


def recognize(frame: Frame, *, columns=10, rows=7) -> Grid | None:
    canvas = [c for c in frame.controls if c.role == Role.CANVAS and c.enabled]
    if len(canvas) != 1:
        return None
    rect = canvas[0].rect
    if not frame.surface.bounds.encloses(rect) or columns * rect.h != rows * rect.w:
        return None
    x, y = frame.surface.local((rect.x, rect.y))
    w = round(rect.w * frame.surface.scale)
    h = round(rect.h * frame.surface.scale)
    if w < 24 * columns or x + w > frame.image.width or y + h > frame.image.height:
        return None
    small = frame.image.crop((x, y, x + w, y + h)).resize(
        (columns * 36, rows * 36), Image.Resampling.BILINEAR
    )
    hue, sat, val = np.moveaxis(np.asarray(small.convert("HSV")), -1, 0)

    def areas(mask, minimum) -> frozenset[Point]:
        counts = mask.reshape(rows, 36, columns, 36).sum(axis=(1, 3))
        return frozenset((int(i), int(j)) for j, i in np.argwhere(counts >= minimum))

    # A pale sail and a coral pennant, a gold light and violet rocks.
    ship = areas((val > 216) & (sat < 40), 12)
    pennant = areas(((hue < 9) | (hue > 246)) & (sat > 85) & (val > 182), 6)
    goal = areas((hue > 20) & (hue < 42) & (val > 175) & (sat > 100), 20)
    obstacles = areas((hue > 165) & (hue < 214) & (val > 150) & (sat > 45), 60)
    if len(ship) != 1 or ship != pennant or len(goal) != 1 or (ship | goal) & obstacles:
        return None
    return Grid((columns, rows), next(iter(ship)), next(iter(goal)), obstacles)


class Pilot(Rules):
    capabilities = replace(
        Rules.capabilities,
        name="chart-pilot",
        modalities=("text", "controls", "image/jpeg"),
    )

    async def propose(self, request: Request) -> Proposal:
        goal = direct_request(request.instruction)
        literal = re.fullmatch(
            r"(?:(?:go|move|press|one step) )?(left|right|up|down)(?: arrow)?", goal
        )
        hint = goal in {"show me the next move", "show me a move", "hint", "which way", "next move"}
        if (
            not literal
            and not hint
            and not re.fullmatch(r"(?:reach|sail to|go to|take me to) the (?:gold )?beacon", goal)
        ):
            if "chart" in goal:
                return await super().propose(request)
            return Proposal(op=Op.ASK, text="Try “move left” or “sail to the beacon”.")
        grid = await asyncio.to_thread(recognize, request.frame)
        if not grid:
            return Proposal(op=Op.ASK, text="I can't distinguish the boat and the beacon.")
        if literal:
            heading = literal[1]
            if grid.neighbor(grid.ship, heading) is None:
                return Proposal(op=Op.ASK, text="That way is blocked. Which other direction?")
        else:
            heading = grid.steer()
            if heading is None:
                return Proposal(op=Op.ASK, text="I can't see a route to the beacon.")
            if not heading:
                if hint:
                    return Proposal(
                        op=Op.ASK, text="You're already at the beacon. Try a direction."
                    )
                return Proposal(op=Op.OBSERVE)
            if hint:
                canvas = next(
                    c.rect for c in request.frame.controls if c.role == Role.CANVAS and c.enabled
                )
                i, j = grid.neighbor(grid.ship, heading)
                area = (
                    canvas.x + round((i + 0.5) * canvas.w / grid.size[0]),
                    canvas.y + round((j + 0.5) * canvas.h / grid.size[1]),
                )
                return Proposal(op=Op.ANNOTATE, point=request.frame.surface.local(area))
        return Proposal(op=Op.CHORD, keys=(heading,))
