"""Independent shot scorer. Only the evaluator sees source frames and edit boundaries."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def decode(path: Path) -> np.ndarray:
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-threads",
            "1",
            "-i",
            str(path),
            "-filter_threads",
            "1",
            "-vf",
            "scale=160:90:flags=area",
            "-an",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        timeout=18,
    )
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, 90, 160, 3)[:, 11:79, 2:-2]


def crop(view):
    # Ignore the application's timecode and its temporary source-name badge.
    return np.asarray(view.resize((160, 90), Image.Resampling.BOX))[11:79, 2:-2]


def compare(frames, sample):
    # Search the film without using the reported ruler position as a prior.
    # Mean squared distances favor correct alignment of the moving subjects.
    a = crop(sample)
    cost = np.empty(len(frames))
    for start in range(0, len(frames), 32):
        segment = frames[start : start + 32]
        d = segment.astype(np.float32) - a
        cost[start : start + len(segment)] = np.mean(d * d, axis=(1, 2, 3))
    nearest = int(np.argmin(cost))
    return nearest, round(float(np.sqrt(cost[nearest])), 3)


def tip(reader):
    # The observer sees a tight crop of the public time ruler. Disallow a
    # dimmed or duplicate cursor and derive position from the broad base.
    a = np.asarray(reader)
    span = np.flatnonzero(a[0].min(axis=1) > 190)
    if not 12 <= len(span) <= 24 or span[-1] - span[0] != len(span) - 1:
        return None
    base = (int(span[0]) + int(span[-1])) / 2
    low = np.flatnonzero(a[-1].min(axis=1) > 70)
    if not 1 <= len(low) <= 2 or abs(base - low.mean()) > 1 or a[-1].max() < 130:
        return None
    return float(low.mean()) / reader.width


def score(frames, manifest, samples):
    shots = manifest["shots"]
    primary, second = manifest["subject"], manifest["companion"]
    expected = [
        next(i for i, s in enumerate(shots) if sought <= {s["left"], s["right"]})
        for sought in ({primary}, {primary, second})
    ]
    if len(frames) != shots[-1]["end"] or expected[0] >= expected[1]:
        raise ValueError("Source mismatch or missing second shot")
    checks = []
    for wanted, (a, b, left, right) in zip(expected, samples, strict=True):
        index, dist = compare(frames, a)
        later, error = compare(frames, b)
        head = tip(left)
        match = next(i for i, s in enumerate(shots) if s["first"] <= index < s["end"])
        cursor = head is not None and abs(index - head * len(frames)) <= 1.6
        stable = np.array_equal(crop(a), crop(b)) and head == tip(right) and index == later
        checks.append(
            dict(
                wanted=wanted,
                observed=match,
                frame=index,
                rmse=dist,
                settled_frame=later,
                cursor=cursor,
                still=stable,
                exact=bool(match == wanted and cursor and stable and max(dist, error) < 11),
            )
        )
    return dict(frames=len(frames), checks=checks, exact=all(x["exact"] for x in checks))


if __name__ == "__main__":
    location = Path(sys.argv[1])
    data = json.load(sys.stdin)
    observations = []
    for i in range(2):
        images = []
        for key in ("before", "after", "head", "settled"):
            with Image.open(location / f"{i}-{key}.png") as image:
                images.append(image.convert("RGB"))
        observations.append(images)
    print(json.dumps(score(decode(location / sys.argv[2]), data, observations)))
