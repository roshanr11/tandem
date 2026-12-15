"""Test-side process management. This package is never imported by the runtime."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from Xlib import XK, X, display
from Xlib.ext import xtest

from aftertouch.desktop.x11 import windows
from aftertouch.types import Surface

from .launch import app_environment as app_environment


def require_isolated():
    if os.environ.get("AFTERTOUCH_LAB") != "private" or not os.getenv("XAUTHORITY"):
        raise SystemExit(
            "Run through ./scripts/isolated. The runner never drives a personal X display."
        )


@asynccontextmanager
async def process(*args: str, wait_for_window=True, extra_env=None):
    require_isolated()
    child = await asyncio.create_subprocess_exec(
        *args, stdin=subprocess.DEVNULL, env=dict(app_environment(), **(extra_env or {}))
    )
    try:
        if wait_for_window:
            end = time.monotonic() + 10
            while child.returncode is None and time.monotonic() < end:
                items = windows(pid=child.pid)
                if items:
                    await asyncio.sleep(0.12)
                    yield items[0]
                    return
                await asyncio.sleep(0.05)
            raise RuntimeError(f"No window from {Path(args[0]).name}")
        yield child
    finally:
        if child.returncode is None:
            child.terminate()
            try:
                await asyncio.wait_for(child.wait(), 3)
            except TimeoutError:
                child.kill()
                await child.wait()


@dataclass
class Trial:
    document: Path
    audit: Path
    surface: Surface
    seed: int


@asynccontextmanager
async def editor(
    seed: int = 5,
    delay: int = 0,
    *,
    staged: bool = False,
    labels: tuple[str, str, str] | None = None,
):
    require_isolated()
    with tempfile.TemporaryDirectory(prefix="aftertouch-trial-") as folder:
        base = Path(folder)
        doc = base / ("Point Reyes", "Cape Rose", "Evening watch", "First light")[seed % 4]
        path = doc.with_suffix(".cove")
        audit = base / "inputs.jsonl"
        async with process(
            sys.executable,
            "-m",
            "lab.editor",
            str(path),
            "--seed",
            str(seed),
            "--audit",
            str(audit),
            "--render-delay",
            str(delay),
            *(["--staged"] if staged else []),
            *(["--labels", *labels] if labels else []),
        ) as surface:
            yield Trial(path, audit, surface, seed)


def verify_lesson_layout(panel, surface: Surface):
    """Check the actual, laid-out widgets from the isolated test participant."""
    from PySide6.QtCore import QRect

    screen = panel.screen().availableGeometry()
    editor = QRect(*surface.bounds.xywh)
    bar = panel.frameGeometry()
    if not screen.contains(editor) or not screen.contains(bar) or bar.intersects(editor):
        raise AssertionError(
            f"Lesson needs separate space for the editor and bar: {screen}, {editor}, {bar}"
        )
    if panel.active != "disconnected":
        stop = panel.stop
        area = QRect(stop.mapToGlobal(stop.rect().topLeft()), stop.size())
        if not stop.isVisible() or not stop.isEnabled() or not bar.contains(area):
            raise AssertionError("Stop or Resume is unavailable in the practice window")


class Driver:
    """External participant. Operations here are never available to a planner."""

    def __init__(self):
        require_isolated()
        self.d = display.Display()

    def focus(self, surface: Surface):
        w = self.d.create_resource_object("window", int(surface.window))
        w.configure(stack_mode=X.Above)
        w.set_input_focus(X.RevertToParent, X.CurrentTime)
        self.d.sync()

    def key(self, *keys: str):
        codes = [self.d.keysym_to_keycode(XK.string_to_keysym(key)) for key in keys]
        if not all(codes):
            raise ValueError("Unknown keysym")
        for code in codes:
            xtest.fake_input(self.d, X.KeyPress, code)
        for code in reversed(codes):
            xtest.fake_input(self.d, X.KeyRelease, code)
        self.d.sync()

    def move(self, x: int, y: int):
        xtest.fake_input(self.d, X.MotionNotify, x=x, y=y)
        self.d.sync()

    def click(self, x: int, y: int):
        self.move(x, y)
        xtest.fake_input(self.d, X.ButtonPress, 1)
        xtest.fake_input(self.d, X.ButtonRelease, 1)
        self.d.sync()

    def close(self):
        self.d.close()


async def wait_until(condition, limit: float = 3):
    async with asyncio.timeout(limit):
        while not condition():  # noqa: ASYNC110 - polls a separate OS process
            await asyncio.sleep(0.015)


async def save_reopen(trial: Trial, *, presenter=None):
    """Take over after handoff, perturb the canvas after save, and reload through the UI."""
    driver = Driver()
    try:
        driver.focus(trial.surface)
        driver.key("Control_L", "s")
        await wait_until(trial.document.is_file)
        await wait_until(lambda: trial.audit.exists() and '"save"' in trial.audit.read_text())
        if presenter:
            await presenter.saved()
        driver.key("Control_L", "z")
        if presenter:
            await presenter.undone()
        await asyncio.sleep(0.09)
        driver.key("F5")
        await wait_until(lambda: '"reopen"' in trial.audit.read_text())
    finally:
        driver.close()
