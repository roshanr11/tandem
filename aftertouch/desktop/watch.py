"""Local X Record emergency path for the *private* lab display.

XTEST events have no authenticated origin. Match exact expected echoes, and
treat every mismatch as a human event. Never enable on somebody's X session.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from Xlib import XK, X, display, error
from Xlib.ext import record
from Xlib.protocol import rq

from ..timing import MS
from ..types import Point, Surface


@dataclass(frozen=True)
class Input:
    ns: int
    surface: Surface
    point: Point | None
    selected: bool
    human: bool
    event: str


class Watch:
    def __init__(
        self,
        active: Callable[[], Surface | None],
        callback: Callable[[Input], None],
        *,
        compose: tuple[int, Callable[[int], None]] | None = None,
    ):
        self.active = active
        self.callback = callback
        self.control = display.Display()
        self.data = display.Display()
        self.expected: deque[tuple[int, int, int, Point | None]] = deque(maxlen=64)
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._closing = False
        self.escape = self.control.keysym_to_keycode(XK.XK_Escape)
        self.compose = compose
        self.typing = False
        self.command_key = self.control.keysym_to_keycode(XK.XK_F2)
        if self.compose:
            # Freeze only the private server's keyboard, only from F2 down
            # through a synchronous transfer of focus. A pasted burst must
            # never race past the switch into the document.
            self.bar = self.control.create_resource_object("window", self.compose[0])
            self.control.screen().root.grab_key(
                self.command_key, X.AnyModifier, False, X.GrabModeAsync, X.GrabModeSync
            )
            self.typing = self.control.get_input_focus().focus == self.bar
            self.control.sync()
        self._last_escape = 0
        if not self.data.has_extension("RECORD"):
            raise RuntimeError("X Record required for input priority")
        self._context = self.data.record_create_context(
            0,
            [record.AllClients],
            [
                {
                    "core_requests": (0, 0),
                    "core_replies": (0, 0),
                    "ext_requests": (0, 0, 0, 0),
                    "ext_replies": (0, 0, 0, 0),
                    "delivered_events": (X.FocusIn, X.FocusOut) if compose else (0, 0),
                    "device_events": (X.KeyPress, X.MotionNotify),
                    "errors": (0, 0),
                    "client_started": False,
                    "client_died": False,
                }
            ],
        )
        self.thread = threading.Thread(target=self._listen, daemon=True, name="physical input")
        self.thread.start()
        if not self._ready.wait(2):
            self.close()
            raise RuntimeError("Input priority could not start")

    def expect(self, kind, detail, point):
        with self._lock:
            self.expected.append((time.monotonic_ns(), kind, detail, point))

    def _echo(self, ns, kind, detail, point):
        with self._lock:
            while self.expected and ns - self.expected[0][0] > 200 * MS:
                self.expected.popleft()
            if not self.expected:
                return False
            then, event, key, xy = self.expected[0]
            if kind == event and detail == key and (xy is None or xy == point) and ns >= then:
                self.expected.popleft()
                return True
            return False

    def _listen(self):
        try:
            self.data.record_enable_context(self._context, self._receive)
        finally:
            surface = self.active()
            if not self._closing and surface:
                self.callback(Input(time.monotonic_ns(), surface, None, False, True, "failure"))

    def _compose(self, surface, ns):
        try:
            if surface and self.compose:
                focus = self.control.get_input_focus().focus
                if focus == self.bar or getattr(focus, "id", None) == int(surface.window):
                    self.compose[1](ns)
                    self.bar.set_input_focus(X.RevertToParent, X.CurrentTime)
                    self.typing = True
        finally:
            self.control.allow_events(X.AsyncKeyboard, X.CurrentTime)
            self.control.flush()

    def _receive(self, reply):
        if reply.category == record.StartOfData:
            self._ready.set()
            return
        if reply.category != record.FromServer or reply.client_swapped:
            return
        data = reply.data
        while data and not self._closing:
            ns = time.monotonic_ns()
            event, data = rq.EventField(None).parse_binary_value(
                data, self.data.display, None, None
            )
            # Look at the focus transition in server event order. Asking
            # get_input_focus() later can already see the effect of Return.
            if event.type in (X.FocusIn, X.FocusOut):
                if self.compose and event.mode in (X.NotifyNormal, X.NotifyWhileGrabbed):
                    if event.window.id == self.compose[0]:
                        self.typing = event.type == X.FocusIn
                    elif event.type == X.FocusIn:
                        self.typing = False
                continue
            surface = self.active()
            if self.compose and event.type == X.KeyPress and event.detail == self.command_key:
                self._compose(surface, ns)
                continue
            if surface is None:
                continue
            is_pointer = event.type in (X.MotionNotify, X.ButtonPress, X.ButtonRelease)
            point = (event.root_x, event.root_y) if is_pointer else None
            human = not self._echo(ns, event.type, event.detail, point)
            if event.type in (X.KeyRelease, X.ButtonRelease):
                continue
            kind = (
                "key"
                if not is_pointer
                else ("motion" if event.type == X.MotionNotify else "button")
            )
            if not is_pointer and event.detail == self.escape and human:
                if ns - self._last_escape < 500 * MS:
                    kind = "escape"
                self._last_escape = ns
            if human and kind != "escape":
                if point:
                    if not surface.bounds.contains(point):
                        continue
                elif self.compose and self.typing:
                    continue
                elif not self.compose and getattr(
                    self.control.get_input_focus().focus, "id", None
                ) != int(surface.window):
                    continue
            self.callback(Input(ns, surface, point, event.type == X.ButtonPress, human, kind))

    def close(self):
        self._closing = True
        with contextlib.suppress(error.XError, error.ConnectionClosedError):
            self.control.record_disable_context(self._context)
            self.control.sync()
            self.thread.join(1)
            self.data.record_free_context(self._context)
            self.data.close()
            self.control.close()
