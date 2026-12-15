"""The notes must follow the live film, not a schedule or an accepted overlay."""

from dataclasses import asdict, replace

import pytest
from PIL import Image

from aftertouch.desktop.overlay import paint as render_cue
from aftertouch.labels import Label
from aftertouch.types import Mark, Rect, Surface
from benchmarks.versus import Header
from examples.referee import Referee
from lab.versus import paint, schedule
from lab.versusscore import audit, expected


@pytest.mark.parametrize("width", [640, 800, 960])
def test_optical_detector_ignores_countdown_and_replay(width):
    referee = Referee()
    size = (width, width * 9 // 16)
    frame = Image.new("RGB", size)
    assert referee.read(frame) is None
    assert referee.read(frame.crop((0, 0, width, 100))) is None
    for shot in schedule(84):
        assert referee.read(paint(shot, shot.reveal - 1).resize(size)) is None
        label = referee.read(paint(shot, shot.reveal).resize(size))
        if shot.replay:
            assert label is None
        else:
            assert label == Label(shot.number, expected(asdict(shot)))


@pytest.mark.parametrize("width", [640, 800, 960])
def test_score_does_not_hide_status_or_title(width):
    h = width * 9 // 16
    window = Surface("x", 2, "screen", "Player", "Match", Rect(41, 33, width, h))
    (anchor,) = Header().read(window, Image.new("RGB", (width, h)))
    mark = Mark(window, anchor.rect, "Sun 9–0 Moon ★", owner=anchor.identity)
    for m in (mark, replace(mark, caption="Sun 0–9 Moon")):
        _, rects = render_cue(m)
        assert rects
        assert all(
            x > width * 0.452 and x + w < width * 0.835 and y + r < width * 0.14
            for x, y, w, r in rects
        )


def test_scorer_rejects_a_stale_overlay_a_replay_and_an_extra_key():
    log = [dict(event="paint", frame=i, ns=i * 100) for i in range(10)] + [
        dict(event="finished", frame=9, ns=1000)
    ]
    segments = [
        dict(left="paper", right="rock", reveal=1, end=5, number=1, replay=replay)
        for replay in (False, True)
    ]
    segments[1].update(reveal=6, end=10)
    label = dict(index=1, value="sun", marked=True, gold=True, mint=False, ns=120, visible_ns=140)
    keys = [dict(kind=k, detail=65) for k in ("key", "release")]

    def check(*labels, inputs=keys):
        return audit(log, segments, labels, ["sun"], inputs, 65)["exact"]

    assert check(label)
    assert not check()
    assert not check(label, label)
    assert not check(dict(label, gold=False))
    assert not check(dict(label, gold=False, mint=True))
    assert not check(dict(label, ns=55))
    assert not check(dict(label, ns=904, visible_ns=905))
    assert not check(label, inputs=keys + keys)
