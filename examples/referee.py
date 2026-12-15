"""A specialist for two cards and a visible seven-segment round number."""

from __future__ import annotations

import numpy as np
from PIL import Image

from aftertouch.adapters.base import Capabilities
from aftertouch.adapters.rules import Rules
from aftertouch.labels import Label
from aftertouch.steering import direct_request
from aftertouch.types import Op, Proposal


def number(gray):
    points = [(320, 29), (332, 40), (332, 60), (320, 71), (308, 60), (308, 40), (320, 50)]
    code = 0
    for x, y in points:
        level = gray[y - 1 : y + 2, x - 1 : x + 2].mean()
        if 80 <= level < 186:
            return None
        code = 2 * code + int(level >= 186)
    return {
        0b0110000: 1,
        0b1101101: 2,
        0b1111001: 3,
        0b0110011: 4,
        0b1011011: 5,
        0b1011111: 6,
        0b1110000: 7,
        0b1111111: 8,
        0b1111011: 9,
    }.get(code)


def icon(gray):
    # Shape features. Pale backgrounds and any countdown digits should yield
    # no decision until a large identifiable silhouette is present.
    y, x = np.nonzero(gray < 114)
    if len(x) < 1000:
        return None
    w = int(x.max() - x.min() + 1)
    h = int(y.max() - y.min() + 1)
    if not 69 <= h <= 148 or not 65 <= w <= 154:
        return None
    aspect = w / h
    ink = len(x) / (w * h)
    if 1.18 < aspect < 1.62 and 0.58 < ink <= 0.92:
        return "rock"
    if 0.67 < aspect < 0.86 and 0.60 < ink < 0.96:
        return "paper"
    if 0.7 < aspect < 0.98 and 0.15 < ink < 0.46:
        return "scissors"
    return None


class Referee:
    capabilities = Capabilities(
        "two-card referee",
        ("image/rgb",),
        "local label",
        "crop",
        "drop pending reading",
        "in process",
        640 * 360,
        25,
        True,
        "on device",
    )

    def read(self, image: Image.Image):
        if image.width * 9 != image.height * 16 or image.width < 640:
            return None
        picture = image.resize((640, 360))
        gray = np.asarray(picture.convert("L"))
        n = number(gray)
        if not n:
            return None
        # Replays have a coral status dot. A replay can never fill a
        # gap. The session also deduplicates by ID independently.
        r, g, b = np.asarray(picture.crop((538, 44, 543, 48))).mean(axis=(0, 1))
        if not (r < 190 and g > 179 and b > 155):
            return None
        a, b = (icon(gray[105:281, x - 88 : x + 88]) for x in (164, 476))
        if not a or not b:
            return None
        beats = {"rock": "scissors", "scissors": "paper", "paper": "rock"}
        result = "tie" if a == b else "sun" if beats[a] == b else "moon"
        return Label(n, result)


class Scoring(Rules):
    """A fixed, explicit request to observe only. The host owns the match rule."""

    async def propose(self, request):
        if direct_request(request.instruction).startswith("mark "):
            return Proposal(op=Op.OBSERVE)
        return await super().propose(request)
