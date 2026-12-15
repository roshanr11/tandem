"""In-memory host double for fault, time, protocol and policy unit tests only."""

import itertools
import time
from dataclasses import replace

from PIL import Image

from aftertouch.gate import Kind
from aftertouch.policy import Grant
from aftertouch.types import Control, Frame, Rect, Refused, Role, Surface


class Overlay:
    mark = None

    def draw(self, mark):
        self.mark = mark

    def clear(self):
        self.mark = None


class Rig:
    fence = 0
    state = "document-1"
    focused = True
    closed = False
    broken = False
    ignore = False
    unicode = True

    def __init__(self, *, clock=None):
        self.overlay = Overlay()
        self.surface = Surface("a", 33, "1", "Editor", "Test image", Rect(20, 10, 440, 280))
        self.allowed = (self.surface,)
        self.items = (
            Control(
                "Saturation",
                Role.SLIDER,
                Rect(40, 40, 150, 24),
                0,
                -20,
                20,
                ref="one",
                rail=(50, 178),
            ),
            Control(
                "Exposure",
                Role.SLIDER,
                Rect(40, 84, 150, 24),
                0,
                -20,
                20,
                ref="two",
                rail=(50, 178),
            ),
            Control(
                "Body",
                Role.TEXT,
                Rect(40, 124, 330, 115),
                ref="three",
                focused=True,
                caret=0,
                content="",
            ),
        )
        self.clock = clock
        self.events = []
        self.count = itertools.count(1)
        self.color = 0
        self.cursor = (35, 20)
        self.before = None
        self.on_post = None
        self.after = None

    def grant(self, **options):
        return replace(
            Grant(self.surface, control=True, sliders=True, editable=True, disposable=True),
            **options,
        )

    def capture(self, surface):
        if self.closed or self.broken:
            raise Refused("Closed host")
        return Frame(
            next(self.count),
            self.clock.now() if self.clock else time.monotonic_ns(),
            self.surface,
            self.items,
            Image.new("RGB", (440, 280), (self.color % 256, 10, 10)),
            str(self.color),
            state=self.state,
            focused=self.focused,
        )

    def check(self, frame, c, stroke):
        if self.before:
            self.before(stroke)
        if frame.surface != self.surface or not self.focused or (c and c not in self.items):
            raise Refused("Changed host")

    def post(self, frame, c, stroke, ticket):
        self.events.append((ticket.epoch, stroke, time.monotonic_ns()))
        if self.on_post:
            self.on_post(stroke)
        if self.ignore:
            return
        if stroke.kind == Kind.SET:
            self.replace(c, value=stroke.value)
        elif stroke.kind == Kind.TEXT:
            self.replace(
                c,
                content=c.content[: c.caret] + stroke.text + c.content[c.caret :],
                caret=c.caret + 1,
            )
        elif stroke.kind == Kind.MOVE:
            self.cursor = stroke.point
        self.color += 1
        if self.after:
            self.after(stroke)

    def replace(self, c, **changes):
        self.items = tuple(replace(old, **changes) if old == c else old for old in self.items)

    def pointer(self):
        return self.cursor

    def release(self, button):
        self.events.append((None, "cleanup", button))

    def close(self):
        self.closed = True
