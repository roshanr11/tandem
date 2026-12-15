"""Describe only verified steps when a short insertion is interrupted."""

import asyncio
from dataclasses import asdict

import pytest

from aftertouch.adapters.rules import Rules
from aftertouch.session import Session
from aftertouch.types import Phase, Refused

from .rig import Rig

DRAFT = "Aurora"


async def begin(session, guide):
    if guide:
        await session.command(f'guide me through type "{DRAFT}"')
        assert session.step and session.step.edit
        token = session.step.edit.token
        return token, asyncio.create_task(session.apply_step(token))
    return None, asyncio.create_task(session.command(f'type "{DRAFT}"'))


@pytest.mark.parametrize("guide", [True, False])
@pytest.mark.parametrize("reason", ["stop", "takeover", "escape", "cancel"])
@pytest.mark.parametrize("length", [1, 3, len(DRAFT)])
async def test_stop_between_the_post_and_readback(reason, length, guide):
    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        loop = asyncio.get_running_loop()
        stop = loop.create_future()

        def brake():
            stop.set_result(session.brake_now(reason))

        def interrupt(stroke):
            if len(rig.events) == length:
                # The host callback runs under the dispatch lock. Stop
                # immediately after its return, before the next readback.
                loop.call_soon(brake)

        rig.after = interrupt
        token, work = await begin(session, guide)
        receipt = await asyncio.wait_for(stop, 2)
        status = await session.finish_brake(receipt)
        await work
        assert session.actions.insertion is None
        # The last input did land in this editor, but Tandem couldn't have
        # confirmed it before stopping. No guess about the current text.
        assert rig.items[-1].content == DRAFT[:length]
        assert status.steps == length - 1 and not status.verified
        assert f"Verified {length - 1} of 6 typing steps" in status.message
        assert status.message == session.notice and "Check the document" in status.message
        assert DRAFT[:3] not in str(asdict(receipt)) + str(asdict(status))
        assert bool(status.frame) == (length > 1)
        assert session.gate.paused == (reason != "cancel")
        if session.gate.paused:
            await session.resume()
        if token:
            assert not (await session.apply_step(token)).verified
        assert len(rig.events) == length
        assert "typing steps" not in (await session.stop()).message


@pytest.mark.parametrize("guide", [True, False])
@pytest.mark.parametrize("failure", ["preflight", "uncertain", "focus", "selection"])
async def test_midway_refusal_keeps_the_verified_prefix(failure, guide):
    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])

        def preflight(stroke):
            if len(rig.events) == 2 and failure == "preflight":
                raise Refused("Control moved")

        def changed(stroke):
            if len(rig.events) == 3:
                if failure == "uncertain":
                    raise OSError("Private document")
                if failure == "focus":
                    rig.focused = False
                if failure == "selection":
                    rig.replace(rig.items[-1], selection=(2, 1))

        rig.before, rig.after = preflight, changed
        token, work = await begin(session, guide)
        result = await work
        assert result.status == "uncertain" and result.steps == 2
        assert result.frame and "Verified 2 of 6 typing steps" in result.message
        assert session.notice == result.message and session.phase == Phase.PAUSED
        assert "Private" not in result.message and DRAFT[:2] not in result.message
        assert session.actions.insertion is None and session.gate.paused
        rig.focused = True
        rig.replace(rig.items[-1], selection=None)
        await session.resume()
        if token:
            assert not (await session.apply_step(token)).verified
        count = 2 if failure == "preflight" else 3
        assert len(rig.events) == count and rig.items[-1].content == DRAFT[:count]


async def test_initial_refusal_and_success_never_leave_a_partial_notice():
    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        rig.replace(rig.items[-1], content="one", selection=(0, 1))
        assert not (await session.command('type "abc"')).verified
        assert not rig.events and not session.actions.insertion
        rig.replace(rig.items[-1], selection=None)
        await session.obs.fresh(after_ns=session.clock.now())
        text = "A🌄b"
        result = await session.command(f'type "{text}"')
        assert result.verified and result.steps == len(text)
        assert not session.actions.insertion
        assert "typing steps" not in (await session.stop()).message
        assert rig.items[-1].content == text + "one"


@pytest.mark.parametrize("guide", [False, True])
@pytest.mark.parametrize("reason", ["stop", "takeover", "cancel"])
async def test_brake_on_input_thread_wins_even_if_edit_wakes_before_ui(reason, guide):
    # The dispatcher can see the invalidated ticket before the control
    # loop receives the brake receipt. Delay only the UI acknowledgement.
    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        loop = asyncio.get_running_loop()
        stopped = loop.create_future()

        def brake():
            stopped.set_result(session.brake_now(reason))

        def posted(stroke):
            if len(rig.events) == 3:
                loop.call_soon(brake)

        rig.after = posted
        token, work = await begin(session, guide)
        receipt = await asyncio.wait_for(stopped, 1)
        result = await asyncio.wait_for(work, 2)
        assert result.status == "stopped"
        assert session.gate.epoch == receipt.epoch
        assert result.steps == 2 and "Verified 2 of 6 typing steps" in result.message
        assert "Check the document" in result.message
        status = await session.finish_brake(receipt)
        assert status.status == ("stopped" if reason == "cancel" else "paused")
        assert status.steps == 2 and session.notice == status.message
        assert len(rig.events) == 3 and rig.items[-1].content == DRAFT[:3]
        assert session.gate.paused == (reason != "cancel")
        assert not session.actions.insertion
        if token:
            assert not (await session.apply_step(token)).verified
