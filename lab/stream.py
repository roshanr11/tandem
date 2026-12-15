"""Paced test source for the microphone callback. Synthetic/public audio only.

One stream, one decoder, continuous silence between recordings. Never send an
endpoint to the decoder. A frame is delivered at the end of its acquisition
interval, as with a real 20 ms sounddevice input block.
"""

from __future__ import annotations

import asyncio
import contextlib
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from aftertouch.speech import RATE, VoiceInput
from aftertouch.timing import MS, Words


@dataclass(frozen=True)
class Burst:
    pcm: bytes
    started: Callable[[int], None]
    finished: Callable[[], None]


class ClockedInput:
    def __init__(self, *, callback, samplerate, blocksize, channels, dtype):
        assert (samplerate, blocksize, channels, dtype) == (RATE, 320, 1, "int16")
        self.callback = callback
        self.shutdown = threading.Event()
        self.blocks = 0
        self.lag_ns = 0
        self.items = queue.Queue(maxsize=1)
        self.thread = threading.Thread(target=self._run, daemon=True, name="paced audio")
        self.ready = False

    def start(self):
        self.thread.start()

    def close(self):
        self.shutdown.set()

    def _run(self):
        now = time.monotonic_ns()
        current = None
        silence = bytes(640)
        while not self.shutdown.is_set():
            if current is None:
                with contextlib.suppress(queue.Empty):
                    current = self.items.get_nowait()
                    pos = 0
                    current.started(now)
            if current is not None:
                block = current.pcm[pos : pos + 640].ljust(640, b"\x00")
                pos += 640
            else:
                block = silence
            now += 20 * MS
            if self.shutdown.wait(max(0.0, (now - time.monotonic_ns()) / 1e9)):
                return
            self.lag_ns = max(self.lag_ns, time.monotonic_ns() - now)
            self.blocks += 1
            self.callback(block, 320, None, None)
            if current is not None and pos >= len(current.pcm):
                current.finished()
                current = None

    async def play(self, pcm: bytes):
        if self.shutdown.is_set():
            raise AssertionError("Input already closed")
        loop = asyncio.get_running_loop()
        start = loop.create_future()
        done = asyncio.Event()

        def began(ns):
            if not start.done():
                start.set_result(ns)

        self.items.put_nowait(
            Burst(
                pcm,
                lambda ns: loop.call_soon_threadsafe(began, ns),
                lambda: loop.call_soon_threadsafe(done.set),
            )
        )
        async with asyncio.timeout(1.5 + len(pcm) / 32000):
            first = await start
            while not done.is_set() and not self.shutdown.is_set():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(done.wait(), 0.05)
            return first


class MeteredVoice(VoiceInput):
    """Capture only the decoder intervals from the public/synthetic test source."""

    def __init__(self, *args, synthetic=False):
        super().__init__(*args)
        self.synthetic = synthetic
        self.onsets = {}
        self.synthetic_words = []
        self.ends = set()

    def handle(self, words: Words):
        self.onsets[words.interval] = words.start_ns
        if self.synthetic:
            self.synthetic_words.append(words)
        if words.final:
            self.ends.add(words.interval)
        super().handle(words)

    async def answer_after(self, start, timeout=3):
        async with asyncio.timeout(timeout):
            while True:
                interval, answer = await self.answers.get()
                if self.onsets.get(interval, 0) >= start - 5 * MS:
                    return interval, answer

    def transcript(self, item, start):
        if not self.synthetic:
            raise ValueError("Recording unavailable")
        words = [w for w in self.synthetic_words if w.start_ns >= start - 5 * MS]
        item["partial"] = [[w.text, (w.end_ns - start) / MS] for w in words if not w.final]
        item["final"] = next((w.text for w in reversed(words) if w.final), "")
