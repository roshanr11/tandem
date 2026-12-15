"""Authority is local. Resolve consequences from trusted context, never a tool's claims."""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from . import steering as s
from .gate import Ticket
from .labels import Follow
from .navigation import Navigation
from .pointing import DRAG, Reference
from .timing import SECOND, Clock
from .types import Control, Frame, Op, Proposal, Refused, Role, Surface

# These English labels can veto a grant. Their absence is never evidence
# that a command is safe. Treat underscores in machine labels as separators.
CONSEQUENCE = re.compile(
    r"(?<![^\W_])(?:"
    r"(?:send|forward|post|discard|upload|order|install|uninstall|accept|sign|confirm|"
    r"allow|destroy|grant|export|unlock|broadcast)(?:s|ed|ing)?|"
    r"(?:publish|trash)(?:es|ed|ing)?|repl(?:y(?:ing)?|ies|ied)|"
    r"(?:delet|eras|remov|purchas|subscrib|shar|invit|authori[sz]|approv|wir|releas|"
    r"revok|overwrit)(?:e[sd]?|ing)|"
    r"sent|paid|pay(?:s|ing|ments?)?|buy(?:s|ing)?|bought|"
    r"transfer(?:s|red|ring)?|submit(?:s|ted|ting)?|submissions?|"
    r"check(?:s|ing|ed)?[ _-]?out|sync(?:s|ed|ing)?|"
    r"empt(?:y(?:ing)?|ied|ies)|withdr(?:aw(?:s|ing|n|als?)?|ew)|"
    r"deletions?|removals?|subscriptions?|invitations?|authori[sz]ations?|"
    r"approvals?|overwrote|overwritten)(?![^\W_])",
    re.I,
)
PRIVATE = re.compile(
    r"(?<![^\W_])(?:pins?|passwords?|passcodes?|credentials?|keychains?|"
    r"permissions?|authentication|one.time[ _-]codes?|(?:security|recovery)[ _-]codes?|"
    r"(?:private|api)[ _-]?keys?|(?:access|security|auth|refresh)[ _-]?tokens?)(?![^\W_])",
    re.I,
)
DANGEROUS_KEYS = {
    frozenset(keys)
    for keys in [
        ("ctrl", "return"),
        ("cmd", "return"),
        ("cmd", "shift", "d"),
        ("return",),
        ("delete",),
        ("cmd", "delete"),
        ("ctrl", "delete"),
        ("ctrl", "shift", "return"),
    ]
}
VIEW = frozenset({Op.ASK, Op.ANNOTATE, Op.CLEAR, Op.HANDOFF, Op.OBSERVE, Op.STOP, Op.WAIT})


@dataclass(frozen=True, slots=True)
class Consequence:
    """Supplied by an independent host integration, never by a model."""

    verb: str
    destination: str
    payload: str
    binding: str

    def __post_init__(self):
        if not all((self.verb, self.destination, self.payload, self.binding)):
            raise ValueError("An incomplete consequence cannot be reviewed")


@dataclass(frozen=True, slots=True)
class Grant:
    """Local permission descriptor for one selected document. All permissions start off."""

    surface: Surface
    control: bool = False
    sliders: bool = False
    editable: bool = False
    focus: bool = False
    navigation: bool = False
    disposable: bool = False
    approved_controls: frozenset[str] = field(default_factory=frozenset)
    shortcuts: frozenset[tuple[str, ...]] = field(default_factory=frozenset)
    # A consequence resolver is only supported for an inert local sink.
    inert: bool = False
    # Host attests that these already-approved buttons keep their meaning
    # across a layout reflow. Only one new plan before any input is allowed.
    follow_layout: frozenset[str] = field(default_factory=frozenset)
    # Explicit equivalents for a disposable canvas task whose prompt offers
    # either a direct drag or a native button. Both targets must be granted.
    canvas_buttons: frozenset[tuple[str, str]] = field(default_factory=frozenset)
    # Literal strokes only. Each (canvas, tool) pair must be approved separately.
    drawing_tools: frozenset[tuple[str, str]] = field(default_factory=frozenset)
    # Spin fields can be bound to an implicit selection. Grant them individually.
    number_fields: frozenset[str] = field(default_factory=frozenset)
    # Explicit, named opt-in to spend two ticks for one unrepresentable
    # numeric level. Applies only to continuous motion without an amount.
    two_point_gaps: frozenset[str] = field(default_factory=frozenset)
    # Trusted local verifier, never received in a wire grant or proposal.
    search: Navigation | None = None
    # Optional local, read-only interpretation of a finite visible sequence.
    follow: Follow | None = None


class Verdict(StrEnum):
    ALLOW = "allow"
    REVIEW = "review"
    PREVIEW = "preview"
    DENY = "deny"


@dataclass(frozen=True, slots=True)
class Decision:
    verdict: Verdict
    why: str
    consequence: Consequence | None = None


class Probe(Protocol):
    """Optional local experiment. A flag can only reduce authority."""

    def flag(self, frame: Frame, proposal: Proposal, control: Control | None) -> bool: ...


class Reviewer(Protocol):
    async def veto(self, consequence: Consequence) -> bool: ...


def resolve(frame: Frame, p: Proposal) -> Control | None:
    point = frame.surface.to_screen(p.point) if p.point else None
    if p.op in (Op.ADJUST, Op.RESTORE):
        matches = frame.matches(p.target, Role.SLIDER)
    elif p.op == Op.INSERT:
        matches = [c for c in frame.controls if c.role == Role.TEXT and c.focused]
    elif p.op == Op.CHORD:
        matches = [c for c in frame.controls if c.focused]
    elif p.op == Op.FOCUS:
        return None
    else:
        matches = [
            c
            for c in frame.controls
            if (not p.target or c.name.casefold() == p.target.casefold())
            and (point is None or c.rect.contains(point))
            and c.role != Role.LABEL
        ]
    return matches[0] if len(matches) == 1 else None


def movable_button(grant: Grant, frame: Frame, instruction: str) -> Control | None:
    """Recognize one literal activation whose location may be reacquired."""
    if not (
        grant.follow_layout
        and grant.disposable
        and not grant.inert
        and grant.control
        and frame.focused
        and frame.mode == "ax"
        and not frame.state
        and frame.surface == grant.surface
        and not s.content(instruction)
    ):
        return None
    label = s.button_request(s.direct_request(instruction))
    if not label:
        return None
    c = frame.find(label)
    if (
        not c
        or c.role != Role.BUTTON
        or not c.ref
        or not c.enabled
        or c.name not in grant.approved_controls
        or c.name not in grant.follow_layout
        or PRIVATE.search(c.name)
        or CONSEQUENCE.search(c.name)
    ):
        return None
    return c


def _requested_effect(words: str, p: Proposal, c: Control | None, effect: Consequence) -> bool:
    # Only direct requests. "What would happen if I clicked send?" is a
    # question, and "by menu" cannot become an unrelated keyboard shortcut.
    verb = re.escape(effect.verb.casefold())
    plain = words.removeprefix("please ").removesuffix(" please")
    if re.fullmatch(verb + r"(?: it| this| the draft| this draft)?", plain):
        return True
    if p.op == Op.CHORD:
        return plain == "press " + "+".join(p.keys) + " to " + effect.verb.casefold()
    if p.op == Op.CLICK and c:
        return bool(
            re.fullmatch(r"(?:click|press|choose|tap) " + re.escape(c.name.casefold()), plain)
            and re.fullmatch(verb + r"(?: by menu)?", c.name.casefold())
        )
    return False


def _equivalent(grant: Grant, frame: Frame, direct: str, p: Proposal, c: Control) -> bool:
    """Allow two explicit routes to a single effect in a disposable exercise."""
    if not grant.disposable or direct.count(" or ") != 1:
        return False
    left, right = direct.split(" or ")
    label = c.name.strip().casefold()
    if c.role in (Role.BUTTON, Role.MENU) and p.op in (Op.CLICK, Op.POINT):
        for button, hover in ((left, right), (right, left)):
            if s.button_request(button) == label == s.point_request(hover):
                return True
    for canvas, button in grant.canvas_buttons:
        if (
            not {canvas, button} <= grant.approved_controls
            or s.button_request(right) != button.casefold()
            or not frame.find(canvas, Role.CANVAS)
            or not frame.find(button, Role.BUTTON)
            or CONSEQUENCE.search(button)
            or CONSEQUENCE.search(canvas)
        ):
            continue
        on = r"on (?:the )?" + re.escape(canvas.casefold())
        thing = r"(?:the )?[\w-]+(?: [\w-]+){0,3}"
        movement = rf"(?:drag|move) {thing} (?:{on} to {thing}|to {thing} {on})(?:\. drag it)?"
        if re.fullmatch(movement, left):
            return (p.op == Op.DRAG and c.name == canvas) or (p.op == Op.CLICK and c.name == button)
    return False


def _literal_stroke(grant: Grant, frame: Frame, direct: str, p: Proposal, canvas: Control):
    """Check a single fully specified stroke, including the currently selected tool."""
    if (
        frame.mode != "pixel"
        or frame.surface.scale != 1
        or grant.inert
        or not grant.disposable
        or not grant.drawing_tools
        or p.target != canvas.name
        or not p.point
        or not p.end
        or not canvas.ref
    ):
        return False
    selected = [b for b in frame.controls if b.checked is True]
    if len(selected) != 1:
        return False
    tool = selected[0]
    if (
        tool.role != Role.BUTTON
        or not tool.enabled
        or not tool.ref
        or not tool.name
        or frame.find(tool.name) != tool
        or (canvas.name, tool.name) not in grant.drawing_tools
        or tool.name not in grant.approved_controls
        or PRIVATE.search(tool.name)
        or CONSEQUENCE.search(tool.name)
        or not frame.surface.bounds.encloses(tool.rect)
        or not any(rect.encloses(tool.rect) for rect in canvas.guard_regions)
    ):
        return False
    x, y = frame.surface.local((canvas.rect.x, canvas.rect.y))
    a, b = p.point[0] - x, p.point[1] - y
    c, d = p.end[0] - x, p.end[1] - y
    literal = f"draw with {tool.name} on {canvas.name} from {a} {b} to {c} {d}"
    return direct == literal.casefold()


def assess(
    grant: Grant,
    frame: Frame,
    p: Proposal,
    c: Control | None,
    *,
    instruction: str,
    teaching: bool,
    last_target: str = "",
    effect: Consequence | None = None,
    probe: Probe | None = None,
    correction: bool = False,
    navigating: bool = False,
    reference: Reference | None = None,
) -> Decision:
    def yes():
        if probe and probe.flag(frame, p, c):
            return Decision(Verdict.PREVIEW, "Local probe asked for a handoff")
        return Decision(Verdict.ALLOW, "Authorized")

    def handoff(msg="I can point it out. Please do this step yourself."):
        return Decision(Verdict.PREVIEW, msg)

    if grant.surface != frame.surface or PRIVATE.search(frame.surface.document):
        return Decision(Verdict.DENY, "Scope changed or private surface")
    if p.op in VIEW:
        return Decision(Verdict.ALLOW, "Observation only")
    if c and c.number and p.op not in (Op.ADJUST, Op.RESTORE):
        return handoff("Only numeric changes are authorized here.")
    words = s.clause(instruction)
    body = s.content(instruction)
    if (
        teaching
        or not grant.control
        or (
            body is None
            and (s.SHOW.search(words) or s.HANDOFF.search(words) or s.NEGATE.search(words))
        )
    ):
        return handoff("You're in control. I can show where to work.")
    if body is not None and p.op != Op.INSERT:
        return Decision(Verdict.DENY, "Dictated content is not a command")
    # A host-declared consequence takes precedence even over an otherwise
    # valid literal insert or window switch. Only the two inert review routes
    # below can describe an effect to the person making the decision.
    if effect and p.op not in (Op.CLICK, Op.CHORD):
        return handoff("This step has an additional effect. Please take it yourself.")
    direct = s.direct_request(instruction)
    if body is None and not direct:
        return handoff("Is that a request to make a change?")
    if p.op == Op.FOCUS:
        if grant.focus and s.focus_request(direct):
            return yes()
        return handoff("Select a window first")
    if not frame.focused:
        return Decision(Verdict.DENY, "Window is not focused")
    if c and (not c.enabled or not frame.surface.bounds.encloses(c.rect) or PRIVATE.search(c.name)):
        return Decision(Verdict.DENY, "Private or unavailable control")
    if p.op == Op.INSERT:
        if (
            c
            and c.role == Role.TEXT
            and not CONSEQUENCE.search(c.name)
            and grant.editable
            and c.focused
            and body == p.text
            and c.selection is None
        ):
            return yes()
        return handoff("Focus the authorized text field and dictate the exact text")
    if c and c.role == Role.TEXT and p.op == Op.CHORD and not grant.editable:
        return handoff()
    dangerous_key = p.op == Op.CHORD and frozenset(p.keys) in DANGEROUS_KEYS
    if effect or dangerous_key or (c and CONSEQUENCE.search(c.name)):
        if (
            grant.inert
            and grant.disposable
            and effect
            and effect.binding == frame.state
            and _requested_effect(words, p, c, effect)
            and (
                p.op == Op.CHORD or (p.op == Op.CLICK and c and c.role in (Role.MENU, Role.BUTTON))
            )
        ):
            if probe and probe.flag(frame, p, c):
                return handoff("Local probe requested handoff")
            return Decision(Verdict.REVIEW, "Confirm the exact action", effect)
        return handoff("I can't establish the exact effect. Please take this step.")
    if navigating:
        if (
            grant.disposable
            and grant.navigation
            and not grant.inert
            and grant.search
            and direct in grant.search.requests
            and grant.search.allows(frame, c, p, direct)
            and (p.op != Op.CHORD or p.keys in grant.shortcuts)
        ):
            return yes()
        return handoff("That operation is outside the selected navigation area.")
    if p.op in (Op.ADJUST, Op.RESTORE):
        if not grant.sliders or not c or c.role != Role.SLIDER or c.value is None:
            return handoff("Select a single named slider")
        if (c.stepper or c.number) and (not grant.disposable or c.name not in grant.number_fields):
            return handoff("This number field requires a separate grant")
        if c.number and (
            not c.rect.encloses(c.number.rect)
            or c.number.draft is not None
            or c.number.selected
            or (not c.number.wheel and p.continuous)
        ):
            return handoff("Finish the active field or request a single numeric change.")
        names = s.slider_names(words, frame)
        if correction:
            if not grant.disposable and not s.UNDO.search(words):
                return handoff()
            return yes()
        if not s.slider_directive(words, c.name, restoring=p.op == Op.RESTORE):
            return handoff("Name the control and change, for example “raise exposure by one”.")
        if p.op == Op.RESTORE and s.UNDO.search(words):
            return yes() if (not names or names == [c.name]) else handoff()
        if names != [c.name] and (names or c.name != last_target):
            return handoff("Which control do you mean?")
        up, down = bool(s.UP.search(words)), bool(s.DOWN.search(words))
        amount = s.amount_in(words)
        if (
            p.op != Op.ADJUST
            or up == down
            or up != (p.amount > 0)
            or abs(p.amount) != (amount if amount is not None else min(c.step, 1))
            or s.UNDO.search(words)
            or p.continuous != bool(s.SLOW.search(words))
        ):
            return handoff("Please confirm the direction and size")
        return yes()
    if p.op == Op.CHORD:
        if p.keys in grant.shortcuts:
            # A visible name is insufficient for a key. The trusted grant
            # and a complete request must agree on its local meaning.
            trigger = {
                ("ctrl", "s"): ("save", "save file", "save changes"),
                ("cmd", "s"): ("save", "save file", "save changes"),
                ("f5",): ("reopen", "reload"),
                ("ctrl", "end"): ("go to end", "end of document"),
                ("cmd", "down"): ("go to end", "end of document"),
            }
            wants = trigger.get(p.keys, ())
            if direct in wants and ("end" in direct or grant.disposable):
                return yes()
        return handoff("That shortcut has no verified local meaning")
    if (
        p.op == Op.SCROLL
        and grant.navigation
        and not grant.search
        and not p.target
        and p.point is None
    ):
        if p.amount == s.scroll_amount(direct):
            return yes()
    if p.op in (Op.CLICK, Op.POINT, Op.DRAG):
        if (
            not c
            or c.name not in grant.approved_controls
            or c.role not in (Role.BUTTON, Role.MENU, Role.CANVAS)
            or len(frame.matches(c.name)) != 1
        ):
            return handoff()
        if p.op == Op.DRAG:
            if (
                not grant.disposable
                or c.role != Role.CANVAS
                or p.point is None
                or not p.end
                or p.point == p.end
                or not c.rect.contains(frame.surface.to_screen(p.point))
                or not c.rect.contains(frame.surface.to_screen(p.end))
            ):
                return handoff()
            if grant.drawing_tools:
                if _literal_stroke(grant, frame, direct, p, c):
                    return yes()
                return handoff("Check the tool and both points on this canvas.")
            if reference and reference.agrees(p) and DRAG.fullmatch(words):
                return yes()
        name = c.name.strip().casefold()
        if not name:
            return handoff()
        if (
            p.op == Op.CLICK
            and c.role in (Role.BUTTON, Role.MENU)
            and s.button_request(direct) == name
        ):
            return yes()
        if p.op == Op.POINT and s.point_request(direct) == name:
            return yes()
        if _equivalent(grant, frame, direct, p, c):
            return yes()
    return handoff()


@dataclass(frozen=True, slots=True)
class Review:
    nonce: str
    ticket: Ticket
    deadline_ns: int
    binding: bytes
    snapshot: bytes
    effect: Consequence


def control_snapshot(frame: Frame) -> bytes:
    # The local coordinator owns state. Bind observed details as well, so
    # even an incomplete state token cannot hide a changed field or selection.
    data = (
        frame.surface,
        frame.state,
        frame.focused,
        tuple(
            (
                c.anchor,
                c.value,
                c.native_value,
                c.checked,
                c.focused,
                c.content,
                c.caret,
                c.selection,
            )
            for c in frame.controls
        ),
    )
    return hashlib.sha256(repr(data).encode("utf-8")).digest()


def _binding(frame: Frame, proposal: Proposal, effect: Consequence) -> bytes:
    # Include exact Unicode, whitespace, window version, action route and relevant state.
    data = (
        control_snapshot(frame),
        proposal.model_dump_json(),
        effect,
    )
    return hashlib.sha256(repr(data).encode("utf-8")).digest()


class Reviews:
    def __init__(self, clock: Clock):
        self.clock = clock
        self.pending: Review | None = None

    def request(self, ticket: Ticket, frame: Frame, p: Proposal, decision: Decision) -> Review:
        if decision.verdict != Verdict.REVIEW or decision.consequence is None:
            raise Refused("No reviewable action")
        effect = decision.consequence
        self.pending = Review(
            secrets.token_urlsafe(20),
            ticket,
            min(ticket.expires_ns, self.clock.now() + 30 * SECOND),
            _binding(frame, p, effect),
            control_snapshot(frame),
            effect,
        )
        return self.pending

    def matches(self, frame: Frame) -> bool:
        review = self.pending
        return bool(
            review
            and self.clock.now() < review.deadline_ns
            and secrets.compare_digest(review.snapshot, control_snapshot(frame))
        )

    def invalidate(self):
        self.pending = None

    def consume(
        self, nonce: str, ticket: Ticket, frame: Frame, p: Proposal, decision: Decision
    ) -> bool:
        review, self.pending = self.pending, None
        if (
            not review
            or review.ticket != ticket
            or not secrets.compare_digest(review.nonce, nonce)
            or self.clock.now() >= review.deadline_ns
            or decision.verdict != Verdict.REVIEW
            or not decision.consequence
            or decision.consequence.binding != frame.state
        ):
            return False
        return secrets.compare_digest(review.binding, _binding(frame, p, decision.consequence))
