"""Short, independently observed steps. No operation here talks to a planner."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from . import numeric
from .cues import column
from .gate import CaretRepaint, ExpiredObservation, Gate, Kind, SpeechHold, Stroke, Ticket
from .navigation import unchanged
from .perception import NoRecentFrame, Observer
from .pointer import PointerModel, guide
from .timing import MS, SECOND
from .types import (
    Control,
    Frame,
    Mark,
    Op,
    Point,
    Proposal,
    Refused,
    Role,
    Route,
    Surface,
    UnavailableStep,
    Uncertain,
)

# A local host can supply a concrete postcondition, such as the appearance
# of a menu item. The model never supplies the verifier or the evidence.
Verify = Callable[[Frame], bool]
Expectation = Callable[[Frame, Proposal, Control | None], Verify | None]


@dataclass
class Change:
    surface: Surface
    control: Control
    before: float
    after: float
    epoch: int
    # Opaque local host binding, never given to the planner or trace.
    state: str = field(kw_only=True, repr=False)
    retired: bool = False
    restored: bool = False
    after_precision: tuple = (None, None)
    samples: dict[float, Control] = field(default_factory=dict, repr=False)
    origin_ns: int = 0
    pending_native: float | None = None
    rendered: deque[tuple[int, float | str]] = field(
        default_factory=lambda: deque(maxlen=800), repr=False
    )

    def belongs(self, frame: Frame) -> bool:
        return (
            not self.retired and frame.surface == self.surface and frame.slider_state == self.state
        )

    def readings(self, token=None):
        """Match transient tokens only to verified steps of this gesture.

        A patch that stayed the same, skipped steps, changed unexpectedly
        or reverted could be a different object. Drop the entire series.
        """
        samples = self.rendered.copy()
        if not self.control.stepper:
            return samples
        if not token:
            return []
        tags = {token(c): value for value, c in self.samples.items()}
        if None in tags or len(tags) != len(self.samples):
            return []
        decoded = [(t, tags.get(v)) for t, v in samples]
        steps = []
        for _, value in decoded:
            if not steps or steps[-1] != value:
                steps.append(value)
        if len(steps) < 2 or steps != list(self.samples):
            return []
        return decoded

    @property
    def key(self):
        return self.control.name, self.control.ref


@dataclass(frozen=True)
class Brake:
    name: str
    cue: float | None
    brake: float | None
    settled: float | None
    cue_age_ms: float | None
    detected_ms: float
    posted_after_sample: bool
    corrected: bool = False
    sample_source: str = "frame"
    after_cue: float | None = None
    next_age_ms: float | None = None

    @property
    def estimate(self):
        """The nearest optical reading is a suggestion, never evidence of agreement.

        The two channels have different latency. Accessibility can lead the
        preview, so never use a later accessibility read as the default.
        """
        if (
            self.sample_source in ("thumb", "patch")
            and self.after_cue is not None
            and self.cue_age_ms is not None
            and self.next_age_ms is not None
            and 0 <= self.next_age_ms < self.cue_age_ms <= 35
        ):
            return self.after_cue
        return self.cue

    @property
    def bracketed(self) -> bool:
        return self.cue is not None and self.after_cue == self.cue


@dataclass(frozen=True)
class Outcome:
    status: str
    message: str
    frame: int | None = None
    steps: int = 0
    brake: Brake | None = None

    @property
    def verified(self):
        return self.status == "verified"


@dataclass(frozen=True)
class Insertion:
    """An immutable observation count. No document text or replay authority."""

    epoch: int
    total: int
    verified: int = 0
    frame: int | None = None

    def report(self, status: str, message: str) -> Outcome:
        return Outcome(
            status,
            f"Verified {self.verified} of {self.total} typing steps. Check the document. {message}",
            self.frame,
            self.verified,
        )


class _NotEntered(Refused):
    """A matching expiry from the locked native preflight, before any call."""

    def __init__(self, observation: Frame):
        super().__init__("Input held before delivery. Check the control.")
        self.observation = observation


class InterruptedText(Uncertain):
    def __init__(self, progress: Insertion):
        self.outcome = progress.report("uncertain", "More text may have arrived.")
        super().__init__(self.outcome.message)


def same(frame: Frame, control: Control) -> Control | None:
    return next((c for c in frame.controls if c.anchor == control.anchor), None)


def confirm_target(old: Frame, new: Frame, control: Control | None, *, changing=False):
    if old.surface != new.surface or old.focused != new.focused:
        raise Refused("Window changed. Select it again.")
    if old.state != new.state:
        raise Refused("Document state changed")
    if control:
        c = same(new, control)
        if (
            not c
            or (not changing and (c.value != control.value or c.precision != control.precision))
            or control.focused != c.focused
            or control.checked != c.checked
            or control.content != c.content
            or control.caret != c.caret
            or control.selection != c.selection
        ):
            raise Refused("The target changed. Please point it out again.")
        return c
    if old.digest != new.digest:
        raise Refused("Screen changed. Please point it out again.")
    return None


def _step(ticket: Ticket, deadline_ns: int) -> Ticket:
    return replace(ticket, expires_ns=min(ticket.expires_ns, deadline_ns))


class Executor:
    def __init__(
        self,
        gate: Gate,
        observer: Observer,
        *,
        pace: float = 0.24,
        route: Route = Route.AX,
        pointer_model: PointerModel | None = None,
        expectation: Expectation | None = None,
    ):
        self.gate = gate
        self.obs = observer
        self.desktop = observer.desktop
        self.clock = observer.clock
        self.trace = gate.trace
        self.route = route
        self.pointer_model = pointer_model
        self.expectation = expectation
        self.history: deque[Change] = deque(maxlen=64)
        self._referent: Change | None = None
        self.moving: Change | None = None
        self.insertion: Insertion | None = None
        self.pace = pace
        self.deadline = 0
        self.max_deadline = 0
        self._context: tuple[Surface, str] | None = None
        self._anchor: tuple | None = None
        self._selection_bound = False
        self._taught: Control | None = None
        self.step_limit = 16
        self.expected: float | None = None
        self.continuous = False
        self.last_target = ""

    @property
    def last_change(self) -> str:
        c = self._referent
        if c and not c.restored and c.surface == self.gate.active and c.before != c.after:
            return c.control.name
        return ""

    def clear_referent(self):
        """‘That’ expires independently of explicit property history."""
        self._referent = None

    def refers_to(self, c: Control | None) -> bool:
        return bool(
            c and self.last_change and self._referent and self._referent.control.anchor == c.anchor
        )

    def forget(self):
        self.moving = None
        self.history.clear()
        self._context = None
        self.clear_referent()
        self.remember(None)
        self.expected = None

    def forget_selection(self, *, keep_taught=False):
        """A numeric field can silently rebind to the next selected object."""
        self.history = deque(
            (c for c in self.history if not (c.control.stepper or c.control.number)), maxlen=64
        )
        if self._referent and (self._referent.control.stepper or self._referent.control.number):
            self.clear_referent()
        if self._selection_bound and not (keep_taught and self._taught):
            self.remember(None)

    async def _inspection_interval(self, ticket: Ticket):
        """Let the user look at the verified change for at least one interval.

        A slow app cannot spend the user's time to react. Re-read the pace
        during the wait so “slower” applies to this step. No lease extension.
        """
        observed = self.clock.now()
        while True:
            self._check(ticket)
            gap = round(max(0.08, min(0.7, self.pace)) * SECOND)
            remaining = min(observed + gap, self.deadline) - self.clock.now()
            if remaining <= 0:
                return
            await self.clock.sleep(min(0.08, remaining / SECOND))

    def renew(self):
        if not self.moving or self.clock.now() >= self.deadline:
            return False
        if not self.continuous or not self.gate.continue_gesture(self.moving.epoch):
            return False
        self.deadline = min(self.max_deadline, self.clock.now() + 3 * SECOND)
        self.trace.add("renew", self.gate.epoch)
        return True

    def remember(self, c: Control | None, *, taught=False):
        self.last_target = c.name if c else ""
        self._anchor = c.anchor if c else None
        self._selection_bound = bool(c and (c.stepper or c.number))
        # A just-taught field can carry its name through Allow edits.
        # No coordinates, edit history or previous authority are reused.
        self._taught = c if taught and self._selection_bound else None

    def refresh(self, frame: Frame):
        """The cue can follow a stable OS element. An old input ticket cannot."""
        context = (frame.surface, frame.slider_state)
        if self._context != context:
            # Another document can expose the same slider at the same coordinates.
            # Once a change of identity was observed, switching back is not proof
            # of continuity. Only retire history on the affected surface.
            for edit in self.history:
                if edit.surface == frame.surface and edit.state != frame.slider_state:
                    edit.retired = True
            if self.moving and not self.moving.belongs(frame):
                self.moving.retired = True
            if self._context is not None:
                self.clear_referent()
                self.remember(None)
                if self.desktop.overlay.mark:
                    self.desktop.overlay.clear()
            self._context = context
        if self._anchor is not None:
            current = frame.find(self.last_target)
            if (
                not current
                or current.anchor != self._anchor
                or (self._taught and current != self._taught)
            ):
                self.remember(None)
        mark = self.desktop.overlay.mark
        if not mark:
            return
        if mark.surface == frame.surface and (frame.focused or frame.bar_focused):
            if mark.owner is None:
                if mark.digest and mark.digest == frame.digest:
                    return
            else:
                matches = [
                    c
                    for c in frame.controls
                    if c.identity == mark.owner
                    and (mark.reading is None or mark.reading == (c.value, c.precision))
                ]
                if len(matches) == 1 and len(frame.matches(matches[0].name)) == 1:
                    target = matches[0]
                    stack = column(frame, target)
                    if target.rect == mark.rect and mark.column == stack:
                        return
                    # Reposition only with a unique, stable OS handle. The
                    # next edit still needs a fresh grounding and instruction.
                    if target.ref and frame.mode != "pixel":
                        self.desktop.overlay.draw(replace(mark, rect=target.rect, column=stack))
                        self.trace.add("cue_moved", self.gate.epoch, frame=frame.seq)
                        return
        if mark.style == "summary":
            self.remember(None)
        self.desktop.overlay.clear()
        self.trace.add("cue_lost", self.gate.epoch, frame=frame.seq)

    def show(self, frame: Frame, c: Control, caption: str, *, early: bool = False):
        self.desktop.overlay.draw(
            Mark(frame.surface, c.rect, caption, early, owner=c.identity, column=column(frame, c))
        )
        self.trace.add("cue", self.gate.epoch, frame=frame.seq, early=early)

    def _check(self, ticket: Ticket):
        if not self.gate.current(ticket):
            raise Refused("Stopped or expired")

    @staticmethod
    def _unchanged(frame: Frame, candidate: Frame) -> None:
        if (
            not candidate.focused
            or candidate.focused != frame.focused
            or candidate.surface != frame.surface
            or candidate.state != frame.state
            or candidate.controls != frame.controls
            or candidate.capture_fence != frame.capture_fence
            or candidate.mode != frame.mode
            or candidate.modified != frame.modified
        ):
            raise Refused("The document changed while checking the control.")

    async def _before_input(
        self, ticket: Ticket, frame: Frame, *, slider: bool = False, prefix: Insertion | None = None
    ) -> Frame:
        """Reserve time for native visibility and identity checks before queuing input.

        An observation can be fresh enough to plan with but leave almost no
        time for a second process to preflight an AX write. Ask for a new
        sample of the same state before posting this step. A previous
        character must already have its own verified effect.
        """
        if not getattr(self.desktop, "native", False):
            return frame
        # An unchanged observation may arrive after one slow capture.
        # Share the three 460 ms waits. Never extend the ticket or accept
        # an older sample just because the window server is busy.
        cutoff = min(ticket.expires_ns, self.clock.now() + 3 * 460 * MS)
        candidate = frame
        # A stationary slider or a verified prefix can spend the last wait
        # on a frame fit for input. The observer may discard older images.
        # Its scene counter sees changes even if they revert. A pending,
        # refused or uncertain character never qualifies as a prefix.
        confirmed = bool(
            prefix
            and prefix is self.insertion
            and prefix.epoch == ticket.epoch
            and prefix.verified > 0
            and prefix.frame == frame.seq
        )
        stable = (
            (slider or confirmed)
            and not self.continuous
            and frame.mode == "mac"
            and frame.focused
            and frame.digest
            and frame.capture_fence == ticket.fence
            and self.obs.timeline.latest is frame
        )
        scene = self.obs.timeline.scene
        for attempt in range(4):
            self._check(ticket)
            if self.gate.suspended:
                raise SpeechHold("Held before native input")
            now = self.clock.now()
            if now >= cutoff:
                break
            if 0 <= now - candidate.oldest_ns <= 88 * MS:
                if attempt:
                    self.trace.add("preflight_refresh", ticket.epoch, frame=candidate.seq)
                return candidate
            if attempt < 3:
                timeout = (cutoff - now) / SECOND
                if stable and attempt == 2:
                    candidate = await self.obs.fresh(
                        after_ns=candidate.ns, max_age_ms=88, timeout=timeout
                    )
                    if self.obs.timeline.scene != scene or candidate.digest != frame.digest:
                        raise Refused("The picture changed while checking the control.")
                else:
                    candidate = await self.obs.fresh(after_ns=candidate.ns, timeout=timeout)
                self._unchanged(frame, candidate)
        raise Refused("The window is updating slowly. Check the result before continuing.")

    async def _changed(
        self,
        ticket: Ticket,
        frame: Frame,
        predicate,
        timeout: float = 0.95,
        *,
        readback: Control | None = None,
    ):
        posted = self.gate.last_post_ns
        prior_scene = self.obs.timeline.scene
        denial = None
        evaluated = False

        def observed(latest):
            nonlocal posted, denial, evaluated
            if getattr(self.desktop, "native", False):
                receipt = self.desktop.delivery(ticket.epoch)
                if receipt is None:
                    return False
                if receipt.status != "posted":
                    denial = receipt
                    return True
                posted = receipt.started_ns
            evaluated = True
            return predicate(latest)

        try:
            try:
                seen = await self.obs.until(observed, posted, timeout)
            except NoRecentFrame:
                # A verified post followed by nothing but stale captures is
                # different from seeing a fresh, contradictory value. Only
                # the former can wait once for a new observation. Never post
                # here, never enter the expiry path, never extend a lease.
                if (
                    evaluated
                    or not readback
                    or not getattr(self.desktop, "native", False)
                    or getattr(self.desktop, "local_sliders", False)
                    or self.gate.suspended
                    or not self.gate.current(ticket)
                ):
                    raise
                receipt = self.desktop.delivery(ticket.epoch)
                if not receipt or receipt.status != "posted" or receipt.frame != frame.seq:
                    raise
                # For one typed character, the only allowed state transition
                # is to the exact expected text and caret. A writer that
                # changes something and then changes it back also invalidates
                # the extra read. This branch cannot submit an event.
                self.trace.add("await_render", ticket.epoch)
                latest = await self.obs.fresh(after_ns=self.clock.now(), timeout=0.68)
                self._check(ticket)
                if (
                    self.gate.suspended
                    or latest.capture_fence != frame.capture_fence
                    or receipt != self.desktop.delivery(ticket.epoch)
                    or (
                        readback.role == Role.TEXT
                        and (
                            frame.mode != "mac"
                            or latest.mode != "mac"
                            or frame.surface != latest.surface
                            or frame.state != latest.state
                            or self.obs.timeline.scene != prior_scene + 1
                            or latest.modified != frame.modified
                            or latest.seq <= frame.seq
                        )
                    )
                    or any(c != readback and c not in latest.controls for c in frame.controls)
                    or len(frame.controls) != len(latest.controls)
                    or not predicate(latest)
                ):
                    raise
                posted = receipt.started_ns
                seen = latest
        except Refused as err:
            raise Uncertain("Input was posted. Check the window before trying again.") from err
        self._check(ticket)
        if denial is not None:
            if self.gate.suspended:
                raise SpeechHold("Held at the native host")
            check = getattr(self.desktop, "missed_preflight", None)
            if (
                denial.status == "expired"
                and seen is not None
                and check is not None
                and check(ticket, frame, seen)
                and seen.seq > frame.seq
                and seen.oldest_ns >= denial.finished_ns
            ):
                raise _NotEntered(seen)
            raise Refused("The native host blocked that input")
        if not seen:
            raise Uncertain("No visible effect. I won't repeat that input.")
        self.trace.add(
            "effect",
            ticket.epoch,
            frame=seen.seq,
            render_ms=(seen.ns - posted) / MS,
            observed_ms=(self.clock.now() - posted) / MS,
        )
        return seen

    @contextmanager
    def _pressed(self, ticket: Ticket, frame: Frame, c: Control, point: Point):
        # Keep time for the button release. A refresh after a press
        # could commit a drag or replay an already committed seek.
        limit = 165 if c.role == Role.SCRUBBER else 200
        self.gate.post(ticket, frame, c, Stroke(Kind.DOWN, point), age_ms=limit)
        try:
            yield
        except Refused as err:
            if ticket.epoch == self.gate.epoch:
                raise Uncertain(
                    "I released the pointer. Check for a partial edit before resuming."
                ) from err
            raise
        finally:
            self.gate.release_owned(ticket)

    async def _pointer(
        self, ticket: Ticket, frame: Frame, c: Control, proposal: Proposal, goal: str, point: Point
    ) -> None:
        if self.route == Route.DEXTER:
            if not self.pointer_model:
                raise Refused("Dexter is unavailable")
            await guide(self.pointer_model, self.gate, self.obs, ticket, frame, c, proposal, goal)
            return
        if not c.rect.contains(point):
            raise Refused("The point is outside its control")
        self.gate.post(ticket, frame, c, Stroke(Kind.MOVE, point))
        if proposal.op == Op.POINT:
            return
        if c.role == Role.SCRUBBER and self.clock.now() - frame.oldest_ns > 115 * MS:
            # A move under load can consume the remaining observation
            # budget. Revalidate once before any button edge. Never
            # repeat the move, extend the ticket or drop a speech hold.
            self._check(ticket)
            if self.gate.suspended:
                raise SpeechHold("Held while listening")
            fresh = await self.obs.fresh(
                after_ns=self.gate.last_post_ns, max_age_ms=120, timeout=0.55
            )
            self._check(ticket)
            current = confirm_target(frame, fresh, c)
            if (
                not current
                or fresh.find(c.name) != current
                or current.rail != c.rail
                or not unchanged(frame, fresh, c.guard_regions)
            ):
                raise Refused("The time ruler or picture changed before the click")
            frame, c = fresh, current
            self.trace.add("press_refresh", ticket.epoch, frame=frame.seq)
        with self._pressed(ticket, frame, c, point):
            if proposal.op == Op.DRAG and proposal.end:
                end = frame.surface.to_screen(proposal.end)
                if not c.rect.contains(end):
                    raise Refused("End outside drag area")
                start = point
                for i in range(1, 11):
                    await self.clock.sleep(0.022)
                    self._check(ticket)
                    latest = await self.obs.fresh()
                    if (
                        not same(latest, c)
                        or latest.state != frame.state
                        or not latest.focused
                        or (c.guard_regions and not unchanged(frame, latest, c.guard_regions))
                    ):
                        raise Refused("Drag surface or tool changed")
                    point = (
                        round(start[0] + i * (end[0] - start[0]) / 10),
                        round(start[1] + i * (end[1] - start[1]) / 10),
                    )
                    frame = latest
                    self.gate.post(ticket, frame, c, Stroke(Kind.MOVE, point))
            self.gate.post(ticket, frame, c, Stroke(Kind.UP, point))

    async def _number(self, ticket: Ticket, frame: Frame, c: Control, value: float):
        """One narrow route on hosts that verify visible number-box states."""
        initial = numeric.entry(c, value)

        def others(image):
            # A wheel field can keep a blinking cursor until focus
            # changes. Keep its identity, selection, draft and value.
            return tuple(
                replace(item, number=replace(item.number, caret_visible=False))
                if item.number
                else item
                for item in image.controls
                if item.anchor != c.anchor
            )

        baseline = others(frame)
        if any(
            item.number and (item.number.selected or item.number.draft is not None)
            for item in baseline
        ):
            raise Refused("Finish editing the other number")
        ready = getattr(self.desktop, "number_ready", None)
        if ready and not ready(frame, c):
            # Focus can return before the widget has painted its active
            # state. Wait for that transition without sending any input.
            def available(seen):
                self._check(ticket)
                latest = confirm_target(frame, seen, c)
                if (
                    not latest
                    or others(seen) != baseline
                    or numeric.entry(latest, value) != initial
                ):
                    raise Refused("The number changed before it became active")
                return ready(seen, latest)

            activated = await self.obs.until(available, frame.ns, timeout=0.45)
            if not activated:
                raise Refused("Wait for the active number before giving another instruction")
            frame = activated
            c = same(frame, c)
        point = initial.point
        if self.desktop.pointer() != point:
            self.gate.post(ticket, frame, c, Stroke(Kind.MOVE, point))
            settled = self.gate.last_post_ns + 80 * MS
        else:
            settled = frame.ns
        # Hover can change the border. It must leave identity, digits, and
        # all values intact before the first button press.
        live = await self.obs.fresh(after_ns=settled, max_age_ms=80, timeout=0.5)
        self._check(ticket)
        field = confirm_target(frame, live, c)
        if not field or others(live) != baseline or numeric.entry(field, value) != initial:
            raise Refused("The number changed under the pointer")
        if initial.kind == Kind.SCROLL:
            try:
                self.gate.post(ticket, live, field, initial)
            except CaretRepaint:
                # No delivery was attempted. Require the opposite blink phase
                # and identical meaning, then run the full preflight once.
                self._check(ticket)
                newer = await self.obs.fresh(after_ns=self.clock.now(), max_age_ms=80, timeout=0.35)
                current = confirm_target(live, newer, field)
                if (
                    not current
                    or not current.number
                    or others(newer) != baseline
                    or current.number.caret_visible == field.number.caret_visible
                    or numeric.entry(current, value) != initial
                ):
                    raise Refused("The field changed before input") from None
                self.trace.add("caret_refresh", ticket.epoch, frame=newer.seq)
                self.gate.post(ticket, newer, current, initial)
                return newer
            return live

        async def advance(before, predicate):
            def matches(seen):
                current = same(seen, c)
                return (
                    current
                    and current.number
                    and seen.focused
                    and seen.surface == frame.surface
                    and seen.state == frame.state
                    and current.value == c.value
                    and others(seen) == baseline
                    and seen.digest != before.digest
                    and predicate(current.number)
                )

            update = await self._changed(ticket, before, matches)
            return update, same(update, c)

        with self._pressed(ticket, live, field, point):
            self.gate.post(ticket, live, field, Stroke(Kind.UP, point))
        try:
            live, field = await advance(
                live, lambda b: b.caret_visible and not b.selected and b.draft is None
            )
            self.gate.post(ticket, live, field, Stroke(Kind.KEY, keys=("ctrl", "a")))
            live, field = await advance(live, lambda b: b.selected and b.draft is None)
            self.gate.post(ticket, live, field, Stroke(Kind.TEXT, text=str(int(value))))
            live, field = await advance(live, lambda b: b.caret_visible and b.draft == value)
            self.gate.post(ticket, live, field, Stroke(Kind.KEY, keys=("return",)))
            return live
        except Refused as err:
            raise Uncertain(
                "Check the active number. Changing focus can apply a pending digit."
            ) from err

    async def _set(
        self,
        ticket: Ticket,
        frame: Frame,
        c: Control,
        value: float,
        *,
        original: Control | None = None,
        native_step: float | None = None,
    ) -> Frame:
        if c.value is None or c.low is None or c.high is None or not c.low <= value <= c.high:
            raise Refused("That value is outside the visible range")
        if value == c.value:
            return frame
        if native_step is not None and (
            original
            or not c.linked
            or not c.stepper
            or not c.display_unit
            or not c.low <= native_step <= c.high
            or abs(native_step - value) > 0.01 * c.display_unit
        ):
            raise Refused("No precise input for this step")
        native = original.native_value if original else native_step
        group = False
        if original and (c.linked or original.linked):
            if not (c.linked and original.linked):
                raise Refused("The linked control changed")
            native = c.linked.restore(c.name, original.linked)
            group = native is None
        self.expected = value
        if self.route == Route.PIXEL and self.clock.now() - frame.oldest_ns > 60 * MS:
            # Reserve time for the complete gesture before a press. Do
            # not widen the deadline when the host is under load.
            recent = await self.obs.fresh(after_ns=self.clock.now(), max_age_ms=60, timeout=0.35)
            self._check(ticket)
            actual = confirm_target(frame, recent, c)
            if not actual or actual.rail != c.rail or actual.value is None:
                raise Refused("Slider geometry changed")
            c, frame = actual, recent
        if c.stepper and self.route != Route.AX:
            raise Refused("This number field has no verified pointer route")
        if c.number and self.route != Route.PIXEL:
            raise Refused("Select the verified visual input route")
        if (
            not c.number
            and self.route != Route.AX
            and not c.rail
            and hasattr(self.desktop, "calibrate")
        ):
            c = self.desktop.calibrate(frame, c)
            frame = replace(
                frame,
                controls=tuple(
                    c if candidate.anchor == c.anchor else candidate for candidate in frame.controls
                ),
            )
        if self.route == Route.AX:
            if group:
                stroke = Stroke(Kind.RESTORE_GROUP, value=value, original=original)
            else:
                stroke = Stroke(Kind.SET, value=native if native is not None else value)
            if getattr(self.desktop, "numbers_only", False):
                # Rechecking the live selection goes over D-Bus. Leave the
                # event loop free to process a stop while it is in progress.
                loop = asyncio.get_running_loop()
                try:
                    await loop.run_in_executor(
                        self.obs.worker, self.gate.post, ticket, frame, c, stroke
                    )
                except ExpiredObservation:
                    # Only this exception guarantees the host was never asked
                    # to post. Refresh once on a completely unchanged editor.
                    self._check(ticket)
                    live = await self.obs.fresh(after_ns=self.clock.now(), timeout=0.4)
                    confirm_target(frame, live, c)
                    if frame.controls != live.controls or frame.digest != live.digest:
                        raise Refused("The inspector changed during validation") from None
                    self.trace.add("preflight_refresh", ticket.epoch, frame=live.seq)
                    frame = live
                    await loop.run_in_executor(
                        self.obs.worker, self.gate.post, ticket, frame, c, stroke
                    )
            else:
                frame = await self._before_input(ticket, frame, slider=c.role == Role.SLIDER)
                self.gate.post(ticket, frame, c, stroke)
        elif c.number:
            frame = await self._number(ticket, frame, c, value)
        elif self.route == Route.PIXEL:
            start, end = c.point_for(c.value), c.point_for(value)
            self.gate.post(ticket, frame, c, Stroke(Kind.MOVE, start))
            with self._pressed(ticket, frame, c, start):
                await self.clock.sleep(0.012)
                self.gate.post(ticket, frame, c, Stroke(Kind.MOVE, end))
                await self.clock.sleep(0.012)
                self.gate.post(ticket, frame, c, Stroke(Kind.UP, end))
        else:
            start, end = c.point_for(c.value), c.point_for(value)
            await self._pointer(
                ticket,
                frame,
                c,
                Proposal(
                    op=Op.DRAG,
                    target=c.name,
                    point=frame.surface.local(start),
                    end=frame.surface.local(end),
                ),
                f"Drag the {c.name} slider from {c.value:g} to {value:g} with the left button.",
                start,
            )

        def verified(f: Frame):
            if f.slider_state != frame.slider_state:
                raise Refused("Document changed during the edit")
            observed = same(f, c)
            if not (
                observed
                and observed.value == value
                and (
                    not observed.number
                    or (observed.number.draft is None and not observed.number.selected)
                )
                and frame.digest != f.digest
                and f.surface == frame.surface
                and f.focused
            ):
                return False
            if c.linked:
                if not group and (
                    not observed.linked
                    or not c.linked.agrees(
                        c.name, native if native is not None else value, observed.linked
                    )
                ):
                    return False
                if original and observed.linked != original.linked:
                    return False
            if c.stepper:
                # The rest of a dense editor can animate independently.
                # Require a new render of the number as well as the AX value.
                b = frame.surface.bounds
                r = c.rect.offset(-b.x, -b.y)
                box = (r.x, r.y, r.x + r.w, r.y + r.h)
                return frame.image.crop(box).tobytes() != f.image.crop(box).tobytes()
            return True

        try:
            stationary = (
                self.route == Route.AX
                and not self.continuous
                and not group
                and not c.linked
                and not c.stepper
                and not c.number
            )
            return await self._changed(ticket, frame, verified, readback=c if stationary else None)
        except _NotEntered as missed:
            # Only one absolute set. The first serial is permanently spent
            # and the host proved it never called the OS. No motion, no
            # stale image, no changed control, no new ticket. A second miss
            # fails closed. A posted or uncertain call never reaches here.
            fresh = missed.observation
            if (
                self.route != Route.AX
                or self.continuous
                or native is not None
                or group
                or not c.ref
                or c.linked
                or c.stepper
                or c.number
                or not frame.digest
                or fresh.digest != frame.digest
                or not 0 <= self.clock.now() - fresh.oldest_ns <= 88 * MS
            ):
                raise
            self._unchanged(frame, fresh)
            self._check(ticket)
            frame = fresh
            self.trace.add("slider_recheck", ticket.epoch, frame=fresh.seq)
            self.gate.post(ticket, fresh, c, Stroke(Kind.SET, value=value))
            return await self._changed(ticket, fresh, verified)

    async def _finish_hold(self, ticket: Ticket) -> Outcome:
        """A word can finish after movement permission has expired.

        Keep the gesture's samples available for the final veto. This
        function cannot issue an OS event, renew or return to the step loop.
        """
        self.continuous = False
        since = self.gate.held_since_ns
        if since is not None:
            retention = (8000 if self.gate.typing_cue else 2500) * MS
            until = min(ticket.expires_ns, since + retention)
            self.trace.add("hold_samples", ticket.epoch)
            while self.gate.suspended and self.gate.current(ticket) and self.clock.now() < until:
                await self.clock.sleep(0.015)
        self.gate.brake_at("hold_expired", expected_hold=ticket.epoch)
        return Outcome("paused", "Still paused. Resume with a new command.")

    async def adjust(
        self, ticket: Ticket, frame: Frame, c: Control, p: Proposal, *, gap_allowed=False
    ) -> Outcome:
        if c.low is None or c.high is None or c.value is None or c.step <= 0:
            raise Refused("I need a slider with a known step and range")
        if abs(p.amount) > 20 or abs(p.amount / c.step - round(p.amount / c.step)) > 1e-6:
            raise Refused("Use a smaller change that fits the slider steps")
        if p.continuous and abs(p.amount) > max(c.step, 1):
            raise Refused("Slow gestures move one step at a time")
        change = Change(
            frame.surface,
            c,
            c.value,
            c.value,
            ticket.epoch,
            state=frame.slider_state,
            origin_ns=self.clock.now(),
            after_precision=c.precision,
        )
        if c.stepper:
            change.samples[c.value] = c
        self.moving = change
        self.continuous = p.continuous
        sensor = None
        if p.continuous and not self.obs.serial and hasattr(self.desktop, "sample_motion"):

            def sampling():
                return self.moving is change and self.gate.current(ticket)

            def sample(ns, value):
                change.rendered.append((ns, value))

            sensor = asyncio.create_task(
                asyncio.to_thread(self.desktop.sample_motion, frame, c, sampling, sample)
            )
        self.expected = c.value
        self.remember(c)
        self.desktop.overlay.clear()
        started = self.clock.now()
        self.max_deadline = started + 6 * SECOND
        self.deadline = started + 3 * SECOND
        steps = 0
        ticks = 0
        try:
            while ticks < (self.step_limit if p.continuous else 1):
                if self.gate.suspended and not p.continuous:
                    raise Refused("Held")
                self._check(ticket)
                if p.continuous and self.clock.now() >= self.deadline:
                    break
                if self.gate.suspended:
                    # Silence or an ambiguous utterance never restarts motion.
                    await self.clock.sleep(0.015)
                    continue
                frame = (
                    await self.obs.fresh()
                    if self.clock.now() - frame.oldest_ns > 140 * MS
                    else frame
                )
                current = same(frame, c)
                if (
                    not change.belongs(frame)
                    or not current
                    or current.value != change.after
                    or current.precision != change.after_precision
                ):
                    raise Refused("Someone else changed this control")
                target = numeric.increment(change.after, p.amount)
                if not numeric.readable(c, target):
                    if steps:
                        break
                    raise Refused("That would exceed the slider's range")
                stride = 1
                native_step = None
                if current.linked and c.linked:
                    try:
                        native_step = current.linked.check_step(c.name, target, c.linked)
                    except UnavailableStep as refused:
                        # No post was attempted. Never infer a larger amount
                        # from a timeout, stale state or failed verification.
                        alternate = target + p.amount
                        if not (
                            current.stepper
                            and abs(p.amount) == c.step == 1
                            and c.low <= alternate <= c.high
                        ):
                            raise
                        try:
                            native_step = current.linked.check_step(c.name, alternate, c.linked)
                        except Refused:
                            raise refused from None
                        if not (gap_allowed and p.continuous):
                            verb = "raise" if p.amount > 0 else "lower"
                            raise Refused(
                                f"I can't set {target:g} reliably. Try “{verb} {c.name.lower()} by two” for {alternate:g}."
                            ) from None
                        if ticks + 2 > self.step_limit:
                            break
                        # Wait one extra interval *before* moving. This also
                        # gives a stop priority while the next level is pending.
                        self.trace.add("gap_wait", ticket.epoch)
                        await self._inspection_interval(ticket)
                        self._check(ticket)
                        if self.gate.suspended:
                            continue
                        if self.clock.now() >= self.deadline:
                            break
                        fresh = await self.obs.fresh(after_ns=self.clock.now())
                        self._check(ticket)
                        confirm_target(frame, fresh, current)
                        if fresh.controls != frame.controls or fresh.digest != frame.digest:
                            raise Refused("The inspector changed while waiting") from None
                        frame, target, stride = fresh, alternate, 2
                sub = _step(ticket, self.deadline) if p.continuous else ticket
                try:
                    change.pending_native = native_step
                    if native_step is not None and native_step != target:
                        self.trace.add("quantized_step", ticket.epoch, frame=frame.seq)
                    frame = await self._set(sub, frame, current, target, native_step=native_step)
                except SpeechHold:
                    continue
                observed = same(frame, c)
                if not observed:
                    raise Uncertain("The result could not be verified.")
                if c.stepper:
                    change.samples[target] = observed
                change.after_precision = observed.precision
                change.after = target
                if not steps:
                    self.history.append(change)
                    self._referent = change
                steps += 1
                ticks += stride
                self.trace.add("step", ticket.epoch, step=steps, frame=frame.seq, ticks=stride)
                if not p.continuous:
                    break
                await self._inspection_interval(ticket)
                frame = await self.obs.fresh()
            if self.gate.suspended:
                return await self._finish_hold(ticket)
            if not steps:
                raise Refused("No verified step fit the gesture limit.")
            return Outcome(
                "verified", f"{c.name} {change.before:g} → {change.after:g}", frame.seq, steps
            )
        except Uncertain:
            # A potentially committed final step still requires a full pause.
            raise
        except Refused as err:
            if not steps or not self.gate.current(ticket):
                raise
            if p.continuous and self.gate.suspended:
                return await self._finish_hold(ticket)
            return Outcome(
                "held",
                f"Last verified {c.name} {change.before:g} → {change.after:g}. {err}",
                frame.seq,
                steps,
            )
        finally:
            if self.moving is change:
                self.moving = None
                self.continuous = False
            if sensor:
                await sensor
            if self.gate.current(ticket):
                change.rendered.clear()

    async def restore(self, ticket: Ticket, frame: Frame, c: Control) -> Outcome:
        change = next(
            (
                item
                for item in reversed(self.history)
                if not item.restored and item.belongs(frame) and item.control.anchor == c.anchor
            ),
            None,
        )
        if not change or c.value != change.after or c.precision != change.after_precision:
            raise Refused("That property changed outside my edit. I left it alone.")
        if self.route != Route.AX and abs(change.before - change.after) > 20:
            raise Refused("Please restore this one manually")
        self.desktop.overlay.clear()
        seen = await self._set(ticket, frame, c, change.before, original=change.control)
        change.restored = True
        self.clear_referent()
        self.remember(c)
        return Outcome("verified", f"{c.name} back to {change.before:g}", seen.seq, 1)

    async def settle(self, change: Change, cue_ns: int, brake_ns: int) -> Brake:
        """Only sample. No correction, no new input, no assumption of exact speech onset."""
        timeline = self.obs.timeline
        at_cue = timeline.value_at(cue_ns, change.surface, change.key, state=change.state)
        at_brake = timeline.value_at(brake_ns, change.surface, change.key, state=change.state)

        def extract(f: Frame):
            return same(f, change.control) if change.belongs(f) else None

        # Give an already-posted event a bounded window to paint. Two independent
        # frames must agree. The most recent post may never have taken effect.
        settled = None
        try:
            frame = await self.obs.fresh(after_ns=brake_ns)
            first = extract(frame)
            if (
                first
                and first.value != self.expected
                and self.gate.last_post_ns > brake_ns - 250 * MS
            ):
                await self.clock.sleep(0.10)
            second = extract(await self.obs.fresh(after_ns=frame.ns))
            if first and second and first.value != second.value:
                first = second
                second = extract(await self.obs.fresh(after_ns=self.clock.now()))
            if (
                first
                and second
                and first.value == second.value
                and first.precision == second.precision
                and (second.value != change.after or second.precision == change.after_precision)
                and second.value in (change.after, self.expected)
                and (
                    not change.control.linked
                    or second.value == change.after
                    or (
                        second.linked
                        and second.value is not None
                        and change.samples[change.after].linked.agrees(
                            second.name,
                            second.value
                            if change.pending_native is None
                            else change.pending_native,
                            second.linked,
                        )
                    )
                )
            ):
                settled = second.value
                if settled is not None and settled != change.after:
                    if not any(item is change for item in self.history):
                        self.history.append(change)
                        if self.gate.epoch == change.epoch + 1:
                            self._referent = change
                    change.after = settled
                    change.after_precision = second.precision
                    if second.stepper:
                        change.samples[settled] = second
        except Refused:
            pass
        rendered = change.readings(getattr(self.desktop, "motion_token", None))
        change.rendered.clear()

        def rendered_at(ns):
            for t, value in reversed(rendered):
                if t <= ns:
                    if ns - t <= 35 * MS:
                        return value, t, 0
                    break
            return None

        optical = rendered_at(cue_ns)
        at_cue = optical or at_cue
        at_brake = rendered_at(brake_ns) or at_brake
        # Only two observations on opposite sides of the cue can establish
        # agreement. Keep the first later value if the transition is ambiguous.
        if optical:
            after = next(((v, t) for t, v in rendered if cue_ns < t <= cue_ns + 35 * MS), None)
        else:
            after = next(
                (
                    (s.values[change.key], s.ns)
                    for s in timeline.samples
                    if cue_ns < s.ns <= cue_ns + 180 * MS
                    and s.surface == change.surface
                    and s.slider_state == change.state
                    and change.key in s.values
                ),
                None,
            )
        return Brake(
            change.control.name,
            at_cue[0] if at_cue else None,
            at_brake[0] if at_brake else None,
            settled,
            (cue_ns - at_cue[1]) / MS if at_cue else None,
            (brake_ns - cue_ns) / MS,
            bool(at_cue and self.gate.last_post_ns > at_cue[1]),
            sample_source=("patch" if change.control.stepper else "thumb") if optical else "frame",
            after_cue=after[0] if after else None,
            next_age_ms=(after[1] - cue_ns) / MS if after else None,
        )

    async def _insert(self, ticket: Ticket, frame: Frame, c: Control, text: str) -> Outcome:
        progress = Insertion(ticket.epoch, len(text))
        stage = "target"
        try:
            source = c.content
            start = c.caret
            self.desktop.overlay.clear()
            current = frame
            # The next post depends on independently read text and caret.
            # A selection, an autocorrection, or a second writer ends the edit.
            for index, ch in enumerate(text):
                stage = "target"
                self._check(ticket)
                editable = same(current, c)
                if (
                    not current.focused
                    or not editable
                    or not editable.focused
                    or editable.selection is not None
                    or editable.content != source[:start] + text[:index] + source[start:]
                    or editable.caret != start + index
                ):
                    raise Refused("The selection changed")
                expected = source[:start] + text[: index + 1] + source[start:]
                end = start + index + 1

                def exact(f: Frame, expected=expected, end=end):
                    actual = same(f, c)
                    return bool(
                        f.focused
                        and actual
                        and actual.content == expected
                        and actual.caret == end
                        and actual.focused
                        and actual.selection is None
                    )

                # Never repeat a posted or ambiguous event. Only the
                # matched native pre-call expiry may start a fresh
                # check once, under the original task and approval deadline.
                for attempt in range(2):
                    stage = "preflight"
                    if not attempt:
                        current = await self._before_input(
                            ticket, current, prefix=progress if editable.ref else None
                        )
                    elif (
                        self.obs.timeline.latest is not current
                        or not 0 <= self.clock.now() - current.oldest_ns <= 88 * MS
                    ):
                        raise Refused("The document is no longer current.")
                    self.insertion = progress
                    stage = "submit"
                    scene = self.obs.timeline.scene
                    self.gate.post(ticket, current, editable, Stroke(Kind.TEXT, text=ch))
                    try:
                        stage = "verify"
                        current = await self._changed(ticket, current, exact, readback=editable)
                        break
                    except _NotEntered as missed:
                        stage = "expiry"
                        if attempt:
                            raise
                        self._unchanged(current, missed.observation)
                        # A declined character has no effect to account for.
                        # Reject even a transient change and require the first
                        # image to be fit for a fresh preflight on its own.
                        observed = missed.observation
                        if (
                            not current.digest
                            or observed.digest != current.digest
                            or self.obs.timeline.scene != scene
                        ):
                            raise
                        current = observed
                        self.trace.add("text_recheck", ticket.epoch, frame=current.seq)
                progress = replace(progress, verified=index + 1, frame=current.seq)
                self.insertion = progress
            return Outcome("verified", "Inserted the exact text", current.seq, len(text))
        except Refused as err:
            # Only a fixed stage name, never the exception, text or selection.
            self.trace.add("text_held", ticket.epoch, stage=stage)
            # A late refusal cannot erase an already verified prefix. A
            # concurrent stop owns its own report and must win the race.
            if isinstance(err, Uncertain):
                raise InterruptedText(progress) from err
            if ticket.epoch != self.gate.epoch and self.insertion is progress:
                # The input thread has already closed the gate. This task
                # can wake before the UI handles the stop receipt. Do not
                # report a refusal, override that stop or count a late post.
                return progress.report("stopped", "More text may have arrived.")
            if progress.verified and ticket.epoch == self.gate.epoch:
                raise InterruptedText(progress) from err
            raise
        finally:
            if self.insertion is progress:
                self.insertion = None

    async def execute(
        self,
        ticket: Ticket,
        frame: Frame,
        c: Control | None,
        p: Proposal,
        *,
        reviewed: bool = False,
        gap_allowed: bool = False,
        require_effect: bool = False,
    ) -> Outcome:
        self._check(ticket)
        if p.op == Op.ADJUST and c:
            return await self.adjust(ticket, frame, c, p, gap_allowed=gap_allowed)
        if p.op == Op.RESTORE and c:
            return await self.restore(ticket, frame, c)
        if p.op == Op.INSERT and c:
            if not p.text or len(p.text) > 512:
                raise Refused("Insert up to 512 characters at a time")
            if c.selection is not None or c.content is None or c.caret is None:
                raise Refused("Use a verified text area with no selection")
            if any(not 32 <= ord(ch) <= 126 for ch in p.text) and not getattr(
                self.desktop, "unicode", False
            ):
                raise Refused("This host needs printable US keyboard text")
            return await self._insert(ticket, frame, c, p.text)
        expected_effect = self.expectation(frame, p, c) if self.expectation else None
        if require_effect and expected_effect is None:
            raise Refused("This step has no independent check")
        prior_post = self.gate.last_post_ns
        if expected_effect and expected_effect(frame):
            return Outcome("verified", "The requested state is already visible", frame.seq)
        if p.op == Op.CHORD:
            saving = p.keys in (("ctrl", "s"), ("cmd", "s"))
            if saving and frame.modified is False:
                return Outcome("verified", "No pending edits", frame.seq)
            frame = await self._before_input(ticket, frame)
            stroke = Stroke(Kind.KEY, keys=p.keys, reviewed=reviewed)
            if p.keys in (("ctrl", "end"), ("cmd", "down")) and c and c.content is not None:

                def at_end(f: Frame):
                    text = same(f, c)
                    return bool(
                        f.focused
                        and text
                        and text.focused
                        and text.selection is None
                        and c.content == text.content
                        and text.caret == len(text.content)
                    )

                if frame.mode == "mac" and at_end(frame):
                    return Outcome("verified", "Caret at the end", frame.seq)
                self.gate.post(ticket, frame, c, stroke)
                try:
                    end = await self._changed(ticket, frame, at_end)
                except _NotEntered as missed:
                    # Only an explicit locked refusal of the native absolute
                    # selection write can enter here. No other chord qualifies.
                    if not (
                        frame.mode == "mac"
                        and getattr(self.desktop, "native", False)
                        and stroke == Stroke(Kind.KEY, keys=("cmd", "down"))
                        and c.role == Role.TEXT
                        and c.ref
                        and c.enabled
                        and c.focused
                        and c.caret is not None
                        and c.selection is None
                    ):
                        raise
                    self._unchanged(frame, missed.observation)
                    frame = await self._before_input(ticket, missed.observation)
                    self.trace.add("caret_recheck", ticket.epoch, frame=frame.seq)
                    self.gate.post(ticket, frame, c, stroke)
                    end = await self._changed(ticket, frame, at_end)
                return Outcome("verified", "Caret at the end", end.seq, 1)
            self.gate.post(ticket, frame, c, stroke)
            if saving and frame.modified is True:
                clean = await self._changed(ticket, frame, lambda f: f.modified is False)
                return Outcome("verified", "The editor reports saved", clean.seq, 1)
        elif p.op == Op.SCROLL:
            point = (
                frame.surface.to_screen(p.point)
                if p.point
                else (c.rect.center if c else frame.surface.bounds.center)
            )
            self.gate.post(ticket, frame, c, Stroke(Kind.MOVE, point))
            self.gate.post(ticket, frame, c, Stroke(Kind.SCROLL, point, p.amount))
        elif p.op in (Op.CLICK, Op.POINT, Op.DRAG) and c:
            point = frame.surface.to_screen(p.point) if p.point else c.rect.center
            if self.route == Route.AX and p.op == Op.CLICK and c.role in (Role.BUTTON, Role.MENU):
                self.gate.post(ticket, frame, c, Stroke(Kind.PRESS, reviewed=reviewed))
            elif reviewed:
                if p.op != Op.CLICK or self.route != Route.PIXEL or not c.rect.contains(point):
                    raise Refused("No verified control for this review")
                self.gate.post(ticket, frame, c, Stroke(Kind.TAP, point, reviewed=True))
            else:
                goal = f"{p.op.value} {c.name}"
                if p.op == Op.DRAG and p.point and p.end:
                    goal = f"Drag inside {c.name} from {p.point} to {p.end} with the left button."
                elif p.op == Op.POINT:
                    goal = f"Hover over {c.name} without clicking."
                await self._pointer(ticket, frame, c, p, goal, point)
            if (
                p.op == Op.POINT
                and not expected_effect
                and (
                    self.desktop.pointer() == point
                    if p.point
                    else c.rect.contains(self.desktop.pointer())
                )
            ):
                return Outcome("verified", "Pointer is on the target", frame.seq, 1)
        else:
            raise Refused("No supported route to that target")
        if self.gate.last_post_ns == prior_post:
            raise Refused("No input was issued. The requested change is unverified.")
        if expected_effect:
            seen = await self._changed(
                ticket,
                frame,
                lambda f: f.surface == frame.surface and f.focused and expected_effect(f),
            )
            return Outcome("verified", "Verified the visible result", seen.seq, 1)
        seen = await self._changed(ticket, frame, lambda f: f.digest != frame.digest)
        return Outcome("observed", "The window changed. Check the result.", seen.seq, 1)
