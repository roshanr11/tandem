"""Bidirectional local runtime. Trusted parents grant windows once per process."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path

from . import protocol as p
from .adapters.base import ModelError
from .config import Profile, Provider
from .policy import Grant
from .session import Session, StopReceipt
from .steering import Address, Channel, local_signal, wait_for_phrase
from .timing import Event, WordCue, Words
from .types import Refused, Route

TRACES = frozenset(
    {
        "observation",
        "plan",
        "prefetch",
        "proposal",
        "late",
        "policy",
        "dispatch",
        "enqueue",
        "effect",
        "cue",
        "early_result",
        "invalidate",
        "brake",
        "ack",
        "cleanup",
        "settled",
        "correction",
        "handoff",
        "outcome",
        "renew",
        "speech_hold",
        "typing_hold",
        "reviewed",
        "review_changed",
        "reviewer",
        "step",
        "scope_lost",
        "suggestion_held",
        "suggestion_retired",
        "topic_retired",
        "pointer_row",
        "pointer_abort",
        "host_dispatch",
        "await_render",
        "text_held",
        "host_refused",
        "host_expired",
    }
)


class Service:
    """One session. A disconnected child cannot be silently reused."""

    def __init__(
        self,
        send: Callable[[p.Reply | p.Notice], None],
        profile: Profile,
        *,
        native_pipe: Path | None = None,
        desktop=None,
        grants: tuple[Grant, ...] = (),
        aliases: dict[str, Provider] | None = None,
        consequence=None,
        expectation=None,
    ):
        self.send = send
        self.profile = profile
        self.settings = profile.settings()
        self.planner = profile.planner.create()
        self.aliases = {"rules": Provider(), **(aliases or {})}
        self.desktop = desktop
        self.grants = grants
        self.consequence = consequence
        self.expectation = expectation
        self.native_pipe = native_pipe
        self.session: Session | None = None
        self.channel = Channel()
        self.barrier = 0
        self.closing = False
        self.opening = False
        self.changed = asyncio.Event()
        self._stop_intervals: set[str] = set()

    def emit(self, kind, data):
        if kind == "state" and data.get("phase") == "disconnected":
            self.closing = True
            self.changed.set()
        try:
            self.send(p.Notice(event=kind, data=data))
        except BrokenPipeError:
            if self.session:
                self.session.trace.unavailable.set()
            # Cleanup must still finish even if the other end vanished.
            if kind in ("host.input", "host.release", "host.capture"):
                raise

    def welcome(self):
        self.emit(
            "welcome",
            {
                "version": 1,
                "phase": "disconnected",
                "provider": asdict(self.planner.capabilities),
                "model": self.profile.planner.model,
                "profiles": sorted(self.aliases),
                "local_only": self.settings.local_only,
                "limit": self.settings.request_budget,
                "seconds": self.settings.session_seconds,
                "pace": self.settings.pace,
                "native": bool(self.native_pipe),
            },
        )

    def trace(self, event: Event):
        if self.native_pipe and event.kind in ("brake", "invalidate"):
            self.emit("host.epoch", {"epoch": event.epoch, "blocked": event.kind == "brake"})
        if event.kind == "frame":
            self.emit("observation", {"ns": event.ns, **event.data})
        if event.kind in TRACES:
            self.emit("trace", asdict(event))

    async def connect(self, a: p.Connect, fence, *, request_id: int | None = None):
        if self.opening or self.session or self.closing:
            raise Refused("Start a fresh session")
        request_id = self.barrier if request_id is None else request_id
        self.opening = True
        try:
            settings = replace(
                self.settings,
                request_budget=min(a.request_budget or 2000, self.settings.request_budget),
                session_seconds=min(a.session_seconds or 86400, self.settings.session_seconds),
            )
            if self.native_pipe:
                from .desktop.native import NativeDesktop

                if settings.route != Route.AX:
                    raise Refused("The Mac host requires accessibility control")
                surfaces = [w.surface() for w in a.windows]
                self.desktop = NativeDesktop(
                    surfaces,
                    self.native_pipe,
                    self.emit,
                    text=a.text,
                    fence=fence,
                    teaching_labels=a.teaching_labels,
                    local_sliders=a.local_sliders,
                )
                self.grants = tuple(
                    Grant(
                        surface,
                        control=a.control,
                        sliders=a.sliders,
                        editable=a.text,
                        focus=a.focus,
                        shortcuts=frozenset({("cmd", "down")}) if a.text else frozenset(),
                    )
                    for surface in surfaces
                )
            elif a.windows or not self.grants or not self.desktop:
                raise Refused("Select the private windows at launch")
            grants = [
                replace(
                    g,
                    control=a.control and g.control,
                    sliders=a.sliders and g.sliders,
                    editable=a.text and g.editable,
                    focus=a.focus and g.focus,
                    navigation=a.navigation and g.navigation,
                )
                for g in self.grants
            ]
            s = self.session = Session(
                self.desktop,
                self.planner,
                settings,
                pointer=self.profile.mouse(),
                consequence=self.consequence,
                expectation=self.expectation,
            )
            s.on_update = self.emit
            s.trace.notify = self.trace
            if self.native_pipe:
                self.desktop.record = s.trace.add
            # Publish the session before checking the reader's barrier. A stop
            # during construction either wins here or reaches the session gate.
            if request_id < self.barrier:
                raise Refused("Connection interrupted")
            frame = await s.connect(grants, consent=a.consent, teaching=a.local_sliders)
            if request_id < self.barrier or s.gate.paused:
                raise Refused("Connection interrupted")
            return {"frame": frame.seq, "window": frame.surface.window, **self.status()}
        except Exception:
            if self.session:
                await self.session.disconnect()
            raise
        finally:
            self.opening = False

    def status(self):
        s = self.session
        if s is None:
            return {"phase": "disconnected", "muted": True, "teaching": True}
        return {
            "phase": s.phase.value,
            "muted": s.muted,
            "teaching": s.teaching,
            "pace": s.actions.pace,
            "epoch": s.gate.epoch,
            "usage": s.usage,
            "provider": asdict(s.planner.capabilities),
        }

    def preempt(self, msg: p.Packet, ns: int) -> StopReceipt | None:
        """Called on the reader thread, before work is sent to asyncio."""
        s, a = self.session, msg.action
        if self.closing:
            return None
        if s and self.native_pipe and msg.fence >= self.desktop.fence:
            self.desktop.advance(msg.fence)
        cue = None
        reason = ""
        if isinstance(a, p.Halt):
            reason, cue = a.reason, a.cue_ns
        elif isinstance(a, p.Simple) and a.type == "disconnect":
            reason = "disconnect"
        elif isinstance(a, p.Command | p.Speech):
            if isinstance(a, p.Speech) and (
                not s or s.muted or a.source != "microphone" or a.interval in self._stop_intervals
            ):
                return None
            text = a.text
            if isinstance(a, p.Speech):
                address, text = self.channel.address(text, bool(s.actions.moving))
                if address != Address.COMMAND:
                    return None
            signal = local_signal(text, moving=bool(s and s.actions.moving))
            if isinstance(a, p.Speech) and wait_for_phrase(
                text, final=a.final, held=s.gate.suspended
            ):
                return None
            if signal in (
                "stop",
                "pause",
                "cancel",
                "cancel task",
                "there",
                "disconnect",
                "end session",
            ):
                reason = {"end session": "disconnect", "cancel task": "cancel"}.get(signal, signal)
                cue = a.start_ns if isinstance(a, p.Speech) else a.cue_ns
                if isinstance(a, p.Speech) and reason == "disconnect" and not a.final:
                    reason = "pause"
                elif isinstance(a, p.Speech):
                    self._stop_intervals.add(a.interval)
                    if len(self._stop_intervals) > 512:
                        self._stop_intervals = {a.interval}
        elif s and isinstance(a, p.Composing):
            s.composing(a.ns)
        elif s and isinstance(a, p.Onset):
            if self.channel.armed:
                s.voice_onset(a.ns)
        elif isinstance(a, p.Physical) and a.human:
            if (
                not s
                or self.opening
                or (s.gate.enabled and not s.gate.paused)
                or a.event in ("escape", "failure")
            ):
                reason = {"failure": "host", "escape": "escape"}.get(a.event, "takeover")
        if reason:
            # Connect and Stop can reach this reader before the loop handles
            # either. Fence older packets even if there is no session yet.
            self.barrier = max(self.barrier, msg.id)
            current = self.session
            if current:
                return current.brake_now(reason, cue_ns=cue, received_ns=ns)
        return None

    async def handle(self, msg: p.Packet, receipt: StopReceipt | None = None):
        a, s = msg.action, self.session
        if msg.id < self.barrier or self.closing:
            raise Refused("Superseded")
        if isinstance(a, p.Connect):
            return await self.connect(a, msg.fence, request_id=msg.id)
        if a.type == "status":
            return self.status()
        if a.type == "disconnect" or (receipt and receipt.reason == "disconnect"):
            await self.close()
            return {"status": "disconnected", "message": "Disconnected"}
        if s is None and msg.id == self.barrier:
            return {"status": "disconnected", "message": "No window is connected."}
        if not s or not s.grants:
            raise Refused("Connect first")
        if self.native_pipe and msg.fence < self.desktop.fence and not receipt:
            raise Refused("Obsolete command")
        if isinstance(a, p.Physical):
            # Record pointing and source even after authority was revoked.
            if a.point and not s.grant.surface.bounds.contains(a.point):
                raise Refused("Pointer outside scope")
            if a.point and abs(time.monotonic_ns() - a.ns) < 2_000_000_000:
                from .timing import Pointer

                s.timeline.pointers.append(
                    Pointer(a.ns, s.grant.surface, a.point, a.human, a.selected)
                )
            s.trace.add(
                "local_input",
                s.gate.epoch,
                source="human" if a.human else "agent",
                event=a.event,
                received_ns=a.ns,
            )
            if not receipt:
                return {}
        if receipt:
            if isinstance(a, p.Speech):
                if not a.final and local_signal(a.text, moving=False) in (
                    "disconnect",
                    "end session",
                ):
                    s._leaving = a.interval
                else:
                    s._seal(a.interval)
                s._emit(
                    "transcript", interval=a.interval, text=a.text, final=True, revision=a.revision
                )
            return asdict(await s.finish_brake(receipt))
        if self.opening:
            raise Refused("Wait for the selected window")
        if isinstance(a, p.Halt):
            return asdict(await s.stop(a.reason, a.cue_ns))
        if isinstance(a, p.ShowOption):
            return asdict(await s.show_option(a.id, a.number))
        if isinstance(a, p.ChooseSample):
            return asdict(await s.choose_sample(a.token, a.choice))
        if isinstance(a, p.ApplyStep):
            return asdict(await s.apply_step(a.token))
        if isinstance(a, p.Command):
            if local_signal(a.text, moving=bool(s.actions.moving)) == "unmute":
                raise Refused("Enable the microphone locally")
            return asdict(await s.command(a.text, cue_ns=a.cue_ns))
        if isinstance(a, p.Speech):
            if a.source != "microphone" or a.interval in self._stop_intervals:
                return {"status": "ignored"}
            words = Words(
                a.interval,
                a.revision,
                a.text,
                a.start_ns,
                a.end_ns,
                a.final,
                tuple(WordCue(c.word, c.ns) for c in a.cues),
            )
            return asdict(await s.hear(words, channel=self.channel, stable=a.stable))
        if isinstance(a, p.Microphone):
            self.channel = Channel(
                a.enabled,
                a.address == "hands_free",
                a.address == "dictation",
                a.address == "narration",
            )
            s.mic(a.enabled)
        elif isinstance(a, p.Control):
            s.set_control(a.enabled)
        elif isinstance(a, p.Pace):
            s.actions.pace = a.seconds
        elif isinstance(a, p.Answer):
            if not s.answer(a.nonce, a.accept):
                raise Refused("Approval is no longer current")
            return {"received": True}
        elif isinstance(a, p.Switch):
            if a.provider not in self.aliases:
                raise Refused("Select a configured provider")
            planner = self.aliases[a.provider].create()
            try:
                await s.switch(planner, consent=a.consent)
            except Exception:
                await planner.close()
                raise
            self.planner = planner
            self.channel = Channel()
            self.emit("provider", asdict(planner.capabilities))
        elif isinstance(a, p.Onset | p.Composing):
            return {"held": s.gate.suspended}
        elif a.type == "resume":
            return asdict(await s.resume())
        elif a.type == "correct":
            return asdict(await s.correct())
        elif a.type == "clear":
            return asdict(await s.command("clear cue"))
        elif a.type == "handoff":
            return asdict(await s.command("my turn"))
        return self.status()

    async def respond(self, msg, receipt):
        try:
            data = await self.handle(msg, receipt)
            self.send(p.Reply(reply=msg.id, ok=True, data=data))
        except Refused as err:
            self.send(p.Reply(reply=msg.id, ok=False, data={"message": str(err)}))
        except (ModelError, ValueError, TimeoutError, OSError):
            if self.session:
                self.session.interrupt("host")
            self.send(
                p.Reply(reply=msg.id, ok=False, data={"message": "Invalid or unavailable input"})
            )
        except Exception:
            if self.session:
                self.session.interrupt("host")
            self.send(
                p.Reply(reply=msg.id, ok=False, data={"message": "The host stopped unexpectedly"})
            )

    async def close(self):
        if self.closing:
            return
        self.closing = True
        try:
            if self.session:
                await self.session.disconnect()
            else:
                if self.desktop:
                    self.desktop.close()
                await self.planner.close()
        finally:
            self.changed.set()
