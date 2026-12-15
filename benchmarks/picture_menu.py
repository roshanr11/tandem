"""Can a novice find a command, then do the work without Tandem?

English GIMP 3, a new disposable home and a private X11 clipboard only.
The keyboard participant is fixed, never planned from assistant output.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from aftertouch.desktop.tools import ToolDesktop
from aftertouch.desktop.x11 import windows
from lab.environment import Driver, process, require_isolated, wait_until

PICTURE = Path(__file__).resolve().parents[1] / "macOS/Art/Point-Reyes.png"
RIGHT = "Image → Transform → Rotate 90° clockwise"
LEFT = "Image → Transform → Rotate 90° counter-clockwise"
FLIP = "Image → Transform → Flip Horizontally"
RIGHT_LAYER = RIGHT.replace("Image", "Layer")
FLIP_LAYER = FLIP.replace("Image", "Layer")
ROTATION_REQUEST = "Turn the whole picture to the right"

# The expected sets are scoring keys only. A valid ambiguity needs both
# paths. A single match or a correct path plus an unrelated one both miss.
CASES = (
    ("Rotate right", (RIGHT, RIGHT_LAYER)),
    ("Turn the picture right", (RIGHT,)),
    (ROTATION_REQUEST, (RIGHT,)),
    ("Rotate just this layer right", (RIGHT_LAYER,)),
    ("Rotate clockwise", (RIGHT, RIGHT_LAYER)),
    ("Flip this layer horizontally", (FLIP_LAYER,)),
    ("Mirror image", (FLIP,)),
    ("Shrink this photo", ("Image → Scale Image...",)),
    ("Make my photo black and white", ("Colors → Desaturate → Desaturate...",)),
    ("Select everything", ("Select → All",)),
    ("Reduce brightness", ("Colors → Brightness-Contrast...",)),
    ("Exposure", ("Colors → Exposure...",)),
    ("How do I rotate the entire picture to the left?", (LEFT,)),
    ("Rotate the photo counter-clockwise", (LEFT,)),
    ("Rotate the image clockwise", (RIGHT,)),
    ("Turn just this layer upside down", ("Layer → Transform → Rotate 180°",)),
    ("Flip horizontally", (FLIP, FLIP_LAYER)),
    ("Flip this picture vertically", ("Image → Transform → Flip Vertically",)),
    ("Resize the current layer", ("Layer → Scale Layer...",)),
    ("Resize the image", ("Image → Scale Image...",)),
    ("Rotate right then send it", ()),
    ("Rotate my layer and my photo", ()),
    ("Don't rotate the picture", ()),
    ("Open recent files", ()),
)


# Written after the first 24 were tuned. Report misses separately even
# when declining is preferable to pointing at the wrong scope.
FOLLOW_UP = (
    ("How do I turn my photo clockwise?", (RIGHT,)),
    ("Can I rotate only the active layer counterclockwise?", (LEFT.replace("Image", "Layer"),)),
    ("Make the entire photo face the other way up", ("Image → Transform → Rotate 180°",)),
    ("What do I use to flip only this layer vertically?", ("Layer → Transform → Flip Vertically",)),
    ("I want a mirror image of this picture", (FLIP,)),
    ("Can I make this photo smaller?", ("Image → Scale Image...",)),
    ("Where is the tool to resize just this layer?", ("Layer → Scale Layer...",)),
    ("Which menu lets me remove color from my photo?", ("Colors → Desaturate → Desaturate...",)),
    ("How do I lighten this picture?", ("Colors → Brightness-Contrast...", "Colors → Exposure...")),
    ("Where do I adjust the contrast?", ("Colors → Brightness-Contrast...",)),
    ("Which command selects the whole canvas?", ("Select → All",)),
    ("How can I turn my picture 90 degrees to the left?", (LEFT,)),
    ("What if I want a horizontal flip?", (FLIP, FLIP_LAYER)),
    ("Rotate my picture or maybe just the layer", ()),
    ("Make a copy and mail it", ()),
    ("I don't want a mirror image", ()),
)


async def select(child, driver):
    """Dismiss only the known first-run greeting in this GIMP process."""
    end = time.monotonic() + 45
    dismissed = False
    while child.returncode is None and time.monotonic() < end:
        visible = windows(pid=child.pid)
        document = [
            w for w in visible if w.app == "Gimp" and w.document.startswith("[Reyes] (imported)")
        ]
        welcome = [
            w for w in visible if w.app == "Gimp" and w.document.startswith("Welcome to GIMP 3.")
        ]
        if len(document) == 1:
            if len(visible) == 2 and not dismissed and len(welcome) == 1:
                driver.focus(welcome[0])
                driver.key("Escape")
                dismissed = True
            elif len(visible) == 1:
                driver.focus(document[0])
                await asyncio.sleep(0.35)
                if windows(pid=child.pid) == document:
                    return document[0]
        await asyncio.sleep(0.12)
    raise RuntimeError("Expected one disposable GIMP 3 window with the sample picture")


async def handoff(app, child, target, driver, sample):
    # GIMP 3 English mnemonics for Image, Transform, Rotate 90° clockwise.
    # This happens after the read-only host is closed. Copy Visible uses
    # only the isolated display. Inspect every native pixel without a codec
    # or display-scale comparison. Never save the image or change the source.
    assert windows(pid=child.pid) == [target]
    driver.focus(target)
    for keys in [("Alt_L", "i"), ("t",), ("c",)]:
        driver.key(*keys)
        await asyncio.sleep(0.2)

    def rotated():
        visible = windows(pid=child.pid)
        return (
            len(visible) == 1
            and visible[0].window == target.window
            and "600x960" in visible[0].document
        )

    await wait_until(rotated, limit=4)
    driver.key("Control_L", "Shift_L", "c")
    clipboard = app.clipboard()

    def ready():
        app.processEvents()
        return clipboard.mimeData().hasImage()

    await wait_until(ready, limit=4)
    picture = clipboard.image().convertToFormat(QImage.Format.Format_RGB888)
    assert (picture.width(), picture.height()) == (600, 960)
    rgb = np.frombuffer(picture.bits(), dtype=np.uint8).reshape(picture.height(), -1)
    pixels = rgb[:, : picture.width() * 3].reshape(picture.height(), picture.width(), 3)
    with Image.open(sample) as original:
        reference = np.asarray(original)
        # Compare source[y,x] with the value at (height-1-y,x) in GIMP.
        matches = (reference == pixels[:, ::-1].transpose(1, 0, 2)).all(axis=2)
        assert matches.all()
    driver.key("Control_L", "z")
    await wait_until(lambda: windows(pid=child.pid) == [target], limit=4)
    return {
        "matched": int(matches.sum()),
        "rgb_sha256": hashlib.sha256(pixels.tobytes()).hexdigest(),
    }


async def check(follow_up=False):
    if not __debug__:
        raise RuntimeError("Keep assertions enabled for the desktop checks")
    require_isolated()
    if os.environ.get("AFTERTOUCH_IP_BLOCKED") != "1":
        raise SystemExit("Run through ./scripts/offline ./scripts/isolated")
    version = await asyncio.create_subprocess_exec(
        "gimp", "--version", stdout=asyncio.subprocess.PIPE
    )
    output, _ = await version.communicate()
    program = output.decode().strip().split()[-1]
    if not program.startswith("3.") or not all(c in "0123456789." for c in program):
        raise RuntimeError("Use GIMP 3 in English")
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        sample = Path(tmp) / "Reyes.png"
        shutil.copyfile(PICTURE, sample)
        original = sample.read_bytes()
        async with process(
            "gimp",
            "--new-instance",
            "--no-splash",
            "--console-messages",
            str(sample),
            extra_env={"LC_ALL": "C.UTF-8"},
            wait_for_window=False,
        ) as child:
            driver = Driver()
            try:
                target = await select(child, driver)
                host = ToolDesktop(target)
                cases = []
                try:
                    for query, expected in FOLLOW_UP if follow_up else CASES:
                        start = time.monotonic_ns()
                        choices = [hit.title for hit in host.find_menu(target, query)]
                        cases.append(
                            dict(
                                query=query,
                                expected=expected,
                                found=choices,
                                ms=round((time.monotonic_ns() - start) / 1e6, 2),
                                exact=sorted(expected) == sorted(choices),
                            )
                        )
                        assert (
                            windows(pid=child.pid) == [target] and sample.read_bytes() == original
                        )
                finally:
                    host.close()
                result = None
                if not follow_up and any(
                    r["query"] == ROTATION_REQUEST and r["found"] == [RIGHT] for r in cases
                ):
                    result = await handoff(app, child, target, driver, sample)
                assert sample.read_bytes() == original and windows(pid=child.pid) == [target]
                driver.key("Control_L", "q")
                status = await asyncio.wait_for(child.wait(), 7)
                assert status == 0
            finally:
                driver.close()
    return dict(
        gimp=program, ip_filter=True, queries=cases, rotation=result, original_unchanged=True
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--follow-up", action="store_true")
    options = parser.parse_args()
    summary = asyncio.run(check(options.follow_up))
    with options.output.open("x") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
        f.write("\n")
    exact = sum(row["exact"] for row in summary["queries"])
    total = len(summary["queries"])
    print(f"{exact}/{total} exact menu results", summary["rotation"])
    if not options.follow_up and (exact != total or not summary["rotation"]):
        raise SystemExit(1)
