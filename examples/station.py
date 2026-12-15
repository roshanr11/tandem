"""A user's six-stroke sketch, with angles from the clock in a fresh observation.

No GUI API or document access. Each instruction can also be typed separately.
The preview contains no control references or authority.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from aftertouch.timing import SECOND
from aftertouch.types import Frame, Refused, Role

STEPS = (
    ("Ring", "Outer rim"),
    ("Scale", "Minute divisions"),
    ("Index", "Hour marks"),
    ("Broad", "Hour hand"),
    ("Fine", "Minute hand"),
    ("Sweep", "Moving second hand"),
)


@dataclass(frozen=True)
class Sketch:
    side: int
    zone_minutes: int
    wall: float
    ns: int
    anchor: tuple

    @classmethod
    def preview(cls, frame: Frame, zone_minutes=0):
        paper = frame.find("Paper", Role.CANVAS)
        if (
            not paper
            or paper.rect.w != paper.rect.h
            or not 400 <= paper.rect.w <= 600
            or not all(frame.find(tool, Role.BUTTON) for tool, _ in STEPS)
            or not -720 <= zone_minutes <= 840
        ):
            raise Refused("Select a square sheet and the six brushes")
        return cls(paper.rect.w, zone_minutes, frame.wall, frame.ns, paper.anchor)

    def endpoint(self, number: int, wall: float):
        # Hour and minute hands take a snapshot at the time of their stroke.
        # The red sweep rotates independently after it is drawn.
        seconds = wall + 60 * self.zone_minutes
        angle = (0.0, 0.0, 0.0, seconds / 43200, seconds / 3600, seconds / 60)[number]
        r = round((0.447, 0.413, 0.413, 0.212, 0.337, 0.298)[number] * self.side)
        c = self.side // 2
        return c + round(r * math.sin(math.tau * (angle % 1))), c - round(
            r * math.cos(math.tau * (angle % 1))
        )

    def instruction(self, number: int, f: Frame):
        paper = f.find("Paper", Role.CANVAS)
        tool = f.find(STEPS[number][0], Role.BUTTON)
        if not (paper and paper.anchor == self.anchor and f.focused and tool and tool.checked):
            raise Refused("The tool or paper changed")
        # Wall-time jumps invalidate the sketch. The actual dispatch lease is
        # always monotonic, even if local time goes backwards.
        if not (
            0 <= f.ns - self.ns < 30 * SECOND
            and abs((f.wall - self.wall) - (f.ns - self.ns) / SECOND) < 0.25
        ):
            raise Refused("Refresh the preview before continuing")
        x, y = self.endpoint(number, f.wall)
        c = self.side // 2
        return f"draw with {tool.name} on Paper from {c} {c} to {x} {y}"


async def apply(sketch: Sketch, session, report, *, epoch):
    """Submit each approved, literal instruction only after checking its predecessor."""
    deadline = session.clock.now() + 16 * SECOND
    steps = []

    async def submit(text):
        nonlocal epoch
        if (
            session.gate.epoch != epoch
            or session.clock.now() >= deadline
            or session.gate.paused
            or session.gate.suspended
            or not session.gate.enabled
        ):
            raise Refused("The drawing was interrupted")
        result = await session.command(text, expected_epoch=epoch)
        if not result.verified or result.frame is None or result.steps != 1:
            raise Refused(result.message)
        epoch += 1
        if session.gate.epoch != epoch:
            raise Refused("The session changed during this stroke")
        return result.frame

    for i, (tool, description) in enumerate(STEPS):
        await submit(f"click {tool}")
        current = await session.obs.fresh(after_ns=session.clock.now())
        instruction = sketch.instruction(i, current)
        frame = await submit(instruction)
        steps.append((tool, frame))
        report(i + 1, description, frame)
    return steps
