"""Connect an independent sketch checklist to a local, blank vector editor."""

from __future__ import annotations

import asyncio
import contextlib
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from Xlib import XK, X, display

from aftertouch.desktop.x11 import XDesktop, surface_of
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.types import Refused, Route
from examples.drawing import Drafter
from examples.station import STEPS, Sketch, apply

from .environment import process, require_isolated
from .folio import Folio
from .panel import Backdrop
from .paper import PaperReader, crop, verify


def permission(surface):
    tools = frozenset(name for name, _ in STEPS)
    return Grant(
        surface,
        control=True,
        disposable=True,
        approved_controls=tools | {"Paper"},
        drawing_tools=frozenset(("Paper", tool) for tool in tools),
    )


def blank(frame):
    paper = frame.find("Paper")
    if (
        not paper
        or not frame.focused
        or any(c.checked for c in frame.controls)
        or len(crop(frame, paper).getcolors(1) or ()) != 1
    ):
        raise Refused("I need a blank page with no brush selected. You have control.")


class Workshop:
    def __init__(self, app, surface, zone, keep):
        self.app = app
        self.surface = surface
        self.zone = zone
        self.keep = keep
        self.session = None
        self.report = None
        self.leave = asyncio.Event()
        self.check = asyncio.Event()
        self.draw = asyncio.Event()
        self.conn = display.Display()
        self.back = Backdrop(surface.bounds)
        self.panel = Folio(surface.bounds, zone)
        self.panel.leave.clicked.connect(self.quit)
        self.panel.action.clicked.connect(self.act)
        self.back.show()
        self.back.lower()
        self.panel.show()
        self.app.processEvents()
        self.panel_id = int(self.panel.winId())
        self.doc_id = int(surface.window)
        self.focus(self.panel_id, initial=True)
        # Only this private server, including when the user returns to the drawing.
        self.q = self.conn.keysym_to_keycode(XK.XK_q)
        self.conn.screen().root.grab_key(
            self.q, X.Mod1Mask, False, X.GrabModeAsync, X.GrabModeAsync
        )
        self.conn.sync()
        self.pump = asyncio.create_task(self.events())

    def act(self):
        if self.panel.phase == "preview":
            self.check.set()
        elif self.panel.phase == "ready":
            self.draw.set()
        elif self.panel.phase == "working" and self.session:
            self.session.interrupt("pause")
        elif self.panel.phase in ("done", "held"):
            self.focus(self.doc_id)
            self.panel.hide()

    def quit(self):
        if self.session:
            self.session.interrupt("disconnect")
        self.leave.set()
        self.check.set()
        self.draw.set()

    async def events(self):
        while not self.leave.is_set():
            self.app.processEvents()
            while self.conn.pending_events():
                event = self.conn.next_event()
                if event.type == X.KeyPress and event.detail == self.q:
                    self.quit()
            if self.session and self.session.gate.paused and self.panel.phase == "ready":
                self.draw.set()
            await asyncio.sleep(0.009)

    def focus(self, which, initial=False):
        current = getattr(self.conn.get_input_focus().focus, "id", None)
        if not initial and current not in (self.doc_id, self.panel_id):
            raise Refused("Select the practice window")
        w = self.conn.create_resource_object("window", which)
        if which == self.doc_id and surface_of(self.conn, w) != self.surface:
            raise Refused("Choose the practice window again")
        if current != which:
            w.set_input_focus(X.RevertToParent, X.CurrentTime)
            self.conn.sync()

    def step(self, count, name, frame):
        self.panel.progress(count)
        self.app.processEvents()
        if self.report:
            self.report(count, frame)

    async def enable(self):
        if self.session or self.leave.is_set() or self.panel.phase != "preview":
            raise Refused("Already connected")
        self.panel.state("connecting")
        self.focus(self.doc_id)
        desktop = XDesktop([self.surface], pixel_only=True, visual=PaperReader())
        session = self.session = Session(
            desktop,
            Drafter(),
            Settings(
                route=Route.PIXEL,
                session_seconds=120,
                request_budget=12,
                lease_seconds=4,
                planner_seconds=2,
            ),
            expectation=verify,
        )
        desktop.compose = (self.panel_id, lambda ns: session.interrupt("pause", ns))
        frame = await session.connect([permission(self.surface)], teaching=True)
        blank(frame)
        self.original = frame.digest
        self.focus(self.panel_id)
        self.panel.state("ready")
        self.panel.action.setFocus()
        self.app.processEvents()
        return frame

    async def execute(self):
        s = self.session
        if not s or self.leave.is_set() or self.panel.phase != "ready":
            raise Refused("Check the page first")
        epoch = s.gate.epoch
        self.focus(self.doc_id)
        frame = await s.obs.fresh(after_ns=s.clock.now())
        blank(frame)
        if self.leave.is_set() or frame.digest != self.original or epoch != s.gate.epoch:
            raise Refused("Page changed. Check the drawing before continuing.")
        sketch = Sketch.preview(frame, self.zone)
        self.panel.state("working")
        s.set_control(True)
        await apply(sketch, s, self.step, epoch=s.gate.epoch)
        await s.handoff()

    async def finish(self, reason=""):
        if self.session:
            await self.session.disconnect()
            self.session = None
        if reason:
            if reason in ("Stopped.", "Superseded", "Cancelled", "The drawing was interrupted"):
                reason = (
                    "Stopped. A release may have made a mark. Inspect it before using Ctrl + Z."
                )
            self.panel.state("held", reason[:135])
        elif self.panel.count == 6:
            notice = (
                "Your turn. Ctrl + S in Meridian keeps the SVG. The red hand rotates from its saved angle."
                if self.keep
                else "Your turn. This is a practice page. Closing the desktop discards this copy."
            )
            self.panel.state("done", notice)
        self.app.processEvents()

    async def close(self):
        self.quit()
        if self.session:
            await self.finish("Stopped.")
        self.pump.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.pump
        self.conn.close()
        self.panel.close()
        self.back.close()
        self.app.processEvents()


@asynccontextmanager
async def workshop(app, seed, zone, path, journal, keep=False):
    require_isolated()
    async with process(
        sys.executable, "-m", "lab.meridian", str(path), str(journal), "--seed", str(seed)
    ) as surface:
        table = Workshop(app, surface, zone, keep)
        try:
            yield table
        finally:
            await table.close()


async def practice(app, seed, zone, target):
    if target and (
        target.suffix != ".svg"
        or target.is_symlink()
        or target.exists()
        or not target.parent.is_dir()
    ):
        raise Refused("Use an unused .svg filename in a writable directory")
    with tempfile.TemporaryDirectory(prefix="aftertouch-station-") as folder:
        root = Path(folder)
        path = target.absolute() if target else root / "Station.svg"
        async with workshop(app, seed, zone, path, root / "events", keep=bool(target)) as table:
            try:
                await table.check.wait()
                if table.leave.is_set():
                    return
                await table.enable()
                await table.draw.wait()
                if table.leave.is_set():
                    return
                await table.execute()
                await table.finish()
            except Refused as error:
                await table.finish(str(error))
            await table.leave.wait()
