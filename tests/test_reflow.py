"""Narrow, pre-dispatch recovery on a moved button with the same OS identity."""

import asyncio
from dataclasses import replace

import pytest

from aftertouch.adapters.rules import Fault, Simulator
from aftertouch.session import Session, Settings
from aftertouch.types import Control, Rect, Role

from .rig import Rig


@pytest.mark.parametrize(
    "condition",
    [
        "moved",
        "replacement",
        "duplicate",
        "missing",
        "held",
        "wrong reply",
        "permission",
        "budget",
        "twice",
        "no-effect",
        "serial",
        "toggle",
        "stopped",
    ],
)
async def test_scope_of_one_replan(condition):
    rig = Rig()
    rig.state = ""
    button = Control("Fern", Role.BUTTON, Rect(40, 40, 70, 40), ref="os:11", checked=False)
    rig.items = (button,)
    names = frozenset({"Fern"})
    grant = rig.grant(
        approved_controls=names, follow_layout=names if condition != "permission" else frozenset()
    )
    first = Fault(0.16, ignore_cancel=True)
    second = Fault(0.05, raw='{"op":"click","target":"Plum"}' if condition == "wrong reply" else "")
    planner = Simulator([first, second])
    settings = Settings(
        serial=condition == "serial", request_budget=1 if condition == "budget" else 3
    )

    def expected(frame, p, c):
        return lambda f: f.digest != frame.digest

    async with Session(rig, planner, settings, expectation=expected) as s:
        await s.connect([grant])
        first_plan, second_plan = asyncio.Event(), asyncio.Event()

        def notify(e):
            if e.kind == "plan":
                (second_plan if first_plan.is_set() else first_plan).set()

        s.trace.notify = notify
        action = asyncio.create_task(s.command("Press Fern"))
        await asyncio.wait_for(first_plan.wait(), 1)
        await asyncio.sleep(0.015)
        if condition == "replacement":
            rig.replace(button, ref="os:12")
        elif condition == "toggle":
            rig.replace(button, checked=True)
        elif condition == "duplicate":
            rig.items += (replace(button, ref="os:22", rect=button.rect.offset(90, 0)),)
        elif condition == "missing":
            rig.items = ()
        elif condition == "held":
            rig.replace(button, enabled=False)
        else:
            rig.replace(button, rect=button.rect.offset(100, 5))
        rig.color += 1
        if not s.obs.serial:
            s.obs.wake()
        if condition in ("stopped", "twice"):
            await asyncio.wait_for(second_plan.wait(), 1)
            if condition == "stopped":
                await s.stop()
            else:
                rig.replace(rig.items[0], rect=button.rect.offset(220, 5))
                s.obs.wake()
        if condition == "no-effect":
            rig.ignore = True
        result = await action
        await asyncio.sleep(0.165)
        assert s.usage["requests"] <= 2
        if condition == "no-effect":
            assert result.status == "uncertain" and len(rig.events) == 1 and s.gate.paused
        elif condition in ("moved", "serial"):
            assert result.verified and len(rig.events) == 1
            assert s.usage["requests"] == 2
            assert sum(e.kind == "reground" for e in s.trace.snapshot()) == 1
            if condition == "moved":
                assert any(e.kind == "late" for e in s.trace.snapshot())
        else:
            assert result.status in ("held", "stopped") and not rig.events
