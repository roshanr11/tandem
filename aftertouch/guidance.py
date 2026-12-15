"""One visible suggestion at a time. A planner can never accept one.

Guide state is short-lived and belongs to the trusted coordinator. A control
name and a proposed change are data. Neither is executed as user input.
"""

from __future__ import annotations

import hashlib
import math
import re
import secrets
import unicodedata
from dataclasses import dataclass, field, replace

from . import explore as options
from . import steering as s
from .gate import Ticket
from .meanings import effects, meaning, normalize, vague
from .policy import CONSEQUENCE, PRIVATE, control_snapshot, resolve
from .timing import MS, SECOND
from .tour import Tour
from .types import Control, Frame, Op, Proposal, Refused, Role

START = re.compile(
    r"^\s*(?:(?:please|can you|could you|would you)\s+){0,2}"
    r"(?:guide me(?: through)?|help me(?: with)?|walk me through|"
    r"(?P<learn>how (?:do|can|would|should) i|(?:show|teach|tell) me how to|"
    r"what do i use to|which (?:tool|button|control) (?:can|should|do) i use to))"
    r"(?:[\s,:]+|$)",
    re.I,
)
ANSWER = re.compile(r"^\s*(?:i mean|reply to guide|my answer is)(?:[\s,:]+|$)", re.I)
NEXT = frozenset({"next step", "next control", "what's next", "what is next", "continue guide"})
REFRESH = frozenset({"check again", "refresh step", "show this step again"})
END = frozenset(
    {"end guide", "close guide", "finish guide", "stop guiding", "end tour", "finish tour"}
)
LIMIT = 8
LIFETIME = 45 * SECOND


# Only for explicit, non-executing guidance. A word like "warmer" in
# narration, a control name or a document never becomes a direct command.
_GUIDED = (
    (r"warmer|warm (?:it )?up|more golden", ("warmth", "temperature"), 1),
    (r"cooler|cool down", ("warmth", "temperature"), -1),
    (r"brighter|lighter|brighten|less dark", ("brightness", "exposure", "lightness"), 1),
    (r"dimmer|darker|darken", ("brightness", "exposure", "lightness"), -1),
    (
        r"richer|more (?:colourful|colorful|vivid|vibrant)|colou?rs? pop|bring out the colou?rs?",
        ("saturation", "vibrance"),
        1,
    ),
    (
        r"less (?:colourful|colorful|vivid|vibrant)|mute the colou?rs?",
        ("saturation", "vibrance"),
        -1,
    ),
    (r"louder|turn up the sound", ("volume", "gain"), 1),
    (r"quieter|turn down the sound", ("volume", "gain"), -1),
    (r"bigger|larger", ("size", "font size", "zoom"), 1),
    (r"smaller", ("size", "font size", "zoom"), -1),
    (
        r"(?:play|playback|animation|video|song|it) (?:a (?:little|bit) )?faster|speed (?:it )?up",
        ("speed", "playback speed", "rate", "tempo"),
        1,
    ),
    (
        r"(?:play|playback|animation|video|song|it) (?:a (?:little|bit) )?slower|slow (?:it )?down",
        ("speed", "playback speed", "rate", "tempo"),
        -1,
    ),
    (
        r"(?:add|increase|more)(?: some| extra)? space between (?:the )?lines|space (?:the )?lines out",
        ("line spacing", "line height", "leading"),
        1,
    ),
    (
        r"(?:less|reduce|decrease) space between (?:the )?lines|lines closer together",
        ("line spacing", "line height", "leading"),
        -1,
    ),
    (r"more transparent|less opaque", ("opacity", "alpha"), -1),
    (r"less transparent|more opaque", ("opacity", "alpha"), 1),
    (r"zoom in", ("zoom", "magnification"), 1),
    (r"zoom out", ("zoom", "magnification"), -1),
)


def slider_hints(words: str, frame: Frame) -> list[tuple[Control, int]]:
    return [
        (c, direction)
        for pattern, labels, direction in _GUIDED
        if re.search(r"\b(?:" + pattern + r")\b", words)
        for c in frame.controls
        if c.enabled and c.role == Role.SLIDER and c.name.casefold() in labels
    ]


def corroborate(words: str, frame: Frame) -> tuple[Control, int] | None:
    """Require a single matching direction before even offering a slider edit.

    An explicit directive can refer to any slider. When the name is absent,
    require an independently understood effect. Unknown goals can still be
    explained or annotated. A weak model guess never becomes a local offer.
    """
    if (
        s.NEGATE.search(words)
        or s.SHOW.search(words)
        or s.UNDO.search(words)
        or s.HANDOFF.search(words)
        or re.search(r"\b(not|except|avoid|unless|either|or|but|until|leave|keep|and)\b", words)
        or re.search(r"(?:\b(?:to|at)\s+|[-+])(?:\d|one\b|two\b|three\b|four\b|five\b)", words)
    ):
        return None
    names = s.slider_names(words, frame)
    if len(names) > 1:
        return None
    if names and s.slider_directive(words, names[0], restoring=False):
        target = frame.find(names[0], Role.SLIDER)
        up, down = bool(s.UP.search(words)), bool(s.DOWN.search(words))
        if target and target.enabled and up != down:
            return target, 1 if up else -1
    matches = slider_hints(words, frame)
    if len(matches) != 1 or names and names != [matches[0][0].name]:
        return None
    return matches[0]


def mismatch(text: str, p: Proposal, c: Control | None, frame: Frame) -> bool:
    """Local knowledge can veto a contradictory cue. Never auto-correct it."""
    if s.content(text) is not None:
        return False
    words = s.clause(text)
    if s.NEGATE.search(s.normal(text)) or re.search(r"\b(not|avoid)\b", words):
        return p.op != Op.ASK
    if p.op != Op.ASK and vague(words) and (not c or c.name.casefold() != words):
        # A vague request does not identify a slider or a point any more
        # than it identifies one member of a pair of buttons.
        return True
    if c and c.role in (Role.BUTTON, Role.MENU, Role.LINK):
        if c.name.casefold() == words:
            return False
        if re.search(r"\b(?:except|either|or)\b", words):
            return True
        matching = effects(frame.controls, words)
        if matching:
            return matching != [c]
        if frame.mode == "labels":
            # A menu heading cannot establish what is inside it. A generic
            # noun in the goal need not identify the identically named tool.
            name = normalize(c.name)
            if c.role == Role.MENU:
                return not re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", words)
            if name in {"button", "line", "list", "frame", "function"}:
                return not re.fullmatch(
                    r"(?:(?:show|point to|highlight|find|insert|add|draw|use|choose|select) "
                    r"(?:me )?)?(?:the |a )?" + name + r"(?: tool| button)?",
                    words,
                )
        return False
    if not c or c.role != Role.SLIDER:
        return False
    if p.op == Op.ADJUST:
        match = corroborate(words, frame)
        return not match or c != match[0] or p.amount * match[1] <= 0
    named = s.slider_names(words, frame)
    if named:
        return named != [c.name]
    matches = slider_hints(words, frame)
    return bool(matches) and (len(matches) != 1 or c != matches[0][0])


def option_number(text: str) -> int:
    return options.number(s.normal(ANSWER.sub("", text, count=1)))


def is_guide(text: str) -> bool:
    return (
        bool(START.match(text) or ANSWER.match(text))
        or bool(option_number(text))
        or s.normal(text) in NEXT | REFRESH | END
        or Tour.parse(text) is not None
    )


def plain(text: str) -> str:
    """Short, single-line copy only. Never render provider text as markup."""
    return " ".join(
        "".join(" " if unicodedata.category(c).startswith("C") else c for c in text).split()
    )[:180]


def clauses(text: str) -> tuple[str, ...]:
    """Split explicit sequences without treating dictated words as further tasks."""
    parts = []
    rest = text.strip()
    while rest:
        # Unquoted dictation consumes the remainder, just like a direct command.
        match = s.CONTENT.match(rest)
        start = 0
        if match:
            if not match[1].startswith('"') or (end := rest.find('"', match.start(1) + 1)) < 0:
                parts.append(rest)
                break
            start = end + 1
        split = re.compile(r"(?:,\s*|\s+)(?:and\s+)?then\s+", re.I).search(rest, start)
        if not split:
            parts.append(rest)
            break
        # Leave ambiguous quoted spans intact. A model sees only a goal here.
        if rest[: split.start()].count('"') % 2:
            parts.append(rest)
            break
        parts.append(rest[: split.start()].strip())
        rest = rest[split.end() :].strip()
    return tuple(parts)


@dataclass(frozen=True, slots=True)
class Guide:
    parts: tuple[str, ...] = field(repr=False)
    index: int = 0
    history: tuple[str, ...] = field(default=(), repr=False)
    tour: Tour | None = field(default=None, repr=False)
    seen: tuple[bytes, ...] = field(default=(), repr=False)
    clarifications: tuple[str, ...] = field(default=(), repr=False)
    learn: bool = False

    @classmethod
    def start(cls, text: str) -> Guide:
        match = START.match(text)
        tour = Tour.parse(text) or (Tour.parse(text[match.end() :]) if match else None)
        if tour:
            return cls(("Explore this window",), tour=tour)
        if not match:
            raise Refused("Try “Help me…” and tell me what you want to do.")
        parts = clauses(text[match.end() :])
        if not parts or not all(parts):
            raise Refused("Tell me what you want to do after “Help me”.")
        if len(parts) > LIMIT:
            raise Refused("Let’s start with up to eight steps.")
        return cls(parts, learn=bool(match["learn"]))

    @property
    def total(self) -> int:
        return len(self.parts) if self.tour or len(self.parts) > 1 else 0

    @property
    def current(self) -> str:
        return self.parts[self.index] if len(self.parts) > 1 else self.parts[0]

    @property
    def context(self) -> tuple[str, ...]:
        history = self.history if len(self.parts) == 1 else ()
        return (*history, *self.clarifications)[-4:]

    def answer(self, words: str) -> Guide:
        """Clarify only the current part. A reply can't append new steps."""
        if self.tour or len(self.clarifications) >= 2:
            raise Refused("Let’s start a new guide. Describe the result you want.")
        answer = ANSWER.sub("", words, count=1).strip()
        if not answer or s.normal(answer) in {
            "yes",
            "no",
            "ok",
            "okay",
            "do it",
            "apply",
            "apply once",
            "confirm",
        }:
            raise Refused("Describe what you want to change or name a control.")
        if len(answer) > 180 or PRIVATE.search(answer):
            raise Refused("Use a short answer without private details.")
        parts = list(self.parts)
        parts[self.index] = answer
        # Task wording came from the user. Do not echo model prose, values
        # from the window, or a review token as a follow-up instruction.
        context = (*self.clarifications, "Earlier goal: " + plain(self.current)[:100])
        return replace(self, parts=tuple(parts), clarifications=context)

    def advance(self, record: str, fingerprint: bytes = b"") -> Guide | None:
        index = self.index + 1
        if index == LIMIT or index == self.total:
            return None
        same_goal = len(self.parts) == 1
        return replace(
            self,
            index=index,
            history=(*self.history, record)[-4:],
            seen=(*self.seen, fingerprint)[-LIMIT:] if same_goal and fingerprint else (),
            clarifications=self.clarifications if same_goal else (),
        )


def fingerprint(frame: Frame, p: Proposal) -> bytes:
    """Local loop detection. The digest never goes to the planner or UI."""
    state = control_snapshot(frame)
    if p.point:
        state += repr(frame.digest).encode()
    return hashlib.sha256(state + p.model_dump_json().encode()).digest()


@dataclass(frozen=True, slots=True)
class Edit:
    token: str = field(repr=False)
    epoch: int
    fence: int
    expires_ns: int
    binding: bytes = field(repr=False)
    proposal: Proposal = field(repr=False)
    instruction: str = field(repr=False)
    label: str = field(repr=False)
    # Only the local practice host can render a preview from its immutable
    # source. This descriptor cannot be used as an input or an approval.
    picture: tuple[int, str, int, int] | None = field(default=None, repr=False)

    def check(self, frame: Frame, ticket: Ticket, now: int) -> Control:
        target = resolve(frame, self.proposal)
        if (
            ticket.epoch != self.epoch + 1
            or self.fence != ticket.fence
            or now >= self.expires_ns
            or not frame.focused
            or target is None
            or control_snapshot(frame) != self.binding
        ):
            raise Refused("This step has changed or expired. Check it again.")
        return target


@dataclass(frozen=True, slots=True)
class Step:
    guide: Guide = field(repr=False)
    advice: str = field(repr=False)
    record: str = field(repr=False)
    edit: Edit | None = field(default=None, repr=False)
    applied: bool = False
    # Keep model-authored prose visually separate from verified host messages.
    from_model: bool = False
    question: bool = False
    fingerprint: bytes = field(default=b"", repr=False)

    reading: str = field(default="", repr=False)
    explore: options.Options | None = field(default=None, repr=False)

    def event(self) -> dict:
        fields = {
            "active": True,
            "number": self.guide.index + 1,
            "tour": self.guide.tour is not None,
            "question": self.question,
            "total": self.guide.total,
            "goal": plain(self.guide.current),
            "advice": self.advice,
            "from_model": self.from_model,
            "applied": self.applied,
            "reading": self.reading,
            "edit": self.edit.label if self.edit else "",
            "token": self.edit.token if self.edit else "",
        }
        if self.explore and self.question and not self.edit:
            fields["explore"] = dict(id=self.explore.id, titles=list(self.explore.titles))
        if self.edit and self.edit.picture:
            frame, name, before, after = self.edit.picture
            fields["picture"] = dict(frame=frame, name=name, before=before, after=after)
        return fields


def _eligible(guide: Guide, frame: Frame, c: Control) -> bool:
    return not (
        not frame.focused
        or not c.enabled
        or not c.name
        or len(c.name) > 48
        or plain(c.name) != c.name
        or not frame.find(c.name)
        or not c.ref
        or PRIVATE.search(c.name)
        or CONSEQUENCE.search(c.name)
        or PRIVATE.search(guide.current)
        or s.NEGATE.search(s.normal(guide.current))
        or s.SHOW.search(s.normal(guide.current))
        or s.UNDO.search(s.normal(guide.current))
    )


def _slider(guide: Guide, frame: Frame, p: Proposal, c: Control) -> tuple[str, str] | None:
    """Independently understand the requested change and its displayed units."""
    if (
        c.role != Role.SLIDER
        or c.number
        or c.stepper
        or p.continuous
        or not all(x is not None and math.isfinite(x) for x in (c.low, c.high, c.step, c.value))
        or c.step <= 0
        or abs(p.amount) > 5
        or abs(p.amount / c.step - round(p.amount / c.step)) > 1e-6
        or not c.low <= c.value + p.amount <= c.high
        or not c.low <= c.value <= c.high
        or s.content(guide.current) is not None
        or CONSEQUENCE.search(guide.current)
    ):
        return None
    # A model must not reverse a literal direction or quietly resize a step.
    words = s.clause(guide.current)
    match = corroborate(words, frame)
    amount = s.amount_in(words)
    expected = c.step if amount is None else amount
    if not match or c != match[0] or p.amount != match[1] * expected:
        return None
    value = c.value + p.amount
    before, after = f"{c.value:g}", f"{value:g}"
    if float(before) != c.value or float(after) != value or before == after:
        return None
    return before, after


def make_edit(
    guide: Guide, frame: Frame, ticket: Ticket, now: int, p: Proposal, c: Control
) -> Edit | None:
    """Limit a review to a small named slider step or the user's exact literal.

    Policy, scope and fresh evidence are checked separately at preview and
    acceptance. No free-form model advice, keystrokes or pointer clicks here.
    """
    picture = None
    if guide.learn or not _eligible(guide, frame, c):
        return None
    if p.op == Op.ADJUST:
        if not (values := _slider(guide, frame, p, c)):
            return None
        before, after = values
        instruction = f"{'raise' if p.amount > 0 else 'lower'} {c.name} by {abs(p.amount):g}"
        label = f"{c.name}  {before} → {after}"
        if (
            frame.mode == "panel"
            and frame.capture_fence == ticket.fence
            and c.name in {"Warmth", "Exposure", "Saturation"}
            and float(before).is_integer()
            and float(after).is_integer()
        ):
            picture = frame.seq, c.name, int(float(before)), int(float(after))
    elif p.op == Op.INSERT:
        if (
            c.role != Role.TEXT
            or not c.focused
            or c.content is None
            or c.caret is None
            or c.selection is not None
            or p.text != s.content(guide.current)
            or (p.target and p.target != c.name)
            or len(p.text) > 96
            or any(unicodedata.category(x).startswith("C") for x in p.text)
        ):
            return None
        instruction = guide.current
        label = f"Insert “{p.text}” in {c.name}"
    else:
        return None
    return Edit(
        secrets.token_hex(16),
        ticket.epoch,
        ticket.fence,
        now + LIFETIME,
        control_snapshot(frame),
        p,
        instruction,
        label,
        picture,
    )


def advice(p: Proposal, target: Control | None) -> tuple[str, bool]:
    """A literal label is never a trusted instruction."""
    if p.op == Op.ASK:
        return plain(p.text) or "Which visible control do you mean?", True
    if target:
        name = plain(target.name)
        if PRIVATE.search(name):
            raise Refused("I can't guide you through this field.")
        if CONSEQUENCE.search(name):
            return f"Review “{name}” yourself. Check the effect before you decide.", False
        if target.role == Role.TEXT and p.op == Op.INSERT:
            return f"Put the text at the caret in “{name}”.", False
        if target.role == Role.SLIDER and p.op == Op.ADJUST:
            direction = "up" if p.amount > 0 else "down"
            return f"Move “{name}” {direction} a little and check the result.", False
        if p.op == Op.ANNOTATE and plain(p.text):
            return plain(p.text), True
        if tool := meaning(target):
            return f"“{name}” is usually used to {tool.explanation}.", False
        return f"Look for “{name}” in the highlighted area.", False
    if p.point and p.op in (Op.ANNOTATE, Op.POINT, Op.CLICK):
        return (plain(p.text), True) if plain(p.text) else ("Check the highlighted spot.", False)
    return "I couldn't find a clear next step. Show the relevant controls and check again.", False


def _practice_scope(frame: Frame, target: Control) -> bytes:
    # Clicking a slider can transfer keyboard focus from another slider
    # or a toolbar button. Keep text focus and other selections bound.
    controls = tuple(
        replace(
            c,
            value=None if c is target else c.value,
            focused=False,
            # A save/export button can be disabled while a preview renders.
            # Its presence, identity, position and any checked state stay bound.
            enabled=True if c.role == Role.BUTTON else c.enabled,
        )
        if c.role in (Role.BUTTON, Role.SLIDER)
        else c
        for c in frame.controls
    )
    return frame.mode.encode() + control_snapshot(replace(frame, controls=controls))


@dataclass(slots=True, repr=False)
class Practice:
    """A local reading with no dispatch ticket, media, transcript or approval."""

    name: str
    binding: bytes
    epoch: int
    fence: int
    expires_ns: int
    initial: float
    delta: float
    exact: bool
    sequence: int
    captured: int
    pending: float | None = None
    since: int = 0

    @classmethod
    def start(
        cls, guide: Guide, frame: Frame, ticket: Ticket, now: int, p: Proposal, c: Control
    ) -> Practice | None:
        if (
            p.op != Op.ADJUST
            or frame.mode not in {"ax", "mac", "labels", "panel"}
            or c.precision != (None, None)
            or not _eligible(guide, frame, c)
            or not _slider(guide, frame, p, c)
        ):
            return None
        return cls(
            c.name,
            _practice_scope(frame, c),
            ticket.epoch,
            ticket.fence,
            now + LIFETIME,
            c.value,
            p.amount,
            s.amount_in(s.clause(guide.current)) is not None,
            frame.seq,
            frame.oldest_ns,
        )

    def after_explanation(
        self, frame: Frame, target: Control, ticket: Ticket, now: int
    ) -> Practice | None:
        """Keep watching the same, still-unmoved slider for the original time only."""
        if (
            now >= self.expires_ns
            or not frame.focused
            or frame.bar_focused
            or not 0 <= now - frame.oldest_ns <= 250 * MS
            or target.name != self.name
            or target.value != self.initial
            or _practice_scope(frame, target) != self.binding
        ):
            return None
        return replace(
            self,
            epoch=ticket.epoch,
            fence=ticket.fence,
            sequence=frame.seq,
            captured=frame.oldest_ns,
            pending=None,
            since=0,
        )

    def observe(self, frame: Frame, now: int) -> str | None:
        """Return None to retire, an empty string while waiting or a stable value."""
        c = frame.find(self.name)
        if (
            now >= self.expires_ns
            or frame.focused == frame.bar_focused
            or frame.seq <= self.sequence
            or frame.oldest_ns <= self.captured
            or not 0 <= now - frame.oldest_ns <= 250 * MS
            or frame.mode not in {"ax", "mac", "labels", "panel"}
            or c is None
            or c.precision != (None, None)
            or c.value is None
            or not math.isfinite(c.value)
            or not c.low <= c.value <= c.high
        ):
            return None
        if frame.bar_focused:
            # Only suspend this read-only lesson while composing in our
            # own bar. Compare everything except the temporary focus switch.
            # Never pass the normalized copy to a planner, gate or executor.
            if (
                c.value != self.initial
                or _practice_scope(replace(frame, focused=True, bar_focused=False), c)
                != self.binding
            ):
                return None
            self.sequence, self.captured = frame.seq, frame.oldest_ns
            self.pending = None
            return ""
        if _practice_scope(frame, c) != self.binding:
            return None
        gap = frame.oldest_ns - self.captured
        self.sequence, self.captured = frame.seq, frame.oldest_ns
        delta = c.value - self.initial
        ticks = delta / c.step
        if (
            delta * self.delta <= 0
            or (self.exact and delta != self.delta)
            or not math.isfinite(ticks)
            or abs(ticks) < 1
            or abs(ticks - round(ticks)) > 1e-6
            or float(f"{c.value:g}") != c.value
        ):
            self.pending = None
            return ""
        if self.pending != c.value or gap > 2 * SECOND:
            self.pending, self.since = c.value, frame.oldest_ns
        if frame.oldest_ns - self.since < 150 * MS:
            return ""
        return f"“{c.name}” moved from {self.initial:g} to {c.value:g}. You can keep adjusting."
