"""Make an original, silent short film for the shot-finding test.

The generator and editor run outside the task agent. Nothing in a frame
encodes a test index, a timestamp or the expected action.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

SIZE = (640, 360)
RATE = 25
PALETTE = {
    "red": ("#F04B3F", "#BD2833", "#872638", "#FF7950"),
    "blue": ("#2881E2", "#285AC7", "#26378C", "#56B7F0"),
    "yellow": ("#FFD22C", "#EB9C20", "#A45726", "#FFF582"),
    "pink": ("#EB4B98", "#B32077", "#7E275C", "#FF84A0"),
    "green": ("#32B683", "#158865", "#11595C", "#70E6A1"),
}


@dataclass(frozen=True)
class Shot:
    first: int
    end: int
    left: str
    right: str
    sky: int
    offset: int


def scenes(seed):
    rng = random.Random(seed)
    main = rng.choice(["red", "pink"])
    other = rng.choice(["blue", "yellow"])
    decoy = "yellow" if other == "blue" else "blue"
    first = rng.choice((1, 2, 3))
    second = rng.choice((6, 7, 8))
    subjects = [
        ("", ""),
        ("green", ""),
        ("", other),
        (other, "green"),
        (decoy, ""),
        ("", "green"),
        ("", decoy),
        ("green", decoy),
        (other, ""),
        ("", ""),
    ]
    subjects[first] = (main, "") if rng.randrange(2) else ("", main)
    subjects[second] = (main, other) if rng.randrange(2) else (other, main)
    shots = []
    begin = 0
    for i, (a, b) in enumerate(subjects):
        duration = rng.randint(27, 40)
        shots.append(
            Shot(begin, begin + duration, a, b, (i + rng.randrange(3)) % 3, rng.randint(-37, 37))
        )
        begin += duration
    return main, other, shots


def background(sky, offset):
    r = random.Random(offset + 73 * sky)
    skies = [
        ((93, 146, 170), (250, 209, 163), (200, 209, 180)),
        ((120, 133, 171), (245, 179, 152), (202, 194, 178)),
        ((90, 160, 174), (255, 225, 180), (174, 211, 196)),
    ]
    top, horizon, lake = skies[sky]
    a = np.empty((360, 640, 3))
    for c in range(3):
        a[:, :, c] = np.interp(
            np.arange(360),
            [0, 207, 242, 261, 359],
            [top[c], horizon[c], horizon[c], lake[c], (38, 89, 109)[c]],
        )[:, None]
    grain = np.random.default_rng(55 + offset).normal(0, 1.4, (360, 640, 1))
    img = Image.fromarray(np.clip(a + grain, 0, 255).astype("uint8"))
    p = ImageDraw.Draw(img, "RGBA")
    sun = r.choice((124, 509, 332)) + offset
    for radius in range(78, 36, -3):
        p.ellipse(
            (sun - radius, 170 - radius, sun + radius, 170 + radius), fill=(255, 219, 145, 10)
        )
    p.ellipse((sun - 36, 134, sun + 36, 206), fill="#FFF3D0")
    for _ in range(24):
        x, y = r.randint(-80, 630), r.randint(25, 187)
        w = r.randint(28, 123)
        p.polygon(
            [(x, y), (x + 17, y - 2), (x + w, y), (x + w - 13, y + 1)],
            fill=(255, 241, 211, r.randint(70, 150)),
        )
    for i, (base, ink) in enumerate(
        [(190, "#A48283"), (207, "#746F87"), (220, "#405B70"), (238, "#274758")]
    ):
        poly = []
        for x in range(-40, 701, 35):
            y = (
                base
                + int(math.sin(0.024 * x + offset + i) * 9 + math.sin(0.012 * x + i) * 11)
                + r.randint(-8, 6)
            )
            y -= int((abs(x - 320) / 320) ** 3 * (34 + 9 * i))
            poly.append((x, y))
        p.polygon(poly + [(680, 253), (-40, 253)], fill=ink)
    for y in range(254, 360):
        x = sun + r.randint(-23, 23)
        p.line(
            (x - r.randint(1, 21), y, x + r.randint(1, 21), y),
            fill=(255, 227, 176, r.randrange(100, 200)),
        )
        for _ in range(2):
            x0 = r.randint(0, 640)
            p.line((x0, y, x0 + r.randint(10, 52), y), fill=(220, 245, 237, r.randint(15, 70)))
    for side in (1, -1):
        x = 0 if side == 1 else 640
        reach = r.randint(80, 302)
        p.polygon(
            [(x, 235), (x + side * reach, 293), (x + side * (reach - 17), 300), (x, 298)],
            fill="#1F4656",
        )
        for _ in range(63):
            shift = r.randrange(reach - 6)
            h = r.randrange(4, 38) * (1 - shift / reach)
            u = x + side * shift
            v = 240 + shift * 57 / reach
            p.polygon([(u - h / 5, v), (u, v - h), (u + h / 5, v)], fill="#1F4656")
    for x in range(700):
        if r.random() > 0.38:
            continue
        y = int(364 - 32 * abs(math.cos(x / 269)) + 5 * math.sin(x / 21))
        p.line((x, y, x, 368), fill="#173747", width=11)
        if r.random() < 0.45:
            tilt = r.randint(-9, 9)
            tip = y - r.randint(4, 26)
            p.line((x, y + 5, x + tilt, tip), fill="#173747", width=r.randint(1, 2))
            if r.random() < 0.5:
                p.ellipse((x + tilt - 1, tip - 1, x + tilt + 1, tip + 1), fill="#E9AD79")
    return img


def balloon(color, size):
    img = Image.new("RGBA", (242, 320))
    p = ImageDraw.Draw(img)
    light, shade, dark, shine = PALETTE[color]
    for x in (80, 105, 135, 162):
        p.line((x, 222, 117 + (x - 120) // 3, 280), fill="#433238", width=3)
    p.rounded_rectangle((101, 273, 141, 302), 5, fill="#763D2D")
    p.rectangle((99, 272, 144, 280), fill="#D59852")
    p.rectangle((104, 281, 124, 298), fill="#AC6541")
    for n in range(228):
        y = n / 227
        t = y * 1.81 - 0.82
        radius = 113 * math.sqrt(max(0, 1 - (min(1, t / 0.82) if t < 0 else t) ** 2))
        radius = max(17 if y > 0.85 else 0, radius * (1 - 0.32 * y**2))
        shift = (1 - t * t) * -17
        left = int(121 - radius)
        right = int(121 + radius)
        for stop, ink in (
            (1, dark),
            (0.8, shade),
            (0.51, light),
            (0.11, shade),
            (-0.20, light),
            (-0.63, shine),
            (-0.73, light),
        ):
            u = min(right, max(left, int(121 + stop * radius + (0 if stop == 1 else shift))))
            p.line((left, n + 10, u, n + 10), fill=ink)
    p.rectangle((102, 234, 140, 246), fill=dark)
    p.line((102, 238, 140, 238), fill="#FFF0C8", width=5)
    for n in range(5):
        x = 58 + n * 30
        y = 173 - int((n - 2) ** 2 * 3)
        p.polygon([(x - 9, y), (x, y + 10), (x + 9, y), (x, y - 10)], fill="#FFF4D5")
    return img.resize((size, round(size * 320 / 242)), Image.Resampling.LANCZOS)


def frames(shots):
    for shot in shots:
        back = background(shot.sky, shot.offset)
        subjects = []
        for i, color in enumerate((shot.left, shot.right)):
            if color:
                size = (113 if i == 0 else 94) + shot.offset // 4
                subjects.append((i, balloon(color, size)))
        for n in range(shot.first, shot.end):
            t = (n - shot.first) / (shot.end - shot.first)
            picture = back.copy()
            for i, c in subjects:
                x = round((115 if i == 0 else 380) + shot.offset + 55 * t)
                y = round(
                    (79 if i == 0 else 48) + shot.offset * 0.27 - 26 * t + 4 * math.sin(3 * t + i)
                )
                picture.paste(c, (x, y), c)
            p = ImageDraw.Draw(picture)
            for i in range(5):
                x = round(237 + 17 * i + 88 * t + shot.offset)
                y = round(137 - i * 6 + 0.3 * shot.offset + 6 * math.sin(2 * t + i))
                dy = round(2 + 3 * math.sin(t * 17 + i))
                p.line([(x - 6, y - dy), (x, y), (x + 6, y - dy)], fill="#273448", width=2)
            yield picture


def encode(path, images):
    # One real silent H.264 clip. Frequent intra frames permit exact seeking.
    process = subprocess.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-framerate",
            str(RATE),
            "-s:v",
            "640x360",
            "-i",
            "pipe:0",
            "-an",
            "-c:v",
            "libx264",
            "-crf",
            "16",
            "-preset",
            "ultrafast",
            "-g",
            "12",
            "-threads",
            "1",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        stdin=subprocess.PIPE,
    )
    try:
        for image in images:
            if image.size != SIZE or image.mode != "RGB":
                raise ValueError("Unexpected frame")
            process.stdin.write(image.tobytes())
    finally:
        process.stdin.close()
        if process.wait(timeout=15):
            raise RuntimeError("Could not encode the clip")


def generate(seed, path):
    main, other, shots = scenes(seed)
    encode(path, frames(shots))
    return {"subject": main, "companion": other, "shots": [asdict(x) for x in shots]}


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("destination", type=Path)
    args.add_argument("--seed", type=int, default=611)
    opts = args.parse_args()
    print(json.dumps(generate(opts.seed, opts.destination)))
