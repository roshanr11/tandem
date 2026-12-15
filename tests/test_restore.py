"""A failed attempt cannot make ‘that’ point through to an unrelated change."""

import asyncio

import pytest

from aftertouch.adapters.rules import Fault, Rules, Simulator
from aftertouch.session import Session

from .rig import Rig


@pytest.mark.parametrize(
    "phrase", ["Actually undo just that. Keep the color.", "Undo that", "undo"]
)
@pytest.mark.parametrize("case", ["outside", "unavailable", "late", "unanswered"])
async def test_no_implicit_restore_through_a_failed_edit(phrase, case):
    r = Rig()
    planner = (
        Simulator([Fault(), Fault(seconds=0.33, ignore_cancel=True), Fault()], default=0)
        if case == "late"
        else Rules()
    )
    async with Session(r, planner) as s:
        await s.connect([r.grant()])
        assert (await s.command("raise saturation by one")).verified
        if case == "late":
            first = asyncio.create_task(s.command("raise exposure by one"))
            await asyncio.sleep(0.025)
        else:
            if case == "unavailable":
                r.replace(r.items[1], enabled=False)
            text = {
                "outside": "raise exposure by 30",
                "unavailable": "raise exposure by one",
                "unanswered": "raise ambient light by ten",
            }[case]
            assert not (await s.command(text)).verified
        answer = await s.command(phrase)
        if case == "late":
            await first
        assert answer.status in ("question", "held")
        assert len(r.events) == 1 and r.items[0].value == 1
        assert (await s.command("restore saturation")).verified
        assert r.items[0].value == 0


@pytest.mark.parametrize("protect", ["color", "colour", "saturation", "contrast", "other"])
async def test_never_ignore_a_protected_effect(protect):
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        await s.command("raise saturation by one")
        answer = await s.command(f"undo just that. Keep the {protect}")
        assert not answer.verified and len(r.events) == 1


async def test_implicit_undo_is_consumed_but_named_undo_still_works():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        await s.command("raise saturation by one")
        await s.command("raise exposure by one")
        assert (await s.command("Actually undo just that. Keep the color.")).verified
        assert r.items[0].value == 1 and r.items[1].value == 0
        assert not (await s.command("undo that")).verified
        assert r.items[0].value == 1
        assert (await s.command("undo saturation")).verified
