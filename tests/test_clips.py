"""Small optical and audit tests. The full GUI experiment needs Kdenlive and --wide."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from aftertouch.adapters.base import Request
from aftertouch.adapters.rules import Rules
from aftertouch.types import Frame, Op, Proposal, Rect, Refused, Surface
from benchmarks.clips import direction, interaction
from examples.balloons import Look, Scan, patches
from lab.clip_host import expected_seek, verify_colors
from lab.clipscore import crop, score
from lab.flight import frames, scenes
from lab.ruler import ClipMonitor, band, position
from lab.witness import Event


def ruler(dim=False, tip=134):
    image = Image.new("RGB", (580, 12), (20, 22, 24))
    p = ImageDraw.Draw(image)
    p.polygon([(tip - 11, 0), (tip + 11, 0), (tip, 11)], fill=(136, 137, 138) if dim else "white")
    return image


def picture(index, *, dim=False):
    img = Image.new("RGB", (1000, 560), "black")
    draw = ImageDraw.Draw(img)
    draw.rectangle((420, 55, 999, 312), fill=(83, 83, 83))
    draw.rectangle((419, 325, 419, 336), fill=(76, 78, 81))
    draw.rectangle((420, 325, 999, 336), fill=(53, 143, 191))
    img.paste(ruler(dim, index), (420, 313))
    return img


def sample(index=0, *, dim=False, reader=None):
    screen = Surface("a", 1, "1", "app", "clip", Rect(27, 19, 1000, 560))
    image = picture(index, dim=dim)
    reader = reader or ClipMonitor()
    return Frame(10, 1, screen, reader.read(screen, image), image)


def heading(monkeypatch):
    monkeypatch.setattr("lab.ruler.words", lambda img: [("Clip", 13, 8), ("Monitor", 60, 8)])


def test_triangles_can_be_clipped_antialiased_and_in_flight():
    lane = Rect(420, 313, 580, 12)
    image = picture(0)
    assert band(image) == lane and position(image, lane) == 0
    assert position(picture(145, dim=True), lane) is None
    image = picture(145)
    image.putpixel((565, 324), (158, 159, 160))
    image.putpixel((566, 324), (114, 116, 117))
    assert position(image, lane) == 145
    image.putpixel((615, 324), (250, 250, 250))
    with pytest.raises(Refused):
        position(image, lane)


def test_monitor_identity_and_change_of_clip(monkeypatch):
    reader = ClipMonitor()
    monkeypatch.setattr("lab.ruler.words", lambda img: [("Project", 13, 8), ("Monitor", 60, 8)])
    with pytest.raises(Refused):
        sample(reader=reader)
    heading(monkeypatch)
    frame = sample(reader=reader)
    rail = frame.find("Playhead")
    assert rail.value == 0 and rail.rect == Rect(447, 332, 580, 12)
    assert sample(145, reader=reader).find("Playhead").anchor == rail.anchor
    frame.image.putpixel((440, 387), (120, 120, 120))
    with pytest.raises(Refused):
        reader.read(frame.surface, frame.image)


def test_seek_needs_a_new_picture_and_full_intensity(monkeypatch):
    heading(monkeypatch)
    f = sample()
    c = f.find("Playhead")
    p = Proposal(op=Op.CLICK, target=c.name, point=(565, 319))
    check = expected_seek(f, p, c)
    assert check is not None and not check(f)
    next_frame = sample(145)
    assert not check(next_frame)
    for idx, dim in [(145, True), (183, False), (145, False)]:
        later = sample(idx, dim=dim)
        later.image.putpixel((550, 169), (200, 201, 202))
        assert check(later) == (idx == 145 and not dim)
        other = replace(later.controls[0], ref="other")
        assert not check(replace(later, controls=(other, later.controls[1])))


@pytest.mark.parametrize("seed", range(610, 618))
async def test_search_handles_the_refined_instruction_on_all_visible_scenes(seed, monkeypatch):
    heading(monkeypatch)
    subject, other, shots = scenes(seed)
    words, goals = direction(seed, subject, other)
    planner = Scan()
    for shot in shots:
        img = next(frames([shot]))
        expected = {shot.left, shot.right} - {"", "green"}
        assert patches(img) == expected
        frame = sample(23)
        view = frame.find("Preview").rect
        box = frame.surface.local((view.x, view.y))
        frame.image.paste(img.resize((view.w, view.h)), box)
        for instruction, colors in zip(words, goals.values(), strict=True):
            assert verify_colors(img, colors) == (colors <= expected)
            result = await planner.propose(Request(instruction, frame))
            if colors <= expected:
                assert result.op == Op.OBSERVE
            else:
                assert result.op == Op.CLICK and result.point[1] == 319


async def test_model_only_receives_monitor_region(monkeypatch):
    heading(monkeypatch)

    class Observer(Rules):
        history = []

        async def classify(self, frame, question, labels):
            assert not frame.controls and not frame.digest
            assert frame.image.width < 500 and frame.image.height < 220
            assert "red" in question and "blue" in question
            assert labels == ("yes", "no", "unclear")
            return self.answer

    model = Observer()
    planner = Look(model)
    for answer, expected in [("yes", Op.OBSERVE), ("no", Op.CLICK), ("unclear", Op.ASK)]:
        model.answer = answer
        action = await planner.propose(Request("find red and blue together", sample()))
        assert action.op == expected


def test_score_rejects_valid_view_on_wrong_shot_and_a_moving_preview():
    subject, other, shots = scenes(611)
    data = dict(subject=subject, companion=other, shots=[vars(s) for s in shots])
    first = next(i for i, s in enumerate(shots) if subject in (s.left, s.right))
    second = next(i for i, s in enumerate(shots) if {s.left, s.right} == {subject, other})
    images = list(frames(shots))
    reference = np.stack([crop(img) for img in images])

    def report(i):
        n = shots[i].first + 12
        pos = round(580 * n / len(images))
        return images[n], images[n], ruler(tip=pos), ruler(tip=pos)

    a, b = report(first), report(second)
    assert score(reference, data, [a, b])["exact"]
    assert not score(reference, data, [a, a])["exact"]
    assert not score(reference, data, [b, a])["exact"]
    assert not score(reference, data, [a, (b[0], a[1], b[2], b[3])])["exact"]
    assert not score(reference, data, [a, (b[0], b[1], a[2], a[3])])["exact"]


def test_audit_rejects_replacement_key_or_extra_input():
    rect = Rect(80, 30, 300, 12)
    down = Event(0, "down", 1, (90, 36))
    up = Event(1, "up", 1, down.point)
    assert interaction([down, up], [1], rect)
    assert not interaction([down, up, down, up], [1], rect)
    assert not interaction([down, replace(up, point=(89, 36))], [1], rect)
    assert not interaction([down, replace(up, detail=3)], [1], rect)
    assert not interaction([replace(down, kind="key"), up], [1], rect)


def test_kdenlive_setup_recognizes_enabled_english_ok(monkeypatch):
    from lab.reel import ready

    tile = Image.new("RGB", (80, 29), (45, 70, 85))
    monkeypatch.setattr("lab.reel.words", lambda _: [("OK", 40, 14)])
    assert not ready(tile)
    tile.putpixel((40, 12), (255, 255, 255))
    assert ready(tile)
    monkeypatch.setattr("lab.reel.words", lambda _: [("Install", 40, 14)])
    assert not ready(tile)


def test_scope_is_applied_at_the_x_request(monkeypatch):
    from aftertouch.desktop import x11
    from lab.clip_host import visible_monitor

    heading(monkeypatch)
    f = sample()
    bounds = f.surface.bounds
    lane = f.find("Playhead")
    region = visible_monitor(f.surface, lane)
    assert all(x11.covers(region, c) for c in f.controls)
    assert not x11.covers(region, replace(lane, rect=lane.rect.offset(-16, 0)))
    assert not x11.covers(region, replace(lane, guard_regions=(bounds,)))
    calls = []

    def sample_region(source, x, y, w, h):
        calls.append((x, y, w, h))
        return source.crop((x, y, x + w, y + h)).tobytes("raw", "BGRX")

    monkeypatch.setattr(x11, "_image", sample_region)
    f.image.putpixel((200, 200), (120, 120, 120))
    image, digest = x11.sample_window(f.image, bounds, region)
    assert calls == [(418, 0, 582, 411)]
    assert image.getpixel((200, 200)) == (0, 0, 0)
    assert ClipMonitor().read(f.surface, image) == f.controls
    f.image.putpixel((200, 200), (240, 240, 240))
    again, second = x11.sample_window(f.image, bounds, region)
    assert digest == second and image == again
    with pytest.raises(Refused):
        x11.sample_window(f.image, bounds, region.offset(1, 0))
    assert len(calls) == 2


def test_region_input_cannot_reach_the_keyboard_or_another_control(monkeypatch):
    from types import SimpleNamespace

    from aftertouch.desktop.x11 import Target, XDesktop
    from aftertouch.gate import Kind, Stroke
    from lab.clip_host import visible_monitor

    heading(monkeypatch)
    f = sample()
    rail = f.find("Playhead")
    x = object.__new__(XDesktop)
    x.targets = {f.surface.window: Target(f.surface, None)}
    x.region = visible_monitor(f.surface, rail)
    x.guard = SimpleNamespace(proc=SimpleNamespace(poll=lambda: None))
    x.numbers_only = x.visual_fields = False
    frame = replace(f, capture_region=x.region)
    move = Stroke(Kind.MOVE, rail.rect.center)
    x.check(frame, rail, move)
    for stroke in (
        Stroke(Kind.KEY, keys=("right",)),
        Stroke(Kind.TEXT, text="x"),
        Stroke(Kind.FOCUS),
        Stroke(Kind.MOVE, (50, 80)),
        Stroke(Kind.SCROLL, rail.rect.center, 1),
    ):
        with pytest.raises(Refused):
            x.check(frame, rail, stroke)
    with pytest.raises(Refused):
        x.check(f, rail, move)
    with pytest.raises(Refused):
        x.check(frame, replace(rail, rect=rail.rect.offset(-8, 0)), move)
