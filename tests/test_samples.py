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


def collect_samples(session):
    offers = []
    session.on_update = lambda kind, data: offers.append(data) if kind == "sample_offer" else None
    return offers


@pytest.mark.parametrize(("choice", "value"), [("earlier", 2), ("later", 3), ("keep", 4)])
async def test_a_button_chooses_only_one_of_the_displayed_readings(choice, value):
    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        offers = collect_samples(session)
        await offer(session, rig)
        (shown,) = offers
        assert shown["active"] and shown["name"] == "Saturation"
        assert (shown["earlier"], shown["later"], shown["current"]) == (2, 3, 4)
        token = shown["token"]
        assert len(token) == 32 and token not in repr(session.trace.snapshot())
        assert (await session.choose_sample("f" * 32, choice)).status == "held"
        assert (await session.choose_sample(token, "7")).status == "held"
        assert not rig.events and len(offers) == 1
        result = await session.choose_sample(token, choice)
        assert result.status == ("cleared" if choice == "keep" else "verified")
        assert offers[-1] == {"active": False}
        assert rig.items[0].value == value
        assert (await session.choose_sample(token, choice)).status == "held"
        assert (await session.command("earlier sample")).status == "held"
        assert len(rig.events) == (choice != "keep")


@pytest.mark.parametrize(
    "interruption", ["new", "stop", "cancel", "changed", "handoff", "disconnect"]
)
async def test_offer_cannot_apply_after_an_intervening_action(interruption):
    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        offers = collect_samples(session)
        await offer(session, rig)
        token = offers[-1]["token"]
        if interruption == "new":
            await offer(session, rig, base=4, settled=8)
        elif interruption == "changed":
            rig.replace(rig.items[0], value=5)
            await session.obs.fresh(after_ns=time.monotonic_ns())
            rig.replace(rig.items[0], value=4)
            await session.obs.fresh(after_ns=time.monotonic_ns())
        elif interruption == "disconnect":
            await session.disconnect()
        elif interruption == "handoff":
            await session.handoff()
        else:
            await session.stop(interruption)
        assert {"active": False} in offers
        assert (await session.choose_sample(token, "earlier")).status == "held"
        assert not rig.events
        if interruption == "new":
            assert offers[-1]["active"] and offers[-1]["token"] != token
            assert (await session.choose_sample(offers[-1]["token"], "earlier")).verified
            assert rig.items[0].value == 6


async def test_never_offer_the_current_position_as_an_edit():
    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        offers = collect_samples(session)
        await offer(session, rig, settled=3)
        (shown,) = offers
        assert shown["current"] == 3 and shown["earlier"] == 2 and "later" not in shown
        assert (await session.choose_sample(shown["token"], "later")).status == "held"
        assert (await session.choose_sample(shown["token"], "keep")).status == "cleared"
        assert not rig.events


@pytest.mark.parametrize(
    "value",
    [
        {"token": "0" * 32, "choice": "later", "value": 9},
        {"token": "", "choice": "earlier"},
        {"token": "0" * 32, "choice": "next"},
        {"token": "0" * 31, "choice": "keep"},
    ],
)
def test_sample_packet_requires_an_opaque_token_and_a_side(value):
    from aftertouch.protocol import Packet

    with pytest.raises(ValueError):
        Packet(id=10, action={"type": "choose_sample", **value})


@pytest.mark.parametrize("arrival", ["before", "during"])
async def test_changed_native_fence_blocks_a_displayed_correction(monkeypatch, arrival):
    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        offers = collect_samples(session)
        await offer(session, rig)
        token = offers[-1]["token"]
        begin = session.gate.begin

        def during(*args, **kwargs):
            rig.fence += 1
            return begin(*args, **kwargs)

        if arrival == "before":
            rig.fence += 1
        else:
            monkeypatch.setattr(session.gate, "begin", during)
        result = await session.choose_sample(token, "earlier")
        assert result.status == "held" and not rig.events
        assert offers[-1] == {"active": False}


@pytest.mark.parametrize("action", ["voice", "button", "update"])
async def test_a_reading_expires_even_when_nothing_appears_to_change(action):
    from dataclasses import replace

    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        offers = collect_samples(session)
        await offer(session, rig)
        token = offers[-1]["token"]
        session._pending_restore = replace(session._pending_restore, expires_ns=session.clock.now())
        if action == "voice":
            assert (await session.command("earlier sample")).status == "held"
        elif action == "button":
            assert (await session.choose_sample(token, "earlier")).status == "held"
        else:
            await session.obs.fresh(after_ns=time.monotonic_ns())
        assert offers[-1] == {"active": False}
        assert not rig.events


@pytest.mark.parametrize(
    ("mode", "local", "expected"),
    [("panel", True, True), ("mac", True, False), ("panel", False, False), ("mac", False, False)],
)
async def test_only_in_app_picture_readings_can_request_a_preview(mode, local, expected):
    from dataclasses import replace

    rig = Rig()
    rig.local_sliders = local
    capture = rig.capture
    rig.capture = lambda surface: replace(capture(surface), mode=mode, capture_fence=rig.fence)
    notices = []
    async with Session(rig, Rules(), Settings(serial=True)) as session:
        session.on_update = lambda key, value: (
            notices.append(value) if key == "sample_offer" else None
        )
        from aftertouch.policy import Grant

        await session.connect([Grant(rig.surface, control=True, sliders=True)], teaching=True)
        session.set_control(True)
        await offer(session, rig)
        card = notices[-1]
        assert card["earlier"] == 2 and card["later"] == 3 and card["current"] == 4
        assert ("picture_frame" in card) == expected
        if expected:
            assert card["picture_frame"] == session.timeline.latest.seq
        assert not rig.events
        assert (await session.choose_sample(card["token"], "keep")).status == "cleared"
        assert notices[-1] == {"active": False}
        assert not rig.events
