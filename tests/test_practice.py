"""Teaching feedback describes observed controls without taking credit for a change."""

from dataclasses import replace

import pytest

from aftertouch.adapters.rules import Rules
from aftertouch.gate import Ticket
from aftertouch.guidance import Guide, Practice
from aftertouch.session import Session, Settings
from aftertouch.timing import MS, SECOND
from aftertouch.types import Op, Proposal, Role

from .rig import Rig


def cue(r, instruction="bring out the colors", amount=1, **changes):
    first = replace(r.capture(None), ns=SECOND)
    c = replace(first.controls[0], **changes)
    first = replace(first, controls=(c, *first.controls[1:]))
    guide = Guide.start("How do I " + instruction)
    ticket = Ticket(1, 12, r.surface, 5 * SECOND, 0)
    proposal = Proposal(op=Op.ADJUST, target=c.name, amount=amount)
    return Practice.start(guide, first, ticket, first.ns, proposal, c)


def sample(watch, rig, ms, age=8, **changes):
    frame = replace(rig.capture(None), ns=SECOND + ms * MS, **changes)
    return watch.observe(frame, frame.ns + age * MS)


def test_feedback_waits_for_a_stable_reading_and_clears_if_reversed():
    r = Rig()
    watch = cue(r)
    assert watch is not None
    assert sample(watch, r, 150) == ""
    r.replace(r.items[0], value=1)
    assert sample(watch, r, 175) == ""
    assert sample(watch, r, 324) == ""
    r.replace(r.items[0], value=2, focused=True)
    assert sample(watch, r, 325) == ""
    assert sample(watch, r, 475) == "“Saturation” moved from 0 to 2. You can keep adjusting."
    assert not r.events
    r.replace(r.items[0], value=0)
    assert sample(watch, r, 625) == ""
    r.replace(r.items[0], value=-1)
    assert sample(watch, r, 950) == sample(watch, r, 1200) == ""
    r.replace(r.items[0], value=1.5)
    assert sample(watch, r, 1550) == sample(watch, r, 1730) == ""


def test_specific_amount_and_direction_and_long_observation_gap():
    r = Rig()
    watch = cue(r, "lower saturation by two", -2)
    r.replace(r.items[0], value=-1)
    assert sample(watch, r, 200) == sample(watch, r, 400) == ""
    r.replace(r.items[0], value=-3)
    assert sample(watch, r, 600) == sample(watch, r, 800) == ""
    r.replace(r.items[0], value=-2)
    assert sample(watch, r, 1000) == sample(watch, r, 3100) == ""
    assert "to -2" in sample(watch, r, 3450)
    assert sample(watch, r, 45000) is None


@pytest.mark.parametrize(
    "change",
    [
        "document",
        "name",
        "object",
        "enabled",
        "focus",
        "role",
        "bounds",
        "limit",
        "other",
        "duplicate",
        "selection",
        "nan",
        "stale",
        "late",
        "mode",
        "seq",
        "age",
        "window",
    ],
)
def test_invalid_or_ambiguous_evidence_retires_the_reading(change):
    r = Rig()
    watch = cue(r)
    r.replace(r.items[0], value=1)
    assert sample(watch, r, 200) == ""
    overrides = {}
    if change == "document":
        r.state = "document-2"
    elif change == "other":
        r.replace(r.items[1], value=2)
    elif change == "duplicate":
        r.items += (replace(r.items[0], ref="duplicate"),)
    elif change == "focus":
        r.focused = False
    elif change == "selection":
        r.replace(r.items[2], selection=(0, 2))
    elif change == "mode":
        overrides["mode"] = "mac"
    elif change == "seq":
        overrides["seq"] = 2
    elif change == "stale":
        overrides["controls_ns"] = SECOND + 190 * MS
    elif change == "age":
        overrides["age"] = 251
    elif change == "late":
        overrides["age"] = -1
    elif change == "window":
        r.surface = replace(r.surface, pid=85)
    else:
        c = r.items[0]
        r.replace(
            c,
            **{
                "name": dict(name="Sat"),
                "object": dict(ref="new"),
                "enabled": dict(enabled=False),
                "role": dict(role=Role.LABEL),
                "bounds": dict(rect=replace(c.rect, x=c.rect.x + 1)),
                "limit": dict(value=21),
                "nan": dict(value=float("nan")),
            }[change],
        )
    assert sample(watch, r, 480, **overrides) is None


@pytest.mark.parametrize(
    "changes",
    [
        {"ref": ""},
        {"stepper": True},
        {"enabled": False},
        {"value": 20},
        {"low": None},
        {"native_value": 0.01},
        {"role": Role.TEXT},
        {"step": 0},
        {"name": "password"},
    ],
)
def test_no_unbound_unreadable_or_private_progress(changes):
    assert cue(Rig(), **changes) is None


@pytest.mark.parametrize("event", ["stop", "authority", "reply", "disconnect", "end", "ref"])
async def test_local_reading_has_no_ticket_history_dispatch_or_automatic_next_step(event):
    r = Rig()
    notices = []
    async with Session(r, Rules()) as s:
        s.on_update = lambda kind, data: notices.append((kind, data))
        await s.connect([r.grant()], teaching=True)
        await s.command("Teach me how to make it brighter then bring out the colors")
        assert s._practice and s.obs.practicing
        assert not s.step.applied and not s.step.edit
        r.replace(r.items[1], value=2)
        first = await s.obs.fresh(after_ns=s.clock.now())
        await s.obs.until(lambda _: bool(s.step.reading), first.ns)
        assert s.step.reading.startswith("“Exposure” moved from 0 to 2")
        entries = [msg for kind, msg in notices if kind == "guide" and msg.get("reading")]
        assert len(entries) == 1 and not entries[0]["applied"] and not entries[0]["token"]
        assert not s.actions.history and not r.events and s.usage["requests"] == 1
        assert s.step.guide.index == 0 and not s.step.edit
        assert "Exposure" not in repr(s.trace.snapshot())
        assert (await s.apply_step("0" * 32)).status == "held"
        if event == "authority":
            s.set_control(True)
        elif event == "stop":
            await s.stop()
        elif event == "disconnect":
            await s.disconnect()
        elif event == "reply":
            await s.command("next step")
            assert s.step.guide.index == 1 and s.step.reading == ""
            assert s.usage["requests"] == 2 and s._practice.name == "Saturation"
            await s.command("end guide")
        elif event == "end":
            await s.command("end guide")
        else:
            r.replace(r.items[1], ref="other")
            await s.obs.fresh(after_ns=s.clock.now())
            assert not s.step.reading
            r.replace(r.items[1], ref="two")
            await s.obs.fresh(after_ns=s.clock.now())
            assert not s.step.reading
        assert not s._practice and not s.obs.practicing
        assert not r.events and not s.actions.history


@pytest.mark.parametrize(
    "grant,settings",
    [(True, Settings()), (False, Settings(local_only=False)), (False, Settings(serial=True))],
)
async def test_no_monitor_in_control_cloud_or_serial_modes(grant, settings):
    r = Rig()
    async with Session(r, Rules(), settings) as s:
        await s.connect([r.grant(control=grant)])
        await s.command("Help me bring out the colors")
        assert s.step and not s._practice and not s.obs.practicing
        assert bool(s.step.edit) == grant


def test_reading_waits_while_typing_in_the_bar_and_rechecks_an_unchanged_editor():
    r = Rig()
    watch = cue(r)
    assert sample(watch, r, 110, focused=False, bar_focused=True) == ""
    assert sample(watch, r, 1250, focused=False, bar_focused=True) == ""
    assert sample(watch, r, 1300) == ""
    r.replace(r.items[0], value=1)
    assert sample(watch, r, 1340) == ""
    assert "moved from 0 to 1" in sample(watch, r, 1490)
    assert not r.events


@pytest.mark.parametrize("change", ["value", "selection", "document", "late", "both", "focus"])
def test_bar_time_cannot_supplant_focus_or_credit_an_unseen_edit(change):
    r = Rig()
    watch = cue(r)
    if change == "value":
        r.replace(r.items[0], value=3)
    if change == "selection":
        r.replace(r.items[2], selection=(0, 2))
    if change == "document":
        r.state = "document-2"
    assert (
        sample(
            watch,
            r,
            45_000 if change == "late" else 110,
            focused=change == "both",
            bar_focused=change != "focus",
        )
        is None
    )
    assert not r.events
