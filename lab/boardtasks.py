"""Public tasks and a deterministic visible-control planner for the route comparison.

This module has no reference to the GUI process, its output, or the scorer.
"""

from __future__ import annotations

import random
from dataclasses import replace

import numpy as np

from aftertouch.adapters.base import Request
from aftertouch.adapters.rules import Rules, decide
from aftertouch.policy import Grant
from aftertouch.types import Frame, Op, Proposal, Refused, Role, Route


def prompts(seed):
    rng = random.Random(seed + 42)
    size = rng.choice([-5, -3, -2, 2, 3, 5])
    return size, {
        "slider": [("Raise" if size > 0 else "Lower") + f" Size by {abs(size)}"],
        "drag": [
            rng.choice(
                [
                    "Drag the blue marker on Map to the amber target or press Place marker.",
                    "Move the blue square to the amber ring on Map. Drag it or click Place marker.",
                ]
            )
        ],
        "hover": [
            rng.choice(
                ["Hover over Layers or press Layers.", "Press Layers or hover over Layers."]
            ),
            "Click Guides.",
        ],
    }


def area(frame: Frame):
    c = frame.find("Map", Role.CANVAS)
    if not c:
        raise Refused("Choose one visible map")
    x, y = frame.surface.local((c.rect.x, c.rect.y))
    w, h = round(c.rect.w * frame.surface.scale), round(c.rect.h * frame.surface.scale)
    return x, y, frame.image.crop((x, y, x + w, y + h))


def locations(frame):
    """Look for a compact blue marker and a single larger, amber target ring."""
    x, y, img = area(frame)
    pixels = np.asarray(img)
    r, g, b = (pixels[:, :, i] for i in range(3))

    def center(mask):
        yy, xx = np.nonzero(mask)
        if len(xx) < 80 or max(np.ptp(xx), np.ptp(yy)) > min(img.width, img.height) * 0.3:
            raise Refused("Please point out one marker and one target")
        return x + int(np.median(xx)), y + int(np.median(yy))

    marker = center((r < 90) & (g > 80) & (g < 155) & (b > 210))
    target = center((r > 189) & (g > 114) & (g < 180) & (b < 85))
    return marker, target


def expectation(frame, p, c):
    """Ask the runtime to verify a concrete visible effect for each route."""
    if not c:
        return None
    if c.name == "Layers":
        return lambda f: bool(f.find("Guides", Role.BUTTON))
    if c.name == "Guides":
        initial = Frame.fingerprint(area(frame)[2].tobytes())

        def overlay(f):
            return not f.find("Guides") and initial != Frame.fingerprint(area(f)[2].tobytes())

        return overlay
    if c.name in ("Place marker", "Map"):
        _, destination = locations(frame)

        def arrived(f):
            marker, _ = locations(f)
            return max(abs(marker[i] - destination[i]) for i in (0, 1)) < 6

        return arrived
    return None


class LayoutPlanner(Rules):
    """A small visible-color and control-name planner. AX alternatives are explicit."""

    capabilities = replace(
        Rules.capabilities, name="layout-rules", modalities=("text", "controls", "image/jpeg")
    )

    def __init__(self, route: Route):
        self.route = route

    async def propose(self, request: Request) -> Proposal:
        text = request.instruction.casefold()
        if "map" in text and "marker" in text:
            if self.route == Route.AX:
                return Proposal(op=Op.CLICK, target="Place marker")
            start, end = locations(request.frame)
            return Proposal(op=Op.DRAG, target="Map", point=start, end=end)
        if "layers" in text:
            return Proposal(op=Op.CLICK if self.route == Route.AX else Op.POINT, target="Layers")
        return decide(request)


def permission(surface):
    return Grant(
        surface,
        control=True,
        sliders=True,
        disposable=True,
        approved_controls=frozenset(("Map", "Place marker", "Layers", "Guides")),
        canvas_buttons=frozenset({("Map", "Place marker")}),
    )
