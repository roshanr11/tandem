"""A direct Mac slider change needs a recent observation before any input."""

import asyncio
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from aftertouch.adapters.rules import Rules
from aftertouch.session import Session, Settings
from aftertouch.timing import MS

from .rig import Rig


class Window(Rig):
    native = True

    def __init__(self):
        super().__init__()
        self.delay_until = 0
        self.obsolete = set()
        self.posted = []
        self.receipts = {}

    def capture(self, surface):
        if time.monotonic_ns() < self.delay_until:
            time.sleep(0.045)
            image = super().capture(surface)
            self.obsolete.add(image.seq)
            return replace(image, mode="mac", ns=image.ns - 220 * MS, capture_fence=0)
        return replace(super().capture(surface), mode="mac", capture_fence=0)

    def post(self, frame, field, stroke, ticket):
        self.posted.append((frame.seq, time.monotonic_ns() - frame.oldest_ns))
        super().post(frame, field, stroke, ticket)
        self.receipts[ticket.epoch] = SimpleNamespace(
            frame=frame.seq, status="posted", started_ns=self.events[-1][2]
        )

    def delivery(self, epoch):
        return self.receipts.get(epoch)


@pytest.mark.parametrize(
    "interruption", ["none", "takeover", "different_control", "reverted", "always_old"]
)
async def test_brief_run_of_old_images_after_a_fast_decision(interruption):
    window = Window()
    decided = asyncio.Event()

    class Decide(Rules):
        async def propose(self, request):
            proposal = await super().propose(request)
            lag = 4000 if interruption == "always_old" else 1320
            window.delay_until = time.monotonic_ns() + lag * MS
            decided.set()
            return proposal

    async with Session(window, Decide(), Settings(serial=True)) as s:
        await s.connect([window.grant()])
        task = asyncio.create_task(s.command("Raise saturation by one"))
        await asyncio.wait_for(decided.wait(), 1)
        await asyncio.sleep(0.17)
        assert window.obsolete and not window.events
        if interruption == "takeover":
            await s.stop("takeover")
        elif interruption in {"different_control", "reverted"}:
            window.replace(window.items[1], value=3)
            if interruption == "reverted":
                await asyncio.sleep(0.42)
                window.replace(window.items[1], value=0)
        outcome = await asyncio.wait_for(task, 3)
        assert s.usage["requests"] == 1
        if interruption == "none":
            assert outcome.verified and len(window.posted) == 1
            assert sum(e.kind == "shared_read" for e in s.trace.snapshot()) == 1
            seq, age = window.posted[0]
            assert seq not in window.obsolete and age < 200 * MS
        else:
            assert not outcome.verified and not window.posted
            if interruption == "takeover":
                assert s.gate.paused
            if interruption == "always_old":
                assert "Check the window" in outcome.message
