"""A stop can arrive before Connect reaches the loop, during setup or during the first read."""

import asyncio
import threading
import time

import pytest

from aftertouch import protocol as p
from aftertouch.adapters.rules import Rules
from aftertouch.config import Profile
from aftertouch.service import Service
from aftertouch.session import Session
from aftertouch.types import Refused

from .rig import Rig

START = p.Packet(id=1, action=p.Connect(control=True, sliders=True))
EDIT = p.Packet(id=2, action=p.Command(text="raise exposure by one"))


def host(rig):
    return Service(lambda _: None, Profile(), desktop=rig, grants=(rig.grant(),))


@pytest.mark.parametrize(
    "signal",
    [
        p.Halt(),
        p.Halt(reason="pause"),
        p.Halt(reason="takeover"),
        p.Command(text="Please stop"),
        p.Command(text="cancel task"),
        p.Simple(type="disconnect"),
        *(
            p.Physical(event=event, ns=1)
            for event in ("key", "button", "motion", "escape", "failure")
        ),
    ],
    ids=[
        "stop",
        "pause",
        "takeover",
        "typed",
        "cancel",
        "disconnect",
        "key",
        "button",
        "motion",
        "escape",
        "host",
    ],
)
async def test_priority_reader_retires_queued_connection_and_command(signal):
    rig = Rig()
    service = host(rig)
    stop = p.Packet(id=3, action=signal)
    try:
        # The reader can get a whole burst before the loop runs even once.
        for packet in (START, EDIT, stop):
            assert service.preempt(packet, time.monotonic_ns()) is None
        for packet in (START, EDIT):
            with pytest.raises(Refused, match="Superseded"):
                await service.handle(packet)
        assert (await service.handle(stop))["status"] == "disconnected"
        assert service.session is None and not rig.events
        if signal.type != "disconnect":
            # No authority returns until a new explicit selection.
            with pytest.raises(Refused):
                await service.handle(EDIT.model_copy(update={"id": 4}))
            assert not rig.events
            fresh = START.model_copy(update={"id": 5})
            assert (await service.handle(fresh))["phase"] == "ready"
            changed = await service.handle(EDIT.model_copy(update={"id": 6}))
            assert changed["status"] == "verified" and len(rig.events) == 1
    finally:
        await service.close()


@pytest.mark.parametrize(
    "signal",
    [
        p.Physical(ns=1, event="motion", human=False),
        p.Command(text='type "stop"'),
        p.Speech(interval="a", revision=1, start_ns=1, end_ns=2, final=True, text="stop"),
        p.Onset(ns=1),
        p.Composing(ns=1),
    ],
    ids=["agent pointer", "literal words", "muted speech", "muted onset", "editing"],
)
async def test_other_traffic_cannot_invent_a_stop_or_an_edit(signal):
    rig = Rig()
    service = host(rig)
    try:
        packet = p.Packet(id=2, action=signal)
        assert service.preempt(packet, time.monotonic_ns()) is None
        assert (await service.handle(START))["phase"] == "ready"
        assert not rig.events
    finally:
        await service.close()


async def test_stop_inside_construction_prevents_even_the_first_observation(monkeypatch):
    rig = Rig()
    service = host(rig)
    original = Session.__init__

    def interrupt(session, *args, **kwargs):
        original(session, *args, **kwargs)
        assert service.session is None and service.opening
        service.preempt(p.Packet(id=2, action=p.Halt()), time.monotonic_ns())

    monkeypatch.setattr(Session, "__init__", interrupt)
    try:
        with pytest.raises(Refused, match="Connection interrupted"):
            await service.handle(START)
        assert not rig.events and next(rig.count) == 1
        assert service.status()["phase"] == "disconnected"
    finally:
        await service.close()


async def test_stop_before_a_direct_session_grant_does_not_arm_the_gate():
    rig = Rig()
    async with Session(rig, Rules()) as session:
        session.brake_now("stop")
        with pytest.raises(Refused, match="Control changed"):
            await session.connect([rig.grant()])
        assert session.gate.paused and not session.grants
        assert not rig.events and next(rig.count) == 1


@pytest.mark.parametrize(
    "signal", [p.Halt(), p.Physical(ns=1, event="motion")], ids=["stop", "takeover"]
)
async def test_stop_while_first_read_is_outstanding(signal):
    rig = Rig()
    service = host(rig)
    read = rig.capture
    started, finish = threading.Event(), threading.Event()

    def delayed(surface):
        frame = read(surface)
        started.set()
        assert finish.wait(3)
        return frame

    rig.capture = delayed
    connection = asyncio.create_task(service.handle(START))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        stop = p.Packet(id=2, action=signal)
        receipt = await asyncio.to_thread(service.preempt, stop, time.monotonic_ns())
        assert receipt and service.session.gate.paused
        finish.set()
        with pytest.raises(Refused):
            await asyncio.wait_for(connection, 3)
        assert not rig.events
        assert service.status()["phase"] == "disconnected"
        with pytest.raises(Refused):
            await service.handle(EDIT.model_copy(update={"id": 3}))
        assert not rig.events
    finally:
        finish.set()
        await asyncio.gather(connection, return_exceptions=True)
        await service.close()
