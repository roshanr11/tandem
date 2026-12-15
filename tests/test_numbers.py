"""Displayed precision, native identity, selection lifetime and independent SVG checks."""

from __future__ import annotations

from dataclasses import replace

import pytest

from aftertouch.adapters.rules import Rules
from aftertouch.executor import confirm_target
from aftertouch.session import Session, Settings
from aftertouch.types import Refused, Route
from lab.seaclock import print_svg
from lab.svgscore import check

from .rig import Rig


@pytest.mark.parametrize(
    "digits,native,expected",
    [
        ("52", 52.252256870269775, (52, 1)),
        ("52", 52.5, (52, 1)),
        ("-2.5", -2.46, (-2.5, 0.1)),
        ("44.00", 44.009, None),
        ("100%", 100, None),
        ("1,000", 1000, None),
        ("1e2", 100, None),
        ("55", float("nan"), None),
        ("100", 99.42, None),
        ("-∞", 0, None),
    ],
)
def test_rounding_is_bounded_by_the_rendered_precision(digits, native, expected):
    pytest.importorskip("jeepney")
    from aftertouch.desktop.values import displayed

    assert displayed(digits, native) == expected


def test_only_document_modified_marker_is_normalized():
    pytest.importorskip("jeepney")
    from aftertouch.desktop.atspi import document_title

    assert document_title("Inkscape", "*View.svg - Inkscape") == "View.svg - Inkscape"
    for name in ("*View - Inkscape", "**Untitled.svg - Inkscape", "*View.svg", "*View"):
        assert document_title("Inkscape", name) == name
    assert document_title("Video", "*View.svg - Inkscape") == "*View.svg - Inkscape"


class Spinner(Rig):
    def __init__(self):
        super().__init__()
        c = replace(
            self.items[0], stepper=True, rail=None, value=2, display_unit=1, native_value=2.25
        )
        self.items = (c, self.items[1])

    def post(self, frame, c, stroke, ticket):
        super().post(frame, c, stroke, ticket)
        if c.stepper:
            self.replace(self.items[0], value=round(stroke.value), native_value=stroke.value)

    def numbers(self, **kw):
        return self.grant(number_fields=frozenset({"Saturation"}), **kw)


@pytest.mark.parametrize(
    "change",
    [
        {"native_value": 1.9},
        {"display_unit": 0.1},
        {"step": 0.1},
        {"stepper": False},
        {"ref": "new field"},
        {"enabled": False},
    ],
)
def test_native_change_with_same_readout_disallows_commit(change):
    rig = Spinner()
    initial = rig.capture(rig.surface)
    rig.replace(rig.items[0], **change)
    with pytest.raises(Refused):
        confirm_target(initial, rig.capture(rig.surface), initial.controls[0])


@pytest.mark.parametrize("variant", ["pixel", "unlisted", "permanent"])
async def test_stepper_requires_native_path_and_an_explicit_disposable_grant(variant):
    rig = Spinner()
    setting = Settings(route=Route.PIXEL if variant == "pixel" else Route.AX)
    async with Session(rig, Rules(), setting) as session:
        grant = (
            rig.grant() if variant == "unlisted" else rig.numbers(disposable=variant != "permanent")
        )
        await session.connect([grant])
        assert not (await session.command("raise saturation by one")).verified
        assert not rig.events


async def test_planner_sees_displayed_number_and_host_restores_exact_prior_value():
    rig = Spinner()
    async with Session(rig, Rules()) as session:
        f = await session.connect([rig.numbers()])
        obs = session._request("show me saturation", f).frame.controls[0]
        assert obs.value == 2 and obs.native_value is None and not obs.ref
        assert (await session.command("raise saturation by one")).verified
        assert rig.items[0].value == 3
        assert (await session.command("undo saturation")).verified
        assert rig.items[0].native_value == 2.25
        assert [event[1].value for event in rig.events] == [3, 2.25]


@pytest.mark.parametrize("variant", ["handoff", "pause", "different", "toggle"])
async def test_never_restore_on_a_new_selection(variant):
    rig = Spinner()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.numbers()])
        assert (await session.command("raise exposure by one")).verified
        assert (await session.command("raise saturation by one")).verified
        if variant == "pause":
            await session.stop()
            await session.resume()
        elif variant == "handoff":
            await session.command("show me what changed")
            session.set_control(True)
        elif variant == "toggle":
            session.set_control(False)
            session.set_control(True)
        else:
            rig.replace(rig.items[0], native_value=3.2)
        assert not (await session.command("undo saturation")).verified
        assert len(rig.events) == 2
        assert (await session.command("undo exposure")).verified


def test_svg_score_checks_every_sibling_and_exact_pixels():
    initial = print_svg(150)
    colors = ["#e27e4f", "#e27e4f", "#e37e4e", "#e48253", "#e37e4e", "#e37e4e", "#e37e4e"]
    saved = initial.replace(colors[0], colors[2])
    assert check(saved, 150, 1, colors)["passed"]
    for broken in [saved.replace("M0 0", "M0 1"), saved.replace("447f91", "447f90"), initial]:
        assert not check(broken, 150, 1, colors)["passed"]
    for i in range(len(colors)):
        altered = colors.copy()
        altered[i] = "#e37e4f"
        assert not check(saved, 150, 1, altered)["passed"]


@pytest.mark.parametrize("mode", ["stable", "changed", "repeated", "posted"])
async def test_only_an_unposted_field_gets_one_refresh(mode):
    import time

    from aftertouch.gate import ExpiredObservation

    rig = Spinner()
    rig.numbers_only = True
    checks = 0

    def preflight(stroke):
        nonlocal checks
        checks += 1
        if mode != "posted" and (checks == 1 or mode == "repeated"):
            time.sleep(0.206)
            if mode == "changed":
                rig.color += 1

    def post(stroke):
        if mode == "posted":
            raise ExpiredObservation("host error after entry to post")

    rig.before = preflight
    rig.on_post = post
    async with Session(rig, Rules()) as s:
        await s.connect([rig.numbers()])
        result = await s.command("raise saturation by one")
        assert result.verified == (mode == "stable")
        assert len(rig.events) == int(mode in ("stable", "posted"))
        assert checks == (2 if mode in ("stable", "repeated") else 1)
        assert sum(e.kind == "preflight_refresh" for e in s.trace.snapshot()) == int(checks > 1)
        if mode == "posted":
            assert s.gate.paused


@pytest.mark.parametrize(
    "case", ["same", "different", "changed_back", "key", "button", "stale", "toggle"]
)
async def test_carry_a_taught_name_only_while_the_selection_is_unchanged(case):
    import asyncio
    import time
    from types import SimpleNamespace

    rig = Spinner()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.numbers()], teaching=True)
        assert (await session.command("Show me saturation")).status == "shown"
        if case in ("different", "changed_back"):
            rig.replace(rig.items[0], native_value=2.15)
            await session.obs.fresh(after_ns=time.monotonic_ns())
            if case == "changed_back":
                rig.replace(rig.items[0], native_value=2.25)
        if case in ("key", "button"):
            session._input(
                SimpleNamespace(human=True, event=case, ns=time.monotonic_ns(), point=None)
            )
            await asyncio.sleep(0)
        if case == "stale":
            await session.stop()
            await session.resume()
        session.set_control(True)
        if case == "toggle":
            session.set_control(False)
            session.set_control(True)
        result = await session.command("increase it by one")
        assert result.verified == (case == "same")
        assert len(rig.events) == int(case == "same")
