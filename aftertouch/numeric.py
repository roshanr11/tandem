"""One wheel notch or a single exact digit in a visible numeric inspector.

Only the local host creates these strokes. Numeric authority grants neither
free typing nor a general Return shortcut. An interrupted draft may commit
on focus loss in some applications, so leave it visible for inspection.
"""

from __future__ import annotations

import math
from decimal import Decimal

from .gate import Kind, Stroke
from .types import Control, Refused, Role


def increment(value: float, amount: float) -> float:
    """Preserve the decimal tick grid across repeated small adjustments."""
    return float(Decimal(str(value)) + Decimal(str(amount)))


def readable(c: Control, value: float) -> bool:
    if c.low is None or c.high is None or not math.isfinite(value):
        return False
    if c.number and c.number.readable is not None:
        lo, hi = c.number.readable
        return c.low <= lo <= value <= hi <= c.high
    return c.low <= value <= c.high


def check_stroke(c: Control, stroke: Stroke):
    """Constrain each individual OS event to the currently rendered state."""
    box = c.number
    if (
        not box
        or not c.enabled
        or c.role != Role.SLIDER
        or c.low is None
        or c.high is None
        or c.value is None
        or not c.rect.encloses(box.rect)
        or not c.guard_regions
        or stroke.reviewed
        or stroke.original
        or stroke.button != 1
        or not all(math.isfinite(n) for n in (c.low, c.value, c.high, c.step))
        or not readable(c, c.value)
        or not c.step > 0
    ):
        raise Refused("Numeric field or range unavailable")
    kind = stroke.kind
    point = box.rect.center
    if stroke == Stroke(Kind.MOVE, point) and box.draft is None and not box.selected:
        return
    if box.wheel:
        if (
            not box.selected
            and box.draft is None
            and stroke.value in (-1, 1)
            and stroke == Stroke(Kind.SCROLL, point, value=stroke.value)
            and readable(c, increment(c.value, c.step * stroke.value))
        ):
            return
    elif box.draft is not None:
        if (
            not box.selected
            and box.caret_visible
            and type(box.draft) is int
            and 0 <= box.draft <= 9
            and readable(c, box.draft)
            and stroke == Stroke(Kind.KEY, keys=("return",))
        ):
            return
    elif box.selected:
        if (
            kind == Kind.TEXT
            and len(stroke.text) == 1
            and stroke.text in "0123456789"
            and readable(c, int(stroke.text))
            and stroke == Stroke(Kind.TEXT, text=stroke.text)
        ):
            return
    elif kind in (Kind.DOWN, Kind.UP) and stroke == Stroke(kind, point):
        return
    elif box.caret_visible and stroke == Stroke(Kind.KEY, keys=("ctrl", "a")):
        return
    raise Refused("This input does not match the numeric field")


def entry(c: Control, value: float) -> Stroke:
    """Select a bounded input method before moving the pointer."""
    box = c.number
    if not box or box.draft is not None or box.selected or c.value is None:
        raise Refused("Finish the active number first")
    if not readable(c, value):
        raise Refused("I can't read the slider reliably at that value.")
    if box.wheel:
        direction = 1 if value > c.value else -1
        if increment(c.value, c.step * direction) != value:
            raise Refused("Ask for one wheel step or a gradual adjustment.")
        stroke = Stroke(Kind.SCROLL, box.rect.center, value=direction)
    elif math.isfinite(value) and int(value) == value and 0 <= value <= 9:
        stroke = Stroke(Kind.DOWN, box.rect.center)
    else:
        raise Refused("This field only supports an exact single digit.")
    check_stroke(c, stroke)
    return stroke
