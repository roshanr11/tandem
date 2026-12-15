"""Continuous scoped observation. There is one capture in flight and no frame queue."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from .gate import Host
from .timing import MS, SECOND, Clock, Timeline, Trace
from .types import CaptureDeadline, Frame, Mark, Refused, SupersededFrame, Surface

READ_TIMEOUT_MS = 1200


class NoRecentFrame(Refused):
    """Scoped observations did not meet the freshness budget in time."""


class Renderer(Protocol):
    mark: Mark | None

    def draw(self, mark: Mark) -> None: ...
    def clear(self) -> None: ...


class Desktop(Host, Protocol):
    overlay: Renderer
    allowed: tuple[Surface, ...]

    def capture(self, surface: Surface) -> Frame: ...
    def pointer(self) -> tuple[int, int]: ...
    def close(self) -> None: ...


class Observer:
    def __init__(
        self,
        desktop: Desktop,
        clock: Clock,
        timeline: Timeline,
        trace: Trace,
        on_failure: Callable[[], None],
        *,
        fps: int = 24,
        idle_fps: float = 1,
        serial: bool = False,
    ):
        self.desktop = desktop
        self.clock = clock
        self.timeline = timeline
        self.trace = trace
        self.on_failure = on_failure
        self.on_frame: Callable[[Frame], None] | None = None
        self.fps = fps
        self.idle_fps = idle_fps
        self.serial = serial
        self.busy = False
        self.practicing = False
        self._speech_until_ns = 0
        self.thinking: int | None = None
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="view")
        self.task: asyncio.Task | None = None
        self.surface: Surface | None = None
        self._request = asyncio.Event()
        self._changed = asyncio.Event()
        self._muted = False
        self._failure = False
        self._last_sent = 0
        self._snap_lock = asyncio.Lock()
        self._generation = 0

    def _signal(self):
        previous = self._changed
        self._changed = asyncio.Event()
        previous.set()

    def select(self, surface: Surface):
        if surface not in self.desktop.allowed:
            raise Refused("Select the window locally first")
        self.surface = surface
        self.timeline.latest = None
        self._generation += 1
        self._failure = False
        self._muted = False
        self._signal()
        self._request.set()
        if not self.serial and self.task is None:
            self.task = asyncio.create_task(self._run(), name="scoped perception")

    def pause(self):
        self._generation += 1
        self._muted = True
        self.timeline.latest = None
        self._signal()
        self._request.set()

    def wake(self):
        if not self._snap_lock.locked():
            self._request.set()

    def speaking(self):
        """Treat an unfinished, addressed clause as activity for a bounded time."""
        if not self.serial and not self._muted:
            self._speech_until_ns = self.clock.now() + 1200 * MS
            self.wake()

    async def _capture(self):
        async with self._snap_lock:
            if self._muted or self._failure or self.surface is None:
                raise Refused("Observation paused")
            surface = self.surface
            version = self._generation
            started = self.clock.now()
            try:
                f = await asyncio.get_running_loop().run_in_executor(
                    self.worker, self.desktop.capture, surface
                )
                if surface != f.surface:
                    raise Refused("Window changed")
            except SupersededFrame:
                self.trace.add("stale_frame")
                self._signal()
                return
            except Exception as err:
                if version == self._generation:
                    self._failure = True
                    self.timeline.latest = None
                    self._signal()
                    self.trace.add(
                        "scope_lost",
                        failure="timeout"
                        if isinstance(err, (TimeoutError, CaptureDeadline))
                        else "unverified",
                    )
                    self.on_failure()
                raise Refused("Window unavailable or its identity changed") from err
            if version != self._generation:
                return
            if f.capture_fence is not None and f.capture_fence != self.desktop.fence:
                self.trace.add("stale_frame")
                self._signal()
                return
            old = self.timeline.latest
            if self.timeline.see(f):
                if self.on_frame:
                    self.on_frame(f)
                self.trace.add(
                    "frame",
                    frame=f.seq,
                    captured_ns=f.ns,
                    cost_ms=(self.clock.now() - started) / MS,
                    changed=not old or old.digest != f.digest,
                    superseded=bool(old and old.seq > self._last_sent),
                )
                self._signal()

    def sent(self, frame: Frame):
        self._last_sent = frame.seq
        self.timeline.sent.append(frame.seq)
        self.trace.add("observation", frame=frame.seq, age_ms=(self.clock.now() - frame.ns) / MS)

    async def _run(self):
        while True:
            self._request.clear()
            if self._muted or self._failure:
                await self._request.wait()
                continue
            start = self.clock.now()
            with contextlib.suppress(Refused):
                await self._capture()
            active_fps = self.fps if self.thinking is None else min(6, self.fps)
            speaking_fps = min(self.fps, 12) if start < self._speech_until_ns else self.idle_fps
            # Read back one stable value while someone follows a local cue.
            # Bound the rate separately from active inference and gestures.
            if self.practicing:
                speaking_fps = max(speaking_fps, min(4, self.fps))
            interval = 1 / (active_fps if self.busy else speaking_fps)
            delay = max(0.001, interval - (self.clock.now() - start) / SECOND)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._request.wait(), delay)

    async def fresh(
        self, *, after_ns: int = -1, max_age_ms: int = 140, timeout: float = READ_TIMEOUT_MS / 1000
    ) -> Frame:
        try:
            async with asyncio.timeout(timeout):
                while True:
                    f = self.timeline.latest
                    if self._failure or self._muted:
                        raise Refused("Observation paused")
                    if (
                        f
                        and f.surface == self.surface
                        and (f.capture_fence is None or f.capture_fence == self.desktop.fence)
                        and f.oldest_ns > after_ns
                        and 0 <= self.clock.now() - f.oldest_ns <= max_age_ms * MS
                    ):
                        return f
                    if self.serial:
                        await self._capture()
                    else:
                        event = self._changed
                        # A running capture will signal this waiter. If its
                        # timestamp is too early, request another on wakeup.
                        # Don't queue a redundant capture ahead of dispatch.
                        self.wake()
                        await event.wait()
        except TimeoutError as err:
            raise NoRecentFrame(
                "I couldn't get a current view. Check the window before giving another instruction."
            ) from err

    async def watch(self, first: Frame, changed: Callable[[Frame], bool]) -> Frame:
        """Wait for a relevant change without driving additional captures."""
        seq = first.seq
        while not self.serial and not self._failure and not self._muted:
            frame = self.timeline.latest
            if frame and frame.seq > seq:
                if changed(frame):
                    return frame
                seq = frame.seq
            signal = self._changed
            await signal.wait()
        raise Refused("Observation interrupted")

    async def until(
        self, condition: Callable[[Frame], bool], after_ns: int, timeout: float = 0.9
    ) -> Frame | None:
        end = self.clock.now() + int(timeout * SECOND)
        last = after_ns
        while (remaining := end - self.clock.now()) > 0:
            f = await self.fresh(after_ns=last, timeout=max(0.05, remaining / SECOND))
            if condition(f):
                return f
            last = f.ns
            await self.clock.sleep(0.007)
        return None

    async def close(self):
        self.pause()
        if self.task:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
            self.task = None
        await asyncio.to_thread(self.worker.shutdown, wait=True, cancel_futures=True)
        self.timeline.clear()
