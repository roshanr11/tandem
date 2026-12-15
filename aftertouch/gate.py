"""Final local input boundary shared by all control paths."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Protocol

from .timing import MS, Clock, Trace
from .types import Control, Frame, Point, Refused, Surface, Uncertain


class ExpiredObservation(Refused):
    """A preflight exceeded its budget before host.post was entered."""


class CaretRepaint(ExpiredObservation):
    """Only one caret column changed at the host's preflight. No input was sent."""


class SpeechHold(Refused):
    """No post took place. The gesture is waiting for an explicit continuation."""


class Block(StrEnum):
    """Stable diagnostics. Never serialize a host's exception text."""

    EXPIRED = "deadline"
    SCOPE = "scope"
    FOCUS = "focus"
    OCCLUDED = "occluded"
    PIXELS = "pixels"
    POINTER = "pointer"
    BUSY = "other_input"
    MODIFIERS = "modifiers"
    REVISION = "revision"
    HELD = "speech"
    STALE = "frame_age"
    UNCERTAIN = "uncertain"
    OTHER = "refused"


class Blocked(Refused):
    def __init__(self, code: Block, reason: str):
        super().__init__(reason)
        self.code = code


class Kind(StrEnum):
    FOCUS = "focus"
    MOVE = "move"
    DOWN = "down"
    UP = "up"
    SCROLL = "scroll"
    KEY = "key"  # one indivisible chord, including releases
    TEXT = "text"  # one character
    SET = "set"
    RESTORE_GROUP = "restore_group"  # one opt-in native restore from a local checkpoint
    PRESS = "press"
    TAP = "tap"  # one immediate down + up for reviewed, inert controls


@dataclass(frozen=True, slots=True)
class Stroke:
    kind: Kind
    point: Point | None = None
    value: float = 0
    keys: tuple[str, ...] = ()
    text: str = ""
    button: int = 1
    reviewed: bool = False
    original: Control | None = None


@dataclass(frozen=True, slots=True)
class Ticket:
    epoch: int
    revision: int
    surface: Surface
    expires_ns: int
    fence: int


class Host(Protocol):
    """Trusted host. Only post() and release() may inject input."""

    @property
    def fence(self) -> int: ...
    def check(self, frame: Frame, control: Control | None, stroke: Stroke) -> None: ...
    def post(
        self, frame: Frame, control: Control | None, stroke: Stroke, ticket: Ticket
    ) -> None: ...
    def release(self, button: int) -> None: ...


class Gate:
    """A cancellation and a single OS post have an unambiguous order.

    check() may inspect the window but cannot post. An emergency invalidation can
    race *through* that work. post() runs the tiny, final native check and post.
    Never await feedback, a timer or the next row while holding this lock.
    """

    def __init__(self, host: Host, clock: Clock, trace: Trace):
        self.host = host
        self.clock = clock
        self.trace = trace
        self._lock = threading.Lock()
        self.epoch = 0
        self.revision = 0
        self.enabled = False
        self.paused = True
        self.held: set[int] = set()
        self.cleanup_failed = False
        self.active: Surface | None = None
        self.last_post_ns = 0
        self.speech_after_ns = 0
        self.typing_cue: tuple[int, int] | None = None
        self.held_since_ns: int | None = None
        self.suspended = False

    def hold(self, epoch: int, onset_ns: int, *, typing: bool = False) -> bool:
        with self._lock:
            if (
                self.epoch != epoch
                or self.paused
                or not self.enabled
                or self.held
                or self.suspended
                or self.cleanup_failed
            ):
                return False
            self.suspended = True
            self.held_since_ns = self.clock.now()
            if typing:
                self.typing_cue = epoch, onset_ns
            self.trace.add(
                "typing_hold" if typing else "speech_hold",
                epoch,
                onset_to_hold_ms=(self.clock.now() - onset_ns) / MS,
            )
            return True

    def continue_gesture(self, epoch: int) -> bool:
        with self._lock:
            if self.epoch != epoch or self.paused or not self.enabled:
                return False
            self.suspended = False
            self.typing_cue = None
            self.held_since_ns = None
            return True

    def configure(
        self,
        surface: Surface | None,
        enabled: bool,
        paused: bool,
        *,
        previous: Ticket | None = None,
        expected_epoch: int | None = None,
    ) -> int:
        with self._lock:
            if expected_epoch is not None and self.epoch != expected_epoch:
                raise Refused("Control changed during this request")
            if previous and (self.suspended or not self.current(previous)):
                raise Refused("Window switch interrupted")
            self._invalidate("scope")
            self.speech_after_ns = self.clock.now()
            self.active = surface
            self.enabled = enabled and surface is not None
            self.paused = paused or surface is None
            return self.epoch

    def retarget(self, previous: Ticket, surface: Surface, enabled: bool) -> Ticket:
        """Carry one existing focus request across a local scope transition.

        Do not begin a second command. Keep the old deadline, revision and
        native fence. A brake after configure makes the returned ticket stale,
        even if the host is still enabled and the cancellation did not pause.
        """
        epoch = self.configure(surface, enabled, False, previous=previous)
        return replace(
            previous,
            surface=surface,
            epoch=epoch,
            expires_ns=min(previous.expires_ns, self.clock.now() + 2000 * MS),
        )

    def relinquish(self) -> int:
        """Drop edit authority without clearing a concurrent stop or takeover."""
        with self._lock:
            self.enabled = False
            self._invalidate("handoff")
            self.speech_after_ns = self.clock.now()
            return self.epoch

    def _release(self):
        for button in tuple(self.held):
            try:
                self.host.release(button)
            except Exception:
                self.cleanup_failed = True
                self.trace.add("cleanup_failed", self.epoch)
            else:
                self.held.remove(button)
                self.trace.add("cleanup", self.epoch, may_commit=True)

    def _invalidate(self, reason: str):
        self.epoch += 1
        self.suspended = False
        self.typing_cue = None
        self.held_since_ns = None
        self.trace.add("invalidate", self.epoch, reason=reason)
        self._release()

    def brake(self, reason: str, *, pause: bool = True, received_ns: int | None = None) -> int:
        return self.brake_at(reason, pause=pause, received_ns=received_ns)[0]

    def brake_at(
        self,
        reason: str,
        *,
        pause: bool = True,
        received_ns: int | None = None,
        expected_hold: int | None = None,
    ) -> tuple[int, int]:
        received = self.clock.now() if received_ns is None else received_ns
        with self._lock:
            if expected_hold is not None and (expected_hold != self.epoch or not self.suspended):
                raise Refused("This hold has ended")
            self.epoch += 1
            self.paused |= pause
            self.suspended = False
            self.typing_cue = None
            self.held_since_ns = None
            blocked = self.clock.now()
            # A correction can still narrow its own unfinished clause.
            if reason != "correction":
                self.speech_after_ns = blocked
            self.trace.add(
                "brake",
                self.epoch,
                reason=reason,
                received_ns=received,
                blocked_ns=blocked,
                latency_ms=(blocked - received) / MS,
            )
            self._release()
            self.trace.add("ack", self.epoch, clean=not self.held)
            return self.epoch, blocked

    def begin(self, surface: Surface, ttl_ms: int, *, expected_epoch: int | None = None) -> Ticket:
        with self._lock:
            if (
                self.paused
                or (expected_epoch is not None and expected_epoch != self.epoch)
                or self.cleanup_failed
                or self.trace.unavailable.is_set()
                or surface != self.active
            ):
                raise Refused("Resume or select the window again")
            self._invalidate("revision")
            if self.held:
                raise Refused("A held input needs attention")
            self.revision += 1
            return Ticket(
                self.epoch, self.revision, surface, self.clock.now() + ttl_ms * MS, self.host.fence
            )

    def current(self, ticket: Ticket) -> bool:
        return (
            ticket.epoch == self.epoch
            and ticket.revision == self.revision
            and ticket.fence == self.host.fence
            and not self.paused
            and not self.cleanup_failed
            and not self.trace.unavailable.is_set()
            and ticket.surface == self.active
            and self.clock.now() < ticket.expires_ns
        )

    def note(self, ticket: Ticket, frame: Frame, index: int, matched: bool):
        """Commit only an in-memory label. No OS calls or recognizer work here."""
        with self._lock:
            if (
                self.enabled
                or self.suspended
                or not self.current(ticket)
                or frame.surface != ticket.surface
                or not frame.focused
                or not 0 <= self.clock.now() - frame.oldest_ns <= 300 * MS
            ):
                raise Refused("Observation stopped or expired")
            self.trace.add("label", ticket.epoch, index=index, frame=frame.seq, matched=matched)

    def post(
        self,
        ticket: Ticket,
        frame: Frame,
        control: Control | None,
        stroke: Stroke,
        *,
        age_ms: int = 200,
    ):
        start = self.clock.now()
        try:
            self._post(ticket, frame, control, stroke, age_ms)
        except Refused as error:
            code = Block.OTHER
            if isinstance(error, Blocked) and type(error.code) is Block:
                code = error.code
            elif isinstance(error, ExpiredObservation):
                code = Block.STALE
            elif isinstance(error, SpeechHold):
                code = Block.HELD
            elif isinstance(error, Uncertain):
                code = Block.UNCERTAIN
            now = self.clock.now()
            self.trace.add(
                "blocked",
                ticket.epoch,
                op=stroke.kind.value,
                frame=frame.seq,
                reason=code.value,
                age_ms=(now - frame.oldest_ns) / MS,
                cost_ms=(now - start) / MS,
            )
            raise

    @contextmanager
    def _dispatch_lock(self, frame: Frame, control: Control | None, stroke: Stroke):
        """A host may reserve a stable target before the final, short commit.

        Stop invalidates under the gate lock, then releases held inputs. A
        reservation may already own the writer while stop owns the gate. Never
        wait for the gate in that order. Yield the writer to cleanup instead.
        """
        reserve = getattr(self.host, "reserve_input", None)
        if reserve is None:
            with self._lock:
                yield
            return
        with reserve(frame, control, stroke):
            if not self._lock.acquire(blocking=False):
                raise Blocked(Block.REVISION, "Another operation took priority")
            try:
                yield
            finally:
                self._lock.release()

    def _post(
        self, ticket: Ticket, frame: Frame, control: Control | None, stroke: Stroke, age_ms: int
    ):
        if not self.current(ticket):
            raise Blocked(Block.REVISION, "Cancelled")
        if frame.surface != ticket.surface or (control and control not in frame.controls):
            raise Refused("Window or control changed")
        if control and (not control.enabled or not frame.surface.bounds.encloses(control.rect)):
            raise Refused("Control unavailable")
        if stroke.point is not None and not frame.surface.bounds.contains(stroke.point):
            raise Refused("Outside the window")
        if stroke.button != 1:
            raise Refused("Only the primary button is authorized")
        started = self.clock.now()
        self.host.check(frame, control, stroke)
        if not self.current(ticket):
            raise Blocked(Block.REVISION, "Control changed before the final check")
        with self._dispatch_lock(frame, control, stroke):
            now = self.clock.now()
            if not self.current(ticket) or not self.enabled:
                raise Blocked(Block.REVISION, "Control is unavailable")
            # During a hold, never turn an aging observation into a refresh
            # and retry. The spoken revision still owns this gesture.
            if self.suspended:
                raise SpeechHold("Gesture held while listening")
            # A numeric inspector needs a final occlusion and pixel check
            # inside post(). Keep a small margin for that work. An expiry
            # here is still a known non-delivery. Never widen the deadline.
            margin = 12 * MS if control and control.stepper else 0
            if (
                not 0 <= now - frame.ns <= age_ms * MS
                or now - frame.oldest_ns + margin > age_ms * MS
            ):
                raise ExpiredObservation("Observation is too old")
            if self.held and stroke.kind not in (Kind.UP, Kind.MOVE):
                raise Refused("Another gesture owns the pointer")
            if stroke.kind == Kind.DOWN:
                self.held.add(stroke.button)
            elif stroke.kind == Kind.UP and stroke.button not in self.held:
                raise Refused("No held button")
            try:
                # The native host can spend time checking focus, pixels and
                # occlusion. Carry the observation deadline through that work.
                local = replace(
                    ticket, expires_ns=min(ticket.expires_ns, frame.oldest_ns + age_ms * MS)
                )
                self.host.post(frame, control, stroke, local)
            except ExpiredObservation as err:
                # A host cannot turn an uncertain post into a repeatable preflight.
                self.paused = True
                self._invalidate("uncertain_post")
                raise Uncertain("Input may have been delivered. Inspect the editor.") from err
            except Refused:
                if stroke.kind == Kind.DOWN:
                    self.held.discard(stroke.button)
                raise
            except Exception as err:
                self.paused = True
                self._invalidate("uncertain_post")
                raise Uncertain(
                    "Could not confirm delivery. Inspect the window before continuing."
                ) from err
            if stroke.kind == Kind.UP:
                self.held.remove(stroke.button)
            self.last_post_ns = self.clock.now()
            self.trace.add(
                "enqueue" if getattr(self.host, "native", False) else "dispatch",
                ticket.epoch,
                op=stroke.kind.value,
                frame=frame.seq,
                age_ms=(now - frame.oldest_ns) / MS,
                pixels_age_ms=(now - frame.ns) / MS,
                check_ms=(now - started) / MS,
                post_ms=(self.last_post_ns - now) / MS,
            )

    def release_owned(self, ticket: Ticket):
        with self._lock:
            if self.epoch == ticket.epoch:
                self._release()
