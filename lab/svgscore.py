"""Independent color and geometry checks on the runner's private SVG and screen samples."""

from __future__ import annotations

import colorsys
import json
import math
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

from .seaclock import pigment, print_svg

SVG = "{http://www.w3.org/2000/svg}"
VIEW = "{http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd}namedview"


def contents(xml):
    """Compare the entire graphical subtree. Ignore only Inkscape's editor metadata."""
    root = ET.fromstring(xml)
    page = tuple(root.get(key) for key in ("viewBox", "width", "height"))
    shapes = []
    sun = None
    for obj in root:
        if obj.tag == VIEW or (obj.tag == SVG + "defs" and not len(obj)):
            continue
        props = obj.attrib.copy()
        if props.get("id") == "sun":
            style = dict(p.split(":", 1) for p in props.pop("style").split(";") if p)
            sun = style.pop("fill")
            if style.get("fill-opacity") == "1":
                del style["fill-opacity"]
            if style:
                props["style"] = style
        shapes.append((obj.tag, props, len(obj), (obj.text or "").strip()))
    # Reject transforms or display changes on the root as well.
    extra = {k for k in root.attrib if "}" not in k} - {
        "id",
        "version",
        "width",
        "height",
        "viewBox",
    }
    return sun, (root.tag, page, extra, shapes)


def hls(rgb):
    return colorsys.rgb_to_hls(*(v / 255 for v in bytes.fromhex(rgb[1:])))


def rgb(h, l, s):  # noqa: E741
    return "#" + bytes(math.floor(v * 255 + 0.5) for v in colorsys.hls_to_rgb(h, l, s)).hex()


def edited(color, index, amount):
    channels = list(hls(color))
    channels[index] = (round(channels[index] * 100) + amount) / 100
    return rgb(*channels)


def next_color(previous, *, skip_missing=False):
    """External oracle for a visible unit step and a separately enabled two-point gap.

    The oracle never consumes a step, stride or value reported by the session.
    Reject skipping over a reliably representable change. Use the same declared
    half-code margin as the public color conversion contract.
    """
    hue, lightness, sat = hls(previous)
    level = round(sat * 100) + 1
    code = edited(previous, 2, 1)
    if skip_missing:
        channels = colorsys.hls_to_rgb(hue, lightness, level / 100)
        tie = any(abs((255 * x) % 1 - 0.5) <= 0.0005 for x in channels)
        if tie or abs(hls(code)[2] * 100 - level) >= 0.4999:
            level += 1
            code = edited(previous, 2, 2)
    if level > 100 or round(hls(code)[2] * 100) != level:
        raise ValueError("No predictable saturation step")
    return code, level


def check(xml, seed, amount, observed, *, lightness=1, sweep=None, spoken=None, skip_missing=False):
    original = pigment(seed)
    actual, objects = contents(xml)
    _, initial = contents(print_svg(seed))
    first = edited(original, 2, amount)
    path = [original]
    if sweep is not None:
        for _ in range(amount):
            try:
                code, _ = next_color(path[-1], skip_missing=skip_missing)
            except ValueError:
                break
            path.append(code)
        first = spoken if spoken in path else path[-1]
    second = edited(first, 1, lightness)
    expected = [original, original, first, second, first, first, first]
    before, cue, sat, light, restored, final, reopened = observed
    error = max(
        abs(x - y) for x, y in zip(bytes.fromhex(sat[1:]), bytes.fromhex(restored[1:]), strict=True)
    )
    checks = dict(
        selected=before == original,
        teaching=cue == before,
        changed=sat == first and sat != before,
        trial=light == second and light != sat,
        selective=restored == sat == final,
        persisted=final == actual == reopened,
        rest_of_document=objects == initial,
    )
    if sweep is not None:
        units = round(hls(path[-1])[2] * 100) - round(hls(original)[2] * 100)
        checks["motion"] = 2 <= amount <= units <= 16 and len(path) == amount + 1 and sweep == path
        checks["cue_exact"] = spoken == sat and spoken in path
    return dict(
        checks=checks,
        **({"cue_exact": checks["cue_exact"]} if sweep is not None else {}),
        colors=observed,
        expected=expected,
        saved=actual,
        max_undo_error=error,
        passed=all(checks.values()),
    )


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1]).read_text(), **json.loads(sys.argv[2]))))
