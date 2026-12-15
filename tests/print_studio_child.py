"""Drive the practice strip and native inspector with the private X keyboard."""

import asyncio
import os
import tempfile
from pathlib import Path

from aftertouch.config import Profile
from aftertouch.types import Refused
from lab.environment import wait_until
from lab.printshop import canvas, open_print
from lab.seaclock import pigment
from lab.studio import Desk, application, new_print
from lab.svgscore import contents, edited


async def check(folder):
    seed = 151
    path = folder / "After sunset.svg"
    new_print(path, seed)
    assert path.stat().st_mode & 0o077 == 0
    backup = path.read_bytes()
    for bad in (path, folder / "After sunset.png", folder / "*After sunset.svg"):
        try:
            new_print(bad, seed + 1)
        except Refused:
            pass
        else:
            raise AssertionError("Expected an unused SVG path")
    assert path.read_bytes() == backup
    desk = Desk(application(), inkscape=True, exact_color=True, keep=True)
    async with open_print(path, seed, selecting=True, staged=True) as trial:
        d = trial.driver
        task = asyncio.create_task(desk.practice(trial, Profile()))
        await wait_until(lambda: desk.pump is not None)
        p = desk.panel

        async def compose():
            if not desk.composing:
                d.key("F2")
            await wait_until(lambda: desk.composing and p.entry.hasFocus())

        async def type_it(text):
            await compose()
            for ch in text:
                d.key("space" if ch == " " else ch)
            await wait_until(lambda: p.entry.text() == text)
            d.key("Return")
            await wait_until(lambda: not p.entry.text())

        def shot(which):
            # Optional opt-in artifacts from the private synthetic test only.
            if directory := os.getenv("AFTERTOUCH_TEST_STILLS"):
                screen = desk.app.primaryScreen()
                assert screen.grabWindow(0).save(str(Path(directory) / (which + ".png")))

        try:
            await wait_until(p.delegate.hasFocus)
            assert not desk.session and p.active == "disconnected" and not p.mic.isEnabled()
            shot("start")
            d.key("space")
            await wait_until(lambda: desk.attached)
            s = desk.session
            assert not s.gate.enabled and s.teaching and s.muted
            await type_it("show me saturation")
            await wait_until(lambda: s.desktop.overlay.mark and "Highlighted" in p.last_note)
            assert trial.sample() == pigment(seed)
            shot("cue")
            first = s.desktop.overlay
            identity, origin, budget = first.id, first.mark.rect, s.usage["requests"]

            def painted():
                return bytes(canvas(d)[origin.center[1], origin.x - 3]).hex()

            assert painted() == "91ebd6"
            await type_it("make the cue gold")
            await wait_until(lambda: first.mark and first.mark.tint == "gold")
            await type_it("make the cue larger")
            await wait_until(lambda: first.mark and first.mark.large)
            assert first.id == identity and first.mark.tint == "gold" and first.mark.rect == origin
            assert painted() == "ffd27f"
            snapshot = await s.obs.fresh(after_ns=s.clock.now())
            b = snapshot.surface.bounds
            pixel = snapshot.image.getpixel((origin.x - 3 - b.x, origin.center[1] - b.y))
            assert bytes(pixel).hex() != "ffd27f" and snapshot.focused
            shot("revised")
            await type_it("clear cue")
            await wait_until(lambda: first.mark is None)
            assert not first.id and not s.gate.enabled and s.teaching
            assert painted() == bytes(pixel).hex()
            assert s.usage["requests"] == budget and trial.sample() == pigment(seed)
            assert path.read_bytes() == backup
            assert not any(e.kind == "dispatch" for e in s.trace.snapshot())
            await type_it("show me saturation")
            await wait_until(lambda: first.mark and "Highlighted" in p.last_note)
            assert first.mark.tint == "mint" and not first.mark.large
            await type_it("raise saturation by one")
            await wait_until(lambda: "in control" in p.last_note)
            assert trial.sample() == pigment(seed)
            await compose()
            d.key("Alt_L", "h")
            await wait_until(lambda: s.gate.enabled and not desk.composing)
            await type_it("turn it up slowly")
            await wait_until(lambda: s.actions.moving and s.actions.moving.after >= 66)
            await compose()
            assert s.gate.suspended and s.gate.typing_cue is not None
            count = len([e for e in s.trace.snapshot() if e.kind == "dispatch"])
            await asyncio.sleep(0.35)
            await type_it("there")
            await wait_until(lambda: "held at" in p.last_note)
            assert not s.gate.paused
            assert count == len([e for e in s.trace.snapshot() if e.kind == "dispatch"])
            color = pigment(seed)
            for _ in range(count):
                color = edited(color, 2, 1)
            assert trial.sample() == color
            shot("held")
            await type_it("raise lightness by ten")
            await wait_until(lambda: "Lightness 58" in p.last_note)
            assert trial.sample() == edited(color, 1, 10)
            await type_it("undo just that")
            await wait_until(lambda: "Lightness back to" in p.last_note)
            assert trial.sample() == color
            await type_it("hand it back")
            await wait_until(lambda: p.active == "teaching" and not s.gate.enabled and first.mark)
            assert "Saturation" in p.last_note and "Lightness restored" in p.last_note
            assert path.read_bytes() == backup
            assert first.mark and first.mark.caption == f"Saturation 64 → {64 + count}"
            assert first.mark.rect == origin
            shot("handoff")
            # The participant alone can save. Reopening is a fresh process.
            d.key("Control_L", "s")
            await wait_until(lambda: path.read_bytes() != backup)
            await asyncio.sleep(0.24)
            await type_it("disconnect")
            await asyncio.wait_for(task, 3)
            assert not s.grants and s.gate.paused and desk.closed
            saved, objects = contents(path.read_text())
            assert saved == color and objects == contents(backup)[1]
        except BaseException:
            shot("failed")
            print("Practice", p.active, p.last_note, desk.error, flush=True)
            raise
        finally:
            desk.action("leave")
            await task
    async with open_print(path, seed, selecting=False, staged=True) as reopened:
        assert reopened.sample() == color and reopened.surface.pid != trial.surface.pid
        print("Reopened", color, flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        asyncio.run(check(Path(root)))
