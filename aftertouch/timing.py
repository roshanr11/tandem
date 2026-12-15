"""Local time and bounded evidence. Raw media stays outside the event stream."""

from __future__ import annotations

import asyncio
import heapq
import itertools
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from .types import Frame, Point, Role, Surface

MS = 1_000_000
SECOND = 1_000_000_000


class Clock(Protocol):
    def now(self) -> int: ...
    def wall(self) -> float: ...
    async def sleep(self, seconds: float) -> None: ...


class RealClock:
    now = staticmethod(time.monotonic_ns)
    wall = staticmethod(time.time)
    sleep = staticmethod(asyncio.sleep)


class VirtualClock:
    """Tests can advance all sleepers, including same-time ties, in insertion order."""

    def __init__(self, at: int = 0):
        self.at = at
        self.sleepers: list[tuple[int, int, asyncio.Future[None]]] = []
        self.counter = itertools.count()

    def now(self):
        return self.at

    def wall(self):
        return 1_700_000_000 + self.at / SECOND

    async def sleep(self, seconds: float):
        if seconds <= 0:
            await asyncio.sleep(0)
            return
        future = asyncio.get_running_loop().create_future()
        heapq.heappush(
            self.sleepers, (self.at + round(seconds * SECOND), next(self.counter), future)
        )
        await future

    def advance(self, seconds: float):
        if seconds < 0:
            raise ValueError("Time cannot run backwards")
        self.at += round(seconds * SECOND)
        while self.sleepers and self.sleepers[0][0] <= self.at:
            _, _, f = heapq.heappop(self.sleepers)
            if not f.done():
                f.set_result(None)


@dataclass(frozen=True, slots=True)
class Event:
    n: int
    ns: int
    kind: str
    epoch: int
    data: dict[str, int | float | bool | str]


class Trace:
    """Timing events only. Emit to clients via a bounded queue, never from the input lock."""

    def __init__(self, clock: Clock, limit: int = 4096):
        self.clock = clock
        self.events: deque[Event] = deque(maxlen=limit)
        self.seq = itertools.count(1)
        self._lock = threading.Lock()
        self.notify: Callable[[Event], None] | None = None
        self.unavailable = threading.Event()

    def add(self, kind: str, epoch: int = 0, **data) -> Event:
        with self._lock:
            event = Event(next(self.seq), self.clock.now(), kind, epoch, data)
            self.events.append(event)
        # The installed callback must be a nonblocking enqueue.
        if self.notify is not None and not self.unavailable.is_set():
            try:
                self.notify(event)
            except Exception:
                # A full or closed control pipe must never interrupt cleanup,
                # including an up event that can finish a pending drag.
                self.unavailable.set()
        return event

    def snapshot(self) -> list[Event]:
        with self._lock:
            return list(self.events)


@dataclass(frozen=True, slots=True)
class Sample:
    ns: int
    surface: Surface
    values: dict[tuple[str, str], float]
    seq: int
    digest: str
    state: str
    slider_state: str


@dataclass(frozen=True, slots=True)
class Pointer:
    ns: int
    surface: Surface
    point: Point
    human: bool
    selected: bool = False


@dataclass(frozen=True, slots=True)
class WordCue:
    word: str
    ns: int


@dataclass(frozen=True, slots=True)
class Words:
    interval: str
    revision: int
    text: str
    start_ns: int
    end_ns: int
    final: bool
    cues: tuple[WordCue, ...] = ()
    veto_only: bool = False
    # Unknown audio or unresolved contradictory directions during this interval.
    uncertain: bool = False


class Timeline:
    """One fresh image and a narrow history of rendered facts. No disk spool."""

    def __init__(self, clock: Clock):
        self.clock = clock
        self.latest: Frame | None = None
        # Monotonic even across changes that revert. Holds no extra media.
        self.scene = 0
        self.samples: deque[Sample] = deque(maxlen=480)
        self.pointers: deque[Pointer] = deque(maxlen=512)
        self.words: OrderedDict[str, Words] = OrderedDict()
        self.sent: deque[int] = deque(maxlen=128)

    def clear(self):
        self.latest = None
        self.samples.clear()
        self.pointers.clear()
        self.words.clear()
        self.sent.clear()

    def prune(self):
        t = self.clock.now()
        for trail in (self.samples, self.pointers):
            while trail and trail[0].ns < t - 10 * SECOND:
                trail.popleft()
        while self.words and next(iter(self.words.values())).end_ns < t - 30 * SECOND:
            self.words.popitem(last=False)
        if self.latest and t - self.latest.ns > 2 * SECOND:
            self.latest = None

    def see(self, frame: Frame):
        if self.latest and (frame.ns < self.latest.ns or frame.seq <= self.latest.seq):
            return False
        old = self.latest
        if (
            not old
            or old.surface != frame.surface
            or old.capture_fence != frame.capture_fence
            or old.state != frame.state
            or old.controls != frame.controls
            or old.focused != frame.focused
            or old.digest != frame.digest
            or old.modified != frame.modified
            or old.mode != frame.mode
        ):
            self.scene += 1
        self.latest = frame
        values = {
            (c.name, c.ref): c.value
            for c in frame.controls
            if c.role == Role.SLIDER and c.value is not None
        }
        self.samples.append(
            Sample(
                frame.ns,
                frame.surface,
                values,
                frame.seq,
                frame.digest,
                frame.state,
                frame.slider_state,
            )
        )
        self.prune()
        return True

    def value_at(
        self,
        ns: int,
        surface: Surface,
        key: tuple[str, str],
        max_age_ms: int = 180,
        *,
        state: str | None = None,
    ):
        for s in reversed(self.samples):
            if s.ns <= ns:
                if (
                    s.surface == surface
                    and (state is None or s.slider_state == state)
                    and ns - s.ns <= max_age_ms * MS
                    and key in s.values
                ):
                    return s.values[key], s.ns, s.seq
                break
        return None

    def human_at(self, ns: int, surface: Surface, window_ms: int = 650) -> Point | None:
        for pointer in reversed(self.pointers):
            if pointer.ns <= ns and pointer.human:
                if pointer.surface == surface and ns - pointer.ns <= window_ms * MS:
                    return pointer.point
                break
        return None

    def revise(self, words: Words) -> bool:
        old = self.words.get(words.interval)
        if old and (words.revision <= old.revision or old.final):
            return False
        now = self.clock.now()
        if (
            words.revision < 1
            or not words.interval
            or len(words.text) > 4096
            or words.end_ns < words.start_ns
            or len(words.cues) > 3
            or any(
                c.word not in ("that", "this", "there")
                or not words.start_ns <= c.ns <= words.end_ns
                for c in words.cues
            )
            or not now - 30 * SECOND <= words.end_ns <= now + 50 * MS
            or (old and words.start_ns != old.start_ns)
        ):
            return False
        self.words[words.interval] = words
        self.words.move_to_end(words.interval)
        while len(self.words) > 32:
            self.words.popitem(last=False)
        self.prune()
        return True
