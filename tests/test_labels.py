"""Read-only ordered evidence, including cancellation and frame repetition."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import replace

import pytest

from aftertouch.adapters.base import Capabilities
from aftertouch.adapters.rules import Rules
from aftertouch.labels import Follow, Label, Series
from aftertouch.session import Session, Settings
from aftertouch.types import Op, Proposal, Rect, Refused

from .rig import Rig

REQUEST = "mark the green lights"


class Read:
    capabilities = Capabilities(
        "color", ("image/rgb",), "label", "crop", "discard", "in process", 1, 30, True, "on device"
    )

    def __init__(self, sequence=()):
        self.items = iter(sequence)
        self.calls = 0

    def read(self, image):
        self.calls += 1
        assert image.size == (80, 64)
        image.putpixel((0, 0), (14, 20, 25))
        return next(self.items, None)


class Local(Rules):
    async def propose(self, request):
        assert request.frame.image.size == (1, 1)
        return Proposal(op=Op.OBSERVE)


def plan(reader):
    return Follow(
        Rect(64, 33, 80, 64), reader, frozenset({"green", "blue"}), ((REQUEST, "green"),), 2, 25
    )


def grant(rig, reader):
    return rig.grant(control=False, sliders=False, editable=False, follow=plan(reader))


def test_two_fresh_readings_identity_and_replay():
    r = Rig()
    book = Series(plan(Read()))
    f = r.capture(r.surface)
    a, b = Label(1, "green"), Label(2, "green")
    f2 = replace(f, seq=f.seq + 1, ns=f.ns + 60_000_000)
    assert not book.consider(a, f)
    assert not book.consider(a, f)
    assert not book.consider(a, replace(f2, ns=f.ns + 5_000_000))
    assert book.consider(a, f2)
    book.accepted.append(a)
    assert not book.consider(a, f2)
    with pytest.raises(Refused):
        book.consider(Label(1, "blue"), f2)
    assert not book.consider(b, f2)
    assert not book.consider(None, f2)
    assert not book.consider(b, f2)
    assert not book.consider(b, replace(f2, seq=4, ns=f2.ns + 7_000_000_000))
    for bad in (Label(True, "blue"), Label(0, "blue"), Label(1, "grant"), Label(3, "green")):
        with pytest.raises(Refused):
            book.consider(bad, f2)


async def test_observe_and_mark_only_requested_results_no_os_inputs():
    a, b = Label(1, "blue"), Label(2, "green")
    reader = Read([a, None, a, a, a, a, a, a, b, b, b])
    r = Rig()
    events = []
    async with Session(r, Local(), Settings(fps=35)) as s:
        s.on_update = lambda kind, d: events.append((kind, d))
        await s.connect([grant(r, reader)])
        assert s.teaching and not s.gate.enabled
        await s.command("do not mark the green lights")
        assert not reader.calls
        result = await s.command(REQUEST)
        assert result.status == "observed" and not result.verified
        assert not r.events
        await s.command(REQUEST)
        signals = [data for kind, data in events if kind == "label"]
        assert [(d["index"], d["marked"]) for d in signals] == [(1, False), (2, True)]
        assert all("value" not in e.data for e in s.trace.events if e.kind == "label")
    assert s._series is None


async def test_no_label_after_stop_even_with_a_stalled_reader():
    active = threading.Event()
    release = threading.Event()

    class Slow(Read):
        def read(self, image):
            if self.calls:
                active.set()
                release.wait(timeout=1)
            self.calls += 1
            return Label(1, "green")

    r = Rig()
    async with Session(r, Local()) as s:
        await s.connect([grant(r, Slow())])
        running = asyncio.create_task(s.command(REQUEST))
        try:
            assert await asyncio.to_thread(active.wait, 2)
            await s.stop()
            assert s.gate.paused
        finally:
            release.set()
        await running
        assert not r.events and not any(e.kind == "label" for e in s.trace.snapshot())


async def test_labels_are_read_only_and_cannot_skip_or_escape_a_region():
    r = Rig()
    reader = Read([Label(2, "blue")] * 4)
    g = grant(r, reader)
    with pytest.raises(ValueError):
        remote = Read()
        remote.capabilities = replace(remote.capabilities, local=False)
        plan(remote)
    with pytest.raises(Refused):
        plan(reader).sample(replace(r.capture(r.surface), capture_region=Rect(35, 38, 50, 18)))
    with pytest.raises(Refused):
        plan(reader).sample(replace(r.capture(r.surface), focused=False))
    async with Session(r, Local()) as s:
        with pytest.raises(Refused):
            await s.connect([replace(g, control=True)])
        await s.connect([g])
        answer = await s.command(REQUEST)
        assert answer.status == "held" and "missed" in answer.message
        assert not r.events and not s.gate.enabled
        assert not any(e.kind == "label" for e in s.trace.snapshot())
