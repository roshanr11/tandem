"""The coupled numeric inspector never grants text, clipboard or all-channel edits."""

from __future__ import annotations

import asyncio
import random
import threading
from dataclasses import replace

import pytest

from aftertouch.adapters.rules import Rules
from aftertouch.desktop.color import HSL8, NAMES, bind_hsl
from aftertouch.session import Session
from aftertouch.types import Control, Rect, Refused, Role
from lab.svgscore import edited, hls

from .rig import Rig


def value(color):
    raw = tuple(x * unit for x, unit in zip(hls(color), (360, 100, 100), strict=True))
    return HSL8(raw, tuple(map(round, raw)), ("illustration",))


def fields(color):
    snap = value(color)
    return tuple(
        Control(
            name,
            Role.SLIDER,
            Rect(28, 40 + 50 * i, 120, 30),
            snap.displayed[i],
            0,
            (360, 100, 100)[i],
            1,
            "id-" + str(i),
            stepper=True,
            native_value=snap.hls[i],
            display_unit=1,
        )
        for i, name in enumerate(NAMES)
    )


@pytest.mark.parametrize(
    "original,changed",
    [
        ("#d68843", "#d78a47"),
        ("#e8695e", "#e96d63"),
        ("#d25b4f", "#d36054"),
        ("#e08e43", "#e19047"),
        ("#de7184", "#df7689"),
        ("#dc864e", "#dc8850"),
    ],
)
def test_exact_undo_of_a_rounded_component(original, changed):
    old, current = value(original), value(changed)
    assert not current.agrees("Lightness", old.hls[1], old)
    back = current.restore("Lightness", old)
    assert round(back) == old.displayed[1]
    assert current.agrees("Lightness", back, old)


@pytest.mark.parametrize("field", ["Saturation", "Lightness"])
def test_every_authorized_reverse_preserves_the_exact_8bit_code(field):
    rng = random.Random(22)
    index = NAMES.index(field)
    n = 0
    for _ in range(1200):
        color = "#" + rng.randbytes(3).hex()
        first = value(color)
        direction = -1 if first.displayed[index] >= 50 else 1
        step = first.displayed[index] + direction
        try:
            native = first.check_step(field, step, first)
        except Refused:
            continue
        current = value(edited(color, index, direction))
        assert current.displayed[index] == step
        assert abs(native - step) < 0.01
        assert first.agrees(field, native, current)
        back = current.restore(field, first)
        assert abs(back - first.displayed[index]) <= 0.5
        assert current.agrees(field, back, first)
        n += 1
    assert n > 650


def test_preflight_refuses_an_impossible_round_trip():
    initial = value("#d2afbb")
    with pytest.raises(Refused, match="exact color"):
        initial.check_step("Lightness", initial.displayed[1] + 1, initial)


@pytest.mark.parametrize("case", ["half", "absent", "two", "non_srgb", "flat", "disabled"])
def test_color_mode_refuses_incomplete_or_inconsistent_controls(case):
    hue, light, sat = fields("#d68843")
    before = (hue, light, sat)
    controls = {
        "half": (replace(hue, display_unit=0.1), light, sat),
        "absent": before[1:],
        "two": (*before, light),
        "non_srgb": (replace(hue, native_value=hue.native_value + 0.24), light, sat),
        "flat": (hue, replace(light, high=200), sat),
        "disabled": (hue, light, replace(sat, enabled=False)),
    }[case]
    with pytest.raises(Refused):
        bind_hsl(controls)


def test_linked_restore_binds_the_other_control_handles_and_selection():
    extra = Control("Width", Role.SLIDER, Rect(50, 160, 110, 28), 50, 1, 100, 1, ref="size")
    original = bind_hsl((*fields("#d68843"), extra))[1].linked
    group = fields("#d78a47")
    for mismatch in [
        (*group, replace(extra, value=51)),
        (replace(group[0], ref="other"), *group[1:], extra),
    ]:
        present = bind_hsl(mismatch)[1].linked
        with pytest.raises(Refused, match="selection"):
            present.restore("Lightness", original)


async def test_slow_numeric_selection_read_does_not_block_a_stop():
    rig = Rig()
    rig.numbers_only = True
    rig.items = bind_hsl(fields("#d68843"))
    started, release = threading.Event(), threading.Event()

    def preflight(stroke):
        started.set()
        assert release.wait(3)

    rig.before = preflight
    async with Session(rig, Rules()) as session:
        grant = rig.grant(number_fields=frozenset(NAMES))
        frame = await session.connect([grant])
        exposed = session._request("Show me lightness", frame).frame
        assert all(c.precision == (None, None) for c in exposed.controls)
        task = asyncio.create_task(session.command("raise lightness by one"))
        assert await asyncio.to_thread(started.wait, 1)
        try:
            stopped = await asyncio.wait_for(session.stop("takeover"), 0.5)
            assert stopped.status == "paused" and not release.is_set()
        finally:
            release.set()
        assert (await task).status == "stopped"
    assert not rig.events


def test_rgba_requires_the_same_visible_field_and_matching_opaque_channels():
    from aftertouch.desktop.color import HexField

    shade = fields("#d4697d")
    after = fields("#d5687d")
    alpha = Control(
        "Alpha", Role.SLIDER, Rect(30, 210, 88, 26), 100, 0, 100, ref="a", native_value=100
    )
    field = HexField("same", Rect(48, 258, 102, 30))
    opts = (field, "d4697dff")
    old = bind_hsl((*shade, alpha), opts)[2].linked
    new = bind_hsl((*after, alpha), (field, "d5687dff"))[2].linked
    assert new.restore("Saturation", old) is None
    for color in ("d4697d80", "d4697cff", "d4697dffffff"):
        with pytest.raises(Refused):
            bind_hsl((*shade, alpha), (field, color))
    for variant in (replace(alpha, native_value=90), replace(alpha, name="Extra")):
        with pytest.raises(Refused):
            bind_hsl((*shade, variant), opts)
    for other in (
        None,
        replace(field, ref="different"),
        replace(field, rect=field.rect.offset(1, 0)),
    ):
        with pytest.raises(Refused):
            new.restore("Saturation", replace(old, field=other))


def test_restore_payload_is_derived_locally():
    pytest.importorskip("jeepney")
    from aftertouch.desktop.color import HexField
    from aftertouch.desktop.values import NumericAccessibility

    field = HexField(":1.21|/org/a11y/atspi/accessible/41", Rect(40, 216, 89, 31))
    alpha = Control(
        "Alpha", Role.SLIDER, Rect(30, 180, 88, 26), 100, 0, 100, ref="a", native_value=100
    )
    c = bind_hsl((*fields("#d4697d"), alpha), (field, "d4697dff"))[2]
    ax = NumericAccessibility.__new__(NumericAccessibility)
    sent = []
    ax._send = sent.append
    ax.restore_hex(c)
    assert len(sent) == 1 and sent[0].body == ("d4697dff",)
    with pytest.raises(Refused):
        ax.restore_hex(replace(c, linked=None))
    assert len(sent) == 1


def test_preview_search_ignores_color_chips_and_refuses_ambiguous_or_incomplete_fills():
    pytest.importorskip("numpy")
    from PIL import Image, ImageDraw

    from aftertouch.desktop.color import locate_color, patch_token
    from aftertouch.types import Frame

    rgb = "#d68843"
    c = bind_hsl(fields(rgb))[-1]
    source = Image.new("RGB", (640, 480), "#ffffff")
    ink = ImageDraw.Draw(source)
    ink.rectangle((120, 210, 156, 248), fill=rgb)
    assert locate_color(source, c) is None
    ink.rectangle((385, 180, 560, 326), fill=rgb)
    rect = locate_color(source, c)
    assert rect and rect.w == rect.h == 9 and 385 < rect.x < 560
    crop = source.crop((rect.x, rect.y, rect.x + 9, rect.y + 9))
    assert Frame.fingerprint(crop.tobytes()) == patch_token(c)
    assert not locate_color(source, replace(c, linked=None))
    altered = source.copy()
    # A hole missed by the coarse grid still invalidates its candidate.
    x, y = rect.center
    altered.putpixel((x + 1, y), (0, 0, 0))
    assert locate_color(altered, c) is None
    ink.rectangle((80, 35, 255, 161), fill=rgb)
    assert locate_color(source, c) is None
    assert locate_color(Image.new("RGB", (640, 480), rgb), c) is None


@pytest.mark.parametrize(
    "sequence", ["002", "0121", "01x2", "1212", "00", "01", "22", "", "012", "0011122"]
)
def test_preview_must_follow_every_verified_step_in_order(sequence):
    from aftertouch.desktop.color import patch_token
    from aftertouch.executor import Change

    rig = Rig()
    history = []
    color = "#d87650"
    for _ in range(3):
        history.append(bind_hsl(fields(color))[-1])
        color = edited(color, 2, 1)
    change = Change(rig.surface, history[0], 64, 66, 1, state=rig.state)
    change.samples = {c.value: c for c in history}
    change.rendered.extend(
        (t, patch_token(history[int(index)]) if index != "x" else "unknown")
        for t, index in enumerate(sequence)
    )
    assert not change.readings()
    assert not change.readings(lambda c: "same")
    decoded = change.readings(patch_token)
    if sequence in ("012", "0011122"):
        assert decoded == [(t, 64 + int(index)) for t, index in enumerate(sequence)]
    else:
        assert not decoded


class Inkwell(Rig):
    def __init__(self):
        super().__init__()
        self.shade = "#ec6562"  # The next displayed saturation jumps from 78 to 80.
        self.items = bind_hsl(fields(self.shade))

    def post(self, frame, c, stroke, ticket):
        index = NAMES.index(c.name)
        change = stroke.value - c.value
        super().post(frame, c, stroke, ticket)
        self.shade = edited(self.shade, index, change)
        self.items = bind_hsl(fields(self.shade))


@pytest.mark.parametrize(
    "mode",
    [
        "strict",
        "single",
        "specified",
        "unrelated",
        "one_left",
        "permitted",
        "change",
        "stop",
        "speech",
    ],
)
async def test_missing_levels_require_the_right_grant_time_budget_and_request(mode):
    from aftertouch.session import Settings

    r = Inkwell()
    request = "raise saturation gradually"
    if mode == "single":
        request = "raise saturation by one"
    if mode == "specified":
        request = "raise saturation by one slowly"
    permitted = {"Saturation"}
    if mode == "strict":
        permitted = set()
    if mode == "unrelated":
        permitted = {"Lightness"}
    grant = r.grant(number_fields=frozenset(NAMES), two_point_gaps=frozenset(permitted))
    async with Session(r, Rules(), Settings(pace=0.1)) as s:
        await s.connect([grant])
        # Even an explicitly permitted gap must fit the motion's distance budget.
        s.actions.step_limit = 1 if mode == "one_left" else 2
        waiting = asyncio.Event()

        def trace(event):
            if event.kind == "gap_wait":
                waiting.set()

        s.trace.notify = trace
        start = s.clock.now()
        task = asyncio.create_task(s.command(request))
        if mode in ("stop", "change", "speech"):
            await asyncio.wait_for(waiting.wait(), 1)
            if mode == "stop":
                await s.stop()
            if mode == "change":
                r.color += 1
            if mode == "speech":
                s.mic(True)
                assert s.voice_onset(s.clock.now())
                await asyncio.sleep(0.15)
                assert s.gate.suspended
                await s.stop()
        answer = await task
        if mode == "permitted":
            assert answer.verified and answer.steps == 1
            assert (
                len(r.events) == 1
                and r.events[0][1].value == 80
                and r.events[0][2] - start >= 100_000_000
            )
            assert r.items[2].value == 80
        else:
            assert not answer.verified and not r.events
            if mode in ("single", "strict", "unrelated"):
                assert "raise saturation by two" in answer.message


def test_external_oracle_rejects_an_unjustified_jump():
    from lab.svgscore import next_color

    assert next_color("#ec6562", skip_missing=True)[1] == 80
    with pytest.raises(ValueError):
        next_color("#ec6562")
    assert next_color("#d87650", skip_missing=True) == next_color("#d87650")


def test_stored_color_must_confirm_a_noncanonical_live_readout():
    from aftertouch.desktop.color import HexField

    # Actual readouts when incrementing saturation from #db4f51 in Inkscape.
    shade = fields("#dc4e50")
    raw = (359.1428303718567, 58.43137502670288, 66.9999897480011)
    live = [replace(c, native_value=n) for c, n in zip(shade, raw, strict=True)]
    alpha = Control(
        "Alpha", Role.SLIDER, Rect(30, 210, 88, 26), 100, 0, 100, ref="a", native_value=100
    )
    field = HexField("same", Rect(48, 258, 102, 30))
    with pytest.raises(Refused):
        bind_hsl((*live, alpha))
    with pytest.raises(Refused):
        bind_hsl((*live, alpha), (field, "dd4e50ff"))
    linked = bind_hsl((*live, alpha), (field, "dc4e50ff"))[2].linked
    assert linked.hls == raw and linked.rgb == (220, 78, 80)
    assert linked.check_step("Saturation", 68, linked) == 68
    # A larger retained deviation could predict a different result from a
    # new edit on persisted RGB. Never silently choose between those two.
    with pytest.raises(Refused, match="predict different results"):
        linked.check_step("Saturation", 83, linked)
