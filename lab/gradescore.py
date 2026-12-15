"""Independent verifier for single-shot 640×360, 25 fps synthetic video projects.

Only the test participant opens the file. Compare every frame rendered by
MLT with a separate render of the original using the intended effects.
The agent never sees evaluator coordinates, files or input events.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import tempfile
import time
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
from Xlib import XK

from aftertouch.types import Rect

from .environment import Driver, app_environment
from .reel import photograph

COUNT = 300


def properties(xml):
    return {p.get("name"): p.text for p in xml.findall("property")}


def parse(project: Path, source: Path):
    """Read only the synthetic output from the disposable profile."""
    xml = ElementTree.parse(project).getroot()
    (node,) = [node for node in xml.iter("entry") if node.findall("filter")]
    chain = xml.find(f"./chain[@id='{node.get('producer')}']")
    if (
        chain is None
        or (project.parent / properties(chain)["resource"]).resolve() != source.resolve()
    ):
        raise ValueError("The filtered track has another source")
    if (node.get("in"), node.get("out")) != ("00:00:00.000", "00:00:11.960"):
        raise ValueError("The clip was trimmed or shifted")
    eq, exp = [properties(f) for f in node.findall("filter")]
    if (eq.get("mlt_service"), exp.get("mlt_service")) != (
        "avfilter.eq",
        "avfilter.exposure",
    ) or any(effect.get("disable", "0") != "0" for effect in (eq, exp)):
        raise ValueError("Expected the enabled equalizer and exposure")
    for name, expected in (
        ("av.brightness", 0),
        ("av.gamma", 1),
        ("av.gamma_r", 1),
        ("av.gamma_g", 1),
        ("av.gamma_b", 1),
        ("av.gamma_weight", 1),
    ):
        if float(eq[name]) != expected:
            raise ValueError("An unrelated color changed")
    if exp["av.black"] != "00:00:00.000=0" or not exp["av.exposure"].startswith("00:00:00.000="):
        raise ValueError("Unexpected keyframes")
    return {
        "contrast": float(eq["av.contrast"]),
        "saturation": float(eq["av.saturation"]),
        "exposure": float(exp["av.exposure"].split("=", 1)[1]),
    }


def render(destination, *args):
    subprocess.run(
        [
            "melt",
            "-silent",
            *map(str, args),
            "-consumer",
            f"avformat:{destination}",
            "f=framehash",
            "vcodec=rawvideo",
            "pix_fmt=rgb24",
            "an=1",
            "real_time=-1",
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=app_environment(),
        timeout=24,
    )
    output = destination.read_text()
    if (
        "#hash: SHA256" not in output
        or "#tb 0: 1/25" not in output
        or "#dimensions 0: 640x360" not in output
    ):
        raise ValueError("Unexpected render format")
    samples = []
    for line in output.splitlines():
        if not line or line.startswith("#"):
            continue
        data = [s.strip() for s in line.split(",")]
        if list(map(int, data[:-1])) != [
            0,
            len(samples),
            len(samples),
            1,
            640 * 360 * 3,
        ] or not re.fullmatch("[0-9a-f]{64}", data[-1]):
            raise ValueError("Missing or repeated frames in the render")
        samples.append(data[-1])
    if len(samples) != COUNT or len(set(samples)) < 80:
        raise ValueError("Incomplete or frozen output")
    return samples


def compare(project: Path, source: Path, saturation: float, contrast: float = 1):
    values = parse(project, source)
    expected = dict(saturation=saturation, exposure=0.0, contrast=contrast)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        real = render(root / "saved", "xml:" + str(project))
        reference = render(
            root / "intended",
            source,
            "-filter",
            "avfilter.eq",
            f"av.saturation={saturation:g}",
            f"av.contrast={contrast:g}",
            "-filter",
            "avfilter.exposure",
            "av.exposure=0",
        )
        return dict(
            values=values,
            expected=expected,
            matches=sum(a == b for a, b in zip(real, reference, strict=True)),
            saved=hashlib.sha256("".join(real).encode()).hexdigest(),
            intended=hashlib.sha256("".join(reference).encode()).hexdigest(),
            complete=real == reference and values == expected,
        )


def preview(driver, surface):
    """Monitor interior. Exclude timecode, transport, focus and in/out badges."""
    r = surface.bounds
    if r.w == 1410:
        view = photograph(driver, Rect(r.x + 954, r.y + 127, 410, 232))
    elif r.w == 2048:
        view = photograph(driver, Rect(r.x + 1264, r.y + 90, 656, 350))
    else:
        raise ValueError("Unknown monitor layout")
    return np.asarray(view, dtype=np.int16)


def delta(a, b):
    return round(float(np.abs(a - b).mean()), 4)


def inspect_preview(before, colored, raised, restored, opened):
    return dict(
        saturation_effect=delta(before, colored),
        exposure_effect=delta(colored, raised),
        brightness=float(raised.mean() - colored.mean()),
        restore_error=delta(colored, restored),
        reopen_error=delta(restored, opened),
    )


# Keep the independent witness on the one calibrated row. Dock edges can
# shift slightly after a fresh launch, even in an identically sized window.
_MARGIN = 24


def _fill_value(line, nominal):
    """Score the lengths of both painted runs, independent of the field reader."""
    if line.shape != (nominal + 2 * _MARGIN, 3):
        return None
    blue = np.flatnonzero(np.all(line == (53, 132, 174), axis=1))
    gray = np.flatnonzero(np.all(line == (62, 65, 68), axis=1))
    if not len(blue) or not len(gray):
        return None
    left, right = int(blue[0]), int(gray[-1]) + 1
    width = right - left
    if (
        left == 0
        or right == len(line)
        or abs(left - _MARGIN) > 16
        or abs(right - nominal - _MARGIN) > 16
        or abs(width - nominal) > 16
        or len(blue) != blue[-1] + 1 - left
        or len(gray) != right - gray[0]
        or gray[0] - blue[-1] - 1 != 19
    ):
        return None
    # Breeze at 96 dpi has 14 pixels of dead travel and a 1–2 pixel
    # anti-aliased edge. Reject readings between the 100 possible notches.
    travel = width - 14
    fill = len(blue) + 1.5
    steps = round(fill * 100 / travel)
    if not 1 <= steps < 99 or abs(fill - steps * travel / 100) > 1.25:
        return None
    return steps / 20


def dial(driver, surface):
    """Sample one row of the private display without consulting task telemetry."""
    r = surface.bounds
    left, width = {1410: (251, 611), 2048: (448, 681)}[r.w]
    strip = photograph(driver, Rect(r.x + left - _MARGIN, r.y + 176, width + 2 * _MARGIN, 1))
    return _fill_value(np.asarray(strip)[0], width)


def sample(surface, done, history):
    driver = Driver()
    try:
        while not done.is_set():
            start = time.monotonic_ns()
            value = dial(driver, surface)
            history.append((start, time.monotonic_ns(), value))
            done.wait(0.003)
    finally:
        driver.close()


def bracket(history, when):
    before = [s for s in history if s[1] <= when]
    after = [s for s in history if s[0] >= when]
    a = before[-1] if before else None
    b = after[0] if after else None
    return dict(
        before=a[2] if a else None,
        after=b[2] if b else None,
        age_ms=(when - a[1]) / 1e6 if a else None,
        next_ms=(b[0] - when) / 1e6 if b else None,
        certain=bool(a and b and a[2] is not None and a[2] == b[2] and b[1] - a[0] <= 50e6),
    )


def verify_events(driver, surface, events, handoff):
    """Accept individual wheel notches and exactly the two digit sequences."""
    sequence = []
    before_handoff = True
    paired = True
    active = set()
    r = surface.bounds
    right = {1410: 912, 2048: 1179}[r.w]
    mapping = {
        driver.d.keysym_to_keycode(XK.string_to_keysym(s)): s
        for s in ("Control_L", "a", "1", "0", "Return")
    }
    for e in events:
        if e.ns >= handoff:
            before_handoff = False
        token = (e.kind in ("key", "release"), e.detail)
        if e.kind in ("release", "up"):
            if token not in active:
                paired = False
            active.discard(token)
        else:
            if token in active:
                paired = False
            active.add(token)
            if e.kind == "key":
                sequence.append(mapping.get(e.detail, "unexpected"))
            elif e.kind == "down":
                x, y = e.point[0] - r.x, e.point[1] - r.y
                if right - 46 <= x <= right and 161 <= y <= 191 and e.detail in (4, 5):
                    sequence.append("+" if e.detail == 4 else "-")
                elif right - 56 <= x <= right and 459 <= y <= 489 and e.detail == 1:
                    sequence.append("field")
                else:
                    sequence.append("unexpected")
    roll = sequence.count("+")
    corrections = sequence.count("-")
    prefix = ["field", "Control_L", "a"]
    expected = (
        ["+"] * roll + ["-"] * corrections + prefix + ["1", "Return"] + prefix + ["0", "Return"]
    )
    return dict(
        wheels=roll,
        corrections=corrections,
        events=len(events),
        exact=(
            roll >= 2
            and corrections <= 1
            and sequence == expected
            and paired
            and not active
            and before_handoff
        ),
        value=(20 + roll - corrections) / 20,
    )
