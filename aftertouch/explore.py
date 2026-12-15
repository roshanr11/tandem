"""Local, read-only ways out of a guide question.

The display copy comes from this file. No names from the window, provider
prose, raw action, text value or approval token can become an option.
"""

from __future__ import annotations

import re
import secrets
from collections import Counter
from dataclasses import dataclass, field, replace

from .gate import Ticket
from .meanings import TOOLS, meaning, vague
from .policy import control_snapshot
from .tour import EFFECTS, Tour, safe_label
from .types import Control, Frame, Refused, Role

# These short headings describe the *effect*, never a direction to apply.
# Require a separate, longer explanation in the local tour vocabulary.
SLIDERS = {
    "warmth": "Warm or cool",
    "temperature": "Warm or cool",
    "exposure": "Light or dark",
    "brightness": "Brightness",
    "lightness": "Lightness",
    "saturation": "Color intensity",
    "vibrance": "Muted colors",
    "contrast": "Lights and darks",
    "hue": "Color shift",
    "opacity": "See through",
    "speed": "Playback speed",
    "balance": "Left or right",
    "volume": "Loud or quiet",
    "zoom": "Near or far",
    "rotation": "Tilt",
    "font size": "Letter size",
    "line spacing": "Gap between lines",
    "sharpness": "Edge detail",
    "blur": "Soft edges",
}

# Short titles are paired with the same conventional label definitions
# that teach a tool. Aliases of one concept can never compete for a slot.
BUTTONS = {
    "sum": "Add numbers",
    "average": "Find average",
    "chart": "Make a graph",
    "accounting": "Money",
    "percentage": "Percent",
    "thousands separator": "Group digits",
    "increase precision": "More decimals",
    "decrease precision": "Fewer decimals",
    "sort ascending": "Low to high",
    "sort descending": "High to low",
    "align left": "Left edge",
    "align center": "Center",
    "align right": "Right edge",
    "bold": "Thicker letters",
    "italic": "Slanted letters",
    "underline": "Line below",
    "strikethrough": "Cross out",
    "bullets": "List with dots",
    "numbering": "Numbered list",
    "word count": "Count words",
    "spell check": "Find typos",
    "find": "Locate text",
    "replace": "Swap words",
    "rotate left": "Turn left",
    "rotate right": "Turn right",
    "crop": "Trim edges",
    "resize": "Change size",
    "straighten": "Level horizon",
    "zoom in": "Closer look",
    "zoom out": "Wider view",
    "actual size": "Real size",
    "fit page": "Whole page",
}
_TITLES = {TOOLS[name]: title for name, title in BUTTONS.items()}
# When a window has many tools, keep a pair of opposites together.
# User words can only filter the local vocabulary. Never echo them.
_TOPICS = (
    (
        re.compile(r"\b(?:sort|reorder|order)\b|\barrange\b.*\bby\b"),
        ("sort ascending", "sort descending"),
    ),
    (re.compile(r"\b(?:decimals?|precision)\b"), ("increase precision", "decrease precision")),
    (
        re.compile(r"\b(?:format|display|show)\b.*\b(?:numbers?|cells?|values?|amounts?)\b"),
        ("accounting", "percentage", "thousands separator"),
    ),
    (re.compile(r"\b(?:align|alignment)\b"), ("align left", "align center", "align right")),
    (re.compile(r"\brotate\b"), ("rotate left", "rotate right")),
    (re.compile(r"\b(?:letters?|text|font|words?)\b"), ("bold", "italic", "underline")),
)
_ORDINAL = re.compile(r"(?:(?:show|explain)(?: me)? )?option (one|two|three|[123])")


def number(words: str) -> int:
    if match := _ORDINAL.fullmatch(words):
        return {"one": 1, "two": 2, "three": 3}.get(match[1]) or int(match[1])
    return 0


def _title(control: Control) -> str:
    if control.role == Role.SLIDER:
        key = control.name.casefold()
        return SLIDERS.get(key, "") if key in EFFECTS else ""
    if control.role == Role.BUTTON and (description := meaning(control)):
        return _TITLES.get(description, "")
    return ""


@dataclass(frozen=True, slots=True)
class Options:
    id: str = field(repr=False)
    titles: tuple[str, ...]
    anchors: tuple[tuple, ...] = field(repr=False)
    window: tuple = field(repr=False)
    binding: bytes = field(repr=False)
    epoch: int
    fence: int
    expires_ns: int

    @classmethod
    def offer(
        cls, frame: Frame, ticket: Ticket, expires_ns: int, *, words: str = ""
    ) -> Options | None:
        if not frame.focused or frame.bar_focused:
            return None
        candidates = [
            (title, c)
            for c in frame.controls
            if c.ref and (title := _title(c)) and safe_label(frame, c)
        ]
        counts = Counter(title for title, _ in candidates)
        candidates.sort(
            key=lambda pair: (pair[1].role != Role.SLIDER, pair[1].rect.y, pair[1].rect.x, pair[0])
        )
        unique = [(title, c) for title, c in candidates if counts[title] == 1]
        for pattern, labels in _TOPICS:
            if pattern.search(words):
                titles = {BUTTONS[name] for name in labels}
                # A lone opposite can imply that it is the correct one.
                # Leave the question open for a free-text reply instead.
                unique = [(title, c) for title, c in unique if title in titles]
                break
        else:
            # The first three buttons of a large unrelated toolbar do not
            # help a person looking for a missing tool. Allow a free reply.
            if frame.mode == "labels" and len(unique) > 3 and words and not vague(words):
                return None
        unique = unique[:3]
        if len(unique) < 2:
            return None
        return cls(
            secrets.token_hex(16),
            tuple(title for title, _ in unique),
            tuple(c.identity for _, c in unique),
            frame.surface.identity,
            control_snapshot(frame),
            ticket.epoch,
            ticket.fence,
            expires_ns,
        )

    def tour(self, position: int) -> Tour:
        # The only possible output is a single-control, pre-bound tour.
        return Tour(window=self.window, anchors=(self.anchors[position - 1],))

    def visible(self, frame: Frame, now: int) -> bool:
        # F2 can move focus to the trusted reply field. Only the menu's
        # visibility gets this allowance. A cue still needs two actual
        # focused observations, with no modification to either frame.
        if now >= self.expires_ns or frame.focused == frame.bar_focused:
            return False
        if frame.bar_focused:
            frame = replace(frame, focused=True, bar_focused=False)
        return self.binding == control_snapshot(frame)

    def check(self, frame: Frame, now: int) -> None:
        if not frame.focused or not self.visible(frame, now):
            raise Refused("This choice changed or expired. Ask for a new guide.")
