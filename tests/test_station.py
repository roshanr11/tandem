"""Clock readings come from wall time. Permission expiry does not."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import replace

import pytest
from PIL import Image
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

from aftertouch.timing import SECOND
from aftertouch.types import Control, Rect, Refused, Role
from examples.station import STEPS, Sketch
from lab.meridian import document, stroke
from lab.paper import contains_ink, page
from lab.stationscore import NS, geometry

from .rig import Rig


def sample():
    r = Rig()
    c = Control("Paper", Role.CANVAS, Rect(28, 92, 512, 512), ref="p")
    tools = tuple(
        Control(t, Role.BUTTON, Rect(600, 40 + 65 * i, 100, 60), checked=t == "Ring")
        for i, (t, _) in enumerate(STEPS)
    )
    f = r.capture(r.surface)
    f = replace(f, surface=replace(f.surface, bounds=Rect(0, 0, 800, 640)), controls=(c, *tools))
    return f


def render(side, elements):
    svg = QSvgRenderer()
    svg.setAnimationEnabled(False)
    assert svg.load(document(side, elements))
    image = QImage(side, side, QImage.Format.Format_RGB32)
    with QPainter(image) as painter:
        svg.render(painter)
    return Image.fromqimage(image).convert("RGB")


def test_clock_jump_or_old_approval_discards_a_sketch():
    f = sample()
    s = Sketch.preview(f, 345)
    assert s.instruction(0, f) == "draw with Ring on Paper from 256 256 to 256 27"
    assert s.instruction(0, replace(f, wall=f.wall + 6, ns=f.ns + 6 * SECOND))
    for sec, advance in [(1, 0), (-1, 0), (3, 2), (50, 50), (-1, -1)]:
        with pytest.raises(Refused):
            s.instruction(0, replace(f, wall=f.wall + sec, ns=f.ns + advance * SECOND))
    with pytest.raises(Refused):
        s.instruction(1, f)


def sketch(side, wall, zone):
    design = Sketch(side, zone, wall, 0, ())
    a = (side // 2, side // 2)
    requests = [dict(origin=a, end=design.endpoint(i, wall)) for i in range(len(STEPS))]
    elements = [
        stroke(tool, q["origin"], q["end"]) for (tool, _), q in zip(STEPS, requests, strict=True)
    ]
    return requests, elements


@pytest.mark.parametrize("side", [480, 512, 544])
def test_cardinal_hands_including_the_reproduced_quarter_to_failure(side):
    # At 08:44:16 UTC both minute/second hands lie along nearly horizontal rays.
    for wall in (1797324256, 0, 15, 900 + 45, 1800 + 30, 2700 + 15):
        requests, items = sketch(side, wall, 0)
        image = render(side, items)
        assert page(image) == Rect(0, 0, side, side)
        image.putpixel((4, side // 2), (2, 17, 12))
        with pytest.raises(Refused):
            page(image)
        # A still-pending final frame must be distinguishable from a commit.
        items[-1].set("opacity", "0.36")
        held = render(side, items)
        assert not contains_ink(held, "Sweep", **requests[-1])


def test_scorer_rejects_a_valid_looking_but_wrong_drawing():
    wall = 1797324256
    inputs = [dict(wall=wall)] * 6
    for zone in (0, 345, -720, 840):
        requests, elements = sketch(480, wall, zone)
        root = ET.fromstring(document(480, elements))
        assert all(geometry(root, requests, inputs, zone)[0].values())
        assert not all(geometry(root, requests, inputs, zone + 30)[0].values())
        root.find(".//" + NS + "animateTransform").set("dur", "90s")
        assert not geometry(root, requests, inputs, zone)[0]["motion"]
        root.findall(NS + "g")[1][10].set("x1", "111")
        assert not geometry(root, requests, inputs, zone)[0]["divisions60"]
