"""Corrections choose evidence from one gesture. They are fresh, gated edits."""

import time

import pytest

from aftertouch.adapters.rules import Rules
from aftertouch.executor import Change
from aftertouch.session import Session, Settings
from aftertouch.timing import MS

from .rig import Rig


async def offer(session, rig, *, base=0, settled=4):
    original = rig.items[0]
    rig.replace(original, value=settled)
    change = Change(rig.surface, original, base, settled, session.gate.epoch, state=rig.state)
    session.actions.moving = change
    session.actions.expected = settled
    session.actions.history.append(change)
    cue = time.monotonic_ns() - 190 * MS
    change.rendered.extend(
        [(cue - 6 * MS, base + 2), (cue + MS, base + 3), (cue + 185 * MS, settled)]
    )
    return await session.stop("there", cue_ns=cue)


async def test_cancel_between_choice_and_ticket_still_wins(monkeypatch):
    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        assert (await offer(session, rig)).brake.estimate == 3
        begin = session.gate.begin

        def intervening_cancel(*args, **kwargs):
            session.gate.brake("cancel", pause=False)
            return begin(*args, **kwargs)

        monkeypatch.setattr(session.gate, "begin", intervening_cancel)
        outcome = await session.correct(later=False)
        assert not rig.events and outcome.status == "held"
        assert rig.items[0].value == 4


@pytest.mark.parametrize("interruption", ["cancel", "pause", "hold", "fence", "none"])
async def test_choosing_another_window_cannot_outrun_intervention(monkeypatch, interruption):
    from dataclasses import replace

    rig = Rig()
    other = replace(rig.surface, document="Second", window="2")
    rig.allowed = (rig.surface, other)
    capture = rig.capture
    rig.capture = lambda surface: replace(capture(surface), surface=surface)
    rig.check = lambda *args: None
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant(focus=True), rig.grant(focus=True, surface=other)])
        select = session.obs.select
        observed = []

        def intervening_select(target):
            select(target)
            observed.append(target)
            if interruption in ("cancel", "pause"):
                session.gate.brake(interruption, pause=interruption == "pause")
            elif interruption == "hold":
                assert session.gate.hold(session.gate.epoch, time.monotonic_ns(), typing=True)
            elif interruption == "fence":
                rig.fence += 1

        monkeypatch.setattr(session.obs, "select", intervening_select)
        outcome = await session.command("switch to the other window")
        assert observed == [other], outcome
        if interruption == "none":
            assert outcome.verified and len(rig.events) == 1
        else:
            assert not rig.events and not outcome.verified


@pytest.mark.parametrize("action", ["correction", "restore", "movement", "handoff", "readback"])
async def test_same_slider_and_window_on_another_document(action):
    from aftertouch.history import recap

    rig = Rig()
    async with Session(rig, Rules(), Settings(pace=0.1)) as session:
        await session.connect([rig.grant()])
        if action == "correction":
            assert (await offer(session, rig)).brake.estimate == 3
            rig.state = "document-2"
            result = await session.correct(later=False)
            assert not rig.events and not result.verified
            return
        if action == "readback":
            rig.after = lambda stroke: setattr(rig, "state", "document-2")
            result = await session.command("raise saturation by one")
            assert result.status == "uncertain" and len(rig.events) == 1
            assert session.gate.paused
            return
        if action == "movement":
            session.actions.step_limit = 2

            def change_document(event):
                if event.kind == "step":
                    rig.state = "document-2"

            session.trace.notify = change_document
            result = await session.command("raise saturation slowly")
            assert len(rig.events) == 1 and not result.verified
            return
        assert (await session.command("raise saturation by one")).verified
        rig.state = "document-2"
        if action == "handoff":
            _, target, _ = recap(session.actions.history, rig.capture(rig.surface))
            assert target is None
            return
        await session.obs.fresh(after_ns=time.monotonic_ns())
        answer = await session.command("restore saturation")
        assert not answer.verified and len(rig.events) == 1


@pytest.mark.parametrize("action", ["restore", "correction", "cue"])
async def test_observed_round_trip_does_not_reinstate_binding(action):
    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        if action == "restore":
            assert (await session.command("raise saturation by one")).verified
        elif action == "cue":
            assert (await session.command("show me saturation")).status == "shown"
        else:
            assert (await offer(session, rig)).brake.estimate == 3
        count = len(rig.events)
        rig.state = "document-2"
        await session.obs.fresh(after_ns=time.monotonic_ns())
        rig.state = "document-1"
        await session.obs.fresh(after_ns=time.monotonic_ns())
        if action == "cue":
            assert rig.overlay.mark is None and not session.actions.last_target
        else:
            result = await session.command(
                "restore saturation" if action == "restore" else "earlier sample"
            )
            assert not result.verified
        assert len(rig.events) == count


def test_inert_draft_keeps_exact_payload_review_when_heading_size_changes():
    from dataclasses import replace

    from aftertouch.desktop.x11 import _state

    rig = Rig()
    a, b, text = rig.items
    resized = (replace(a, value=2), b, text)
    assert _state(rig.items) != _state(resized)
    scope = _state(resized, slider_scope=True)
    assert scope == _state(rig.items, slider_scope=True)
    assert scope != _state((a, b, replace(text, content="another draft")), slider_scope=True)
    assert scope != _state((replace(a, ref="other"), b, text), slider_scope=True)
    assert scope != _state((a, b, replace(text, selection=(1, 2))), slider_scope=True)
    assert scope != _state((a, b, replace(text, caret=1)), slider_scope=True)
