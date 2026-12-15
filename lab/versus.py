"""Generate Sun & Moon, a short, silent rock-paper-scissors broadcast."""

from __future__ import annotations

import argparse
import json
import math
import random
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .flight import RATE, SIZE, encode

INK = "#131d36"
CREAM = "#fff6df"
GOLD = "#ffd367"
SKY = "#90dacc"


@dataclass(frozen=True)
class Segment:
    number: int
    left: str
    right: str
    start: int
    reveal: int
    end: int
    replay: bool
    shift: int
    size: int


def schedule(seed):
    rng = random.Random(seed)
    pairs = [(a, b) for a in ("rock", "paper", "scissors") for b in ("rock", "paper", "scissors")]
    rng.shuffle(pairs)
    # A genuine repeat result in a *new* round, then several old rounds.
    pairs.insert(3, pairs[2])
    rounds = []
    end = 0
    for i, (a, b) in enumerate(pairs[:9], 1):
        show = end + rng.randint(6, 11)
        live = Segment(
            i,
            a,
            b,
            end,
            show,
            show + rng.randint(18, 25),
            False,
            rng.randint(-6, 6),
            rng.randint(59, 76),
        )
        rounds.append(live)
        end = live.end
        if i in (2, 5, 8):
            other = rng.choice([r for r in rounds if not r.replay and r.number < i])
            replay = Segment(
                other.number, other.left, other.right, end, end + 6, end + 24, True, 2, 65
            )
            rounds.append(replay)
            end = replay.end
    return rounds


@lru_cache
def font(size):
    return ImageFont.truetype("DejaVuSans-Bold.ttf", size)


def digit(p, n):
    for i, (x1, y1, x2, y2) in enumerate(
        [
            (-10, -21, 10, -21),
            (12, -19, 12, -2),
            (12, 2, 12, 19),
            (-10, 21, 10, 21),
            (-12, 2, -12, 19),
            (-12, -19, -12, -2),
            (-10, 0, 10, 0),
        ]
    ):
        if (
            str(i)
            in (
                "012345",
                "12",
                "01346",
                "01236",
                "1256",
                "02356",
                "023456",
                "012",
                "0123456",
                "012356",
            )[n]
        ):
            p.line((320 + x1, 50 + y1, 320 + x2, 50 + y2), fill="#f2ffe5", width=5)


@lru_cache
def symbol(kind, radius):
    tile = Image.new("RGBA", (192, 192))
    p = ImageDraw.Draw(tile)

    def shape(color, *pts):
        p.polygon([(96 + x, 96 + y) for x, y in pts], fill=color)

    if kind == "rock":
        shape(
            INK,
            (-89, 16),
            (-58, -38),
            (-19, -66),
            (38, -59),
            (77, -21),
            (89, 22),
            (56, 60),
            (-46, 60),
        )
        shape("#404b68", (-82, 13), (-54, -33), (-14, -58), (20, -54), (-9, -9))
        shape("#2f395a", (-7, -5), (22, -52), (64, -18), (65, -1), (26, 20))
        shape("#5d6885", (-57, -31), (-14, -58), (23, -54), (-9, -47))
        shape("#293450", (-39, 53), (-77, 20), (-7, -3))
    elif kind == "paper":
        shape(INK, (-61, -82), (20, -82), (61, -41), (61, 82), (-61, 82))
        shape("#677597", (16, -75), (16, -36), (55, -36))
        for i in range(4):
            p.rounded_rectangle(
                (55, 78 + i * 21, 122 if i == 3 else 137, 85 + i * 21), radius=3, fill=CREAM
            )
    else:
        for direction in (-1, 1):
            shape(
                INK,
                (direction * -37, 52),
                (direction * 54, -84),
                (direction * 53, -45),
                (direction * -25, 58),
            )
            x = 96 + direction * 40
            p.ellipse((x - 32, 118, x + 32, 182), fill=INK)
            p.ellipse((x - 18, 132, x + 18, 168), fill=CREAM)
        p.ellipse((80, 74, 112, 106), fill=INK)
        p.ellipse((91, 85, 101, 95), fill=CREAM)
    side = round(radius * 2)
    return tile.resize((side, side), Image.Resampling.LANCZOS)


def paint(scene: Segment, frame: int) -> Image.Image:
    p_t = max(0, (frame - scene.reveal) / RATE)
    phase = 2 * math.pi * p_t
    image = Image.new("RGB", SIZE, INK)
    p = ImageDraw.Draw(image)
    p.text((36, 45), "Sun & Moon", anchor="lm", fill=CREAM, font=font(25))
    p.text((264, 50), "ROUND", anchor="mm", fill="#96a7c5", font=font(13))
    digit(p, scene.number)
    color = "#ff9978" if scene.replay else SKY
    p.ellipse((535, 40, 546, 51), fill=color)
    p.text((555, 46), "REPLAY" if scene.replay else "LIVE", anchor="lm", fill=color, font=font(15))
    for direction, x, label, bg, icon in [
        (1, 164, "SUN", GOLD, scene.left),
        (-1, 476, "MOON", SKY, scene.right),
    ]:
        p.rounded_rectangle((x - 129, 90, x + 129, 330), radius=22, fill=bg)
        p.ellipse((x - 92, 101, x + 92, 285), fill=CREAM)
        if frame >= scene.reveal:
            offset = scene.shift + round(3 * math.sin(phase) * direction)
            r = scene.size
            sprite = symbol(icon, r)
            image.paste(sprite, (x + offset - r, 193 - r - round(3 * math.cos(phase))), sprite)
        else:
            p.text(
                (x, 190),
                str(1 + (scene.reveal - frame - 1) // 3),
                anchor="mm",
                fill=INK,
                font=font(58),
            )
        p.text((x, 306), label, font=font(16), anchor="mm", fill=INK)
        for sign in (1, -1):
            off = 25 + round(math.cos(phase) * 5)
            u, v = x + sign * 103, 193 + sign * off
            p.polygon(
                [
                    (u, v - 8),
                    (u + 3, v - 2),
                    (u + 9, v),
                    (u + 3, v + 2),
                    (u, v + 8),
                    (u - 3, v + 2),
                    (u - 9, v),
                    (u - 3, v - 2),
                ],
                fill=CREAM,
            )
    p.text((320, 205), "vs", font=font(18), anchor="mm", fill=CREAM)
    return image


def frames(shots):
    for s in shots:
        # Hold the last six frames exactly, on top of the repeated full shots.
        for i in range(s.start, s.end):
            yield paint(s, min(i, s.end - 6))


def generate(seed, path):
    shots = schedule(seed)
    encode(path, frames(shots))
    return {"rate": RATE, "segments": [asdict(s) for s in shots]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path", type=Path)
    ap.add_argument("--seed", type=int, default=81)
    args = ap.parse_args()
    print(json.dumps(generate(args.seed, args.path)))
