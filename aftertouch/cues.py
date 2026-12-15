"""Local, non-mutating cue adjustments and geometry. No planner calls."""

from __future__ import annotations

import re
from dataclasses import replace

from .steering import normal
from .types import Control, Frame, Mark, Rect

_CUE = r"(?:the |that )?(?:cue|highlight|marker)"
_CHANGE = re.compile(
    r"(?:make|turn|change|set) "
    + _CUE
    + r"(?: to)? (gold|yellow|pink|rose|mint|green|bigger|larger|smaller|normal size)"
)
_TINT = {
    "gold": "gold",
    "yellow": "gold",
    "mint": "mint",
    "green": "mint",
    "pink": "rose",
    "rose": "rose",
}


# Only complete, deliberate phrases change a cue. Delay planner prefetch
# for their prefixes so “make the cue” stays local, too.
_PREFIX = re.compile(
    r"(?:(?:hey )?(?:tandem|aftertouch)[, ]+|please )?"
    r"(?:(?:make|change|set|turn|shrink|enlarge)(?: (?:the|that))?(?: (?:cue|highlight|marker)(?: .*)?)?"
    r"|clear(?: (?:cue|overlay))?)"
)
VOICE = tuple(f"make the cue {word}" for word in ("gold", "pink", "mint", "larger", "smaller"))


def pending(text: str) -> bool:
    return bool(_PREFIX.fullmatch(normal(text)))


def edit(text: str) -> str:
    """An exact, addressed command about the overlay. Never guess what 'it' means."""
    bare = re.sub(r"^(?:(?:hey )?(?:tandem|aftertouch)[, ]+|please )", "", normal(text))
    change = _CHANGE.fullmatch(bare)
    if change:
        value = change[1]
        return _TINT.get(value, "large" if value in ("larger", "bigger") else "regular")
    if re.fullmatch(r"enlarge " + _CUE, bare):
        return "large"
    if re.fullmatch(r"shrink " + _CUE, bare):
        return "regular"
    return ""


def revised(mark: Mark, change: str) -> Mark:
    if change in ("large", "regular"):
        return replace(mark, large=change == "large")
    if change in _TINT.values():
        return replace(mark, tint=change)
    raise ValueError("Unknown cue change")


def column(frame: Frame, control: Control) -> Rect | None:
    """Keep a caption off the row of a tightly stacked number inspector."""
    r = control.rect
    if control.number:
        # Keep an editor preview to the side of a wide inspector clear.
        block = [c.rect for c in frame.controls if c.number and c.rect.x == r.x and c.rect.w == r.w]
        if block:
            top = min(b.y for b in block)
            bottom = min(
                frame.surface.bounds.y + frame.surface.bounds.h, max(b.y + 2 * b.h for b in block)
            )
            return Rect(r.x, top, r.w, bottom - top)
    if not control.stepper:
        return None
    others = [
        c.rect
        for c in frame.controls
        if c.stepper
        and c != control
        and abs(c.rect.x - r.x) <= 5
        and abs(c.rect.w - r.w) <= 8
        and abs(c.rect.h - r.h) <= 4
    ]
    top, bottom = r.y, r.y + r.h
    for rect in sorted(others, key=lambda v: abs(v.y - r.y)):
        if 0 <= top - (rect.y + rect.h) <= 12:
            top = rect.y
        elif 0 <= rect.y - bottom <= 12:
            bottom = rect.y + rect.h
    if bottom - top == r.h:
        return None
    return Rect(r.x, top, r.w, bottom - top)
