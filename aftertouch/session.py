"""One local session shared by native, CLI and embedded callers."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace

from . import cues as ink
from . import explore, guidance
from . import steering as s
from . import tour as window_tour
from .adapters.base import Cue, LivePlanner, ModelError, Planner, Request, bounded, model_issue
from .executor import (
    Brake,
    Change,
    Executor,
    Expectation,
    Insertion,
    InterruptedText,
    Outcome,
    confirm_target,
    same,
)
from .gate import Gate, Kind, Stroke, Ticket
from .history import recap
from .labels import Series
from .perception import READ_TIMEOUT_MS, Desktop, Observer
from .pointer import PointerModel, capture_size
from .pointing import Reference, bind
from .policy import (
    Consequence,
    Grant,
    Probe,
    Reviewer,
    Reviews,
    Verdict,
    assess,
    control_snapshot,
    movable_button,
    resolve,
)
from .timing import MS, SECOND, Clock, Pointer, RealClock, Timeline, Trace, WordCue, Words
from .types import (
    Control,
    Frame,
    Mark,
    Op,
    Phase,
    Proposal,
    Rect,
    Refused,
    Role,
    Route,
    Uncertain,
)


@dataclass(frozen=True)
class Settings:
    fps: int = 24
    idle_fps: float = 1
    pace: float = 0.24
    route: Route = Route.AX
    lease_seconds: float = 16
    planner_seconds: float = 10
    request_budget: int = 80
    session_seconds: int = 1800
    local_only: bool = True
    serial: bool = False
    early: bool = True
    reuse_drafts: bool = True
    autocorrect: bool = False

    def __post_init__(self):
        if not (
            1 <= self.fps <= 60
            and 0.1 <= self.idle_fps <= 5
            and 0.08 <= self.pace <= 0.7
            and 1 <= self.planner_seconds <= 120
            and self.planner_seconds <= self.lease_seconds <= 150
            and 1 <= self.request_budget <= 2000
            and 1 <= self.session_seconds <= 86400
        ):
            raise ValueError("Settings outside supported bounds")


@dataclass(frozen=True)
class Prepared:
    """One proposal for a stable clause. Never retains pixels or a dispatch ticket."""

    interval: str
    text: str
    scene: int
    epoch: int
    fence: int
    expires_ns: int
    proposal: Proposal


@dataclass(frozen=True)
class StopReceipt:
    reason: str
    epoch: int
    cue_ns: int
    brake_ns: int
    moving: Change | None
    veto_only: bool = False
    insertion: Insertion | None = None
    fence: int = 0


@dataclass(frozen=True)
class _SampleOffer:
    change: Change
    report: Brake
    epoch: int
    token: str
    fence: int
    expires_ns: int

    def current(self, epoch: int, fence: int, now: int) -> bool:
        return self.epoch == epoch and self.fence == fence and now < self.expires_ns

    def matches(self, frame: Frame) -> bool:
        c = same(frame, self.change.control)
        return bool(
            self.change.belongs(frame)
            and c
            and c.value == self.report.settled
            and c.precision == self.change.after_precision
        )

    def choices(self) -> dict[str, float]:
        # Keep is always a dismissal, never a request to post the current
        # number again. Offer a stepper only if we can restore its exact state.
        values = {}
        for side, value in (("earlier", self.report.cue), ("later", self.report.after_cue)):
            if (
                value is not None
                and value != self.report.settled
                and value not in values.values()
                and min(self.change.before, self.change.after)
                <= value
                <= max(self.change.before, self.change.after)
                and (not self.change.control.stepper or value in self.change.samples)
            ):
                values[side] = value
        return values


@dataclass
class _SearchProgress:
    """Evidence for this one task. A refusal cannot erase earlier verified moves."""

    steps: int = 0
    frame: int | None = None

    def include(self, result: Outcome) -> Outcome:
        if not self.steps or result.steps:
            return result
        unit = "move" if self.steps == 1 else "moves"
        return replace(
            result,
            steps=self.steps,
            frame=result.frame or self.frame,
            message=f"{self.steps} verified {unit}. {result.message}",
        )


def _consume(task: asyncio.Task):
    if not task.cancelled():
        task.exception()


class Session:
    """The trusted caller grants surfaces. Providers never receive this object."""

    def __init__(
        self,
        desktop: Desktop,
        planner: Planner,
        settings: Settings | None = None,
        *,
        clock: Clock | None = None,
        pointer: PointerModel | None = None,
        expectation: Expectation | None = None,
        probe: Probe | None = None,
        reviewer: Reviewer | None = None,
        consequence: Callable[[Frame, Proposal, Control | None], Consequence | None] | None = None,
    ):
        self.settings = settings or Settings()
        self.clock = clock or RealClock()
        self.timeline = Timeline(self.clock)
        self.trace = Trace(self.clock)
        self.desktop = desktop
        self.gate = Gate(desktop, self.clock, self.trace)
        self.obs = Observer(
            desktop,
            self.clock,
            self.timeline,
            self.trace,
            self._scope_lost,
            fps=self.settings.fps,
            idle_fps=self.settings.idle_fps,
            serial=self.settings.serial,
        )
        self.actions = Executor(
            self.gate,
            self.obs,
            pace=self.settings.pace,
            route=self.settings.route,
            pointer_model=pointer,
            expectation=expectation,
        )
        self.planner = planner
        self._audio_shared = False
        self._audio_token: object | None = None
        self._audio_setup: asyncio.Task | None = None
        self._audio_reserved = False
        self._audio_since_ns = 0
        self._media_epoch: int | None = None
        self._device_close: Callable[[], None] | None = None
        self._live = None
        self._bind_media()
        self.probe = probe
        self.reviewer = reviewer
        self.consequence = consequence
        self.reviews = Reviews(self.clock)
        self._answer: asyncio.Future[str] | None = None
        self.phase = Phase.DISCONNECTED
        self.muted = True
        self.teaching = True
        self.grants: dict[str, Grant] = {}
        self._grant: Grant | None = None
        self._series: Series | None = None
        self._active: asyncio.Task | None = None
        self._timer: asyncio.Task | None = None
        self._draft: asyncio.Task | None = None
        self._closed = False
        self._disconnected = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pending_restore: _SampleOffer | None = None
        self._provisional: tuple[str, str] | None = None
        self._prepared: Prepared | None = None
        self._narrow: tuple[str, str, int, int] | None = None
        self._completed: dict[str, int] = {}
        self._speech_after_ns = 0
        self._speech_sequence = s.SpeechSequence()
        self._repeat_boundary_ns = -1
        self._leaving: str | None = None
        self._held_cues: dict[str, None] = {}
        self._requests = 0
        self._started_ns = 0
        self._budget_end_ns = 0
        self._applied_stops: set[int] = set()
        self._generation = 0
        self.step: guidance.Step | None = None
        self._practice: guidance.Practice | None = None
        self._revoked_step = ""
        self.goal = ""
        self.notice = "Disconnected"
        self.on_update: Callable[[str, dict], None] | None = None

    @property
    def grant(self) -> Grant:
        if self._grant is None:
            raise Refused("Connect a window first")
        return self._grant

    @property
    def usage(self):
        return {
            "requests": self._requests,
            "limit": self.settings.request_budget,
            "seconds": round((self.clock.now() - self._started_ns) / SECOND, 2)
            if self.grants
            else 0,
            "session_limit": self.settings.session_seconds,
        }

    def _emit(self, kind: str, **data):
        # Trusted UI only. This is distinct from the redacted trace.
        if self.on_update:
            self.on_update(kind, data)

    def _phase(self, phase: Phase, message: str):
        self.phase = phase
        self.notice = message
        self.trace.add("phase", self.gate.epoch, phase=phase.value)
        self._emit(
            "state",
            phase=phase.value,
            message=message,
            muted=self.muted,
            teaching=self.teaching,
            epoch=self.gate.epoch,
            usage=self.usage,
        )

    def _rest(self, message: str):
        self.obs.busy = False
        if self.gate.paused:
            self.obs.pause()
        if self.phase == Phase.DISCONNECTED:
            return
        if self.gate.paused:
            self._phase(Phase.PAUSED, message)
        elif self.teaching:
            self._phase(Phase.TEACHING, message)
        else:
            self._phase(Phase.READY if self.muted else Phase.LISTENING, message)

    def _bind_media(self):
        self._live = self.planner if isinstance(self.planner, LivePlanner) else None
        if self._live:
            active = self._live

            def failed():
                if self._live is active and self._media_epoch is not None:
                    self.interrupt("provider")

            active.bind(failed, self.obs.sent)
        self.obs.on_frame = self._offer_frame

    def _offer_frame(self, frame: Frame):
        self.actions.refresh(frame)
        offer = self._pending_restore
        if offer and (
            not offer.current(self.gate.epoch, self.desktop.fence, self.clock.now())
            or not offer.matches(frame)
        ):
            self._dismiss_samples()
            if self.phase in (Phase.READY, Phase.LISTENING):
                self._rest("That reading changed or expired. Check the current value.")
        if self._practice:
            self._read_slider(frame)
        if self.step and (topics := self.step.explore):
            if topics.epoch != self.gate.epoch or not topics.visible(frame, self.clock.now()):
                # Only a fixed reason code can leave the coordinator.
                stage = (
                    "revision"
                    if topics.epoch != self.gate.epoch
                    else "timeout"
                    if self.clock.now() >= topics.expires_ns
                    else "scene"
                )
                self.trace.add("topic_retired", self.gate.epoch, stage=stage)
                # Keep the question open so a late reply stays a suggestion.
                self._set_step(replace(self.step, explore=None))
        if self.step and self.step.edit:
            edit = self.step.edit
            reason = None
            if self.clock.now() >= edit.expires_ns:
                reason = "timeout"
            elif self.desktop.fence != edit.fence:
                reason = "intervention"
            elif self.gate.epoch != edit.epoch:
                reason = "revision"
            elif control_snapshot(frame) != edit.binding:
                reason = "scene"
            if reason:
                # A later return to the old values cannot resurrect consent.
                self._set_step(
                    replace(
                        self.step,
                        edit=None,
                        advice="This preview changed or expired. Check the step again.",
                    )
                )
                self.trace.add("suggestion_retired", self.gate.epoch, frame=frame.seq, stage=reason)
        if self._prepared and self._prepared.scene != self.timeline.scene:
            self._prepared = None
            self.trace.add("draft_changed", self.gate.epoch, frame=frame.seq)
        if self.reviews.pending and not self.reviews.matches(frame):
            self.trace.add("review_changed", self.gate.epoch)
            self.reviews.invalidate()
            if self._answer and not self._answer.done():
                self._answer.set_result("")
        if (
            self._live
            and self._media_epoch == self.gate.epoch
            and not self._closed
            and not self.gate.paused
            and self.phase != Phase.REVIEW
            and self.clock.now() < self._budget_end_ns
            and self.gate.active == frame.surface
        ):
            self._live.video(self._request("", frame).frame)

    async def start_live_audio(self, destination: str):
        """Grant one live turn. Local recognition never enables this implicitly."""
        if (
            not self._live
            or self._closed
            or self.muted
            or self.gate.paused
            or self._active
            or self._audio_token is not None
            or destination != self.planner.capabilities.destination
            or self._requests >= self.settings.request_budget
            or self.clock.now() >= self._budget_end_ns
        ):
            raise Refused("Live microphone requires a separate, current grant")
        # Claim ownership before the first yield. An old opener cannot close
        # another turn, or enable audio on its successor.
        token = self._audio_token = object()
        active, epoch = self._live, self.gate.epoch

        def current():
            return (
                token is self._audio_token
                and active is self._live
                and self.gate.epoch == epoch
                and not self.muted
                and not self._closed
                and not self.gate.paused
                and self.clock.now() < self._budget_end_ns
            )

        try:
            frame = await self.obs.fresh(after_ns=self.clock.now())
            if not current() or self._requests >= self.settings.request_budget:
                raise Refused("Audio request superseded")
            # Spend the request before opening the connection, even if no
            # instruction follows or setup fails. The final plan redeems it.
            self._requests += 1
            self._media_epoch = epoch
            self.obs.busy = True
            self.obs.wake()
            self.trace.add("media_open", epoch, frame=frame.seq)
            self._emit("live", audio=False, opening=True, destination=destination)
            if not current():
                raise Refused("Audio request superseded")
            setup = self._audio_setup = asyncio.create_task(
                active.start_audio(self._request("", frame).frame)
            )
            setup.add_done_callback(_consume)
            await bounded(setup, self.settings.planner_seconds)
            if not current():
                raise Refused("Audio request superseded")
            self._audio_setup = None
            self._audio_since_ns = self.clock.now()
            self._speech_after_ns = max(self._speech_after_ns, self._audio_since_ns)
            self._audio_shared = True
            self._audio_reserved = True
            self._emit("live", audio=True, opening=False, destination=destination)
        except BaseException as error:
            if self._audio_token is token:
                self._end_turn("failed")
                self.obs.busy = False
                raise
            if isinstance(error, asyncio.CancelledError) and asyncio.current_task().cancelling():
                raise
            raise Refused("Audio request superseded") from error

    def live_chunk(self, ns: int, pcm: bytes):
        """Deliver one mono 16 kHz PCM16 chunk on the session loop."""
        if (
            self._live
            and self._audio_shared
            and self._media_epoch == self.gate.epoch
            and not self.muted
            and not self.gate.paused
            and not self._closed
            and self._audio_since_ns <= ns <= self.clock.now() < self._budget_end_ns
            and self.phase != Phase.REVIEW
        ):
            self._live.audio(ns, pcm)

    def end_unaddressed(self, ns: int):
        """Close an unused live turn without forwarding the ambient words."""
        if self._audio_shared and not self._active and ns >= self._audio_since_ns:
            self._end_turn("unused")
            self.obs.busy = False

    def _end_turn(self, status: str):
        setup, self._audio_setup = self._audio_setup, None
        streaming = self._media_epoch is not None
        announced = self._audio_token is not None
        self._media_epoch = None
        self._audio_token = None
        self._audio_shared = False
        self._audio_reserved = False
        self._audio_since_ns = 0
        if setup and not setup.done():
            setup.cancel()
        if streaming and self._live:
            self._live.end_turn(status)
        if announced:
            self._emit("live", audio=False, opening=False)

    def _permitted(self, planner: Planner, consent: str | None):
        cap = planner.capabilities
        if (
            getattr(self.desktop, "teaching_labels", False)
            or getattr(self.desktop, "local_sliders", False)
        ) and (
            not cap.local
            or isinstance(planner, LivePlanner)
            or any(mime.casefold().startswith("image/") for mime in cap.modalities)
        ):
            raise Refused("This teaching view only accepts a local planner using control names")
        if self.grants and self.grant.drawing_tools and isinstance(planner, LivePlanner):
            raise Refused("Draw with a local, single-step planner")
        if self._series and (not cap.local or isinstance(planner, LivePlanner)):
            raise Refused("The selected sequence is local only")
        if not cap.local and (self.settings.local_only or consent != cap.destination):
            raise Refused("Authorize the exact provider destination before sharing")

    async def connect(
        self, grants: list[Grant], *, consent: str | None = None, teaching: bool = False
    ):
        if self._closed or self.grants or not grants:
            raise Refused("Select windows for a new session")
        self._permitted(self.planner, consent)
        if getattr(self.desktop, "local_sliders", False) and (
            not self.settings.local_only
            or self.settings.route != Route.AX
            or not teaching
            or len(grants) != 1
            or grants[0] != Grant(grants[0].surface, control=True, sliders=True)
        ):
            raise Refused("Start the local slider panel in teaching mode")
        if getattr(self.desktop, "teaching_labels", False) and (
            not self.settings.local_only
            or self.settings.route != Route.AX
            or len(grants) != 1
            or grants[0] != Grant(grants[0].surface)
        ):
            raise Refused("Select one window for read-only teaching")
        if any(
            g.surface not in self.desktop.allowed or (g.inert and not g.disposable) for g in grants
        ):
            raise Refused("Invalid window grant")
        if any(g.inert for g in grants) and (
            not self.settings.local_only or self.settings.serial or not self.consequence
        ):
            raise Refused("Local inert review requires continuous observation")
        if len({g.surface.window for g in grants}) != len(grants):
            raise Refused("Duplicate grant")
        if self.settings.autocorrect and not all(g.disposable for g in grants):
            raise Refused("Automatic correction is only available on disposable documents")
        if any(g.follow for g in grants):
            plan = grants[0].follow
            if (
                len(grants) != 1
                or not plan
                or grants[0].control
                or self._live
                or not self.settings.local_only
                or not self.planner.capabilities.local
                or not grants[0].surface.bounds.encloses(plan.area)
            ):
                raise Refused("Following a sequence needs one read-only on-device view")
            self._series = Series(plan)
        if any(g.drawing_tools for g in grants) and (
            len(grants) != 1
            or self.settings.route != Route.PIXEL
            or self.actions.expectation is None
            or not self.settings.local_only
            or self._live
            or not grants[0].disposable
            or grants[0].inert
            or not grants[0].control
        ):
            raise Refused("Use a local disposable canvas with a tool and an effect check")
        # A reader can interrupt between publishing this session and its
        # first grant. Never clear an earlier brake by configuring the gate.
        teach_only = teaching or not grants[0].control
        opening_epoch = self.gate.configure(
            grants[0].surface, not teach_only, False, expected_epoch=0
        )
        self._loop = asyncio.get_running_loop()
        self.grants = {g.surface.window: g for g in grants}
        self._grant = grants[0]
        self._started_ns = self.clock.now()
        self._budget_end_ns = self._started_ns + self.settings.session_seconds * SECOND
        self._timer = asyncio.create_task(self._lifetime())
        self.teaching = teach_only
        if hasattr(self.desktop, "listen"):
            self.desktop.listen(lambda: self.gate.active, self._input)
        self.obs.select(self.grant.surface)
        self._phase(Phase.READY, "Checking this window")
        try:
            frame = await self.obs.fresh(timeout=4)
            if self.settings.route == Route.DEXTER:
                pointer = self.actions.pointer_model
                if not pointer or not pointer.capabilities.local or not self.settings.local_only:
                    raise Refused("Select an on-device pointer and a local-only profile")
                self._phase(Phase.WORKING, "Warming the local pointer model")
                await pointer.warm(capture_size(frame.image.size))
                if self.gate.paused or self._closed:
                    raise Refused("Connection interrupted")
                frame = await self.obs.fresh()
            if self._closed or self.gate.paused or self.gate.epoch != opening_epoch:
                raise Refused("Connection interrupted")
        except Refused:
            self._scope_lost()
            raise
        self._rest("What would you like to try?")
        return frame

    async def _lifetime(self):
        while self.clock.now() < self._budget_end_ns:
            await self.clock.sleep(1)
            self.timeline.prune()
            # A superseding task can discard a brake receipt before settle().
            # Keep the same short lifetime for leftover optical readings.
            cutoff = self.clock.now() - 10 * SECOND
            for edit in self.actions.history:
                if edit.origin_ns < cutoff and edit is not self.actions.moving:
                    edit.rendered.clear()
            if self._prepared and self.clock.now() >= self._prepared.expires_ns:
                self._prepared = None
        if not self._closed:
            await self.disconnect()

    def _cancel_tasks(self, *, keep_primed: bool = False):
        self._set_step(None)
        if not (keep_primed and self._audio_shared and not self._active):
            self._end_turn("cancelled")
        actor = asyncio.current_task()
        for task in (self._active, self._draft):
            if task and not task.done() and task is not actor:
                task.cancel()
        self._active = None
        self._draft = None
        self._prepared = None
        self._dismiss_samples()
        self._provisional = None
        self._narrow = None
        self.reviews.invalidate()
        if self._answer and not self._answer.done():
            self._answer.cancel()
        self._answer = None
        self.goal = ""
        self._generation += 1

    def _input(self, event):
        # Called by the host input thread. Brake before scheduling any UI work.
        if self._closed:
            return
        if event.human and event.event == "failure":
            self.interrupt("host", event.ns)
        elif event.human and event.event == "escape":
            self.interrupt("escape", event.ns)
        elif event.human and not self.gate.paused and self.gate.enabled:
            self.interrupt("takeover", event.ns)
        elif event.human and event.event in ("button", "key") and self._loop:
            # A manual selection change in teaching mode can leave identical
            # numeric controls on a different object.
            self._loop.call_soon_threadsafe(self.actions.forget_selection)
        self.trace.add(
            "local_input",
            self.gate.epoch,
            source="human" if event.human else "agent",
            event=event.event,
            received_ns=event.ns,
        )
        if self._loop and event.point:
            self._loop.call_soon_threadsafe(
                self.timeline.pointers.append,
                Pointer(event.ns, event.surface, event.point, event.human, event.selected),
            )

    def _scope_lost(self):
        if self._closed or self.gate.paused:
            return
        insertion = self.actions.insertion
        self.gate.brake("scope")
        self._cancel_tasks()
        self.obs.pause()
        self.desktop.overlay.clear()
        message = "Window changed. Select it again to continue."
        if insertion and insertion.epoch + 1 == self.gate.epoch:
            message = insertion.report("paused", message).message
        self._phase(Phase.PAUSED, message)

    def voice_onset(self, ns: int) -> bool:
        """Local veto before ASR, including a pending one-shot decision."""
        return self._onset(ns, typing=False)

    def composing(self, ns: int) -> bool:
        """An edit in the trusted bar cannot authorize a pending proposal."""
        return self._onset(ns, typing=True)

    def _onset(self, ns: int, *, typing: bool) -> bool:
        if self._closed or (self.muted and not typing) or self.gate.paused:
            return False
        epoch = self.gate.epoch
        step = self.step
        if step and step.edit:
            # Called on an input thread. Revoke synchronously, update the UI
            # on its own loop. Starting an utterance cannot approve a step.
            self._revoked_step = step.edit.token
            if self._loop:
                self._loop.call_soon_threadsafe(self._revoke_edit, step.edit.token)
        if not self.actions.moving and not self._active:
            return False
        if self._answer is not None:
            self.interrupt("pause", ns)
            return True
        held = self.gate.hold(epoch, ns, typing=typing)
        if not held and self.gate.held:
            # A down input cannot be left latched while the person speaks.
            # Releasing can commit the drop. Do not continue this drag.
            self.interrupt("pause", ns)
            return True
        if held and self._loop:
            self._loop.call_soon_threadsafe(self._emit, "holding")
        return held

    def brake_now(
        self,
        reason: str = "stop",
        *,
        cue_ns: int | None = None,
        received_ns: int | None = None,
        veto_only: bool = False,
    ) -> StopReceipt:
        """Thread-safe emergency entry. No model, media work or event-loop hop."""
        if reason not in {
            "there",
            "stop",
            "pause",
            "cancel",
            "takeover",
            "escape",
            "disconnect",
            "host",
            "provider",
            "mute",
            "correction",
            "budget",
            "scope",
        }:
            reason = "stop"
        when = self.clock.now() if received_ns is None else received_ns
        moving = self.actions.moving
        insertion = self.actions.insertion
        if reason == "there" and moving:
            # Typing may take seconds. The effective cue was the initial
            # hold in the trusted bar, before the user spelled out “there”.
            typed = self.gate.typing_cue
            if typed and typed[0] == moving.epoch:
                cue_ns = typed[1]
        if reason == "there" and moving and cue_ns is not None and cue_ns < moving.origin_ns:
            # A late veto can stop this gesture, never choose an old value for it.
            reason = "pause"
        epoch, blocked = self.gate.brake_at(
            reason, pause=reason not in {"there", "cancel", "correction"}, received_ns=when
        )
        return StopReceipt(
            reason,
            epoch,
            when if cue_ns is None else min(cue_ns, when),
            blocked,
            moving,
            veto_only,
            self.actions.insertion or insertion,
            self.desktop.fence,
        )

    def interrupt(self, reason: str = "takeover", received_ns: int | None = None):
        receipt = self.brake_now(reason, received_ns=received_ns)
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._finish_interrupt, receipt)
        return receipt

    def _finish_interrupt(self, receipt: StopReceipt):
        if not self._closed:
            task = asyncio.create_task(self.finish_brake(receipt))
            task.add_done_callback(_consume)

    async def stop(self, reason: str = "stop", cue_ns: int | None = None) -> Outcome:
        return await self.finish_brake(self.brake_now(reason, cue_ns=cue_ns))

    async def finish_brake(self, receipt: StopReceipt) -> Outcome:
        if receipt.epoch != self.gate.epoch or self._closed or receipt.epoch in self._applied_stops:
            return Outcome("stopped", "Stopped")
        self._applied_stops = {receipt.epoch}
        self._cancel_tasks()
        self.desktop.overlay.clear()
        reason = receipt.reason
        insertion = receipt.insertion
        if insertion and insertion.epoch + 1 == receipt.epoch and not receipt.moving:
            if self.gate.paused:
                result = insertion.report("paused", "Resume explicitly.")
            else:
                result = insertion.report("stopped", "More text may have arrived.")
            self._rest(result.message)
            return result
        if self.gate.paused:
            self._phase(
                Phase.PAUSED,
                "Paused. Resume when ready."
                if self.muted
                else "Paused. Say “resume now” when ready.",
            )
        if reason in ("takeover", "host", "scope", "disconnect", "provider"):
            self.obs.pause()
            self._phase(Phase.PAUSED, "Control returned to you. Resume explicitly.")
            return Outcome("paused", self.notice)
        moving = receipt.moving
        result = Outcome(
            "paused" if self.gate.paused else "stopped",
            self.notice if self.gate.paused else "Stopped",
        )
        if moving:
            report = await self.actions.settle(moving, receipt.cue_ns, receipt.brake_ns)
            if self.gate.epoch != receipt.epoch:
                return Outcome("stopped", "Superseded", brake=report)
            self.trace.add(
                "settled",
                receipt.epoch,
                known=report.settled is not None,
                sample_age_ms=report.cue_age_ms if report.cue_age_ms is not None else -1,
                overshoot_known=report.cue is not None and report.settled is not None,
                bracketed=report.bracketed,
                source=report.sample_source,
                next_age_ms=report.next_age_ms if report.next_age_ms is not None else -1,
            )
            self._emit(
                "brake",
                name=report.name,
                cue=report.cue,
                brake=report.brake,
                settled=report.settled,
                after_cue=report.after_cue,
                estimate=report.estimate,
                sample_source=report.sample_source,
                available=reason == "there"
                and not self.gate.paused
                and report.cue is not None
                and report.settled is not None
                and report.cue != report.settled,
                bracketed=report.bracketed,
            )
            if report.settled is not None:
                text = f"{report.name} held at {report.settled:g}"
            else:
                text = "Stopped. Check the final value."
            if (
                report.cue is not None
                and report.settled is not None
                and report.cue != report.settled
                and reason == "there"
                and not self.gate.paused
                and self.desktop.fence == receipt.fence
            ):
                automatic = self.settings.autocorrect and report.bracketed and not receipt.veto_only
                offer = _SampleOffer(
                    moving,
                    report,
                    receipt.epoch,
                    "" if automatic else secrets.token_hex(16),
                    receipt.fence,
                    self.clock.now() + guidance.LIFETIME,
                )
                self._pending_restore = offer
                if report.bracketed:
                    text += f". At cue ≈ {report.cue:g}. Request “back to cue” to restore."
                elif report.after_cue is not None:
                    text += (
                        f". I saw {report.cue:g} then {report.after_cue:g}. "
                        "Choose “earlier sample” or “later sample”."
                    )
                    if report.sample_source in ("thumb", "patch"):
                        text += f" Nearest to your cue ≈ {report.estimate:g}."
                else:
                    text += (
                        f". Last sample {report.cue:g}. Request “back to cue” to use that estimate."
                    )
                if automatic:
                    return await self.correct(automatic=True)
                choices = offer.choices()
                if choices:
                    # The built-in picture can illustrate an alternative
                    # only from a rendered observation of this exact stop.
                    # An external editor receives no preview capability.
                    picture = {}
                    current = self.timeline.latest
                    if (
                        current is not None
                        and current.mode == "panel"
                        and getattr(self.desktop, "local_sliders", False)
                        and current.focused
                        and current.capture_fence == offer.fence
                        and offer.matches(current)
                    ):
                        picture["picture_frame"] = current.seq
                        text = f"{report.name} is at {report.settled:g}. Choose Keep to leave it there."
                    self._emit(
                        "sample_offer",
                        active=True,
                        token=offer.token,
                        name=report.name,
                        current=report.settled,
                        **picture,
                        **choices,
                    )
                else:
                    self._pending_restore = None
                    text = (
                        f"{report.name} held at {report.settled:g}. I couldn't verify a correction."
                    )
            result = Outcome(result.status, text, brake=report)
        if self.gate.paused:
            self.obs.pause()
        self._rest(result.message)
        return result

    def _dismiss_samples(self):
        offer = self._pending_restore
        self._pending_restore = None
        if offer and offer.token:
            self._emit("sample_offer", active=False)

    async def choose_sample(self, token: str, choice: str) -> Outcome:
        """A button names a side of one exact gesture. It cannot supply a value."""
        offer = self._pending_restore
        if not offer or not token or offer.token != token:
            return Outcome("held", "That choice has expired.")
        if self.gate.paused or not offer.current(
            self.gate.epoch, self.desktop.fence, self.clock.now()
        ):
            self._dismiss_samples()
            return Outcome("held", "That choice has expired.")
        if choice == "keep":
            self._dismiss_samples()
            self._rest("Left the slider alone.")
            return Outcome("cleared", self.notice)
        if choice not in offer.choices():
            return Outcome("held", "That reading isn't available.")
        return await self.correct(later=choice == "later")

    async def correct(self, *, automatic: bool = False, later: bool | None = None) -> Outcome:
        pending = self._pending_restore
        self._dismiss_samples()
        if (
            not pending
            or self.gate.paused
            or not pending.current(self.gate.epoch, self.desktop.fence, self.clock.now())
        ):
            return Outcome("held", "No current correction is available")
        change, report, epoch = pending.change, pending.report, pending.epoch
        if report.cue is None or report.settled is None:
            return Outcome("held", "I couldn't reconstruct that value")
        if automatic and not (
            self.settings.autocorrect and self.grant.disposable and report.bracketed
        ):
            return Outcome("held", "Choose the value you saw")
        chosen = report.estimate if later is None else report.after_cue if later else report.cue
        if chosen is None:
            return Outcome("held", "I have no later sample")
        if not min(change.before, change.after) <= chosen <= max(change.before, change.after):
            return Outcome("held", "I couldn't verify that sample against the gesture")
        try:
            ticket = self.gate.begin(self.grant.surface, 1600, expected_epoch=epoch)
            # An out-of-band host veto may arrive before its event is serviced.
            # A fresh ticket cannot silently inherit that newer native fence.
            if ticket.fence != pending.fence:
                raise Refused("That choice has expired.")
            ticket = replace(ticket, expires_ns=min(ticket.expires_ns, pending.expires_ns))
            frame = await self.obs.fresh(after_ns=self.clock.now())
            c = same(frame, change.control)
            if not pending.matches(frame) or not c or self.clock.now() - ticket.expires_ns > 0:
                raise Refused("The control changed. I didn't correct it.")
            p = Proposal(op=Op.RESTORE, target=c.name)
            decision = assess(
                self.grant,
                frame,
                p,
                c,
                instruction="restore at cue",
                teaching=self.teaching,
                correction=True,
                probe=self.probe,
            )
            if decision.verdict != Verdict.ALLOW:
                raise Refused(decision.why)
            self.actions._check(ticket)
            if c.value == chosen:
                text = f"{report.name} already at {chosen:g}"
                self.trace.add("correction_unneeded", ticket.epoch)
                self._rest(text)
                return Outcome("verified", text, frame.seq, 0, report)
            self.trace.add("correction", ticket.epoch, automatic=automatic)
            self._phase(Phase.WORKING, f"Restoring {chosen:g} in one step")
            original = change.samples.get(chosen)
            if c.stepper and not original:
                raise Refused("I couldn't verify the exact value at that sample.")
            seen = await self.actions._set(ticket, frame, c, chosen, original=original)
            current = same(seen, change.control)
            if not current:
                raise Uncertain("Check the current number before continuing.")
            change.after = chosen
            change.after_precision = current.precision
            text = f"{report.name} back to {chosen:g} from {report.settled:g}"
            self._rest(text)
            return Outcome("verified", text, seen.seq, 1, replace(report, corrected=True))
        except Uncertain as err:
            self.gate.brake("uncertain")
            self._rest(str(err))
            return Outcome("uncertain", str(err), brake=report)
        except Refused as err:
            self._rest(str(err))
            return Outcome("held", str(err), brake=report)

    async def resume(self, *, expected_epoch: int | None = None):
        if self._closed or not self.grants:
            raise Refused("Connect a window first")
        self._cancel_tasks()
        self.actions.forget_selection()
        self.gate.configure(
            self.grant.surface,
            self.grant.control and not self.teaching,
            False,
            expected_epoch=expected_epoch,
        )
        self.obs.select(self.grant.surface)
        frame = await self.obs.fresh(timeout=3)
        if not frame.focused:
            self._scope_lost()
            raise Refused("Focus the selected window first")
        self._rest("Ready for a new instruction")
        return Outcome("ready", self.notice)

    def bind_microphone(self, close: Callable[[], None]):
        """Tie a physical stream's lifetime to this connection, even during startup."""
        if self._closed or not self.grants or self._device_close:
            raise Refused("Microphone unavailable")
        self._device_close = close

    def _release_mic(self):
        stop, self._device_close = self._device_close, None
        if stop:
            try:
                stop()
            except Exception:
                self.gate.brake("host")
                self.trace.add("cleanup_failed", self.gate.epoch, source="microphone")

    def mic(self, enabled: bool):
        if self._closed or not self.grants:
            raise Refused("Connect a window first")
        self._speech_after_ns = self.clock.now()
        self.muted = not enabled
        if self.muted:
            self._speech_sequence = s.SpeechSequence()
            self._release_mic()
            if self._live and self._audio_token is not None:
                if self._audio_shared:
                    self._live.mute()
                self._end_turn("muted")
                if not self._active:
                    self.obs.busy = False
            self.timeline.words.clear()
            self._prepared = None
            self._narrow = None
            if self._draft:
                self._draft.cancel()
                self._draft = None
            self._provisional = None
            if self.desktop.overlay.mark and self.desktop.overlay.mark.provisional:
                self.desktop.overlay.clear()
        if self.phase in (Phase.READY, Phase.LISTENING, Phase.TEACHING):
            self._rest("Listening" if enabled else "Microphone off")
        else:
            self._emit("microphone", muted=self.muted)

    def answer(self, nonce: str, accept: bool) -> bool:
        review = self.reviews.pending
        if (
            not self._answer
            or self._answer.done()
            or not review
            or review.nonce != nonce
            or self.clock.now() >= review.deadline_ns
            or type(accept) is not bool
            or self.gate.suspended
            or not self.gate.current(review.ticket)
        ):
            return False
        self._answer.set_result(nonce if accept else "")
        return True

    async def switch(self, planner: Planner, *, consent: str | None = None):
        self._permitted(planner, consent)
        await self.stop("provider")
        old, self.planner = self.planner, planner
        self._bind_media()
        self.timeline.clear()
        self.actions.forget()
        self._provisional = None
        self.muted = True
        self._release_mic()
        await old.close()
        self._phase(Phase.PAUSED, "Provider changed. Resume to share a fresh view.")

    async def disconnect(self):
        # A spoken disconnect, UI close and hard time budget may coincide.
        # Later callers must wait for the original cleanup, including input release.
        if self._closed:
            await self._disconnected.wait()
            return
        self._closed = True
        try:
            await self._shutdown()
        finally:
            self._disconnected.set()

    async def _shutdown(self):
        self.gate.configure(None, False, True)
        self._cancel_tasks()
        if self._timer and self._timer is not asyncio.current_task():
            self._timer.cancel()
        self.muted = True
        self._release_mic()
        self._grant = None
        self.grants.clear()
        self._series = None
        self._completed.clear()
        self._held_cues.clear()
        self._leaving = None
        self._provisional = None
        self.actions.forget()
        self.desktop.overlay.clear()
        self.obs.pause()
        self._phase(Phase.DISCONNECTED, "Disconnected")
        try:
            await self.obs.close()
            # An uncooperative network provider may never delay independent
            # pointer cleanup or keep the desktop open.
            participants = [self.planner]
            if self.actions.pointer_model:
                participants.append(self.actions.pointer_model)
            closers = [asyncio.create_task(component.close()) for component in participants]
            for closer in closers:
                closer.add_done_callback(_consume)
            done, pending = await asyncio.wait(closers, timeout=2)
            for closer in pending:
                closer.cancel()
            if pending or any(t.cancelled() or t.exception() for t in done):
                self.trace.add("cleanup_incomplete", self.gate.epoch)
        finally:
            self.desktop.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.disconnect()

    async def _plan(self, request: Request, epoch: int) -> Proposal:
        reserved = self._audio_reserved and self._audio_shared and not request.partial
        if (
            not reserved and self._requests >= self.settings.request_budget
        ) or self.clock.now() >= self._budget_end_ns:
            raise Refused("Session budget reached")
        if len(request.instruction) > self.planner.capabilities.context_limit:
            raise Refused("The instruction is too long for this planner")
        if reserved:
            self._audio_reserved = False
        else:
            self._requests += 1
        if self._live:
            self._media_epoch = epoch
        else:
            self.obs.sent(request.frame)
        self.trace.add("prefetch" if request.partial else "plan", epoch, frame=request.frame.seq)
        then = self.clock.now()
        task = asyncio.create_task(self.planner.propose(request), name="proposal only")

        abandoned = False

        def arrived(t: asyncio.Task):
            _consume(t)
            if not t.cancelled() and (abandoned or epoch != self.gate.epoch):
                self.trace.add("late", epoch, frame=request.frame.seq)

        task.add_done_callback(arrived)
        if not request.partial:
            self.obs.thinking = epoch
        try:
            p = await bounded(task, self.settings.planner_seconds)
        except (asyncio.CancelledError, ModelError):
            abandoned = True
            raise
        finally:
            if not request.partial and self.obs.thinking == epoch:
                self.obs.thinking = None
                self.obs.wake()
        if not isinstance(p, Proposal):
            raise ModelError("Planner returned an invalid operation")
        # Also validate proposals from local Python extensions at the same boundary.
        p = Proposal.model_validate_json(p.model_dump_json())
        self.trace.add(
            "proposal",
            epoch,
            frame=request.frame.seq,
            partial=request.partial,
            op=p.op.value,
            delay_ms=(self.clock.now() - then) / MS,
        )
        return p

    async def _decide(
        self, ticket: Ticket, frame: Frame, request: Request
    ) -> tuple[Frame, Proposal]:
        """Retire at most one displaced decision before issuing any input.

        Both the serial and concurrent paths get the same policy, retry budget
        and post-plan observation. With continuous observation an old request
        can be abandoned while it is still being computed.
        """
        item = movable_button(self.grant, frame, request.instruction)
        if (
            not item
            or self.teaching
            or self._live
            or request.reference
            or not self.planner.capabilities.local
            or self.settings.route == Route.DEXTER
        ):
            return frame, await self._plan(request, ticket.epoch)
        displaced = False
        waiting = None
        answer = None
        proposal = asyncio.create_task(self._plan(request, ticket.epoch))
        try:
            if not self.obs.serial:
                waiting = asyncio.create_task(
                    self.obs.watch(frame, lambda f: f.find(item.name) != item)
                )
                await asyncio.wait((waiting, proposal), return_when=asyncio.FIRST_COMPLETED)
                if waiting.done():
                    moved = waiting.result()
                    displaced = True
                    if not proposal.done():
                        self.trace.add("plan_retired", ticket.epoch, frame=moved.seq)
            if not displaced or proposal.done():
                answer = await proposal
                if answer.op != Op.CLICK or answer.target != item.name:
                    return frame, answer
        finally:
            for task in (waiting, proposal):
                if task:
                    task.add_done_callback(_consume)
                    if not task.done():
                        task.cancel()
            # _plan has bounded cancellation independent of provider shutdown.
            await asyncio.gather(*(t for t in (proposal, waiting) if t), return_exceptions=True)
        self.actions._check(ticket)
        fresh = await self.obs.fresh(after_ns=self.clock.now())
        self.actions._check(ticket)
        current = movable_button(self.grant, fresh, request.instruction)
        if not (
            current
            and current.ref == item.ref
            and replace(current, rect=item.rect) == item
            and fresh.surface == frame.surface
            and fresh.modified == frame.modified
            and fresh.capture_fence == frame.capture_fence
        ):
            raise Refused("The selected control changed. Please choose it again.")
        if current.rect == item.rect and not displaced and answer:
            return frame, answer
        # The observation that triggered retirement must also belong to the
        # original element. Disappearance, a duplicate, and replacement fail closed.
        if displaced and movable_button(self.grant, moved, request.instruction) != current:
            raise Refused("The layout is still changing. Please point it out again.")
        self.trace.add("reground", ticket.epoch, frame=fresh.seq)
        new = await self._plan(self._request(request.instruction, fresh), ticket.epoch)
        if new.op != Op.CLICK or new.target != current.name or resolve(fresh, new) != current:
            raise Refused("The new proposal did not match the moved control")
        return fresh, new

    def _request(self, text: str, frame: Frame, partial: bool = False) -> Request:
        from PIL import Image

        pixels = "image/jpeg" in self.planner.capabilities.modalities
        mark = self.desktop.overlay.mark
        cue = None
        if mark and mark.surface == frame.surface:
            rect = mark.rect.offset(-frame.surface.bounds.x, -frame.surface.bounds.y)
            geometry = tuple(round(n * frame.surface.scale) for n in rect.xywh)
            cue = Cue(
                mark.owner[0] if mark.owner else "",
                mark.provisional,
                mark.style,
                geometry if pixels else None,
                mark.tint,
                mark.large,
            )
        restricted = replace(
            frame,
            # Providers never own the mutable image used for verification.
            image=frame.image.copy() if pixels else Image.new("RGB", (1, 1)),
            digest=frame.digest if pixels else "",
            controls=tuple(
                replace(
                    c,
                    ref="",
                    content=None,
                    selection=None,
                    caret=None,
                    press_index=None,
                    native_value=None,
                    linked=None,
                    guard_regions=(),
                )
                for c in frame.controls
            ),
            state="",
        )
        return Request(
            text,
            restricted,
            self.actions.last_target,
            self.actions.last_change,
            partial=partial,
            cue=cue,
        )

    async def prepare(self, text: str, interval: str, *, stable: bool = False):
        """Only annotations may become visible. A draft has no ticket for dispatch."""
        if (
            self._live
            or self._closed
            or self.gate.paused
            or not self.grants
            or guidance.is_guide(text)
            or (self.step is not None and self.step.question)
        ):
            return
        generation = self._generation
        epoch = self.gate.epoch
        try:
            frame = await self.obs.fresh()
            if generation != self._generation or epoch != self.gate.epoch:
                return
            scene, fence = self.timeline.scene, self.desktop.fence
            p = await self._plan(self._request(text, frame, True), epoch)
            if (
                self.gate.paused
                or self.gate.epoch != epoch
                or generation != self._generation
                or self.actions.moving
                or not stable
                or self.phase == Phase.REVIEW
            ):
                return
            latest = await self.obs.fresh(after_ns=self.clock.now())
            c = confirm_target(frame, latest, resolve(frame, p))
            if (
                c
                and resolve(latest, p) == c
                and p.op in (Op.ANNOTATE, Op.ADJUST, Op.CLICK)
                and len(c.name) > 1
                and p.target == c.name
                and c.enabled
                and latest.focused
                and s.content(text) is None
                and self.timeline.scene == scene
                and self.desktop.fence == fence
                and c.name.casefold() in s.clause(text)
                and not s.NEGATE.search(s.clause(text))
                and epoch == self.gate.epoch
                and generation == self._generation
            ):
                # Only flag plainly named controls. A risky control, binding
                # change, focus switch, text edit, or gesture always plans anew.
                ordinary = p.op == Op.ANNOTATE or (
                    self.grant.disposable
                    and not self.grant.inert
                    and p.op in (Op.CLICK, Op.ADJUST)
                    and not p.continuous
                    and not p.point
                    and assess(
                        self.grant, latest, p, c, instruction=text, teaching=self.teaching
                    ).verdict
                    == Verdict.ALLOW
                )
                if p.op == Op.CLICK and not ordinary:
                    return
                self.actions.show(latest, c, c.name, early=True)
                self._provisional = (interval, c.name)
                if (
                    ordinary
                    and self.settings.reuse_drafts
                    and self.planner.capabilities.local
                    and latest.digest
                    and not self._active
                ):
                    self._prepared = Prepared(
                        interval, text, scene, epoch, fence, self.clock.now() + 1200 * MS, p
                    )
                    self.trace.add("prepared", epoch, frame=latest.seq)
        except (ModelError, Refused, ValueError, TimeoutError):
            self.trace.add("draft_dropped", epoch)

    async def hear(
        self,
        words: Words,
        *,
        address: s.Address = s.Address.COMMAND,
        stable: bool = False,
        channel: s.Channel | None = None,
    ) -> Outcome:
        sequence = None
        if channel is not None:
            # Only a current microphone revision can establish a new
            # address. Never let a stale or repeated packet clear a veto.
            uncertain = words.uncertain
            if not channel.dictating and not channel.narrating:
                sequence = replace(self._speech_sequence)
                uncertain |= sequence.withhold(
                    words.interval, words.text, words.final, uncertain=uncertain
                )
            address, text = channel.address(
                words.text, bool(self.actions.moving), uncertain=uncertain
            )
            words = replace(words, text=text, uncertain=uncertain)
        if (
            words.uncertain
            and address != s.Address.AMBIENT
            and s.local_signal(words.text, moving=bool(self.actions.moving))
            not in (
                "stop",
                "pause",
                "there",
                "cancel",
                "cancel task",
                "mute",
                "disconnect",
                "end session",
            )
        ):
            address = s.Address.REPEAT
        if words.final and (
            address in (s.Address.AMBIENT, s.Address.REPEAT) or not words.text.strip()
        ):
            self.end_unaddressed(words.start_ns)
        if self.muted or self._closed or address == s.Address.AMBIENT:
            return Outcome("ignored", "Microphone is off or speech isn't addressed to me")
        epoch = self.gate.epoch
        # Reject a buffered final across cancellation, reauthorization, a new
        # instruction, or a microphone restart. Do this before transcript,
        # preparation and network paths. A late emergency can still reduce
        # authority. A provisional disconnect can only close or remain paused.
        boundary = max(self.gate.speech_after_ns, self._speech_after_ns)
        is_old = words.start_ns < boundary
        if (
            is_old
            and words.interval != self._leaving
            and s.local_signal(words.text, moving=bool(self.actions.moving))
            not in ("stop", "pause", "cancel", "cancel task", "there")
        ):
            self.trace.add(
                "late_speech",
                epoch,
                final=words.final,
                before_boundary_ms=(boundary - words.start_ns) / MS,
            )
            self._seal(words.interval)
            if words.final and self.gate.paused and self.phase == Phase.PAUSED:
                # Keep the old words sealed. Prompt a person who is still
                # waiting for a response without replaying any audio.
                self._phase(Phase.PAUSED, "I missed that during the pause. Say “resume now” again.")
                self._emit("repeat", reason="paused")
            elif (
                words.final
                and words.end_ns > boundary
                and self._repeat_boundary_ns != boundary
                and boundary == self.gate.speech_after_ns
                and self.phase == Phase.LISTENING
                and not self._active
                and not self.gate.paused
                and address in (s.Address.COMMAND, s.Address.REPEAT)
            ):
                # A word in the same audio block as a grant cannot inherit
                # it. Ask once, without exposing or replaying those words.
                self._repeat_boundary_ns = boundary
                self._phase(self.phase, "Speech overlapped a control change. Please repeat.")
                self._emit("repeat", reason="control")
            return Outcome("ignored", "That speech began before the current instruction")
        if words.veto_only and s.local_signal(words.text, moving=bool(self.actions.moving)) not in (
            "stop",
            "pause",
            "there",
            "cancel",
        ):
            words = replace(words, text="")
            address = s.Address.REPEAT
        if words.interval in self._completed or not self.timeline.revise(words):
            return Outcome("ignored", "This interval was already handled")
        if sequence is not None:
            self._speech_sequence = sequence
        self.trace.add(
            "speech",
            self.gate.epoch,
            revision=words.revision,
            final=words.final,
            onset_ns=words.start_ns,
            end_ns=words.end_ns,
        )
        self._emit(
            "transcript",
            interval=words.interval,
            text=words.text,
            final=words.final,
            revision=words.revision,
        )
        prepared, self._prepared = self._prepared, None
        if not words.final and address == s.Address.COMMAND:
            self.obs.speaking()
        signal = s.local_signal(words.text, moving=bool(self.actions.moving))
        if s.wait_for_phrase(words.text, final=words.final, held=self.gate.suspended):
            self._held_cues[words.interval] = None
            if len(self._held_cues) > 512:
                self._held_cues.pop(next(iter(self._held_cues)))
            self.trace.add("phrase_held", epoch, revision=words.revision)
            return Outcome("listening", "Holding while I listen")
        if signal in ("disconnect", "end session") and not words.final:
            self._leaving = words.interval
            await self.stop("pause", words.start_ns)
            return Outcome("listening", "Paused while I confirm disconnect")
        if self._leaving == words.interval and signal not in ("disconnect", "end session"):
            if words.final:
                self._seal(words.interval)
                self._leaving = None
                return Outcome("paused", "Still connected. Resume with a fresh instruction.")
            return Outcome("listening", "Still paused")
        if signal in (
            "stop",
            "pause",
            "there",
            "cancel",
            "cancel task",
            "disconnect",
            "end session",
        ):
            self._seal(words.interval)
            if words.veto_only:
                return await self.finish_brake(
                    self.brake_now(signal, cue_ns=words.start_ns, veto_only=True)
                )
            return await self.command(signal, cue_ns=words.start_ns)
        uncertain_cue = words.interval in self._held_cues
        if uncertain_cue and not words.final:
            return Outcome("listening", "Holding while I listen")
        if words.final and (uncertain_cue or address == s.Address.REPEAT or not words.text.strip()):
            self._seal(words.interval)
            self.end_unaddressed(words.start_ns)
            if self._draft:
                self._draft.cancel()
            self._provisional = None
            if self.desktop.overlay.mark and self.desktop.overlay.mark.provisional:
                self.desktop.overlay.clear()
            prompt = (
                "Still paused. Say “Tandem, resume now” or “disconnect”."
                if self.gate.paused
                else "I missed that. Start again with “Tandem” or type a correction."
            )
            if address == s.Address.REPEAT and not self.gate.paused and not words.uncertain:
                prompt = "Name a control, say how much, or use the wake phrase."
            report = None
            if self.gate.suspended:
                # An unclear sound can veto movement. Report the state at
                # its onset, never synthesize a “there” or a restore request.
                paused = await self.finish_brake(
                    self.brake_now("pause", cue_ns=words.start_ns, veto_only=True)
                )
                if paused.status != "paused" or not self.gate.paused:
                    return Outcome("stopped", "Superseded")
                report = paused.brake
                prompt = "I missed that. Paused. Say “Tandem, resume now” for a fresh command."
                if report and report.settled is not None:
                    prompt = f"I missed that. Paused at {report.name} {report.settled:g}."
                    if report.cue is not None and report.cue != report.settled:
                        prompt += f" Last sample before the sound ≈ {report.cue:g}."
                    prompt += " Say “Tandem, resume now” to continue."
            if not self._active:
                self._rest(prompt)
            return Outcome("question", prompt, brake=report)
        if address in (s.Address.DICTATION, s.Address.NARRATION):
            if not words.final:
                return Outcome("listening", "Listening for content")
            self._seal(words.interval)
            return await self.command('type "' + words.text + '"', expected_epoch=epoch)
        if self._draft and not self._draft.done():
            self._draft.cancel()
            self._draft = None
        if self._provisional and self._provisional[0] == words.interval:
            name = self._provisional[1]
            match = name.casefold() in s.clause(words.text) and not s.NEGATE.search(words.text)
            if not match or words.final:
                self.trace.add("early_result", self.gate.epoch, matched=match)
                if not match:
                    self.desktop.overlay.clear()
                self._provisional = None
        if words.final:
            self._seal(words.interval)
            pending = ""
            prior, self._narrow = self._narrow, None
            if (
                prior
                and prior[0] == words.interval
                and prior[2] == self.gate.epoch
                and self.clock.now() <= prior[3]
            ):
                pending = prior[1]
            return await self.command(
                words.text,
                cue_ns=words.start_ns,
                cues=words.cues,
                _prior=pending,
                _spoken=True,
                expected_epoch=epoch,
                _prepared=prepared if prepared and prepared.interval == words.interval else None,
            )
        if address == s.Address.REPEAT:
            # Keep untrusted revisions out of speculative inference.
            return Outcome("listening", "Waiting for a clearer instruction")
        if s.CORRECT.search(s.normal(words.text)) and self._active:
            direction = s.relative_size(self.goal) if not self.actions.moving else ""
            receipt = self.brake_now("correction")
            await self.finish_brake(receipt)
            if direction and self.gate.epoch == receipt.epoch and not self.gate.paused:
                self._narrow = (
                    words.interval,
                    direction,
                    receipt.epoch,
                    self.clock.now() + 5 * SECOND,
                )
        if (
            words.text.strip()
            and not ink.pending(words.text)
            and self.settings.early
            and not self._live
            and not self.gate.paused
            and not self.settings.serial
            and self.phase != Phase.REVIEW
        ):
            self._draft = asyncio.create_task(
                self.prepare(words.text, words.interval, stable=stable)
            )
            self._draft.add_done_callback(_consume)
        return Outcome("listening", "Waiting for the rest of your instruction")

    def _seal(self, interval: str):
        self._held_cues.pop(interval, None)
        self._completed[interval] = self.clock.now()
        while len(self._completed) > 512:
            self._completed.pop(next(iter(self._completed)))

    def _policy(
        self,
        f: Frame,
        p: Proposal,
        c: Control | None,
        reference: Reference | None = None,
        *,
        navigating=False,
        instruction: str | None = None,
    ):
        then = self.clock.now()
        effect = self.consequence(f, p, c) if self.consequence and self.grant.inert else None
        decision = assess(
            self.grant,
            f,
            p,
            c,
            instruction=self.goal if instruction is None else instruction,
            teaching=self.teaching,
            last_target=reference.name if reference else self.actions.last_target,
            reference=reference,
            effect=effect,
            probe=self.probe,
            navigating=navigating,
        )
        self.trace.add(
            "policy",
            self.gate.epoch,
            verdict=decision.verdict.value,
            op=p.op.value,
            cost_ms=(self.clock.now() - then) / MS,
        )
        return decision

    async def _review(self, ticket: Ticket, frame: Frame, p: Proposal, c: Control | None, decision):
        self.actions._check(ticket)
        review = self.reviews.request(ticket, frame, p, decision)
        answer = asyncio.get_running_loop().create_future()
        try:
            if self.reviewer:
                then = self.clock.now()
                task = asyncio.create_task(self.reviewer.veto(decision.consequence))
                task.add_done_callback(_consume)
                allowed = False
                try:
                    remaining = max(0, (review.deadline_ns - then) / SECOND)
                    allowed = await bounded(task, min(2.0, remaining)) is False
                except Exception as err:
                    raise Refused("Independent review unavailable") from err
                finally:
                    self.trace.add(
                        "reviewer",
                        ticket.epoch,
                        allowed=allowed,
                        delay_ms=(self.clock.now() - then) / MS,
                    )
                self.actions._check(ticket)
                if not allowed:
                    raise Refused("Independent review blocked this action")
            # Recheck the observed state before showing the confirmation and
            # monitor subsequent frames, including a change that reverts.
            before = await self.obs.fresh(after_ns=frame.ns)
            self.actions._check(ticket)
            if self.reviews.pending is not review or not self.reviews.matches(before):
                raise Refused("Details changed before confirmation")
            self._answer = answer
            self._phase(Phase.REVIEW, "Review this exact action")
            self._emit(
                "review",
                nonce=review.nonce,
                verb=review.effect.verb,
                destination=review.effect.destination,
                payload=review.effect.payload,
            )
            then = self.clock.now()
            try:
                nonce = await asyncio.wait_for(answer, max(0, (review.deadline_ns - then) / SECOND))
            except TimeoutError as err:
                raise Refused("Review expired. No action taken.") from err
            self.actions._check(ticket)
            if not nonce or self.reviews.pending is not review:
                raise Refused("Review declined or details changed")
            # A second, independent native read and pixel comparison still
            # have to fit inside the 200 ms input budget. Keep the review
            # live while waiting for a fresh view. Every intervening frame
            # can still veto it, even if the visible state later reverts.
            updated = await self.obs.fresh(after_ns=self.clock.now(), max_age_ms=75)
            target = confirm_target(frame, updated, c)
            if not self.reviews.consume(
                nonce, ticket, updated, p, self._policy(updated, p, target)
            ):
                raise Refused("Review was declined or details changed")
            self.trace.add("reviewed", ticket.epoch, delay_ms=(self.clock.now() - then) / MS)
            # The approval can expire sooner than the gesture ticket.
            # Preserve its exact cutoff through the final native checks.
            return updated, target, replace(ticket, expires_ns=review.deadline_ns)
        finally:
            if self.reviews.pending is review:
                self.reviews.invalidate()
            if self._answer is answer:
                self._answer = None

    async def _focus(self, ticket: Ticket, p: Proposal):
        name = s.focus_request(s.direct_request(self.goal))
        if not name:
            raise Refused("Which authorized window?")
        other = name == "other window"

        def matches_name(g: Grant) -> bool:
            if not g.focus:
                return False
            if other:
                return g != self._grant
            title = g.surface.document
            aliases = {title, title.partition(" — ")[0], g.surface.app}
            return any(value.strip() and s.normal(value) == name for value in aliases)

        matches = [g for g in self.grants.values() if matches_name(g)]
        if len(matches) != 1:
            raise Refused("Which authorized window?")
        selected = matches[0]
        if selected == self._grant:
            current = await self.obs.fresh(after_ns=self.clock.now())
            self.actions._check(ticket)
            if current.focused:
                return Outcome("verified", "That window is already selected", current.seq)
        self.actions._check(ticket)
        self.desktop.overlay.clear()
        local = self.gate.retarget(ticket, selected.surface, selected.control)
        self._grant = selected
        self.obs.select(selected.surface)
        self.actions._check(local)
        frame = await self.obs.fresh()
        self.gate.post(local, frame, None, Stroke(Kind.FOCUS))
        seen = await self.obs.until(lambda f: f.focused, self.gate.last_post_ns)
        self.actions._check(local)
        if getattr(self.desktop, "native", False):
            receipt = self.desktop.delivery(local.epoch)
            if receipt is None or receipt.status != "posted":
                raise Uncertain("Native focus change not confirmed")
        if not seen:
            raise Uncertain("Please focus the window yourself")
        self.actions.forget_selection()
        self.actions.clear_referent()
        self.actions.remember(None)
        self.teaching = not selected.control
        return Outcome("verified", "Switched to the selected window", seen.seq, 1)

    async def _navigate(
        self, ticket: Ticket, frame: Frame, p: Proposal, progress: _SearchProgress
    ) -> Outcome:
        """One explicitly scoped search. A correction supersedes the whole loop."""
        g = self.grant
        path = g.search
        goal = s.direct_request(self.goal)
        if self.teaching:
            raise Refused("You're in control. Ask for a hint or enable steering first.")
        if (
            not path
            or not g.disposable
            or not g.navigation
            or not g.control
            or g.inert
            or goal not in path.requests
            or self._live
            or not self.planner.capabilities.local
            or self.settings.route == Route.DEXTER
            or self.actions.expectation is None
        ):
            raise Refused("This search needs a local, verified navigation grant")
        self.desktop.overlay.clear()
        self.actions.forget_selection()
        visited = set()
        literal = path.literal(goal)
        steps = 0
        while True:
            self.actions._check(ticket)
            if self.gate.suspended:
                raise Refused("Search held for your next instruction")
            if p.op == Op.ASK:
                return Outcome("question", p.text, frame.seq, steps)
            if p.op == Op.STOP:
                return await self.stop()
            control = path.locate(frame)
            if not control:
                raise Refused("Navigation control changed. Select it again.")
            latest = await self.obs.fresh(after_ns=self.clock.now())
            self.actions._check(ticket)
            current = confirm_target(frame, latest, control)
            if not current or path.locate(latest) != current:
                raise Refused("Navigation control changed")
            if not path.same_view(frame, latest):
                raise Refused(
                    "The picture changed while I was looking. Check it before continuing."
                )
            if p.op == Op.OBSERVE:
                if literal:
                    raise Refused("The requested step has not been taken.")
                # A planner prediction alone cannot complete this request.
                hit = path.complete(goal, latest)
                self.trace.add(
                    "goal_check", ticket.epoch, frame=latest.seq, matched=hit, steps=steps
                )
                if not hit:
                    raise Refused("I couldn't verify that destination. Please check the view.")
                return Outcome(
                    "verified", "Found and checked the requested view", latest.seq, steps
                )
            if steps >= path.limit:
                raise Refused("Search limit reached. Try a narrower request.")
            if p.op not in (Op.CLICK, Op.CHORD) or resolve(frame, p) != control:
                raise Refused("Only navigation on the selected control is available")
            decision = self._policy(latest, p, current, navigating=True)
            if decision.verdict != Verdict.ALLOW:
                raise Refused(decision.why)
            signature = (current.value, latest.digest, p.point, p.keys)
            if signature in visited:
                raise Refused("That would repeat the same step. Try a new direction.")
            visited.add(signature)
            transition = await self.actions.execute(ticket, latest, current, p, require_effect=True)
            if not transition.verified or transition.steps != 1:
                raise Refused("No new position was verified. I won't repeat the step.")
            steps += 1
            progress.steps, progress.frame = steps, transition.frame
            self.trace.add("navigation", ticket.epoch, step=steps, frame=transition.frame)
            if literal:
                return Outcome("verified", f"Moved {literal} one step", transition.frame, steps)
            # A time ruler can react before the new picture appears. Require
            # a post-transition observation after the host settling interval.
            await self.clock.sleep(max(path.settle_seconds, self.actions.pace))
            self.actions._check(ticket)
            frame = await self.obs.fresh(after_ns=self.clock.now())
            self.actions._check(ticket)
            if self.gate.suspended or not path.locate(frame):
                raise Refused("Check the selected control before continuing")
            p = await self._plan(
                replace(self._request(self.goal, frame), feedback=f"Verified steps {steps}"),
                ticket.epoch,
            )

    async def _apply(
        self,
        ticket: Ticket,
        observed: Frame,
        p: Proposal,
        reference: Reference | None = None,
        *,
        read_start_ns: int,
        observed_scene: int,
    ):
        self.actions._check(ticket)
        if reference and not reference.agrees(p):
            raise Refused("The proposal did not match your pointing. I held it.")
        if p.op == Op.STOP:
            return await self.stop()
        if p.op == Op.ASK:
            return Outcome("question", p.text)
        if p.op == Op.CLEAR:
            self.desktop.overlay.clear()
            return Outcome("cleared", "Cue cleared")
        # The latest in-flight capture might precede a change made while
        # the planner was working. Require both controls and pixels to be
        # observed after the answer. Dispatch has its own final checks.
        now = self.clock.now()
        # Only a direct, stationary native slider may use the unspent
        # part of its first observation wait. Include planning in the
        # shared allowance. Never borrow time from preflight or verification.
        remaining = min(read_start_ns + 2 * READ_TIMEOUT_MS * MS, ticket.expires_ns) - now
        if (
            remaining > READ_TIMEOUT_MS * MS
            and observed.mode == "mac"
            and getattr(self.desktop, "native", False)
            and self.settings.route == Route.AX
            and not self.teaching
            and self.gate.enabled
            and p.op == Op.ADJUST
            and not p.continuous
            and not reference
        ):
            latest = await self.obs.fresh(after_ns=now, timeout=remaining / SECOND)
            self.actions._check(ticket)
            elapsed = self.clock.now() - now
            if elapsed > READ_TIMEOUT_MS * MS:
                # Reject even a change that reverted during the decision.
                if (
                    elapsed > remaining
                    or observed_scene != self.timeline.scene
                    or not latest.focused
                    or self.gate.suspended
                ):
                    raise Refused("The view changed while waiting. Check the window first.")
                self.trace.add("shared_read", ticket.epoch, frame=latest.seq)
        else:
            latest = await self._question_read(now)
        self.actions._check(ticket)
        if p.op == Op.OBSERVE:
            names = ", ".join(c.name for c in latest.controls if c.name)[:240]
            return Outcome("observed", names or "Window visible", latest.seq)
        if p.op == Op.WAIT:
            seen = await self.obs.until(lambda f: bool(f.find(p.target)), latest.ns, 1.5)
            if not seen:
                raise Refused("That control didn't appear")
            return Outcome("verified", "Control visible", seen.seq)
        if p.op == Op.HANDOFF or (
            s.content(self.goal) is None and s.HANDOFF.search(s.clause(self.goal))
        ):
            self._relinquish()
            return self._recap(latest)
        if (p.op == Op.DRAG or reference) and observed.digest != latest.digest:
            raise Refused("The indicated surface changed")
        original = resolve(observed, p)
        target = None if p.op == Op.FOCUS else confirm_target(observed, latest, original)
        if target is not None and resolve(latest, p) != target:
            raise Refused("That target is no longer unique. Please choose it again.")
        if p.op == Op.POINT and target and (self.teaching or s.SHOW.search(s.clause(self.goal))):
            # A pointer request in instruction mode is rendered as ink only.
            # No movement, click, focus change or mutation is allowed here.
            self.trace.add("point_as_cue", ticket.epoch, frame=latest.seq)
            p = p.model_copy(update={"op": Op.ANNOTATE})
        if p.op == Op.ANNOTATE:
            named = s.slider_names(s.clause(self.goal), latest)
            if named and (not target or named != [target.name]):
                raise Refused("The suggested control didn't match your request")
        decision = self._policy(latest, p, target, reference)
        if decision.verdict == Verdict.REVIEW:
            if self.settings.route == Route.DEXTER:
                raise Refused("Use a verified control for this action")
            latest, target, ticket = await self._review(ticket, latest, p, target, decision)
        elif decision.verdict != Verdict.ALLOW:
            if decision.verdict == Verdict.PREVIEW and target:
                self.actions.show(latest, target, "Your turn")
            raise Refused(decision.why)
        if p.op == Op.FOCUS:
            return await self._focus(ticket, p)
        if p.op == Op.ANNOTATE:
            message = "Highlighted. You can do it, or ask me."
            if target and target.role == Role.CANVAS and p.point and not p.target:
                # A pixel inside a canvas is a location, not the whole
                # control. The hint retires on the first changed picture.
                if not latest.digest or latest.digest != observed.digest:
                    raise Refused("The picture changed. Ask for a fresh hint.")
                target = None
            if target:
                self.actions.remember(target, taught=self.teaching)
                caption = (
                    target.name
                    + (
                        "  ·  Scroll value"
                        if target.number and target.number.wheel
                        else "  ·  Number field"
                        if target.stepper or target.number
                        else "  ·  Drag to adjust"
                    )
                    if target.role == Role.SLIDER
                    else target.name
                )
                self.actions.show(latest, target, caption)
            elif p.point and not p.target:
                x, y = latest.surface.to_screen(p.point)
                rect = Rect(x - 10, y - 10, 20, 20)
                if not latest.surface.bounds.encloses(rect):
                    raise Refused("The hint would be outside this window.")
                caption = "Suggested location"
                path = self.grant.search
                if path and path.caption:
                    hint = path.caption(latest, (x, y)) if path.locate(latest) else None
                    if not hint:
                        raise Refused("I couldn't verify the suggested location.")
                    caption = hint
                    message = "Highlighted. " + hint
                self.actions.remember(None)
                self.desktop.overlay.draw(
                    Mark(
                        latest.surface,
                        rect,
                        caption,
                        digest=latest.digest,
                    )
                )
            else:
                raise Refused("I couldn't identify one matching control")
            return Outcome("shown", message, latest.seq)
        if p.op == Op.RESTORE and not s.slider_names(s.clause(self.goal), latest):
            if not self.actions.refers_to(target):
                raise Refused("Which property should I restore? Please name it.")
        if p.op == Op.ADJUST and p.continuous:
            gap_allowed = bool(
                target
                and target.stepper
                and self.grant.disposable
                and target.name in self.grant.two_point_gaps & self.grant.number_fields
                and s.amount_in(s.clause(self.goal)) is None
            )
            self._emit("motion", active=True, epoch=ticket.epoch, gap_allowed=gap_allowed)
            try:
                return await self.actions.execute(
                    ticket, latest, target, p, gap_allowed=gap_allowed
                )
            finally:
                self._emit("motion", active=False, epoch=ticket.epoch)
        return await self.actions.execute(
            ticket,
            latest,
            target,
            p,
            reviewed=decision.verdict == Verdict.REVIEW,
            require_effect=bool(self.grant.drawing_tools) and p.op in (Op.CLICK, Op.DRAG),
        )

    def _relinquish(self) -> int:
        epoch = self.gate.relinquish()
        self.teaching = True
        self.actions.clear_referent()
        self.desktop.overlay.clear()
        self.trace.add("handoff", epoch)
        return epoch

    def handoff(self) -> Awaitable[Outcome]:
        """Drop authority before returning to the UI. Await only the optional recap."""
        if self._closed or not self.grants:
            raise Refused("No window is connected")
        epoch = self._relinquish()
        self._cancel_tasks()
        generation = self._generation
        self._rest("You have control.")
        return self._finish_handoff(epoch, generation)

    async def _finish_handoff(self, epoch: int, generation: int) -> Outcome:
        if self.gate.epoch != epoch or self._generation != generation:
            return Outcome("handoff", "Control returned. The session changed.")
        if self.gate.paused:
            return Outcome("handoff", "You have control. Observation is paused.")
        try:
            frame = await self.obs.fresh(after_ns=self.clock.now())
        except Refused:
            frame = None
        if (
            self.gate.epoch != epoch
            or self._closed
            or not self.teaching
            or self._generation != generation
        ):
            return Outcome("handoff", "Control returned. The session changed.")
        if frame is None or not frame.focused:
            result = Outcome("handoff", "You have control. I couldn't check the last changes.")
        else:
            result = self._recap(frame)
        self._rest(result.message)
        return result

    def _recap(self, frame: Frame) -> Outcome:
        text, c, caption = recap(self.actions.history, frame)
        if not c and not self.actions.history:
            c = frame.find(self.actions.last_target, Role.SLIDER)
            if c:
                caption = "Your turn  ·  " + c.name
        self.actions.remember(c)
        if c and frame.focused:
            self.desktop.overlay.draw(
                Mark(
                    frame.surface,
                    c.rect,
                    caption,
                    style="summary",
                    reading=(c.value, c.precision),
                    owner=c.identity,
                    column=ink.column(frame, c),
                )
            )
        return Outcome("handoff", text, frame.seq)

    def _read_slider(self, frame: Frame):
        watch, step = self._practice, self.step
        if not watch or not step:
            return
        if (
            not self.teaching
            or self.gate.enabled
            or self.gate.epoch != watch.epoch
            or self.gate.paused
            or self.desktop.fence != watch.fence
        ):
            self._set_step(None)
            return
        reading = watch.observe(frame, self.clock.now())
        if reading is None:
            self._set_step(
                replace(step, reading="", advice="Check this step again for a fresh hint.")
            )
        elif step.reading != reading:
            self._set_step(replace(step, reading=reading), practice=watch)
            self.trace.add("guide_reading", self.gate.epoch, frame=frame.seq, stable=bool(reading))

    def _set_step(self, step: guidance.Step | None, *, practice: guidance.Practice | None = None):
        self._practice = practice
        self.obs.practicing = practice is not None
        before = self.step
        self.step = step
        if before is not None or step:
            self._emit("guide", **(step.event() if step else {"active": False}))

    def _revoke_edit(self, token: str):
        if self.step and self.step.edit and self.step.edit.token == token:
            self._set_step(replace(self.step, edit=None))

    async def _question_read(self, after_ns: int = -1, *, tour: bool = False) -> Frame:
        # A tour or a disarmed native guide can wait for a discarded image
        # and a fresh one. Never extend frame age, ticket or input deadlines.
        if (tour or (self.teaching and not self.gate.enabled)) and getattr(
            self.desktop, "native", False
        ):
            return await self.obs.fresh(after_ns=after_ns, timeout=2.7)
        return await self.obs.fresh(after_ns=after_ns)

    async def _explore(
        self,
        guide: guidance.Guide,
        ticket: Ticket,
        observed: Frame,
        mark: Mark | None = None,
        prior: guidance.Step | None = None,
        watching: guidance.Practice | None = None,
        options: explore.Options | None = None,
    ) -> Outcome:
        """The tour has no planner, edit token, dispatch or text extraction path."""
        tour = guide.tour
        if not tour or self.clock.now() >= self._budget_end_ns:
            raise Refused("The session has ended.")
        if not tour.anchors:
            tour = tour.start(observed, guidance.LIMIT, mark)
            guide = replace(guide, parts=tour.names, tour=tour)
        if options:
            options.check(observed, self.clock.now())
        before = tour.find(observed, guide.index)
        latest = await self._question_read(observed.ns, tour=True)
        self.actions._check(ticket)
        if options:
            options.check(latest, self.clock.now())
        current = tour.find(latest, guide.index)
        if confirm_target(observed, latest, before) != current:
            raise Refused("That control changed. Ask me to show you around again.")
        if (
            prior
            and prior.guide.tour
            and prior.guide.tour.find(latest, prior.guide.index) != current
        ):
            raise Refused("The highlighted control changed. Start a fresh tour.")
        advice = tour.hint.explain(current) if tour.hint else window_tour.explain(current)
        self.actions._check(ticket)
        self.actions.show(latest, current, current.name)
        self.actions.remember(current, taught=self.teaching)
        self.trace.add("suggested", ticket.epoch, frame=latest.seq, reviewable=False)
        if prior:
            # Keep the person's place, never a pending change or provider copy.
            practice = None
            if watching and self.teaching and not self.gate.enabled:
                practice = watching.after_explanation(latest, current, ticket, self.clock.now())
            self._set_step(replace(prior, advice=advice), practice=practice)
            return Outcome(
                "guided",
                "Here’s the highlighted control. You’re still on the same step.",
                latest.seq,
            )
        self._set_step(guidance.Step(guide, advice, "Explored a control"))
        if options:
            return Outcome(
                "guided", "Here’s the control. This highlight makes no edit.", latest.seq
            )
        if tour.hint:
            return Outcome("guided", "Hint only. You can try the slider yourself.", latest.seq)
        if mark is not None:
            return Outcome("guided", "Here’s the highlighted control.", latest.seq)
        message = (
            "Choose Next control to look around."
            if guide.index + 1 < guide.total
            else "That’s the last control in this tour."
        )
        return Outcome("guided", message, latest.seq)

    async def _advise(self, guide: guidance.Guide, ticket: Ticket, observed: Frame) -> Outcome:
        """Suggestions have no dispatch path, even in a control session."""
        request = replace(
            self._request(guide.current, observed),
            guided=True,
            learn=guide.learn,
            # Independent clauses get a clean observation. Carry suggestions
            # only when continuing the same open-ended goal.
            history=guide.context,
            last_target="",
            last_change="",
        )
        proposal = await self._plan(request, ticket.epoch)
        self.actions._check(ticket)
        latest = await self._question_read(self.clock.now())
        self.actions._check(ticket)
        if not latest.focused:
            raise Refused("Focus your selected window and ask again.")
        if guide.learn and proposal.op == Op.INSERT:
            proposal = Proposal(
                op=Op.ASK, text="Would you like help finding a tool or a text area?"
            )
        usable = proposal.op in (Op.POINT, Op.ANNOTATE, Op.CLICK, Op.INSERT, Op.ADJUST)
        target = None
        edit = None
        if usable:
            target = confirm_target(observed, latest, resolve(observed, proposal))
            if target is not None and (
                not target.enabled
                or not latest.surface.bounds.encloses(target.rect)
                or not target.name
                or resolve(latest, proposal) != target
            ):
                raise Refused("I need one visible, available control.")
            if target is None and (not proposal.point or proposal.target):
                raise Refused("I couldn't identify one matching control.")
        conflict = guidance.mismatch(guide.current, proposal, target, latest)
        signature = guidance.fingerprint(latest, proposal)
        repeated = signature in guide.seen
        question = repeated or conflict or proposal.op == Op.ASK
        if repeated:
            target = None
            usable = False
            advice, model = (
                "That would repeat the last suggestion. What should we try instead?",
                False,
            )
        elif conflict:
            target = None
            usable = False
            advice, model = (
                "I couldn't match that change. Which control and direction do you want?"
                if proposal.op == Op.ADJUST
                else "I couldn't match that request to one control. What should it do?",
                False,
            )
        else:
            advice, model = guidance.advice(proposal, target)
        if target:
            # Show a locally rendered cue only. The planner cannot supply
            # the approval label or the values bound to an edit.
            if not self.teaching and self.gate.enabled and self.settings.route == Route.AX:
                candidate = guidance.make_edit(
                    guide, latest, ticket, self.clock.now(), proposal, target
                )
                if candidate:
                    decision = self._policy(
                        latest, proposal, target, instruction=candidate.instruction
                    )
                    if decision.verdict == Verdict.ALLOW:
                        edit = candidate
            self.actions._check(ticket)
            self.actions.show(latest, target, target.name)
            self.actions.remember(target, taught=self.teaching)
        elif usable and proposal.point:
            # A visual hint can never be promoted to an input action.
            if not latest.digest or observed.digest != latest.digest:
                raise Refused("The picture changed. Ask for a fresh hint.")
            x, y = latest.surface.to_screen(proposal.point)
            rect = Rect(x - 10, y - 10, 20, 20)
            if not latest.surface.bounds.encloses(rect):
                raise Refused("The hint would be outside this window.")
            self.desktop.overlay.draw(
                Mark(latest.surface, rect, "Suggested location", digest=latest.digest)
            )
        self.actions._check(ticket)
        record = "Suggested " + (guidance.plain(target.name) if target else "a manual step")
        practice = None
        if (
            target
            and self.teaching
            and not self.gate.enabled
            and self.settings.local_only
            and self.planner.capabilities.local
            and not self._live
            and not self.obs.serial
            and self.settings.route == Route.AX
        ):
            practice = guidance.Practice.start(
                guide, latest, ticket, self.clock.now(), proposal, target
            )
        options = None
        if question and not self._live and control_snapshot(observed) == control_snapshot(latest):
            options = explore.Options.offer(
                latest, ticket, self.clock.now() + guidance.LIFETIME, words=s.normal(guide.current)
            )
        self._set_step(
            guidance.Step(
                guide,
                advice,
                record,
                edit,
                from_model=model,
                question=question,
                fingerprint=signature,
                explore=options,
            ),
            practice=practice,
        )
        self.trace.add("suggested", ticket.epoch, frame=latest.seq, reviewable=bool(edit))
        if question:
            return Outcome(
                "guided",
                "Answer in your own words or choose a topic. A topic only highlights a control."
                if options
                else "Answer the guide or choose End guide. Replies never approve an edit.",
                latest.seq,
            )
        return Outcome("guided", "Suggestion ready. You decide what happens next.", latest.seq)

    async def apply_step(self, token: str) -> Outcome:
        """The trusted host must present the exact local preview for one click.

        Consuming a token starts a new, short ticket. No planner calls, retry,
        approval reuse, typed or spoken acceptance, or automatic next step.
        """
        step = self.step
        # Trace only closed stage codes. A refusal can embed private host
        # data. No document state, user text or capability goes in the log.
        stage = ""
        if (
            not step
            or not (edit := step.edit)
            or not isinstance(token, str)
            or not token.isascii()
            or not secrets.compare_digest(token, edit.token)
        ):
            stage = "choice"
        elif self._active or self._revoked_step == token:
            stage = "interrupted"
        elif self._closed or self.gate.paused or self.teaching or not self.gate.enabled:
            stage = "authority"
        elif self.clock.now() >= edit.expires_ns:
            stage = "expired"
        elif edit.epoch != self.gate.epoch or self.desktop.fence != edit.fence:
            stage = "revision"
        if stage:
            self.trace.add("suggestion_held", self.gate.epoch, stage=stage)
            if isinstance(token, str):
                self._revoke_edit(token)
            return Outcome("held", "That suggestion is no longer active. Check the step again.")
        self._cancel_tasks()
        self._speech_after_ns = self.clock.now()
        self.desktop.overlay.clear()
        self._active = actor = asyncio.current_task()
        self.goal = edit.instruction
        stage = "ticket"
        self.obs.busy = True
        self.obs.wake()
        try:
            ticket = self.gate.begin(self.grant.surface, 5_000, expected_epoch=edit.epoch)
            ticket = replace(ticket, expires_ns=min(ticket.expires_ns, edit.expires_ns))
            self._phase(Phase.WORKING, "Checking the control again…")
            stage = "observation"
            frame = await self.obs.fresh(after_ns=self.clock.now())
            self.actions._check(ticket)
            stage = "binding"
            target = edit.check(frame, ticket, self.clock.now())
            if self._revoked_step == token:
                stage = "interrupted"
                raise Refused("The suggestion was interrupted.")
            stage = "permission"
            decision = self._policy(frame, edit.proposal, target)
            if decision.verdict != Verdict.ALLOW:
                raise Refused("Please handle this step yourself.")
            stage = "execution"
            result = await self.actions.execute(ticket, frame, target, edit.proposal)
            if result.status == "stopped":
                # finish_brake owns the UI. Keep the verified prefix for
                # the original caller even if the receipt is still queued.
                return result
            self.actions._check(ticket)
            if result.verified:
                self._set_step(
                    replace(
                        step,
                        advice=result.message,
                        applied=True,
                        edit=None,
                        record="Verified " + guidance.plain(target.name),
                    )
                )
        except asyncio.CancelledError:
            if self._active is actor:
                self.gate.brake("cancelled")
                self._rest("Stopped")
                raise
            return Outcome("stopped", "Superseded")
        except Uncertain as err:
            self.gate.brake("uncertain")
            result = (
                err.outcome if isinstance(err, InterruptedText) else Outcome("uncertain", str(err))
            )
        except Refused as err:
            self.trace.add("suggestion_held", self.gate.epoch, stage=stage)
            result = Outcome("held", str(err))
        except Exception:
            self.gate.brake("host")
            self._rest("Stopped after an unexpected host failure")
            raise
        finally:
            if self._active is actor:
                self._active = None
                self.goal = ""
        if self.gate.epoch != edit.epoch + 1 and not self.gate.paused:
            return Outcome("stopped", "Superseded")
        if not result.verified:
            self.actions.clear_referent()
        self._rest(result.message)
        self.trace.add("outcome", self.gate.epoch, status=result.status, steps=result.steps)
        return result

    async def show_option(self, menu_id: str, number: int) -> Outcome:
        """A UI selection names a question and a slot. It carries no executable text."""
        if type(menu_id) is not str or type(number) is not int or not 1 <= number <= 3:
            return Outcome("held", "Choose an available topic.")
        options = self.step.explore if self.step and self.step.question else None
        if not options:
            return Outcome("held", "Choose a current topic or ask for a new guide.")
        if menu_id != options.id or number > len(options.titles):
            reason = "choice"
        elif options.fence != self.desktop.fence:
            reason = "intervention"
        elif options.epoch != self.gate.epoch:
            reason = "revision"
        elif self.clock.now() >= options.expires_ns:
            reason = "timeout"
        else:
            reason = ""
        if reason:
            self.trace.add("topic_retired", self.gate.epoch, stage=reason)
            return Outcome("held", "Choose a current topic or ask for a new guide.")
        return await self.command(
            f"Show option {number}", expected_epoch=options.epoch, _menu_id=menu_id
        )

    async def command(
        self,
        text: str,
        *,
        cue_ns: int | None = None,
        cues: tuple[WordCue, ...] = (),
        _prior: str = "",
        _spoken: bool = False,
        expected_epoch: int | None = None,
        _prepared: Prepared | None = None,
        _menu_id: str | None = None,
    ) -> Outcome:
        """Submit concurrently. A newer request invalidates a stalled older one.

        A caller basing a follow-up on an earlier observation can bind the
        observed epoch. This condition can only narrow the dispatch grant.
        """
        epoch = self.gate.epoch if expected_epoch is None else expected_epoch
        if epoch != self.gate.epoch:
            return Outcome("ignored", "Control changed during this request")
        if self._closed or not self.grants:
            return Outcome("disconnected", "Select a window first")
        if not text.strip() or len(text) > 4096:
            return Outcome("held", "Enter a short instruction")
        self._speech_after_ns = self.clock.now()
        signal = s.local_signal(text, moving=bool(self.actions.moving))
        appearance = ink.edit(text)
        if (
            self._audio_token is not None
            and not self._active
            and (
                not _spoken
                or appearance
                or signal
                or s.normal(text)
                in (
                    "earlier sample",
                    "later sample",
                    "back to cue",
                    "correct to cue",
                    "restore the cue",
                )
            )
        ):
            self._end_turn("unused")
            self.obs.busy = False
        if signal in ("stop", "pause", "there", "cancel", "cancel task"):
            return await self.stop("cancel" if signal.startswith("cancel") else signal, cue_ns)
        if signal == "resume":
            return await self.resume(expected_epoch=epoch)
        if signal in ("end session", "disconnect"):
            await self.disconnect()
            return Outcome("disconnected", "Disconnected")
        if signal in ("mute", "unmute"):
            self.mic(signal == "unmute")
            return Outcome("microphone", self.notice)
        if signal in ("clear", "clear cue", "clear overlay"):
            self._set_step(None)
            # A late highlight or handoff hint must not undo a deliberate clear.
            self._generation += 1
            if self._draft:
                self._draft.cancel()
                self._draft = None
            if self._active and (
                guidance.is_guide(self.goal)
                or (s.SHOW.search(s.clause(self.goal)) and s.content(self.goal) is None)
            ):
                await self.stop("cancel")
            self.desktop.overlay.clear()
            self._prepared = None
            self._provisional = None
            return Outcome("cleared", "Cue cleared")
        if s.asks_for_control_back(text) and not guidance.is_guide(text):
            return await self.handoff()
        if self.gate.paused:
            return Outcome("paused", "Resume explicitly before giving another instruction")
        guide = None
        # While the guide waits, ordinary answers can only refine a
        # suggestion. Even a complete command is never dispatched as input.
        # An explicitly tagged late reply cannot become a new command.
        prompted = self.step is not None and self.step.question
        options = None
        position = guidance.option_number(text)
        if position or _menu_id is not None:
            options = self.step.explore if prompted else None
            if (
                not options
                or not 1 <= position <= len(options.titles)
                or options.epoch != epoch
                or self.clock.now() >= options.expires_ns
                or (
                    _menu_id is not None
                    and (_menu_id != options.id or options.fence != self.desktop.fence)
                )
            ):
                self.trace.add("topic_retired", self.gate.epoch, stage="selection")
                return Outcome("held", "Choose a current topic or ask for a new guide.")
            # An ordinal reply is a new read-only request. The native fence
            # may advance on typing. An actual button must still have its
            # original fence. Both require the same currently observed controls.
            tour = options.tour(position)
            guide = guidance.Guide(tour.names, tour=tour)
        elif guidance.ANSWER.match(text) or (
            prompted and not guidance.is_guide(text) and not signal and not appearance
        ):
            if not self.step or not self.step.question:
                return Outcome("held", "There’s no open question. Start a new guide.")
            try:
                guide = self.step.guide.answer(text)
            except Refused as err:
                if len(self.step.guide.clarifications) >= 2:
                    self._set_step(None)
                    self.desktop.overlay.clear()
                return Outcome("question", str(err))
        elif guidance.is_guide(text):
            words = s.normal(text)
            if (
                words in window_tour.MORE
                and self.step
                and self.step.guide.tour
                and self.step.guide.total > 1
            ):
                words = "next control"
            if words in guidance.END:
                if self._active:
                    return await self.stop("cancel")
                if self.step and self.step.guide.tour:
                    self.actions.remember(None)
                self._set_step(None)
                self.desktop.overlay.clear()
                return Outcome("cleared", "Guide closed.")
            if words in guidance.NEXT | guidance.REFRESH:
                if not self.step:
                    return Outcome("held", "Tell me what you want to do with “Help me…”")
                step = self.step
                if step.question:
                    return Outcome("held", "Answer the question first or choose End guide.")
                guide = step.guide
                if words in guidance.NEXT:
                    guide = (
                        None
                        if step.applied and len(guide.parts) == 1
                        else guide.advance(step.record, step.fingerprint)
                    )
                elif step.applied:
                    return Outcome("held", "Already applied. Choose Next step or End guide.")
                if guide is None:
                    self._set_step(None)
                    self.desktop.overlay.clear()
                    if step.guide.tour:
                        self.actions.remember(None)
                        return Outcome(
                            "cleared", "Tour finished. You can ask about any visible control."
                        )
                    return Outcome("cleared", "End of the guide. Check the result in your window.")
            else:
                try:
                    guide = guidance.Guide.start(text)
                except Refused as err:
                    self._set_step(None)
                    return Outcome("question", str(err))
        if appearance and not guide:
            mark = self.desktop.overlay.mark
            if (
                not mark
                or mark.provisional
                or self._active
                or self._draft
                and not self._draft.done()
            ):
                return Outcome("held", "Show a control first, then change its cue.")
            try:
                frame = await self.obs.fresh(after_ns=self.clock.now())
            except Refused:
                return Outcome("held", "The cue is no longer visible.")
            if (
                self.gate.epoch != epoch
                or self.desktop.overlay.mark is not mark
                or not frame.focused
                or frame.surface != mark.surface
            ):
                return Outcome("held", "The cue has changed. Ask to see it again.")
            self.desktop.overlay.draw(ink.revised(mark, appearance))
            self.trace.add("cue_updated", epoch, frame=frame.seq)
            return Outcome("shown", "Cue updated", frame.seq)
        if signal in ("slower", "faster"):
            self.actions.pace = max(
                0.08, min(0.7, self.actions.pace * (1.35 if signal == "slower" else 0.75))
            )
            self._emit("pace", seconds=self.actions.pace)
            return Outcome("pace", f"Pause about {self.actions.pace * 1000:.0f} ms after each step")
        if s.normal(text) in ("earlier sample", "later sample"):
            return await self.correct(later=s.normal(text) == "later sample")
        if s.normal(text) in ("back to cue", "correct to cue", "restore the cue"):
            return await self.correct()
        if s.normal(text) in s.CONTINUE:
            if self.actions.renew():
                return Outcome("renewed", "Continuing briefly")
            if self.actions.moving and self.gate.suspended:
                # A late renewal cannot restart a completed or expired gesture.
                return await self.stop("pause", cue_ns)

        narrowed = s.narrow_size(
            text,
            _prior
            or (s.relative_size(self.goal) if self._active and not self.actions.moving else ""),
        )
        # Resolve a pronoun only against the immediately preceding verified
        # edit. An attempted edit, even one that times out before input, makes
        # any older property ambiguous. Named undo keeps its own history.
        if self._active or s.content(text) is not None or not s.UNDO.search(s.clause(text)):
            self.actions.clear_referent()
        # Bind the question before replacing the old cue. A retired name alone
        # cannot revive it. Both observations still have to agree on identity.
        cue = None
        prior = None
        watching = None
        if guide and guide.tour and guide.tour.about_cue and not self._active:
            cue = self.desktop.overlay.mark
            if self.step and not self.step.question:
                prior = replace(self.step, edit=None, reading="", from_model=False, advice="")
                watching = self._practice
        self._cancel_tasks(keep_primed=_spoken)
        self._active = asyncio.current_task()
        actor = self._active
        progress = _SearchProgress()
        self.obs.busy = True
        self.obs.wake()
        self.goal = ("Reply to guide " + text) if guide and not guidance.is_guide(text) else text
        clause = s.clause(text)
        if guide or (
            s.SHOW.search(clause) and not s.repeats_hint(clause) and s.content(text) is None
        ):
            # A different question retires the old pronoun even if the new
            # model request fails, times out or is interrupted.
            self.actions.remember(None)
            self.desktop.overlay.clear()
        self._provisional = None
        if self.desktop.overlay.mark and self.desktop.overlay.mark.provisional:
            self.desktop.overlay.clear()
        if (
            not guide
            and s.DELEGATE.search(s.normal(text))
            and self.grant.control
            and not self.gate.enabled
        ):
            # Teaching handoff is sticky. Re-arm only from a trusted UI call.
            self._active = None
            self.obs.busy = False
            self.goal = ""
            return Outcome("held", "Enable control locally to delegate again")
        try:
            ticket = self.gate.begin(
                self.grant.surface, int(self.settings.lease_seconds * 1000), expected_epoch=epoch
            )
            if self._audio_shared:
                self._media_epoch = ticket.epoch
            self._phase(Phase.WORKING, "Looking at your window")
            self.trace.add(
                "intent", ticket.epoch, word_ns=cue_ns if cue_ns is not None else self.clock.now()
            )
            # Tours describe a current value or location. Both readings
            # must postdate the request, including a manual check again.
            read_start_ns = self.clock.now()
            if guide and guide.tour:
                frame = await self._question_read(read_start_ns, tour=True)
            else:
                frame = await self._question_read()
            observed_scene = self.timeline.scene
            self.actions._check(ticket)
            if guide and guide.tour:
                if _menu_id is not None and ticket.fence != options.fence:
                    raise Refused("This choice changed. Ask for a new guide.")
                result = await self._explore(guide, ticket, frame, cue, prior, watching, options)
            elif guide:
                result = await self._advise(guide, ticket, frame)
            else:
                if narrowed:
                    name, direction = narrowed
                    if not frame.find(name, Role.SLIDER):
                        raise Refused("Name one visible size control")
                    self.trace.add("narrowed", ticket.epoch)
                    self.goal = text = f"Make {name} {direction}"
                try:
                    reference = bind(text, frame, self.timeline, cues, cue_ns)
                except Refused as err:
                    self.trace.add("ambiguous", ticket.epoch)
                    result = Outcome("question", str(err))
                else:
                    if reference:
                        self.trace.add("reference", ticket.epoch, points=2 if reference.end else 1)
                    request = replace(self._request(text, frame), reference=reference)
                    if (
                        _prepared
                        and not narrowed
                        and not reference
                        and _prepared.text == text
                        and _prepared.scene == self.timeline.scene
                        and _prepared.fence == ticket.fence
                        and _prepared.epoch + 1 == ticket.epoch
                        and self.clock.now() < _prepared.expires_ns
                    ):
                        self.trace.add("draft_reused", ticket.epoch, frame=frame.seq)
                        proposal = _prepared.proposal
                    else:
                        frame, proposal = await self._decide(ticket, frame, request)
                    self.actions._check(ticket)
                    if self._series and s.direct_request(text) in dict(self._series.plan.requests):
                        if proposal.op != Op.OBSERVE or reference or self._live:
                            raise Refused("An observation request cannot act")
                        self.desktop.overlay.clear()
                        series = self._series
                        label = dict(series.plan.requests)[s.direct_request(text)]
                        seq = await series.follow(self.obs, self.gate, ticket, label, self._emit)
                        self.actions._check(ticket)
                        n = len(series.accepted)
                        result = Outcome("observed", f"{n} results observed", seq)
                    elif self.grant.search and s.direct_request(text) in self.grant.search.requests:
                        if reference:
                            raise Refused("Please indicate one destination at a time")
                        result = await self._navigate(ticket, frame, proposal, progress)
                    else:
                        result = await self._apply(
                            ticket,
                            frame,
                            proposal,
                            reference,
                            read_start_ns=read_start_ns,
                            observed_scene=observed_scene,
                        )
        except asyncio.CancelledError:
            if self._active is actor:
                self.gate.brake("cancelled")
                self._end_turn("cancelled")
                self._rest("Stopped")
                self._active = None
                self.goal = ""
                raise
            return progress.include(Outcome("stopped", "Superseded"))
        except Uncertain as err:
            self.gate.brake("uncertain")
            result = (
                err.outcome if isinstance(err, InterruptedText) else Outcome("uncertain", str(err))
            )
        except Refused as err:
            result = Outcome("held", str(err))
        except ModelError as error:
            self.gate.brake("provider")
            issue = model_issue(error)
            self.trace.add("provider_issue", self.gate.epoch, category=issue.value)
            result = Outcome("paused", issue.hint + " Check your window before resuming.")
        except (TimeoutError, ValueError, OSError):
            self.gate.brake("provider")
            result = Outcome("paused", "No valid proposal. Inspect the window before resuming.")
        except Exception:
            self.gate.brake("host")
            self._end_turn("failed")
            self._rest("Stopped after an unexpected host failure")
            self.goal = ""
            self._active = None
            raise
        result = progress.include(result)
        if self._active is actor:
            if not result.verified:
                self.actions.clear_referent()
            if result.status in ("question", "held", "uncertain"):
                # A preview is never a new teaching reference. Preserve a
                # known control through a denied edit only when it is the
                # same named cue and the user is still in teaching mode.
                name = self.actions.last_target
                mark = self.desktop.overlay.mark
                if not (
                    name
                    and self.teaching
                    and result.status == "held"
                    and mark
                    and mark.owner
                    and mark.owner[0] == name
                    and self.timeline.latest
                    and s.slider_names(s.clause(text), self.timeline.latest) == [name]
                ):
                    self.actions.remember(None)
                if result.status == "question":
                    self.desktop.overlay.clear()
            self._end_turn(result.status)
            self._active = None
            self.goal = ""
            self._rest(result.message)
            self.trace.add("outcome", self.gate.epoch, status=result.status, steps=result.steps)
        return result

    def set_control(self, enabled: bool):
        epoch = self.gate.epoch
        if self.gate.paused or (enabled and not self.grant.control):
            raise Refused("Window control unavailable")
        self._cancel_tasks()
        self.gate.configure(self.grant.surface, enabled, False, expected_epoch=epoch)
        self.actions.forget_selection(keep_taught=enabled and self.teaching)
        self.teaching = not enabled
        self._rest("Control enabled" if enabled else "You have control")
