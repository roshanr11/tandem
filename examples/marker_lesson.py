"""Load Marker through the SDK, then inspect the actual X11 cue and editor."""

import asyncio
import json
import os
import sys
from collections import Counter
from pathlib import Path

from Xlib import X
from Xlib.ext import shape

from aftertouch.desktop.atspi import Accessibility
from aftertouch.sdk import Client
from aftertouch.types import Role
from lab.environment import Driver, editor, require_isolated
from lab.launch import app_environment

PROFILE = Path(__file__).with_name("marker") / "profile.toml"


def visible_cues(conn):
    return [
        window
        for window in conn.screen().root.query_tree().children
        if window.get_wm_name() == "Tandem cue"
        and window.get_attributes().map_state == X.IsViewable
    ]


def verify_outline(conn, field):
    # Read the shapes of the real window, independently of the planner's
    # answer. A cue must surround the named control without taking clicks.
    (window,) = visible_cues(conn)
    assert not window.shape_get_rectangles(shape.SK.Input).rectangles
    geometry = window.get_geometry()
    bands = window.shape_get_rectangles(shape.SK.Bounding).rectangles

    def outlined(x, y):
        u, v = x - geometry.x, y - geometry.y
        return any(r.x <= u < r.x + r.width and r.y <= v < r.y + r.height for r in bands)

    x, y, w, h = field.rect.xywh
    cx, cy = field.rect.center
    assert outlined(x - 2, cy) and outlined(x + w + 1, cy)
    assert outlined(cx, y - 2) and outlined(cx, y + h + 1)
    assert not outlined(cx, cy)


async def run(seed=48):
    require_isolated()
    if not __debug__ or os.environ.get("AFTERTOUCH_IP_BLOCKED") != "1":
        raise SystemExit("Use ./scripts/check-planner --desktop with assertions enabled.")
    async with editor(seed, staged=True) as trial:
        driver = Driver()
        reader = Accessibility()
        try:
            driver.focus(trial.surface)
            # The server uses -I so it must find the installed runtime and
            # plugin without importing either from the checkout.
            async with await Client.launch(
                "--window",
                trial.surface.window,
                "--config",
                str(PROFILE.resolve()),
                command=(sys.executable, "-I", "-m", "aftertouch", "serve"),
                env=app_environment(),
            ) as client:
                session = await client.connect()
                assert session["phase"] == "teaching" and session["provider"]["name"] == "marker"
                original = reader.read(trial.surface)
                for name in ("Warmth", "Saturation"):
                    (field,) = (c for c in original if c.role == Role.SLIDER and c.name == name)
                    result = await client.command("Show me " + name)
                    assert result["status"] == "shown"
                    verify_outline(driver.d, field)
                    assert driver.d.get_input_focus().focus.id == int(trial.surface.window)
                for words in ("Show me Depth", "Raise exposure by one"):
                    result = await client.command(words)
                    assert result["status"] == "question"
            counts = Counter()
            async for notice in client.events():
                if notice.event == "trace":
                    counts[notice.data["kind"]] += 1
            assert counts["cue"] == 2 and counts["dispatch"] == 0
            assert client.process.returncode == 0 and not visible_cues(driver.d)
            assert reader.read(trial.surface) == original
            audit = [
                json.loads(line) for line in trial.audit.read_text(encoding="utf-8").splitlines()
            ]
            assert audit and all(event["kind"] == "paint" for event in audit)
            print("Cove showed two click-through outlines. Two questions. No editor input.")
        finally:
            reader.close()
            driver.close()


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(run(), 30))
