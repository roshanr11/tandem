"""Visible numeric entry is a short series of conditional proposals, not blind typing."""

import asyncio
from dataclasses import replace

import pytest

from aftertouch import numeric
from aftertouch.adapters.rules import Rules
from aftertouch.gate import Kind, Stroke
from aftertouch.session import Session, Settings
from aftertouch.types import NumberBox, Rect, Refused, Route

from .rig import Rig


class Inspector(Rig):
    def __init__(self):
        super().__init__()
        self.items = tuple(
            replace(
                c,
                value=1.0 if not i else 0.0,
                low=-3 if i else 0,
                high=3 if i else 5,
                number=NumberBox(Rect(156, c.rect.y, 32, 24), i == 0),
                step=1 if i else 0.05,
                guard_regions=(Rect(46, 24, 145, 14),),
            )
            for i, c in enumerate(self.items[:2])
        )

    def numbers(self, **kw):
        return self.grant(number_fields=frozenset({"Exposure", "Saturation"}), **kw)

    def session(self, route=Route.PIXEL):
        return Session(self, Rules(), Settings(route=route, fps=50))

    def check(self, frame, c, stroke):
        super().check(frame, c, stroke)
        numeric.check_stroke(c, stroke)

    def post(self, frame, c, stroke, ticket):
        self.events.append((ticket.epoch, stroke, self.color))
        if stroke.kind == Kind.MOVE:
            self.cursor = stroke.point
        elif stroke.kind == Kind.SCROLL:
            self.replace(c, value=numeric.increment(c.value, stroke.value * c.step))
        elif stroke.kind == Kind.UP:
            self.replace(c, number=replace(c.number, caret_visible=True))
        elif stroke.keys == ("ctrl", "a"):
            self.replace(c, number=replace(c.number, selected=True))
        elif stroke.kind == Kind.TEXT:
            self.replace(c, number=replace(c.number, selected=False, draft=int(stroke.text)))
        elif stroke.keys == ("return",):
            self.replace(
                c, value=c.number.draft, number=replace(c.number, draft=None, caret_visible=False)
            )
        self.color += 1
        if self.after:
            self.after(stroke)


async def test_decimal_wheel_then_one_digit_and_property_restore():
    r = Inspector()
    async with r.session() as s:
        await s.connect([r.numbers()])
        for _ in range(4):
            assert (await s.command("increase saturation")).verified
        assert r.items[0].value == 1.2
        assert (await s.command("raise exposure by one")).verified
        assert r.items[1].value == 1
        assert (await s.command("Actually undo just that. Keep the color.")).verified
        assert r.items[1].value == 0 and r.items[0].value == 1.2
        strokes = [e for _, e, _ in r.events]
        assert [e.text for e in strokes if e.kind == Kind.TEXT] == ["1", "0"]
        assert [e.keys for e in strokes if e.kind == Kind.KEY] == [("ctrl", "a"), ("return",)] * 2
        assert sum(e.kind == Kind.SCROLL for e in strokes) == 4


@pytest.mark.parametrize("missing", ["disposable", "sliders", "names", "pixel"])
async def test_disjoint_numeric_grant(missing):
    r = Inspector()
    g = (
        r.grant()
        if missing == "names"
        else r.numbers(sliders=missing != "sliders", disposable=missing != "disposable")
    )
    async with r.session(Route.AX if missing == "pixel" else Route.PIXEL) as s:
        await s.connect([g])
        assert not (await s.command("raise exposure by one")).verified
        assert not r.events


@pytest.mark.parametrize(
    "phrase",
    [
        "increase saturation by one",
        "lower exposure by one",
        "raise exposure slowly",
        "raise exposure by ten",
        "type 1",
        "press ctrl+a",
        "press return",
        "click exposure",
    ],
)
async def test_no_other_method_or_magnitude(phrase):
    r = Inspector()
    async with r.session() as s:
        await s.connect([r.numbers()])
        assert not (await s.command(phrase)).verified
        assert not r.events


@pytest.mark.parametrize(
    "fault", ["wrong_digit", "stop", "focus", "other_surface", "wrong_field", "no_caret"]
)
async def test_ambiguous_draft_never_gets_return(fault):
    r = Inspector()
    async with r.session() as s:
        await s.connect([r.numbers()])

        def alter(stroke):
            if stroke.kind == Kind.TEXT:
                c = r.items[1]
                if fault == "stop":
                    asyncio.get_running_loop().call_soon(s.gate.brake, "stop")
                if fault == "wrong_digit":
                    r.replace(c, number=replace(c.number, draft=3))
                if fault == "no_caret":
                    r.replace(c, number=replace(c.number, caret_visible=False))
                if fault == "focus":
                    r.focused = False
                if fault == "wrong_field":
                    r.replace(c, ref="new")
                if fault == "other_surface":
                    r.state = "other"

        r.after = alter
        assert not (await s.command("raise exposure by one")).verified
        assert r.items[1].value == 0 and r.items[1].number.draft is not None
        assert r.events[-1][1].kind == Kind.TEXT
        assert not any(e.keys == ("return",) for _, e, _ in r.events)


def test_every_stroke_depends_on_the_current_field():
    wheel, c = Inspector().items
    click = Stroke(Kind.DOWN, c.number.rect.center)
    caret = replace(c, number=replace(c.number, caret_visible=True))
    selected = replace(c, number=replace(caret.number, selected=True))
    draft = replace(c, number=replace(caret.number, draft=1))
    for field, stroke in (
        (c, Stroke(Kind.KEY, keys=("ctrl", "a"))),
        (c, Stroke(Kind.TEXT, text="1")),
        (caret, Stroke(Kind.TEXT, text="1")),
        (c, replace(click, button=2)),
        (selected, click),
        (replace(c, guard_regions=()), click),
        (replace(c, value=5), click),
        (selected, Stroke(Kind.KEY, keys=("return",))),
        (selected, Stroke(Kind.TEXT, text="2\n")),
        (selected, Stroke(Kind.TEXT, text="9")),
        (draft, Stroke(Kind.KEY, keys=("ctrl", "a"))),
        (draft, Stroke(Kind.TEXT, text="1")),
        (wheel, Stroke(Kind.SCROLL, wheel.number.rect.center, value=2)),
        (wheel, Stroke(Kind.DOWN, wheel.number.rect.center)),
        (wheel, Stroke(Kind.SCROLL, (2, 3), value=1)),
        (wheel, Stroke(Kind.KEY, keys=("return",))),
    ):
        with pytest.raises(Refused):
            numeric.check_stroke(field, stroke)


@pytest.mark.parametrize("other", ["cursor", "value", "draft", "selection", "location"])
async def test_only_incidental_caret_blink_is_ignored_in_adjacent_field(other):
    rig = Inspector()
    async with rig.session() as session:
        await session.connect([rig.numbers()])

        def changed(stroke):
            if stroke.kind != Kind.MOVE:
                return
            c = rig.items[0]
            if other == "value":
                rig.replace(c, value=1.05)
            elif other == "location":
                rig.replace(c, ref="another")
            else:
                updates = {
                    "selection": dict(selected=True),
                    "cursor": dict(caret_visible=True),
                    "draft": dict(draft=0),
                }
                rig.replace(c, number=replace(c.number, **updates[other]))

        rig.after = changed
        result = await session.command("raise exposure by one")
        assert result.verified == (other == "cursor")
        if not result.verified:
            assert len(rig.events) == 1


@pytest.mark.parametrize("fault", ["none", "changed", "paused", "never"])
async def test_inactive_number_after_bar_focus_must_repaint(fault):
    rig = Inspector()
    checked = asyncio.Event()
    active = False

    def ready(frame, control):
        checked.set()
        return active

    rig.number_ready = ready
    async with rig.session() as session:
        await session.connect([rig.numbers()])
        pending = asyncio.create_task(session.command("raise exposure by one"))
        async with asyncio.timeout(1):
            await checked.wait()
        assert not rig.events
        if fault == "paused":
            await session.stop()
        elif fault == "changed":
            rig.replace(rig.items[1], value=1)
        active = fault != "never"
        answer = await pending
        assert answer.verified == (fault == "none")
        if fault != "none":
            assert rig.events == []


async def test_physical_takeover_forgets_number_binding():
    rig = Inspector()
    async with rig.session() as s:
        await s.connect([rig.numbers()])
        assert (await s.command("raise exposure by one")).verified
        await s.stop("takeover")
        await s.resume()
        count = len(rig.events)
        assert not (await s.command("undo exposure")).verified
        assert len(rig.events) == count and rig.items[1].value == 1


@pytest.mark.parametrize("fault", ["blink", "unchanged", "stop", "other", "twice", "uncertain"])
async def test_reobserve_only_a_proven_preflight_blink(fault):
    from aftertouch.gate import CaretRepaint

    class Wheel(Inspector):
        attempts = 0

        def check(self, frame, c, stroke):
            super().check(frame, c, stroke)
            if stroke.kind == Kind.SCROLL:
                self.attempts += 1
                if fault != "uncertain" and (self.attempts == 1 or fault == "twice"):
                    if fault == "stop":
                        s.gate.brake("stop")
                    if fault == "other":
                        self.replace(c, value=1.1)
                    elif fault != "unchanged":
                        self.replace(
                            c, number=replace(c.number, caret_visible=not c.number.caret_visible)
                        )
                    raise CaretRepaint("Blink")

        def post(self, frame, c, stroke, ticket):
            super().post(frame, c, stroke, ticket)
            if fault == "uncertain" and stroke.kind == Kind.SCROLL:
                raise CaretRepaint("Host reported a late error")

    r = Wheel()
    async with r.session() as s:
        await s.connect([r.numbers()])
        answer = await s.command("increase saturation")
        assert answer.verified == (fault == "blink")
        assert r.attempts == (2 if fault in ("blink", "twice") else 1)
        assert sum(e.kind == Kind.SCROLL for _, e, _ in r.events) == int(
            fault in ("blink", "uncertain")
        )
        if fault == "uncertain":
            assert s.gate.paused


@pytest.mark.parametrize("source,amount", [(0.2, -1), (4.8, 1)])
async def test_never_step_past_an_optically_readable_endpoint(source, amount):
    r = Inspector()
    c = r.items[0]
    current = replace(c, value=source, number=replace(c.number, readable=(0.2, 4.8)))
    r.items = (current, r.items[1])
    with pytest.raises(Refused):
        numeric.check_stroke(current, Stroke(Kind.SCROLL, current.number.rect.center, value=amount))
    with pytest.raises(Refused):
        numeric.entry(current, numeric.increment(source, amount * current.step))
    async with r.session() as s:
        await s.connect([r.numbers()])
        verb = "lower" if amount < 0 else "raise"
        assert not (await s.command(verb + " saturation slowly")).verified
        assert not r.events


async def test_typed_target_must_be_observable_before_first_click():
    r = Inspector()
    c = r.items[1]
    r.replace(c, number=replace(c.number, readable=(0.0, 2.75)))
    async with r.session() as s:
        await s.connect([r.numbers()])
        assert not (await s.command("raise exposure by three")).verified
        assert not r.events
        assert (await s.command("raise exposure by one")).verified
