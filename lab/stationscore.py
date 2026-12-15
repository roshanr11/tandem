"""Independent score for the SVG, visible progress, input provenance and moving hand."""

from __future__ import annotations

import argparse
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image

NS = "{http://www.w3.org/2000/svg}"
BRUSHES = ["Ring", "Scale", "Index", "Broad", "Fine", "Sweep"]


def number(node, key):
    value = float(node.attrib[key])
    if not math.isfinite(value):
        raise ValueError("Nonfinite point")
    return value


def point(node, x, y):
    return number(node, x), number(node, y)


def degrees(origin, end):
    return math.degrees(math.atan2(end[0] - origin[0], origin[1] - end[1])) % 360


def delta(a, b):
    return (a - b + 180) % 360 - 180


def geometry(root, strokes, inputs, zone):
    """Compare the saved shape tree with the SIX actual gestures and event wall times."""
    width = int(root.attrib["width"])
    c = (width // 2, width // 2)
    groups = root.findall(NS + "g")
    tests = dict(
        vector=root.tag == NS + "svg"
        and int(root.attrib["height"]) == width
        and len(groups) == 6
        and len(list(root)) == 7
        and len(root.findall(".//" + NS + "line")) == 75
        and len(root.findall(".//" + NS + "circle")) == 4
        and len(root.findall(".//" + NS + "animateTransform")) == 1
        and not any(
            n.tag
            not in {NS + k for k in ("svg", "g", "rect", "line", "circle", "animateTransform")}
            for n in root.iter()
        ),
        origin=all(tuple(r["origin"]) == c for r in strokes),
    )
    if not tests["vector"] or len(strokes) != 6 or len(inputs) != 6:
        return dict(tests, valid=False), []
    rim = groups[0].find(NS + "circle")
    tests["rim"] = (
        rim is not None
        and point(rim, "cx", "cy") == c
        and abs(number(rim, "r") - width * 0.447) <= 0.6
        and number(rim, "stroke-width") == 9
    )
    for index, n, length, weight in ((1, 60, 13, 3), (2, 12, 30, 13)):
        marks = groups[index].findall(NS + "line")
        ok = len(marks) == n
        for k, line in enumerate(marks):
            a = point(line, "x1", "y1")
            b = point(line, "x2", "y2")
            ok &= (
                abs(delta(degrees(c, b), k * 360 / n)) < 0.015
                and abs(delta(degrees(c, a), k * 360 / n)) < 0.015
                and abs(math.dist(a, b) - length) < 0.005
                and abs(math.dist(c, b) - width * 0.413) < 0.6
                and number(line, "stroke-width") == weight
            )
        tests[f"divisions{n}"] = ok
    errors = []
    for i, period, radius, weight, tolerance in (
        (3, 43200, 0.212, 17, 0.55),
        (4, 3600, 0.337, 9, 0.5),
        (5, 60, 0.298, 4, 2.0),
    ):
        line = groups[i].find(NS + "line")
        if line is None:
            tests[f"hand{i}"] = False
            continue
        b = point(line, "x2", "y2")
        target = (inputs[i]["wall"] + zone * 60) % period * 360 / period
        offset = delta(degrees(c, b), target)
        errors.append(round(offset, 3))
        tests[f"hand{i}"] = (
            abs(offset) <= tolerance
            and (i == 5 or point(line, "x1", "y1") == c)
            and b == tuple(strokes[i]["end"])
            and number(line, "stroke-width") == weight
            and abs(math.dist(c, b) - width * radius) < 1.3
        )
    motion = groups[5].find(NS + "animateTransform")
    tests["motion"] = (
        motion is not None
        and motion.get("type") == "rotate"
        and motion.get("dur") == "60s"
        and motion.get("repeatCount") == "indefinite"
        and motion.get("attributeName") == "transform"
        and motion.get("from") == f"0 {c[0]} {c[1]}"
        and motion.get("to") == f"360 {c[0]} {c[1]}"
    )
    return tests, errors


def sweep(picture):
    rgb = np.asarray(picture, dtype=np.int16)
    ys, xs = np.nonzero(
        (rgb[:, :, 0] - rgb[:, :, 1] > 95) & (rgb[:, :, 1] < 135) & (rgb[:, :, 2] < 96)
    )
    if len(xs) < 700:
        return None
    # Use the outermost ink rather than the planner's or renderer's estimate.
    x, y = picture.width / 2 - 0.5, picture.height / 2 - 0.5
    far = (xs - x) ** 2 + (ys - y) ** 2 > (picture.width * 0.229) ** 2
    if far.sum() < 180:
        return None
    return degrees((x, y), (float(xs[far].mean()), float(ys[far].mean())))


def count_ticks(picture):
    pixels = np.asarray(picture)
    region = pixels[283 : picture.height - 172, :64]
    spots = np.all(region == [153, 232, 197], axis=-1)
    active = spots.sum(axis=1) >= 4
    runs = np.flatnonzero(np.diff(np.r_[0, active, 0])).reshape(-1, 2)
    return sum(1 for x, y in runs if y - x >= 14)


def background(picture):
    rgb = np.asarray(picture, dtype=np.int16)
    return (rgb[:, :, 0] < 105) & (rgb[:, :, 1] < 140) & (rgb[:, :, 2] < 170)


def compare(before, after):
    a = background(before)
    b = background(after)
    # A moving red ray can cover parts of the fixed hands. Require all
    # twelve hour marks and the full rim to persist in the outside band.
    yy, xx = np.ogrid[: before.height, : before.width]
    outer = (xx - before.width / 2) ** 2 + (yy - before.height / 2) ** 2 > (
        before.width * 0.36
    ) ** 2
    return bool(
        (a[outer] != b[outer]).sum() < 18
        and a[outer].sum() > 12000
        and (a != b).sum() < 1200
        and a.sum() > 15000
    )


def audit(root, zone, notes, events, sample, start, epoch_ok):
    def read(name):
        with Image.open(root / (name + ".png")) as im:
            return im.convert("RGB")

    log = [json.loads(line) for line in (root / "events").read_text().splitlines()]
    strokes = [e for e in log if e["event"] == "stroke"]
    begins = [e for e in log if e["event"] == "begin"]
    order = [e["event"] for e in log]
    svg = ET.parse(root / "station.svg").getroot()
    checks, errors = geometry(svg, strokes, begins, zone)
    ticks = [count_ticks(read(f"list-{k}")) for k in range(7)]
    indexes = [e["count"] for e in notes]
    sheet = read("preview")
    checks.update(
        preview=sheet.getcolors(1) == [(sheet.width**2, (255, 247, 223))] and ticks[0] == 0,
        action_log=order == ["tool", "begin", "stroke"] * 6 + ["save", "undo", "open"]
        and [s["tool"] for s in strokes] == BRUSHES,
        checklist=ticks == list(range(7)) and indexes == list(range(1, 7)),
        ordering=epoch_ok
        and len(notes) == len(strokes) == 6
        and all(
            strokes[i]["ns"]
            <= n["observed"]
            <= n["ns"]
            < (begins[i + 1]["ns"] if i < 5 else log[-3]["ns"])
            for i, n in enumerate(notes)
        ),
        input=len(events) == 24
        and [e["kind"] for e in events] == ["down", "up"] * 12
        and all(e["detail"] == 1 for e in events),
    )
    for i, s in enumerate(strokes):
        if not checks["input"]:
            break
        for e, expected in zip(events[i * 4 + 2 : i * 4 + 4], (s["origin"], s["end"]), strict=True):
            checks["input"] &= [e["point"][k] - start[k] for k in (0, 1)] == expected
        checks["input"] &= events[4 * i]["point"] == events[4 * i + 1]["point"]
    prior, removed, first, last = map(read, ("paint", "undo", "open", "later"))
    angles = list(map(sweep, (prior, removed, first, last)))
    checks["reopened"] = (
        angles[0] is not None
        and angles[1] is None
        and angles[2] is not None
        and angles[3] is not None
        and compare(prior, last)
        and compare(removed, first)
    )
    rate = None
    if checks["reopened"]:
        rate = round(delta(angles[3], angles[2]) / ((sample[1] - sample[0]) / 1e9), 3)
    checks["rate"] = rate is not None and 5.1 <= rate <= 6.9
    return dict(
        exact=all(checks.values()),
        checks=checks,
        ticks=ticks,
        errors_deg=errors,
        deg_per_second=rate,
        bytes=(root / "station.svg").stat().st_size,
        commit_to_tick_ms=[
            round((n["ns"] - s["ns"]) / 1e6, 3) for n, s in zip(notes, strokes, strict=False)
        ],
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    params = ap.parse_args()
    print(json.dumps(audit(params.root, **json.load(sys.stdin))))
