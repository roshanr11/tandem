"""Changing an annotation never borrows authority from a previous edit."""

import asyncio
import time
from dataclasses import replace

import pytest

from aftertouch import cues
from aftertouch.adapters.rules import Fault, Rules, Simulator
from aftertouch.session import Session, Settings
from aftertouch.timing import Words
from aftertouch.types import Rect

from .rig import Rig


@pytest.mark.parametrize(
    "phrase",
    [
        "make it bigger",
        "set gold",
        "make it gold",
        "shrink",
        "don't enlarge the highlight",
        "I said make the cue pink",
        "set the cue to yellow and lower saturation",
    ],
)
def test_change_requires_a_single_explicit_annotation(phrase):
    assert not cues.edit(phrase)


async def test_local_style_revision_in_teaching_and_mixed_input():
    r = Rig()
    async with Session(r, Rules(), Settings(request_budget=1)) as s:
        await s.connect([r.grant(control=False)])
        assert (await s.command("show me saturation")).status == "shown"
        mark = r.overlay.mark
        assert mark and not s.gate.enabled
        epoch = s.gate.epoch
        s.mic(True)
        when = time.monotonic_ns()
        for i, text in enumerate(("make", "make the", "make the cue", "make the cue pink"), 1):
            last = i == 4
            result = await s.hear(
                Words("cue", i, text, when, time.monotonic_ns(), last), stable=True
            )
            await asyncio.sleep(0.025)
            if not last:
                assert result.status == "listening" and r.overlay.mark is mark
        assert result.status == "shown" and r.overlay.mark == replace(mark, tint="rose")
        s.mic(False)
        assert (await s.command("enlarge the highlight")).status == "shown"
        assert r.overlay.mark == replace(mark, tint="rose", large=True)
        await s.command("please change that cue to mint")
        await s.command("make the cue smaller")
        assert r.overlay.mark == mark and s.gate.epoch == epoch
        assert (await s.command("clear cue")).status == "cleared"
        assert (await s.command("make the cue gold")).status == "held"
        assert not r.overlay.mark and not r.events
        assert not s.gate.enabled and s.usage["requests"] == 1


@pytest.mark.parametrize("change", ["moved", "duplicate", "switched", "removed", "bar", "pixel"])
async def test_cue_follows_only_one_stable_control(change):
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        await s.command("show me exposure")
        await s.command("set the cue to yellow")
        mark = r.overlay.mark
        c = r.items[1]
        dest = c.rect.offset(186, 4)
        frame = r.capture(r.surface)
        if change in ("moved", "pixel"):
            r.replace(c, rect=dest)
            frame = replace(frame, controls=r.items, mode="pixel" if change == "pixel" else "ax")
        if change in ("bar", "switched"):
            frame = replace(frame, focused=False, bar_focused=change == "bar")
        if change == "removed":
            frame = replace(frame, controls=r.items[:1])
        if change == "duplicate":
            frame = replace(frame, controls=r.items + (replace(c, ref="copy", rect=dest),))
        s.actions.refresh(frame)
        if change == "moved":
            assert r.overlay.mark == replace(mark, rect=dest)
        elif change == "bar":
            assert not frame.focused and r.overlay.mark is mark
        else:
            assert not r.overlay.mark
        assert not r.events


@pytest.mark.parametrize("partial", [False, True])
async def test_clear_wins_against_late_highlight(partial):
    r = Rig()
    async with Session(r, Simulator([Fault(0.14, ignore_cancel=True)])) as s:
        await s.connect([r.grant()])
        plan = asyncio.Event()
        s.trace.notify = lambda e: plan.set() if e.kind in ("plan", "prefetch") else None
        if partial:
            s.mic(True)
            ns = time.monotonic_ns()
            await s.hear(Words("interval", 1, "show me exposure", ns, ns, False), stable=True)
        else:
            task = asyncio.create_task(s.command("show me exposure"))
        await asyncio.wait_for(plan.wait(), 1)
        await asyncio.sleep(0.015)
        assert (await s.command("clear cue")).status == "cleared"
        if not partial:
            assert (await task).status == "stopped"
        await asyncio.sleep(0.18)
        assert not r.overlay.mark and not r.events
        assert any(e.kind == "late" for e in s.trace.snapshot())


def test_number_column_contains_only_neighbors():
    r = Rig()
    base = replace(r.items[0], rect=Rect(320, 55, 80, 32), stepper=True)
    rows = [replace(base, rect=base.rect.offset(0, n * 38)) for n in (3, 0, 1, 6, 2)]
    frame = replace(r.capture(r.surface), controls=tuple(rows))
    assert cues.column(frame, rows[2]) == Rect(320, 55, 80, 146)
    assert cues.column(frame, rows[3]) is None


async def test_handoff_points_to_the_surviving_edit():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        for text in ("raise saturation by three", "raise exposure by one", "undo just that"):
            assert (await s.command(text)).verified
        out = await s.command("Show me what you changed. I'll do the next one.")
        assert out.status == "handoff" and not s.gate.enabled
        assert out.message == "Saturation 0 → 3  ·  Exposure restored"
        assert s.actions.last_target == "Saturation"
        assert r.overlay.mark.caption == "Saturation 0 → 3"
        assert r.overlay.mark.rect == r.items[0].rect
        r.replace(r.items[0], value=6)
        s.actions.refresh(r.capture(r.surface))
        assert not r.overlay.mark and not s.actions.last_target
        assert (await s.command("raise exposure by one")).status == "held"
        assert r.items[0].value == 6 and r.items[1].value == 0


@pytest.mark.parametrize("drift", ("none", "during", "after", "removed", "duplicate"))
async def test_recap_respects_the_participant_and_current_selection(drift):
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        assert (await s.command("raise saturation by one")).verified
        if drift == "during":
            r.replace(r.items[0], value=7)
            await s.obs.fresh(after_ns=s.clock.now())
        assert (await s.command("raise saturation by one")).verified
        if drift == "after":
            r.replace(r.items[0], value=9)
        elif drift == "removed":
            r.items = r.items[1:]
        elif drift == "duplicate":
            r.items += (replace(r.items[0], ref="copy"),)
        out = await s.command("my turn")
        assert out.status == "handoff" and not s.gate.enabled
        if drift in ("none", "during"):
            expected = "Saturation 0 → 2" if drift == "none" else "Saturation 7 → 8"
            assert r.overlay.mark.caption == out.message == expected
        else:
            assert out.message == "Saturation changed again"
            assert r.overlay.mark is None and not s.actions.last_target


async def test_restored_property_only_and_teaching_only_handoffs():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        assert (await s.command("raise exposure by one")).verified
        assert (await s.command("undo just that")).verified
        assert (await s.command("my turn")).message == "Exposure restored"
        assert r.overlay.mark.caption == "Exposure restored to 0"

    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant(control=False)])
        await s.command("show me exposure")
        assert (await s.command("my turn")).message == "You have control."
        assert r.overlay.mark.caption == "Your turn  ·  Exposure"
        assert not r.events


@pytest.mark.parametrize("while_waiting", ["clear", "stop", "rearm", "bad_frame"])
async def test_handoff_releases_control_before_observation(monkeypatch, while_waiting):
    from aftertouch.types import Refused

    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        await s.command("show me saturation")
        blocked, release = asyncio.Event(), asyncio.Event()

        async def fresh(**kwargs):
            blocked.set()
            await release.wait()
            if while_waiting == "bad_frame":
                raise Refused("Capture failed")
            return r.capture(r.surface)

        monkeypatch.setattr(s.obs, "fresh", fresh)
        pending = asyncio.create_task(s.command("my turn"))
        await asyncio.wait_for(blocked.wait(), 1)
        assert not s.gate.enabled and not r.overlay.mark and s.teaching
        if while_waiting == "stop":
            await s.stop()
        elif while_waiting == "clear":
            await s.command("clear cue")
        elif while_waiting == "rearm":
            s.set_control(True)
        release.set()
        assert (await pending).status == "handoff"
        assert s.gate.paused == (while_waiting == "stop")
        assert s.gate.enabled == (while_waiting == "rearm")
        assert r.overlay.mark is None and not r.events


async def test_hand_back_while_paused_stays_read_only_after_resume():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        await s.stop()
        assert (await s.command("hand it back")).status == "handoff"
        assert s.teaching and s.gate.paused and not s.gate.enabled
        await s.resume()
        assert (await s.command("raise exposure by one")).status == "held"
        assert not s.gate.paused and not r.events


async def test_handoff_button_revokes_before_returning_to_ui():
    r = Rig()
    async with Session(r, Simulator([Fault(0.18, ignore_cancel=True)])) as s:
        await s.connect([r.grant()])
        active = asyncio.create_task(s.command("raise saturation by one"))
        await asyncio.sleep(0.02)
        pending = s.handoff()
        assert s.teaching and not s.gate.enabled
        s.set_control(True)
        assert (await active).status == "stopped"
        assert (await pending).status == "handoff"
        await asyncio.sleep(0.2)
        assert not r.events and not r.overlay.mark and s.gate.enabled


async def test_repeating_a_cue_keeps_it_but_a_different_preview_never_becomes_it():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()], teaching=True)
        assert (await s.command("show me exposure")).status == "shown"
        await s.command("clear cue")
        assert not r.overlay.mark
        assert (await s.command("show me it again")).status == "shown"
        assert s.actions.last_target == "Exposure"
        assert (await s.command("raise saturation by one")).status == "held"
        assert r.overlay.mark.rect == r.items[0].rect
        assert not s.actions.last_target
        s.set_control(True)
        assert not (await s.command("turn it up")).verified
        assert not r.events


async def test_known_teaching_cue_survives_a_matching_edit_that_needs_permission():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()], teaching=True)
        await s.command("show me exposure")
        assert (await s.command("raise exposure by one")).status == "held"
        assert s.actions.last_target == "Exposure"
        s.set_control(True)
        assert (await s.command("turn it up")).verified
        assert r.items[1].value == 1


@pytest.mark.parametrize("left", [342, 868])
def test_wide_inspector_caption_does_not_cover_larger_preview(left):
    pytest.importorskip("Xlib")
    from aftertouch.desktop.overlay import position
    from aftertouch.types import Mark

    surface = replace(Rig().surface, bounds=Rect(38, 34, 2048, 1100))
    mark = Mark(surface, Rect(38 + left, 210, 838, 32), "Saturation")
    label, line = position(mark, 162, 34)
    assert label and len(line) == 2
    if left == 342:
        assert label.x + label.w < left and max(x for x, _ in line) < left
    else:
        assert label.x > left + 838 and min(x for x, _ in line) > left + 838
    # If there is only one place where the wide caption will fit, use it.
    long, _ = position(mark, 415, 38)
    assert long and 4 <= long.x and long.x + long.w <= 2044
