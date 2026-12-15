"""Example of a local specialist. This planner knows color words and nothing about clips.

Search the visible view for a requested set of colored objects. A caller
that supplies a different inspector can use the same one-step controller.
Only intended for simple, well-separated hot air balloons against muted skies.
"""

from __future__ import annotations

import re
from dataclasses import replace
from itertools import combinations

import numpy as np
from PIL import Image

from aftertouch.adapters.base import Request
from aftertouch.adapters.rules import Rules
from aftertouch.types import Frame, Op, Proposal, Role


def preview(frame: Frame) -> Image.Image | None:
    region = frame.find("Preview", Role.LABEL)
    if not region or not frame.surface.bounds.encloses(region.rect):
        return None
    x, y = frame.surface.local((region.rect.x, region.rect.y))
    return frame.image.crop(
        (
            x,
            y,
            x + round(region.rect.w * frame.surface.scale),
            y + round(region.rect.h * frame.surface.scale),
        )
    )


def patches(picture: Image.Image) -> set[str]:
    """Estimate large saturated patches in the sky, ignoring the monitor readouts."""
    small = picture.resize((288, 162), Image.Resampling.BILINEAR).convert("HSV")
    hue, sat, value = np.moveaxis(np.asarray(small)[12:109, 7:-7], -1, 0)
    masks = {
        "red": (hue < 6) | (hue >= 248),
        "pink": (hue >= 217) & (hue <= 238),
        "blue": (hue >= 145) & (hue <= 170),
        "yellow": (hue >= 26) & (hue <= 43),
    }
    seen = set()
    for color, mask in masks.items():
        pixels = mask & (sat > 135) & (value > 135)
        if pixels.sum() > 265 and (pixels.sum(axis=0) > 9).sum() > 10:
            seen.add(color)
    return seen


class Scan(Rules):
    capabilities = replace(
        Rules.capabilities, name="balloon-scan", modalities=("text", "controls", "image/jpeg")
    )

    async def matches(self, frame, picture, instruction):
        sought = set(re.findall(r"\b(?:blue|pink|red|yellow)\b", instruction.lower()))
        if not sought:
            return None
        return sought <= patches(picture)

    async def propose(self, request: Request) -> Proposal:
        frame = request.frame
        controls = [c for c in frame.controls if c.enabled and c.role == Role.SCRUBBER]
        pic = preview(frame)
        if len(controls) != 1 or pic is None:
            return Proposal(op=Op.ASK, text="Which time ruler goes with this picture?")
        c = controls[0]
        hit = await self.matches(frame, pic, request.instruction)
        if hit is None or c.value is None:
            return Proposal(op=Op.ASK, text="Which balloon colors should I look for?")
        if hit:
            return Proposal(op=Op.OBSERVE)
        # Scan one section at a time from the visible playhead, without
        # opening media, reading an edit list or assuming a clip duration.
        step = max(10, round(c.rect.w / 18))
        x = c.rect.x + int(c.value) + step
        if x >= c.rect.x + c.rect.w - 3:
            return Proposal(op=Op.ASK, text="I reached the end. Start again from the beginning?")
        return Proposal(
            op=Op.CLICK, target=c.name, point=frame.surface.local((x, c.rect.center[1]))
        )


class Look(Scan):
    """Local VLM region classification with the same one-step scan controller."""

    def __init__(self, observer, *, inventory=False):
        self.inventory = inventory
        self.observer = observer
        self.history = observer.history
        self.capabilities = replace(
            observer.capabilities,
            name="clip-" + observer.capabilities.name,
            coordinates="window pixels",
            tools="image classification + one proposed seek",
        )

    async def matches(self, frame, picture, instruction):
        colors = sorted(set(re.findall(r"\b(?:blue|pink|red|yellow)\b", instruction.lower())))
        if not 1 <= len(colors) <= 2:
            return None
        # Leave the editor chrome, source badge and time counters out.
        picture = picture.crop((0, 30, picture.width, picture.height - 22))
        region = replace(frame, image=picture, controls=(), digest="")
        if self.inventory:
            palette = ("blue", "green", "pink", "red", "yellow")
            labels = ("none", *palette, *(" and ".join(pair) for pair in combinations(palette, 2)))
            question = (
                "What are the main colors of ALL the hot air balloons in this picture? "
                "There can be zero, one or two. Ignore the sun, sky and scenery."
            )
            answer = await self.observer.classify(region, question, labels)
            return set(colors) <= set(answer.split(" and "))
        if len(colors) == 1:
            prompt = f"Does the picture show a {colors[0]} hot air balloon?"
        else:
            prompt = (
                f"Does the picture show BOTH a {colors[0]} hot air balloon "
                f"AND a {colors[1]} hot air balloon side by side?"
            )
        answer = await self.observer.classify(region, prompt, ("yes", "no", "unclear"))
        return None if answer == "unclear" else answer == "yes"

    async def close(self):
        await self.observer.close()
