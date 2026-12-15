"""A handoff describes the edits still present on this surface."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .types import Control, Frame

if TYPE_CHECKING:
    from .executor import Change


@dataclass(frozen=True)
class Span:
    start: float
    end: float
    precision: tuple
    anchor: tuple


def recap(history: Iterable[Change], frame: Frame) -> tuple[str, Control | None, str]:
    """Join only contiguous changes. Never claim credit for an intervening edit."""
    changes: dict[str, Span] = {}
    for edit in history:
        if edit.surface != frame.surface or edit.before == edit.after:
            continue
        item = edit.control
        previous = changes.pop(item.name, None)
        adjacent = (
            previous
            and previous.anchor == item.anchor
            and previous.end == edit.before
            and previous.precision == item.precision
        )
        changes[item.name] = Span(
            previous.start if adjacent else edit.before,
            edit.before if edit.restored else edit.after,
            item.precision if edit.restored else edit.after_precision,
            item.anchor,
        )
    lines = []
    target = restored = None
    caption = ""
    for name, span in changes.items():
        c = frame.find(name)
        if not (
            c and c.anchor == span.anchor and c.value == span.end and c.precision == span.precision
        ):
            lines.append(f"{name} changed again")
        elif span.start == span.end:
            lines.append(f"{name} restored")
            restored = c
        else:
            caption = f"{name} {span.start:g} → {span.end:g}"
            lines.append(caption)
            target = c
    if not target and restored:
        target = restored
        caption = f"{target.name} restored to {target.value:g}"
    return "  ·  ".join(lines) or "You have control.", target, caption
