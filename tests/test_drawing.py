from dataclasses import replace

import pytest

from aftertouch.adapters.base import Request
from aftertouch.gate import Kind
from aftertouch.policy import Verdict, assess, resolve
from aftertouch.session import Session, Settings
from aftertouch.types import Control, Op, Rect, Refused, Role, Route
from examples.drawing import Drafter

from .rig import Rig

COMMAND = "Draw with Line on Page from 10 25 to 120 70"
TOOLS = frozenset({"Page", "Line", "Circle"})
APPROVED = frozenset({("Page", "Line")})


class Paper(Rig):
    def __init__(self):
        super().__init__()
        self.items = (
            Control("Line", Role.BUTTON, Rect(35, 21, 80, 35), ref="1", checked=True),
            Control("Circle", Role.BUTTON, Rect(145, 21, 80, 35), ref="2", checked=False),
            Control(
                "Page",
                Role.CANVAS,
                Rect(35, 70, 400, 200),
                ref="3",
                guard_regions=(Rect(35, 21, 200, 35),),
            ),
        )
        self.drawing = self.grant(
            sliders=False, editable=False, approved_controls=TOOLS, drawing_tools=APPROVED
        )

    def capture(self, surface):
        frame = super().capture(surface)
        tool = (17, 25, 69) if self.items[0].checked else (0, 0, 0)
        frame.image.paste(tool, (15, 11, 215, 46))
        return replace(frame, mode="pixel")


async def test_stroke_agrees_with_the_current_tool_and_both_requested_points():
    r = Paper()
    f = r.capture(r.surface)
    planner = Drafter()
    p = await planner.propose(Request(COMMAND, f))
    assert p.op == Op.DRAG and p.point == (25, 85) and p.end == (135, 130)

    def accepts(goal=COMMAND, frame=f, grant=r.drawing, proposal=p, teaching=False):
        c = resolve(frame, proposal)
        decision = assess(grant, frame, proposal, c, instruction=goal, teaching=teaching)
        return decision.verdict == Verdict.ALLOW

    assert accepts()
    for altered in (
        "do not " + COMMAND,
        COMMAND + "?",
        "please " + COMMAND + " and undo",
        COMMAND + " then erase",
        COMMAND.replace("120", "121"),
        COMMAND.replace("Line", "Circle"),
        "draw on Page",
        "draw with Line on Page from 10 25 to 400 70",
    ):
        assert not accepts(altered)
    a, b, c = f.controls
    for elements in (
        (a, b, b, c, c),
        (a, replace(b, checked=True), c),
        (replace(a, enabled=False), b, c),
        (replace(a, checked=False), b, c),
        (a, b, replace(c, guard_regions=())),
        (a, b, replace(c, guard_regions=(b.rect,))),
        (a, b, replace(c, ref="")),
    ):
        assert not accepts(frame=replace(f, controls=elements))
    assert not accepts(frame=replace(f, mode="ax"))
    assert not accepts(frame=replace(f, focused=False))
    assert not accepts(teaching=True)
    assert not accepts(proposal=p.model_copy(update={"end": (100, 100)}))
    for kw in (
        {"drawing_tools": frozenset()},
        {"control": False},
        {"disposable": False},
        {"approved_controls": frozenset({"Page"})},
        {"inert": True},
    ):
        assert not accepts(grant=replace(r.drawing, **kw))


async def test_a_stroke_cannot_use_a_missing_verifier_or_generic_pixel_difference():
    r = Paper()
    settings = Settings(route=Route.PIXEL)
    async with Session(r, Drafter(), settings) as s:
        with pytest.raises(Refused):
            await s.connect([r.drawing])
    r = Paper()
    async with Session(r, Drafter(), settings, expectation=lambda *_: None) as s:
        await s.connect([r.drawing])
        assert (await s.command(COMMAND)).status == "held"
        assert not r.events
    r = Paper()

    def painted(f, p, c):
        return lambda new: any(stroke.kind == Kind.UP for _, stroke, _ in r.events)

    async with Session(r, Drafter(), settings, expectation=painted) as s:
        await s.connect([r.drawing])
        result = await s.command(COMMAND)
        assert result.status == "verified"
        assert [
            stroke.point for _, stroke, _ in r.events if stroke.kind in (Kind.DOWN, Kind.UP)
        ] == [(45, 95), (155, 140)]


async def test_tool_switch_while_drawing_releases_and_stops_without_another_step():
    r = Paper()

    def change(stroke):
        if stroke.kind == Kind.DOWN:
            r.replace(r.items[0], checked=False)
            r.replace(r.items[1], checked=True)

    r.on_post = change
    async with Session(
        r, Drafter(), Settings(route=Route.PIXEL, fps=40), expectation=lambda *_: lambda _: False
    ) as s:
        await s.connect([r.drawing])
        epoch = s.gate.epoch
        result = await s.command(COMMAND, expected_epoch=epoch)
        assert result.status == "uncertain" and s.gate.paused
        assert not s.gate.held
        assert len(r.events) < 12 and any(e.kind == "cleanup" for e in s.trace.snapshot())
        await s.resume()
        assert (await s.command(COMMAND, expected_epoch=epoch)).status == "ignored"
