"""A visual planner, an independent verifier, a move journal and an X witness."""

from __future__ import annotations

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from aftertouch.adapters.base import Request
from aftertouch.steering import direct_request
from aftertouch.types import Frame, Op, Proposal, Rect, Refused, Surface
from examples.pilot import Pilot, recognize
from lab.chart_host import GOALS, LITERALS, Coast, destination, expected_move, positions
from lab.passage import layout
from lab.passagescore import distances, score


def sample(boat=(0, 0), beacon=(1, 1), reefs=((0, 1),), scale=1):
    surface = Surface("x", 1, "2", "test", "game", Rect(43, 18, 704, 580), scale)
    image = Image.new("RGB", (704, 580), "#162f41")
    pen = ImageDraw.Draw(image)
    pen.rectangle((25, 78, 678, 536), outline="#438791", width=2)

    def square(pt, color, r=13):
        x, y = half(pt)
        pen.rectangle((x - r, y - r, x + r, y + r), fill=color)

    def half(pt):
        return (59 + pt[0] * 65, 112 + pt[1] * 65)

    for point in reefs:
        square(point, "#b3a4f7")
    square(beacon, "#ffca50", 19)
    if boat:
        square(boat, "#f9fff0", 12)
        square(boat, "#ff786a", 7)
    return Frame(1, 2, surface, Coast().read(surface, image), image, focused=True)


def test_two_independent_detectors_and_a_missing_boat():
    f = sample()
    actor, local = recognize(f), positions(f)
    assert actor.ship == local.boat == (0, 0)
    assert actor.target == local.beacon == (1, 1)
    assert actor.obstacles == local.reefs == {(0, 1)}
    f = sample(None)
    assert not recognize(f) and not positions(f)
    f.image.putpixel((25, 132), (128, 128, 128))
    with pytest.raises(Refused):
        Coast().read(f.surface, f.image)
    with pytest.raises(Refused):
        sample(scale=2)


def test_key_requires_open_water_and_exact_new_position():
    f = sample()

    def check(d):
        return expected_move(f, Proposal(op=Op.CHORD, keys=(d,)), f.find("Chart"))

    for key in ("up", "down", "left", "return"):
        assert check(key) is None
    move = check("right")
    assert not move(f)
    assert move(sample((1, 0)))
    assert not move(sample((2, 0)))
    assert not move(sample((1, 0), beacon=(9, 0)))
    assert not move(sample((1, 0), reefs=((4, 5),)))
    assert not move(replace(sample((1, 0)), focused=False))
    assert not destination(GOALS[0], sample())
    assert destination(GOALS[0], sample((1, 1)))
    assert not destination("anything", sample((1, 1)))


async def test_ask_dont_steer_when_the_only_instruction_is_blocked():
    p = Pilot()
    f = sample()
    for lang in ("left", "move down", "press down arrow", "one step up", "go up"):
        assert direct_request(lang) in LITERALS
        assert (await p.propose(Request(lang, f))).op == Op.ASK
    for goal in GOALS:
        assert (await p.propose(Request(goal, f))).keys == ("right",)
        assert (await p.propose(Request(goal, sample((1, 1))))).op == Op.OBSERVE
    for literal in ("right", "move right", "one step right"):
        assert (await p.propose(Request(literal, f))).keys == ("right",)
    for prompt in ("do not move right", "would you like to go right?", "go nowhere"):
        assert (await p.propose(Request(prompt, f))).op == Op.ASK
    for question in ("show me the next move", "hint"):
        hint = await p.propose(Request(question, f))
        assert hint.op == Op.ANNOTATE
        assert abs(hint.point[0] - 124) <= 1 and abs(hint.point[1] - 112) <= 1
    assert (await p.propose(Request(GOALS[0], sample(reefs=((1, 0), (0, 1)))))).op == Op.ASK


def test_generated_chart_has_a_route_and_both_start_sides():
    sides = set()
    for seed in range(200):
        ship, target, reefs = layout(seed)
        sides.add(ship[0])
        assert 9 <= distances(target, reefs)[ship] <= 17
    assert sides == {0, 9}


def test_scorer_checks_every_server_event_and_manual_return():
    keys = ["right", "left", "right", "left", "right", "down", "up", "down"]
    journal = [dict(event="start", ns=1, boat=[0, 0], goal=[1, 1], reefs=[[0, 1]])]
    ordered = [(1, 0), (0, 0), (1, 0), (0, 0), (1, 0), (1, 1), (1, 0), (1, 1)]
    for idx, (k, pt) in enumerate(zip(keys, ordered, strict=True)):
        journal.append(dict(event="move", ns=(idx + 1) * 10, key=k, boat=pt))
    spec = dict(
        turn=1,
        correction_ns=32,
        handoff_ns=65,
        initial=keys[:2],
        manual=keys[-2:],
        reverse="left",
        events=[dict(event=e, direction=k) for k in keys for e in ("key", "release")],
    )
    ok = sample((1, 1)).image
    assert score(journal, spec, ok)["exact"]
    assert not score(journal, spec, sample().image)["exact"]
    assert not score(journal, dict(spec, correction_ns=44), ok)["exact"]
    spec["events"].append({"event": "key", "direction": "up"})
    assert not score(journal, spec, ok)["exact"]
