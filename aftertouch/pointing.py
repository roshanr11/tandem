"""Time-bound human references. The model cannot create, shift, or approve a cue."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .steering import clause
from .timing import MS, SECOND, Timeline, WordCue
from .types import Frame, Op, Point, Proposal, Refused, Role

DRAG = re.compile(r"(?:please )?(?:move|drag) (?:that|this)(?: one)? (?:right )?there(?: please)?$")
SINGLE = re.compile(
    r"(?:please )?(?:point to|show me|highlight|raise|lower|increase|decrease) "
    r"(this|that one)(?: by (?:\d+|one|two|three))?(?: slowly| gradually)?$"
)


@dataclass(frozen=True)
class Reference:
    name: str
    point: Point
    end: Point | None = None

    def agrees(self, p: Proposal):
        if p.op in (Op.ASK, Op.STOP):
            return True
        if self.name.casefold() != p.target.casefold():
            return False
        if self.end is not None:
            return p.op == Op.DRAG and p.point == self.point and p.end == self.end
        return p.op in (Op.ANNOTATE, Op.ADJUST, Op.POINT) and p.point in (None, self.point)


def bind(
    text: str, frame: Frame, timeline: Timeline, cues: tuple[WordCue, ...], cue_ns=None
) -> Reference | None:
    words = clause(text)
    pair = DRAG.fullmatch(words)
    single = SINGLE.fullmatch(words)
    if not pair and not single:
        return None
    label = "this" if "this" in words else "that"
    targets = [label, "there"] if pair else [label]
    if not pair and not cues and cue_ns is not None:
        cues = (WordCue(label, cue_ns),)
    if [c.word for c in cues] != targets or any(
        b.ns <= a.ns for a, b in zip(cues, cues[1:], strict=False)
    ):
        raise Refused("Point as you say each word, or name the control")
    now = timeline.clock.now()
    pts = []
    for cue in cues:
        if not 0 <= now - cue.ns <= 10 * SECOND:
            raise Refused("Please point again")
        point = timeline.human_at(cue.ns, frame.surface)
        seen = next((s for s in reversed(timeline.samples) if s.ns <= cue.ns), None)
        if (
            point is None
            or not frame.surface.bounds.contains(point)
            or not seen
            or cue.ns - seen.ns > 500 * MS
            or seen.surface != frame.surface
            or not seen.digest
            or seen.digest != frame.digest
            or seen.state != frame.state
        ):
            raise Refused("I can't tell which item you meant. Point again.")
        pts.append(point)
    possible = [
        c
        for c in frame.controls
        if c.enabled
        and c.role not in (Role.LABEL, Role.UNKNOWN)
        and c.name
        and all(c.rect.contains(pt) for pt in pts)
    ]
    if len(possible) != 1 or len(frame.matches(possible[0].name)) != 1:
        raise Refused("Which visible control did you mean?")
    target = possible[0]
    if pair and (target.role != Role.CANVAS or pts[0] == pts[1]):
        raise Refused("Indicate two different places on one canvas")
    return Reference(
        target.name, frame.surface.local(pts[0]), frame.surface.local(pts[1]) if pair else None
    )
