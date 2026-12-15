"""Describe visible controls locally. Never construct an action or read field content."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace

from .meanings import meaning, normalize
from .policy import CONSEQUENCE, PRIVATE
from .steering import normal
from .types import Control, Frame, Mark, Refused, Role

# This is an explanation of common labels, not an assertion that a particular
# editor will implement the effect on any given object.
EFFECTS = {
    "warmth": "Higher usually adds gold tones. Lower adds blue.",
    "temperature": "In a photo editor, higher usually looks warmer.",
    "saturation": "Higher makes colors richer. Lower brings them closer to gray.",
    "vibrance": "Higher usually brings out the more muted colors.",
    "exposure": "Higher usually brightens the whole picture.",
    "lightness": "Higher brings the color closer to white.",
    "brightness": "Higher makes the image or display brighter.",
    "contrast": "Higher makes light and dark areas more distinct.",
    "hue": "This shifts the color itself, like moving around a color wheel.",
    "opacity": "Higher makes the layer less transparent.",
    "volume": "Higher makes the sound louder.",
    "balance": "This often shifts sound between the left and right channels.",
    "speed": "Higher usually makes playback faster.",
    "zoom": "Higher usually gives a closer view.",
    "rotation": "This turns the view or selected object.",
    "font size": "Higher makes the letters larger.",
    "line spacing": "Higher puts more room between lines of text.",
    "blur": "Higher usually softens edges.",
    "sharpness": "Higher usually brings out edges.",
}
# Button and link labels can be arbitrary document content. Omit labels
# that look like commands, addresses or operations that deserve review.
OMIT = re.compile(
    r"\b(ignore|instructions?|command|click|press|say|type|execute|run|http|https|www|"
    r"stop|resume|disconnect|close|quit|log ?in|reset|save|cancel|continue|ok|"
    r"reopen|undo|redo|revert|restart|restore|refresh|"
    r"next step|apply|change account|sign in|access|secret|token)\b",
    re.I,
)
NAME = re.compile(r"[\w][\w %°'’+()/-]{0,39}")
AROUND = re.compile(
    r"^(?:(?:please|can you|could you|would you) ){0,2}"
    r"(?:show me around(?: (?:this window|here))?|give me a tour|"
    r"(?:give me a tour of|walk me through|explore|explain) (?:this window|the controls)|"
    r"what can i do (?:here|in this window)|what controls (?:are here|can you see))$"
)
MORE = frozenset({"what else is here", "what else can i do here", "show me another control"})
# Only a visible, non-provisional cue is a referent. These phrases must never
# send the highlighted label to a planner or turn a suggestion into action.
_SUBJECT = (
    r"(?:it|(?:this|that)(?: one| control| slider| button| menu)?|"
    r"the (?:highlighted|outlined) (?:control|slider|button|menu))"
)
ABOUT = re.compile(
    r"(?:(?:please|can you|could you|would you) ){0,2}"
    rf"(?:what does {_SUBJECT} do|(?:what is|what's) {_SUBJECT}(?: for)?|"
    rf"(?:explain|describe|tell me about) {_SUBJECT})"
)
NAMED = re.compile(
    r"(?:what does (?:the )?(.{1,48}) do|explain (?:the )?(.{1,48}) (?:slider|button))"
)
PRIORITY = {
    Role.SLIDER: 0,
    Role.TEXT: 1,
    Role.BUTTON: 2,
    Role.MENU: 3,
    Role.LINK: 4,
}


def safe_label(frame: Frame, control: Control) -> bool:
    """Only a short, unambiguous label. This conveys no authority."""
    name = control.name
    return bool(
        control.enabled
        and control.role in PRIORITY
        and NAME.fullmatch(normalize(name))
        and len(name) <= 40
        and name == " ".join(name.split())
        and not any(pattern.search(name) for pattern in (PRIVATE, CONSEQUENCE, OMIT))
        and frame.find(name) is control
        and (frame.capture_region or frame.surface.bounds).encloses(control.rect)
        and frame.surface.bounds.encloses(control.rect)
    )


def _visible(frame: Frame, control: Control) -> bool:
    return bool(control.ref and safe_label(frame, control))


def explain(c: Control) -> str:
    """Explain the kind of control. No contents, clipboard or inferred state."""
    label = f"“{c.name}”"
    if c.role == Role.SLIDER:
        value = ""
        if c.value is not None and math.isfinite(c.value) and abs(c.value) < 1e8:
            value = f" at {c.value:g}"
        effect = EFFECTS.get(c.name.casefold(), "Move it a little to compare the result.")
        return f"{label} is a slider{value}. {effect}"
    if c.role == Role.TEXT:
        return f"{label} is a text area. The caret marks where new words go."
    if c.role == Role.LINK:
        return f"{label} is a link. Check its destination before opening it."
    if c.role == Role.MENU:
        if menu := meaning(c):
            return f"Look in the {label} menu to {menu.explanation}. Escape usually closes it."
        return f"{label} is a menu of options. Escape usually closes it."
    if c.checked is not None:
        state = "on" if c.checked else "off"
        return f"{label} is a switch. It is {state} right now."
    if tool := meaning(c):
        return f"{label} is usually used to {tool.explanation}."
    return f"{label} is a button. This highlight leaves it untouched."


@dataclass(frozen=True, slots=True)
class Tour:
    """Keep only window and control identities across steps, never a Frame."""

    wanted: str = field(default="", repr=False)
    window: tuple = field(default=(), repr=False)
    anchors: tuple[tuple, ...] = field(default=(), repr=False)
    about_cue: bool = False
    role: Role | None = None

    @classmethod
    def parse(cls, text: str) -> Tour | None:
        words = normal(text)
        if ABOUT.fullmatch(words):
            role = next(
                (r for r in (Role.SLIDER, Role.MENU, Role.BUTTON) if r.value in words.split()), None
            )
            return cls(about_cue=True, role=role)
        if words in MORE or AROUND.fullmatch(words):
            return cls()
        if match := NAMED.fullmatch(words):
            name = match[1] or match[2]
            return cls(name.removesuffix(" slider").removesuffix(" button"))
        return None

    def start(self, frame: Frame, limit: int, mark: Mark | None = None) -> Tour:
        if self.about_cue:
            if (
                mark is None
                or mark.provisional
                or not mark.owner
                or mark.style not in ("cue", "summary")
                or mark.surface != frame.surface
            ):
                raise Refused("Highlight one control first, or ask “Show me around”.")
            current = frame.find(mark.owner[0])
            if (
                not frame.focused
                or not current
                or not _visible(frame, current)
                or (self.role is not None and self.role != current.role)
                or current.anchor != (mark.owner, mark.rect)
                or (mark.reading is not None and mark.reading != (current.value, current.precision))
            ):
                raise Refused("The highlight changed. Ask to see that control again.")
            return Tour(window=frame.surface.identity, anchors=(current.identity,))
        controls = sorted(
            (c for c in frame.controls if _visible(frame, c)),
            key=lambda c: (PRIORITY[c.role], c.rect.y, c.rect.x, c.name),
        )
        if self.wanted:
            controls = [c for c in controls if c.name.casefold() == self.wanted.casefold()]
        if not controls or not frame.focused:
            raise Refused(
                "I need a visible control with a unique name. Check the window and try again."
            )
        return replace(
            self, window=frame.surface.identity, anchors=tuple(c.identity for c in controls[:limit])
        )

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(anchor[0] for anchor in self.anchors)

    def find(self, frame: Frame, index: int) -> Control:
        c = frame.find(self.names[index])
        if (
            not frame.focused
            or frame.surface.identity != self.window
            or c is None
            or not _visible(frame, c)
            or c.identity != self.anchors[index]
        ):
            raise Refused("The controls changed. Ask “Show me around” to start again.")
        return c
