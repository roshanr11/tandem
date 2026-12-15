"""Independent input counts inside the private benchmark server. Never on a shared display."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from Xlib import XK, X, display
from Xlib.ext import record
from Xlib.protocol import rq

from .environment import require_isolated


@dataclass(frozen=True)
class Event:
    ns: int
    kind: str
    detail: int
    point: tuple[int, int]


class Witness:
    """Watch X server events, without participating in attribution or input."""

    def __init__(self):
        require_isolated()
        self.control = display.Display()
        self.reader = display.Display()
        self.ctx = self.reader.record_create_context(
            0,
            [record.AllClients],
            [
                {
                    "core_requests": (0, 0),
                    "core_replies": (0, 0),
                    "ext_requests": (0, 0, 0, 0),
                    "ext_replies": (0, 0, 0, 0),
                    "delivered_events": (0, 0),
                    "device_events": (X.KeyPress, X.ButtonRelease),
                    "errors": (0, 0),
                    "client_started": False,
                    "client_died": False,
                }
            ],
        )
        self.ready = threading.Event()
        self.events = []
        self.thread = threading.Thread(
            target=self.reader.record_enable_context,
            args=(self.ctx, self._receive),
            daemon=True,
            name="Lab input audit",
        )

    def _receive(self, reply):
        if reply.category == record.StartOfData:
            self.ready.set()
            return
        if reply.category != record.FromServer or reply.client_swapped:
            return
        data = reply.data
        kinds = {
            X.ButtonPress: "down",
            X.ButtonRelease: "up",
            X.KeyPress: "key",
            X.KeyRelease: "release",
        }
        while data:
            ns = time.monotonic_ns()
            e, data = rq.EventField(None).parse_binary_value(data, self.reader.display, None, None)
            if e.type in kinds:
                self.events.append(Event(ns, kinds[e.type], e.detail, (e.root_x, e.root_y)))

    def arrow(self, event):
        if event.kind not in ("key", "release"):
            return None
        for key in ("Up", "Down", "Left", "Right"):
            if self.control.keysym_to_keycode(XK.string_to_keysym(key)) == event.detail:
                return key.lower()
        return None

    def __enter__(self):
        self.thread.start()
        if not self.ready.wait(2):
            self.__exit__(None, None, None)
            raise RuntimeError("Cannot count input events")
        return self

    def __exit__(self, *args):
        self.control.record_disable_context(self.ctx)
        self.control.sync()
        self.thread.join(2)
        self.reader.record_free_context(self.ctx)
        self.reader.close()
        self.control.close()
        if self.thread.is_alive():
            raise RuntimeError("Input audit did not finish")
