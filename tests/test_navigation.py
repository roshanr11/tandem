"""The local navigation grant is narrower than the ordinary action API."""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace

import pytest

from aftertouch.adapters.rules import Rules
from aftertouch.gate import Kind
from aftertouch.navigation import Navigation
from aftertouch.policy import Verdict, assess, resolve
from aftertouch.session import Session, Settings
from aftertouch.types import Control, Op, Proposal, Rect, Role

from .rig import Rig

GOAL = "find a blue balloon"
STEP = Proposal(op=Op.CLICK, target="Position", point=(130, 55))
LAST = Proposal(op=Op.OBSERVE)
RAIL = Control(
    "Position", Role.SCRUBBER, Rect(40, 60, 350, 10), value=12, low=0, high=350, ref="real"
)
BOARD = Control("Board", Role.CANVAS, Rect(40, 60, 240, 170), ref="real", focused=True)
ARROW = Proposal(op=Op.CHORD, keys=("right",))


class Choices(Rules):
    def __init__(self, *choices, goal=GOAL):
        self.goal = goal
        self.choices = iter(choices)
        self.steps = 0

    async def propose(self, request):
        self.steps += 1
        assert request.frame.controls[0].ref == ""
        assert request.instruction == self.goal
        return next(self.choices)


def fixture(item=RAIL, *, limit=4, complete=None):
    rig = Rig()
    rig.items = (item,)
    done = complete or (lambda goal, f: f.controls[0].value == 130)
    grant = rig.grant(
        search=Navigation(item, frozenset({GOAL}), done, limit),
        navigation=True,
        shortcuts=frozenset({("right",)}),
    )
    return rig, grant


def expect(frame, p, c):
    return lambda later: later.controls[0].value == p.point[0]


def make(rig, planner, expectation=expect):
    return Session(rig, planner, Settings(pace=0.08, fps=40), expectation=expectation)


def effect(rig):
    def move(stroke):
        if stroke.kind == Kind.UP:
            rig.replace(rig.items[0], value=stroke.point[0] - rig.surface.bounds.x)

    rig.after = move


@pytest.mark.parametrize("target,step", [(RAIL, STEP), (BOARD, ARROW)])
def test_navigation_needs_grant_and_bound_goal(target, step):
    rig, g = fixture(target)
    f = rig.capture(rig.surface)

    def permits(p=step, *, grant=g, frame=f, goal=GOAL, navigating=True):
        return (
            assess(
                grant,
                frame,
                p,
                resolve(frame, p),
                instruction=goal,
                teaching=False,
                navigating=navigating,
            ).verdict
            == Verdict.ALLOW
        )

    assert permits()
    assert not permits(navigating=False)
    assert not permits(grant=replace(g, disposable=False))
    assert not permits(grant=replace(g, navigation=False))
    assert not permits(grant=replace(g, search=None))
    assert not permits(grant=replace(g, inert=True))
    assert not permits(grant=replace(g, control=False))
    assert not permits(goal="do not " + GOAL)
    assert not permits(goal="what if you " + GOAL + "?")
    assert not permits(frame=replace(f, focused=False))
    assert not permits(frame=replace(f, controls=(target, target)))
    assert not permits(frame=replace(f, controls=(replace(target, ref="new"),)))
    assert not permits(frame=replace(f, controls=(replace(target, rect=target.rect.offset(1, 0)),)))
    assert not permits(Proposal(op=Op.CHORD, keys=("left",)))
    assert not permits(Proposal(op=Op.CHORD, keys=("ctrl", "right")))
    assert not permits(Proposal(op=Op.CLICK, target="Position", point=(130, 53)))
    assert not permits(Proposal(op=Op.CLICK, target="Position", point=(20, 55)))
    assert not permits(Proposal(op=Op.CLICK, target="Position"))
    assert not permits(Proposal(op=Op.ADJUST, target="Position", amount=5))
    assert not permits(Proposal(op=Op.DRAG, target="Position", point=(95, 55), end=(117, 55)))


async def test_search_observes_between_steps():
    rig, g = fixture()
    effect(rig)
    planner = Choices(replace_step(95), STEP, LAST)
    async with make(rig, planner) as session:
        await session.connect([g])
        result = await session.command(GOAL)
        assert result.verified and result.steps == 2
        assert [s.kind for _, s, _ in rig.events] == [Kind.MOVE, Kind.DOWN, Kind.UP] * 2
        assert planner.steps == 3
        trace = [
            e.kind
            for e in session.trace.events
            if e.kind in {"plan", "policy", "effect", "goal_check"}
        ]
        assert trace == [
            "plan",
            "policy",
            "effect",
            "plan",
            "policy",
            "effect",
            "plan",
            "goal_check",
        ]


def replace_step(x):
    return Proposal(op=Op.CLICK, target="Position", point=(x, 55))


async def test_goal_limit_still_allows_verification_and_blocks_an_extra_step():
    for last in [LAST, replace_step(225)]:
        rig, g = fixture(limit=1)
        effect(rig)
        async with make(rig, Choices(STEP, last)) as session:
            await session.connect([g])
            res = await session.command(GOAL)
            assert res.verified == (last == LAST)
            assert len(rig.events) == 3


@pytest.mark.parametrize(
    "verifier", [None, lambda old, p, c: None, lambda old, p, c: lambda frame: True]
)
async def test_non_effects_and_missing_verifiers_do_not_dispatch(verifier):
    rig, g = fixture()
    async with make(rig, Choices(STEP), verifier) as s:
        await s.connect([g])
        assert not (await s.command(GOAL)).verified
        assert not rig.events


async def test_predicting_completion_does_not_count():
    rig, g = fixture()
    async with make(rig, Choices(LAST)) as s:
        await s.connect([g])
        result = await s.command(GOAL)
        assert result.status == "held" and not rig.events


async def test_no_repeated_click_after_an_uncertain_effect():
    rig, g = fixture()
    rig.ignore = True
    planner = Choices(STEP, STEP, STEP)
    async with make(rig, planner) as s:
        await s.connect([g])
        result = await s.command(GOAL)
        assert result.status == "uncertain"
        assert len(rig.events) == 3 and planner.steps == 1
        assert s.gate.paused


async def test_changed_target_cannot_receive_a_second_step():
    rig, g = fixture()

    def change(stroke):
        if stroke.kind == Kind.UP:
            rig.replace(rig.items[0], value=130, ref="replacement")

    rig.after = change
    async with make(rig, Choices(STEP, STEP)) as s:
        await s.connect([g])
        assert not (await s.command(GOAL)).verified
        assert len(rig.events) == 3


async def test_explicit_takeover_during_search_keeps_first_effect_only():
    rig, g = fixture()
    effect(rig)
    posted = asyncio.Event()
    rig.on_post = lambda stroke: posted.set() if stroke.kind == Kind.UP else None
    async with make(rig, Choices(STEP, replace_step(155))) as s:
        await s.connect([g])
        running = asyncio.create_task(s.command(GOAL))
        async with asyncio.timeout(2):
            await posted.wait()
        now = time.monotonic_ns()
        await s.handoff()
        await running
        assert s.teaching and not s.gate.enabled
        assert len(rig.events) == 3 and all(ns <= now for _, _, ns in rig.events)


async def test_arrow_goal_uses_the_same_gate():
    rig, g = fixture(BOARD, complete=lambda goal, f: f.digest == "1")

    def verify(prior, p, c):
        return lambda frame: frame.digest != prior.digest

    async with make(rig, Choices(ARROW, LAST), verify) as s:
        await s.connect([g])
        assert (await s.command(GOAL)).verified
        assert len(rig.events) == 1 and rig.events[0][1].keys == ("right",)


async def test_refusal_does_not_erase_verified_steps():
    rig, grant = fixture(complete=lambda *_: False)
    effect(rig)
    async with make(rig, Choices(replace_step(95), STEP, LAST)) as session:
        await session.connect([grant])
        res = await session.command(GOAL)
        assert res.status == "held" and not res.verified and res.steps == 2
        assert res.frame and "2 verified moves" in res.message
        assert len(rig.events) == 6
        assert session.trace.snapshot()[-1].data["steps"] == 2


@pytest.mark.parametrize("claim", [STEP, LAST])
async def test_no_action_or_success_from_a_replaced_preview(claim):
    region = Rect(58, 90, 180, 104)
    rail = replace(RAIL, guard_regions=(region,))
    rig, grant = fixture(rail, complete=lambda *_: True)

    class Stale(Rules):
        async def propose(self, request):
            assert not request.frame.controls[0].guard_regions
            rig.color += 1
            return claim

    async with make(rig, Stale()) as s:
        await s.connect([grant])
        result = await s.command(GOAL)
        assert result.status == "held" and not rig.events
        assert "picture changed" in result.message


def test_guard_regions_are_local_bounded_and_fail_closed():
    rail = replace(RAIL, guard_regions=(Rect(58, 90, 180, 104),))
    rig, grant = fixture(rail)
    frame = rig.capture(rig.surface)
    changed = frame.image.copy()
    changed.putpixel((1, 1), (100, 110, 120))
    assert grant.search.same_view(frame, replace(frame, image=changed))
    changed.putpixel((39, 81), (150, 110, 120))
    assert not grant.search.same_view(frame, replace(frame, image=changed))
    for regions in [(Rect(0, 0, 400, 270),), rail.guard_regions * 5]:
        wrong = replace(RAIL, guard_regions=regions)
        other, g = fixture(wrong)
        assert not g.search.locate(other.capture(other.surface))


@pytest.mark.parametrize("goal", ["right", "move right", "press right arrow", "one step right"])
async def test_literal_arrow_consumes_just_one_step_and_never_delegates(goal):
    for chosen in (LAST, ARROW, Proposal(op=Op.CHORD, keys=("left",))):
        rig, g = fixture(BOARD, complete=lambda *_: True)
        g = replace(
            g,
            shortcuts=frozenset({("left",), ("right",)}),
            search=replace(g.search, requests=frozenset({goal})),
        )
        planner = Choices(chosen, ARROW, LAST, goal=goal)
        async with make(
            rig, planner, lambda before, *_: lambda now: before.digest != now.digest
        ) as s:
            await s.connect([g])
            result = await s.command(goal)
            assert result.verified == (chosen == ARROW)
            assert result.steps == len(rig.events) == int(chosen == ARROW)
            assert planner.steps == 1


@pytest.mark.parametrize("changed", ["none", "preview", "rail", "duplicate", "cue"])
async def test_old_move_reacquires_once_before_a_scrubber_press(changed):
    rail = replace(RAIL, guard_regions=(Rect(58, 90, 180, 104),))
    rig, grant = fixture(rail)

    def delayed_move(stroke):
        if stroke.kind == Kind.MOVE:
            if changed != "preview":
                rig.color -= 1
            if changed == "rail":
                rig.replace(rail, rail=(40, 389))
            if changed == "duplicate":
                rig.items = (rail, rail)
            # One expensive move. No delay during click or verification.
            time.sleep(0.13)
        if stroke.kind == Kind.UP:
            rig.replace(rail, value=130)

    rig.after = delayed_move
    async with make(rig, Choices(STEP, LAST)) as s:
        await s.connect([grant])
        if changed == "cue":
            # Insert a cue between the move and pre-press observation.
            fresh = s.obs.fresh

            async def cue(**kwargs):
                if kwargs.get("max_age_ms") == 120:
                    s.gate.hold(s.gate.epoch, s.clock.now())
                return await fresh(**kwargs)

            s.obs.fresh = cue
        result = await s.command(GOAL)
        assert result.verified == (changed == "none")
        kinds = [stroke.kind for _, stroke, _ in rig.events]
        assert kinds == ([Kind.MOVE, Kind.DOWN, Kind.UP] if changed == "none" else [Kind.MOVE])
        if changed == "none":
            assert sum(e.kind == "press_refresh" for e in s.trace.events) == 1


async def test_hint_on_a_canvas_tracks_pixels_instead_of_the_whole_board():
    rig, grant = fixture(BOARD)
    hint = Proposal(op=Op.ANNOTATE, point=(72, 100))
    async with make(rig, Choices(hint)) as session:
        await session.connect([grant], teaching=True)
        assert (await session.command(GOAL)).status == "held"
        assert not rig.events
    rig, grant = fixture(BOARD)
    async with make(rig, Choices(hint, goal="hint")) as session:
        await session.connect([grant], teaching=True)
        assert (await session.command("hint")).status == "shown"
        mark = rig.overlay.mark
        assert mark.owner is None and mark.digest == "0"
        assert mark.rect.center == rig.surface.to_screen(hint.point)
        assert not rig.events
        rig.color += 1
        session.actions.refresh(rig.capture(rig.surface))
        assert not rig.overlay.mark


async def test_navigation_only_does_not_grant_unrelated_scrolling():
    rig, grant = fixture(BOARD)
    planner = Choices(Proposal(op=Op.SCROLL, amount=1), goal="scroll down")
    async with make(rig, planner) as session:
        await session.connect([grant])
        assert (await session.command("scroll down")).status == "held"
        assert not rig.events
