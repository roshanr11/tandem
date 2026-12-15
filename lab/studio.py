"""Use the Tandem practice bar with an editor, a spreadsheet or Night Passage in a private Linux desktop."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import math
import os
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication
from Xlib import X, display

from aftertouch.config import Profile, load
from aftertouch.desktop.x11 import XDesktop, surface_of
from aftertouch.policy import Grant
from aftertouch.session import Session
from aftertouch.speech import VoiceInput, VoskStream
from aftertouch.steering import Channel, asks_for_control_back, local_signal
from aftertouch.types import Phase, Refused, Route

from .environment import editor, require_isolated
from .panel import Backdrop, Panel


def application():
    require_isolated()
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    return app


class Desk:
    """Single-editor client. Widgets never post input on the planner's behalf."""

    def __init__(
        self,
        app,
        *,
        model=None,
        synthetic=False,
        inkscape=False,
        video=False,
        passage=False,
        sheet=False,
        exact_color=False,
        skip_missing=False,
        keep=False,
    ):
        self.app = app
        self.model = model
        self.synthetic = synthetic
        self.inkscape = inkscape
        self.video = video
        self.lens = None
        self.passage = passage
        self.sheet = sheet
        self.sheet_hint = ""
        self.sheet_shortcut = None
        self.exact_color = exact_color
        self.skip_missing = skip_missing
        self.keep = keep
        self.session: Session | None = None
        self.exit = asyncio.Event()
        self.attached = False
        self.tasks: set[asyncio.Task] = set()
        self.voice: VoiceInput | None = None
        self._opening: object | None = None
        self._decoder_lock = asyncio.Lock()
        self.loading = False
        self.closed = False
        self.generation = 0
        self.composing = False
        self.requested = threading.Event()
        self.error = None
        self.pump = None

    def show(self, surface, provider):
        self.surface = surface
        self.conn = display.Display()
        self.backdrop = Backdrop(surface.bounds)
        self.backdrop.show()
        self.backdrop.lower()
        scope = (
            "Gnumeric  /  Market"
            if self.sheet
            else "Kdenlive  /  Dawn"
            if self.video
            else "Night Passage"
            if self.passage
            else f"Inkscape  /  {surface.document.removesuffix(' - Inkscape')}"
            if surface.app == "Inkscape"
            else f"Cove  /  {surface.document.removesuffix(' — Cove')}"
        )
        self.panel = Panel(
            scope,
            provider,
            self.action,
            synthetic=self.synthetic,
            with_voice=bool(self.model),
            steering=self.passage,
            labels_only=self.sheet,
        )
        self.panel.show()
        self.app.processEvents()
        self.editor_id = int(surface.window)
        self.panel_id = int(self.panel.winId())
        self.panel.hint.setText("Alt + H  Connect    ·    Alt + Q  End")
        if self.sheet:
            from .sheet import SheetShortcut

            self.sheet_shortcut = SheetShortcut(self.conn, self.surface)
            self.panel.lesson_note.setText(
                "How many baskets did the market sell? Learn to total a column in Gnumeric."
            )
            self.panel.leave.setText("End practice")
            self.panel.leave.setToolTip("Close and discard this copy  ·  Alt + Q")
            self.panel.leave.setAccessibleDescription(self.panel.leave.toolTip())
            self.panel.message(
                "Connect to share toolbar and menu names only. This copy will be discarded."
            )
        elif self.passage:
            self.panel.entry.setPlaceholderText("Try “show me the next move”")
            self.panel.message("Connect for local hints. Steering and microphone start off.")
        elif self.video:
            self.panel.message(
                "New cut. Ctrl + S in Kdenlive keeps your work. Connect to explore the controls."
                if self.keep
                else "Practice cut. Connect to explore the controls. Closing discards this copy."
            )
        elif self.inkscape:
            self.panel.message(
                "New print. Ctrl + S in Inkscape keeps your work. Connect for color guidance."
                if self.keep
                else "Practice print. Connect for guidance on the sun’s fill. Closing discards this copy."
            )
        else:
            self.panel.message("Connect for local guidance. Sliders and microphone start off.")
        if not self.synthetic:
            self.focus(self.panel_id, initial=True)
            self.panel.delegate.setFocus()
        self.pump = asyncio.create_task(self.events())

    def focus(self, target, *, initial=False):
        """Return focus only between the bar and the same disposable document."""
        current = getattr(self.conn.get_input_focus().focus, "id", None)
        if not initial and current not in (self.panel_id, self.editor_id):
            raise Refused("Select the practice window first")
        window = self.conn.create_resource_object("window", target)
        if target == self.editor_id and surface_of(self.conn, window) != self.surface:
            raise Refused("Practice window changed")
        if current != target:
            window.set_input_focus(X.RevertToParent, X.CurrentTime)
            self.conn.sync()

    def bind(self, session: Session):
        self.session = session

        # The X watcher sets this before releasing any subsequent keys.
        # Consume before Qt drains the burst, never as a late command.
        def request(ns):
            session.composing(ns)
            self.requested.set()

        session.on_update = self.on_event
        if not self.sheet:
            session.desktop.compose = (self.panel_id, request)
            self.panel.show_pace(session.actions.pace)
        self.hint()

    def hint(self):
        self.panel.hint.setText(
            "F6  Ask   ·   Alt + H  Disconnect"
            if self.sheet_shortcut and self.sheet_shortcut.code
            else "Tools only   ·   No cell access"
            if self.sheet
            else "F2  Type     ·     Esc twice  Stop"
        )

    async def open(self, session):
        name = session.planner.capabilities.name
        self.show(session.desktop.allowed[0], "Local commands" if name == "rules" else name)
        self.bind(session)
        self.attached = True

    def sheet_bar(self):
        """A person's request to focus the UI never reopens a session."""
        if self.attached:
            self.action("compose")
        else:
            with contextlib.suppress(Refused):
                self.focus(self.panel_id)
                button = (
                    self.panel.delegate if self.panel.delegate.isVisible() else self.panel.leave
                )
                button.setFocus(Qt.FocusReason.ShortcutFocusReason)

    async def events(self):
        next_budget = 0
        try:
            while True:
                if self.sheet_shortcut:
                    self.sheet_shortcut.poll(self.sheet_bar)
                if self.requested.is_set():
                    self.action("compose")
                self.app.processEvents()
                if self.voice and not self.voice.terminated and not self.panel.mic.quiet:
                    if self.panel.mic.amplitude != self.voice.level:
                        self.panel.mic.amplitude = self.voice.level
                        self.panel.mic.update()
                if not self.panel.isVisible():
                    self.action("leave")
                    return
                if time.monotonic() >= next_budget:
                    self.budget()
                    next_budget = time.monotonic() + 1
                await asyncio.sleep(0.012)
        except Exception as exc:
            self.error = exc
            self.action("leave")

    def budget(self):
        if self.session and self.session.grants:
            u = self.session.usage
            remaining = max(0, u["session_limit"] - u["seconds"])
            duration = (
                f"{math.ceil(remaining / 60)}m" if remaining >= 60 else f"{math.ceil(remaining)}s"
            )
            self.panel.usage.setText(f"{u['limit'] - u['requests']} left   ·   {duration}")
            self.panel.usage.setAccessibleName(
                f"{u['limit'] - u['requests']} planner requests left, {duration} left"
            )

    def on_event(self, kind, data):
        p = self.panel
        if kind == "state":
            p.set_state(data["phase"], data["muted"], data["teaching"])
            if self._opening is not None and data["muted"] and data["phase"] != "disconnected":
                p.mic.opening()
                p.hands_free.setEnabled(False)
            self.budget()
            p.message(data["message"])
            if data["phase"] == "paused":
                self.generation += 1
            if data["phase"] == "disconnected":
                self.attached = False
                self.generation += 1
                p.hint.clear()
                if self.sheet and not self.exit.is_set():
                    # Returning the sheet to the person must leave it open.
                    p.delegate.hide()
                    p.lesson_note.setText(
                        self.sheet_hint
                        or "Keep working in Gnumeric. Tandem has stopped reading the toolbar."
                    )
                    p.message("End practice closes and discards this copy.")
                    p.hint.setText(
                        "F6  Bar   ·   Alt + Q  End"
                        if self.sheet_shortcut and self.sheet_shortcut.code
                        else "Guide disconnected"
                    )
                    p.appearance()
                else:
                    self.exit.set()
        elif kind == "guide":
            p.show_step(data)
        elif kind == "microphone":
            p.mic.set_mic(not data["muted"], self.synthetic)
        elif kind == "transcript":
            p.show_words(data["text"], data["final"])
        elif kind == "holding":
            if not self.composing:
                p.message("Holding while you speak")
        elif kind == "pace":
            p.show_pace(data["seconds"])
        elif kind == "motion" and data["active"] and self.session:
            p.message(
                "Say “right there” to hold the value, or “stop” to pause."
                if not self.session.muted
                else "Press F2 to hold the slider and type"
            )
        elif kind == "sample_offer":
            p.show_samples(data)
            p.hint.setText(
                "Alt + R  Choose a reading"
                if data["active"]
                else "F2  Type     ·     Esc twice  Stop"
            )

    def schedule(self, coroutine):
        async def handle():
            try:
                await coroutine
            except Refused as exc:
                self.panel.message(str(exc))
            except Exception as exc:
                if self.session and self.session.grants:
                    self.session.interrupt("host")
                self.panel.message("Stopped. The practice session needs to restart.")
                self.error = exc
                self.exit.set()

        task = asyncio.create_task(handle())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def compose(self):
        s = self.session
        if not s or not self.attached:
            return
        if not self.composing:
            self.generation += 1
            self.composing = True
            if s.actions.continuous and s.actions.moving:
                s.composing(time.monotonic_ns())
            elif s.step and s.step.edit:
                s.composing(time.monotonic_ns())
            elif s.phase == Phase.WORKING:
                self.schedule(s.finish_brake(s.brake_now("correction")))
            if self.voice or self._opening is not None:
                self.mute()
        # The Guide and Answer buttons can take keyboard focus even when
        # a draft is already active. Return subsequent typing to that draft.
        self.focus(self.panel_id)
        self.panel.entry.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if not self.panel.dirty:
            self.panel.entry.selectAll()
        if s.gate.suspended:
            self.panel.message("Held. Type “there” to finish or “keep going” to continue briefly.")
        elif self.panel.question:
            self.panel.message(
                "Type a reply. Return asks for a suggestion and never approves an edit."
            )
        elif self.panel.transcript:
            self.panel.message(
                "Edit the transcript to give a new instruction. An unchanged line won’t run twice."
            )

    def mute(self):
        pending = self._opening is not None
        self._opening = None
        if self.voice:
            self.voice.close()
            self.voice = None
        self.panel.flow.setText(self.provider_label)
        self.panel.mic.set_mic(False, self.synthetic)
        self.panel.hands_free.setEnabled(True)
        if pending:
            self.panel.message("Microphone setup cancelled. Mic off.")

    async def listen(self, attempt, hands_free):
        s = self.session

        def current():
            return (
                self._opening is attempt
                and s is self.session
                and s
                and s.grants
                and not self.exit.is_set()
            )

        stage = "model"
        try:
            if not current():
                return
            from aftertouch.cues import VOICE
            from aftertouch.speech import PRACTICE_WORDS

            from .printshop import COLOR_WORDS

            extra = VOICE + PRACTICE_WORDS + (COLOR_WORDS if self.inkscape else ())
            if self.passage:
                from .chart_host import VOICE as directions

                extra += directions
            # A cancelled loader can finish privately. Never let it start
            # audio, steal focus or replace the status of a newer attempt.
            async with self._decoder_lock:
                if not current():
                    return
                decoder = await asyncio.to_thread(
                    VoskStream,
                    self.model,
                    commands=True,
                    extra_words=extra,
                    stop_guard=not self.inkscape and not self.passage,
                )
            if not current():
                return
            stage = "microphone"
            self.focus(self.editor_id)
            self.composing = False
            voice = VoiceInput(s, decoder, Channel(armed=True, hands_free=hands_free))
            self.voice = voice
            self.panel.message("Checking for microphone input")
            await voice.start()
            if not current() or self.voice is not voice:
                return
            if voice.terminated:
                self.mute()
                self.panel.message(voice.failure or "Microphone off.")
                return
            style = "Hands-free" if hands_free else "Say “Tandem”"
            self.panel.flow.setText(f"{style}   ·   {self.provider_label}")
            self.panel.message(
                "Say “move left”. Nearby speech can sound like instructions."
                if hands_free and self.passage
                else "Say “Tandem, show me the next move”. You can always say “stop”."
                if self.passage
                else "Use a phrase like “a bit more”. Nearby speech can sound like instructions."
                if hands_free
                else "Say “Tandem, show me saturation”. You can always say “stop” or “disconnect”."
            )
            self.schedule(self.responses(voice))
        except Refused as error:
            if current():
                self.mute()
                self.panel.message(str(error))
        except Exception:
            if current():
                self.mute()
                self.panel.message(
                    "Couldn't load the Vosk model. Check the model folder. Mic off."
                    if stage == "model"
                    else "Couldn't start the microphone. Check the input device. Mic off."
                )
        finally:
            if self._opening is attempt:
                self._opening = None
                if not self.exit.is_set():
                    self.panel.hands_free.setEnabled(s.muted)
                    self.panel.mic.set_mic(not s.muted, self.synthetic)
                    self.panel.mic.setEnabled(bool(s.grants))

    async def responses(self, source):
        while source is self.voice and not self.exit.is_set():
            try:
                _, answer = await asyncio.wait_for(source.answers.get(), 0.25)
            except TimeoutError:
                if source is self.voice and source.terminated:
                    self.mute()
                    if source.failure:
                        self.panel.message(source.failure)
                    break
                continue
            if self.session.muted and source is self.voice:
                self.mute()
                if source.failure:
                    self.panel.message(source.failure)
            if source is self.voice and answer.message != "Superseded":
                self.show_result(answer)

    def show_result(self, answer):
        if self.session.gate.paused and answer.status != "paused":
            return
        self.panel.message(answer.message)
        if self.sheet:
            self.sheet_hint = ""
            mark = self.session.desktop.overlay.mark
            if (
                mark
                and mark.owner
                and mark.owner[0] == "Sum"
                and answer.status in {"shown", "guided"}
            ):
                self.sheet_hint = (
                    "In B8 under Baskets sold, choose ∑ and drag over the five counts. "
                    "Or type =SUM(B3:B7) in B8. Press Enter."
                )
                self.panel.message(self.sheet_hint)
            elif answer.status == "question" or (
                self.session.step and self.session.step.question and not self.session.step.explore
            ):
                self.panel.message(
                    "I can point out tools. I can’t read the numbers. Try “How do I add these up?”"
                )
        self.panel.receipt(
            answer.status,
            mark=self.session.desktop.overlay.mark,
            window=self.surface.bounds,
        )

    async def settle(self, receipt, generation):
        answer = await self.session.finish_brake(receipt)
        if self.generation == generation and answer.message != "Superseded":
            self.show_result(answer)

    async def apply_step(self, token, generation):
        s = self.session
        if not s or self.exit.is_set() or generation != self.generation or not self.attached:
            return
        answer = await s.apply_step(token)
        if generation == self.generation:
            self.show_result(answer)

    async def show_option(self, menu_id, number, generation):
        s = self.session
        if not s or self.exit.is_set() or generation != self.generation or not self.attached:
            return
        answer = await s.show_option(menu_id, number)
        if generation == self.generation:
            self.show_result(answer)

    async def choose_sample(self, token, choice, generation):
        s = self.session
        if not s or self.exit.is_set() or generation != self.generation or not self.attached:
            return
        answer = await s.choose_sample(token, choice)
        if generation == self.generation:
            self.show_result(answer)

    async def submit(self, text, generation, now):
        s = self.session
        if not s or not self.attached or generation != self.generation or self.exit.is_set():
            return
        signal = local_signal(text, moving=bool(s.actions.moving))
        if signal in ("mute", "unmute"):
            if signal == "mute":
                self.mute()
            else:
                self.panel.message("Use the microphone button to start hands-free input")
            return
        epoch = s.gate.epoch
        if signal != "resume" and not s.gate.paused:
            # The typed cue precedes the X focus round trip. A frame from
            # that interval can still show the bar as the active window.
            # Wait for a capture started after focus returned, while keeping
            # the original cue time for pointing and interruption semantics.
            await s.obs.fresh(after_ns=s.clock.now())
        if generation != self.generation or epoch != s.gate.epoch:
            return
        answer = await s.command(text, cue_ns=now)
        if generation == self.generation and answer.message != "Superseded":
            self.show_result(answer)

    def action(self, name, value=None):
        try:
            self._action(name, value)
        except Refused as exc:
            self.panel.message(str(exc))

    def park(self):
        """One deliberate UI request. No pointer tolerance or automatic return."""
        s = self.session
        if (
            not s
            or not self.attached
            or self.synthetic
            or s.gate.held
            or (s.gate.enabled and not s.gate.paused)
            or s.phase not in (Phase.TEACHING, Phase.PAUSED)
        ):
            raise Refused("Choose My turn or Stop before parking the pointer.")
        root = self.conn.screen().root
        buttons = X.Button1Mask | X.Button2Mask | X.Button3Mask | X.Button4Mask | X.Button5Mask
        if root.query_pointer().mask & buttons:
            raise Refused("Release the pointer button before parking.")
        # The private lab has a noninteractive backdrop. Require all 80 by
        # 80 pixels to be clear of other windows, including our controls.
        width, height = self.backdrop.width(), self.backdrop.height()
        obstacles = []
        for child in root.query_tree().children:
            if (
                child.id == int(self.backdrop.winId())
                or child.get_attributes().map_state != X.IsViewable
            ):
                continue
            g = child.get_geometry()
            obstacles.append((g.x, g.y, g.x + g.width, g.y + g.height))
        for y in range(height - 85, 42, -40):
            for x in (54, width - 54):
                if any(
                    x + 40 >= left and x - 40 < right and y + 68 >= top and y - 40 < bottom
                    for left, top, right, bottom in obstacles
                ):
                    continue
                if root.query_pointer().mask & buttons:
                    raise Refused("Release the pointer button before parking.")
                # This is strictly a user shortcut on the practice display,
                # unavailable to planners, bots and the speech channel.
                self.backdrop.rest = QPoint(x, y)
                self.backdrop.update()
                root.warp_pointer(x, y)
                self.conn.sync()
                observed = root.query_pointer()
                if abs(observed.root_x - x) > 6 or abs(observed.root_y - y) > 6:
                    raise Refused("I couldn't verify the pointer position.")
                self.panel.message(
                    "Pointer parked once. Returning to the editor will still pause edits."
                )
                return
        raise Refused("No room to rest the pointer. Move the bar and try again.")

    def _action(self, name, value):
        s = self.session
        if name == "leave":
            if s and s.grants:
                s.brake_now("disconnect")
            self.generation += 1
            self.exit.set()
            return
        if self.exit.is_set():
            return
        if not s:
            if name == "control" and not self.loading:
                self.loading = True
                self.schedule(self.start())
            return
        if name == "pace":
            s.actions.pace = value
            return
        if not self.attached:
            return
        if self.sheet and name in {"park", "apply", "mic", "sample"}:
            return
        if self.sheet and name == "control":
            self.release_sheet()
            return
        if name == "park":
            self.park()
            return
        if name == "key":
            if not self.requested.is_set():
                return
            name = "compose"
        if name in {"compose", "editing"} and self._opening is not None:
            self.mute()
        if name == "compose" or (name == "editing" and not self.composing):
            self.requested.clear()
            self.compose()
            return
        if name == "mic":
            if self.voice or self._opening is not None:
                self.mute()
            elif not self.loading and self.model:
                self._opening = object()
                self.panel.hands_free.setEnabled(False)
                self.panel.mic.opening()
                self.panel.message("Loading local speech recognition. Choose Cancel to stop setup.")
                self.schedule(self.listen(self._opening, self.panel.hands_free.isChecked()))
            return
        if name == "explore":
            menu_id, number = value
            if (
                not menu_id
                or menu_id != self.panel.menu_id
                or self.panel.dirty
                or s.gate.paused
                or s.phase not in {Phase.READY, Phase.LISTENING, Phase.TEACHING}
            ):
                return
            self.generation += 1
            self.composing = False
            self.focus(self.editor_id)
            self.schedule(self.show_option(menu_id, number, self.generation))
            return
        if name == "apply":
            if not s.step or not s.step.edit or self.panel.dirty or self.composing or s.gate.paused:
                self.panel.message("Check the current step again.")
                return
            self.generation += 1
            self.focus(self.editor_id)
            self.schedule(self.apply_step(value, self.generation))
            return
        if name == "brake":
            name, value = "command", "pause"
        if name == "stop" and self.panel.active == "paused":
            name, value = "command", "resume"
        if name == "stop" or name == "cancel":
            name, value = "command", name
        if name == "sample":
            token, side = value
            if (
                not token
                or token != self.panel.sample_token
                or self.panel.dirty
                or s.gate.paused
                or s.phase not in {Phase.READY, Phase.LISTENING}
            ):
                return
            self.generation += 1
            self.composing = False
            self.focus(self.editor_id)
            self.schedule(self.choose_sample(token, side, self.generation))
            return
        if name == "control":
            if s.teaching:
                self.generation += 1
                self.focus(self.editor_id)
                self.composing = False
                s.set_control(True)
                self.panel.message(
                    "Try “move left” or “sail to the beacon”. F2 interrupts the route."
                    if self.passage
                    else "Slow adjustments can cross a missing level in two ticks. Press F2 to hold."
                    if self.skip_missing
                    else "You can interrupt at any time. Try “turn it up slowly”."
                    if s.actions.last_target
                    else "You can interrupt at any time. Try “raise saturation slowly”."
                )
                return
            name, value = "command", "my turn"
        if name != "command":
            return
        self.requested.clear()
        self.generation += 1
        self.composing = False
        now = time.monotonic_ns()
        self.hint()
        signal = local_signal(value, moving=bool(s.actions.moving))
        if signal in {"stop", "pause", "cancel", "cancel task", "there"}:
            reason = "cancel" if signal.startswith("cancel") else signal
            self.schedule(self.settle(s.brake_now(reason, cue_ns=now), self.generation))
            return
        if self.sheet and (signal in {"disconnect", "end session"} or asks_for_control_back(value)):
            self.release_sheet()
            return
        if signal in {"disconnect", "end session"}:
            self.action("leave")
            return
        if asks_for_control_back(value):
            # Focus and screen checks must never stand between the user
            # and the return of edit authority.
            self.schedule(s.handoff())
            with contextlib.suppress(Refused):
                self.focus(self.editor_id)
            return
        self.focus(self.editor_id)
        self.schedule(self.submit(value, self.generation, now))

    def release_sheet(self):
        self.session.brake_now("disconnect")
        self.generation += 1
        self.attached = False
        self.schedule(self.session.disconnect())
        with contextlib.suppress(Refused):
            self.focus(self.editor_id)

    async def start(self):
        if self.exit.is_set():
            return
        # XComposite redirection and the input watcher both start only after Connect.
        settings = self.profile.settings()
        expectation = None
        if self.sheet:
            from aftertouch.desktop.tools import ToolDesktop

            desktop = ToolDesktop(self.surface)
            scope = Grant(self.surface)
        elif self.passage:
            from .chart_host import chart_desktop, expected_move

            settings = replace(settings, route=Route.PIXEL, fps=15, pace=0.32, lease_seconds=32)
            desktop, scope = await chart_desktop(self.surface)
            expectation = expected_move
        elif self.video:
            from .grading import grant, host

            settings = replace(settings, route=Route.PIXEL, fps=min(14, settings.fps))
            scope = grant(self.surface)
            desktop = host(self.surface, self.lens)
        elif self.inkscape:
            from .printshop import grant, inspector

            settings = replace(settings, fps=min(8, settings.fps))
            scope = grant(self.surface, skip_missing=self.skip_missing)
            desktop = inspector(self.surface, exact_color=self.exact_color)
        else:
            scope = Grant(self.surface, control=True, sliders=True, disposable=True)
            desktop = XDesktop([self.surface], pixel_only=settings.route == Route.PIXEL)
        s = Session(desktop, self.planner, settings, expectation=expectation)
        self.bind(s)
        self.focus(self.editor_id)
        await s.connect([scope], teaching=True)
        self.attached = True
        self.loading = False
        if self.sheet:
            self.panel.message(
                "The empty total is selected. Ask “How do I add these up?” or “How do I make a graph?”"
            )
        elif self.passage:
            self.panel.message("Try “show me the next move”. Allow arrows lets me steer the boat.")
        elif self.video:
            self.panel.message(
                "Try “show me saturation”. Allow edits enables the Saturation wheel and Exposure digits 0–3."
            )
            self.panel.delegate.setToolTip(
                "Allow wheel steps and single-digit edits on this clip  ·  Alt + H"
            )
            self.panel.delegate.setAccessibleDescription(self.panel.delegate.toolTip())
        elif self.inkscape:
            self.panel.message(
                "Try “show me saturation”. Allow edits enables Hue, Saturation, Lightness"
                + (" and exact RGBA undo." if self.exact_color else ".")
            )
            self.panel.delegate.setToolTip(
                "Allow color adjustments only on this practice print  ·  Alt + H"
            )
            self.panel.delegate.setAccessibleDescription(self.panel.delegate.toolTip())
        else:
            self.panel.message(
                "Try “Show me saturation”. Choose Allow edits to let me adjust these sliders."
            )
        self.action("compose")

    async def practice(self, trial, profile: Profile):
        self.profile = profile
        if self.video:
            self.lens = trial.lens
        if self.passage:
            from examples.pilot import Pilot

            self.planner = Pilot()
        else:
            self.planner = profile.planner.create()
        name = self.planner.capabilities.name
        if (
            not self.planner.capabilities.local
            or not profile.settings().local_only
            or profile.settings().route == Route.DEXTER
        ):
            await self.planner.close()
            raise Refused("The practice desktop requires an on-device AX or pixel profile")
        if self.sheet:
            from .sheet import accepts_tools

            if (
                trial.surface.app != "Gnumeric"
                or self.model
                or self.synthetic
                or not accepts_tools(profile, self.planner)
            ):
                await self.planner.close()
                raise Refused("Use a local planner that only needs toolbar names for this lesson.")
        if self.inkscape and (
            trial.surface.app != "Inkscape" or profile.settings().route != Route.AX
        ):
            await self.planner.close()
            raise Refused("The color inspector requires Inkscape with a local AX profile")
        self.provider_label = "Local commands" if name == "rules" else f"Local  ·  {name}"
        if self.skip_missing:
            self.provider_label += "   ·   1–2 point steps"
        self.show(trial.surface, self.provider_label)
        try:
            await self.exit.wait()
        finally:
            if self.session:
                await self.session.disconnect()
                if self.voice:
                    self.mute()
            else:
                await self.planner.close()
            await self.close()
        if self.error:
            raise self.error

    async def close(self):
        if self.closed:
            return
        self.closed = True
        if self.pump:
            self.pump.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.pump
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.panel.close()
        self.backdrop.close()
        self.app.processEvents()
        self.conn.close()


def new_print(path: Path, seed: int):
    """Create a new, private file. Never load or replace the user's own SVG."""
    from .seaclock import print_svg

    if path.suffix != ".svg" or path.name.startswith("*") or not path.name.isprintable():
        raise Refused("Choose a new file name ending in .svg")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as error:
        raise Refused("Select an unused file name in a writable folder") from error
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        output.write(print_svg(seed))


async def main(args):
    app = application()
    if args.clock:
        from .workshop import practice

        return await practice(
            app,
            args.seed if args.seed is not None else 43,
            args.utc_minutes or 0,
            args.new_drawing,
        )
    profile = load(args.config)
    desk = Desk(
        app,
        model=args.model,
        inkscape=args.inkscape,
        video=args.video,
        passage=args.passage,
        sheet=args.sheet,
        exact_color=args.exact_color,
        keep=bool(args.new_print or args.new_cut),
        skip_missing=args.skip_missing,
    )
    if args.sheet:
        from .sheet import open_sheet

        async with open_sheet(args.seed if args.seed is not None else 429) as trial:
            await desk.practice(trial, profile)
    elif args.passage:
        from .chart_host import open_chart

        async with open_chart(args.seed if args.seed is not None else 716, staged=True) as trial:
            await desk.practice(trial, profile)
    elif args.video:
        from .grading import practice

        await practice(desk, profile, args.seed if args.seed is not None else 6301, args.new_cut)
    elif args.inkscape:
        import shutil

        from .printshop import open_print

        if not shutil.which("inkscape"):
            raise Refused("Install Inkscape 1.4 to practice with a vector print")
        seed = args.seed if args.seed is not None else 151
        with tempfile.TemporaryDirectory(prefix="aftertouch-print-") as folder:
            path = args.new_print.absolute() if args.new_print else Path(folder) / "Last light.svg"
            new_print(path, seed)
            async with open_print(path, seed, selecting=True, staged=True) as study:
                await desk.practice(study, profile)
            # No save on close. Only the person can decide to keep changes.
    else:
        async with editor(args.seed if args.seed is not None else 48, staged=True) as trial:
            await desk.practice(trial, profile)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument(
        "--model",
        type=Path,
        help="Offer a local hands-free microphone button using this Vosk model",
    )
    ap.add_argument("--config", type=Path, help="Local-only planner profile")
    ap.add_argument("--seed", type=int)
    workspace = ap.add_mutually_exclusive_group()
    workspace.add_argument(
        "--clock", action="store_true", help="Preview a six-stroke vector sketch in Meridian"
    )
    ap.add_argument(
        "--utc-minutes", type=int, help="Clock offset in minutes from UTC, for example 330"
    )
    ap.add_argument(
        "--new-drawing",
        type=Path,
        metavar="NEW.svg",
        help="Keep a new drawing at this path when you save",
    )
    workspace.add_argument(
        "--video", action="store_true", help="Grade a new balloon film in Kdenlive"
    )
    ap.add_argument(
        "--new-cut",
        type=Path,
        metavar="NEW_FOLDER",
        help="Create footage and a fresh Kdenlive project. Save your edits using Ctrl + S.",
    )
    workspace.add_argument(
        "--sheet", action="store_true", help="Learn the tools in a new Gnumeric workbook"
    )
    workspace.add_argument("--passage", action="store_true", help="Steer the boat in Night Passage")
    workspace.add_argument(
        "--inkscape", action="store_true", help="Use a new print in stock Inkscape"
    )
    ap.add_argument(
        "--exact-color",
        action="store_true",
        help="Permit exact undo through the matching RGBA field on this print",
    )
    ap.add_argument(
        "--skip-missing",
        action="store_true",
        help="During continuous motion, allow up to two points over a missing color level after an extra wait",
    )
    ap.add_argument(
        "--new-print",
        type=Path,
        metavar="NEW.svg",
        help="Create a new print at this path. Use Ctrl + S in Inkscape to keep edits.",
    )
    args = ap.parse_args()
    if args.new_cut and not args.video:
        ap.error("--new-cut applies only to --video")
    if (args.new_print or args.exact_color or args.skip_missing) and not args.inkscape:
        ap.error("--new-print, --exact-color and --skip-missing apply only to --inkscape")
    if (args.utc_minutes is not None or args.new_drawing) and not args.clock:
        ap.error("--utc-minutes and --new-drawing apply only to --clock")
    if args.clock and (args.config or args.model or not -720 <= (args.utc_minutes or 0) <= 840):
        ap.error("Use the local clock tools with an offset from -720 to 840 minutes")
    if args.sheet and args.model:
        ap.error("The toolbar lesson uses typed questions. Omit --model.")
    if args.passage and args.config:
        ap.error("Night Passage uses its local chart planner. Omit --config.")
    try:
        asyncio.run(main(args))
    except Refused as error:
        ap.error(str(error))
