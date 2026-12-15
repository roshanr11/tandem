"""Use the ordinary bar with an unmodified video project and only a keyboard."""

import asyncio
import os
import tempfile
from pathlib import Path

from aftertouch.config import Profile
from lab import gradescore, grading
from lab.environment import wait_until
from lab.studio import Desk, application


async def check(root):
    app = application()
    desk = Desk(app, video=True, keep=True)
    folder = grading.new_cut(root / "Dawn-1")
    project, source = folder / "review.kdenlive", folder / "dawn.mp4"
    await asyncio.to_thread(grading.footage, 6311, source)
    async with grading.compact(source, app.font(), project=project) as trial:
        backup = project.read_bytes()
        d = trial.driver
        task = asyncio.create_task(desk.practice(trial, Profile()))
        await wait_until(lambda: desk.pump is not None)
        p = desk.panel

        def shot(which):
            if directory := os.getenv("AFTERTOUCH_TEST_STILLS"):
                screen = app.primaryScreen()
                assert screen.grabWindow(0).save(str(Path(directory) / (which + ".png")))

        async def compose():
            if not desk.composing:
                d.key("F2")
            await wait_until(lambda: desk.composing and p.entry.hasFocus())

        async def write(text):
            await compose()
            await asyncio.sleep(0.13)
            for ch in text:
                d.key("space" if ch == " " else ch)
            await wait_until(lambda: p.entry.text() == text)
            d.key("Return")
            await wait_until(lambda: not p.entry.text())

        try:
            await wait_until(p.delegate.hasFocus)
            assert not desk.session and p.active == "disconnected"
            shot("start")
            d.key("space")
            await wait_until(lambda: desk.attached, 5)
            s = desk.session
            assert s.muted and s.teaching and not s.gate.enabled
            await write("show me saturation")
            await wait_until(lambda: s.desktop.overlay.mark and "Highlighted" in p.last_note)
            shot("cue")
            await write("make the cue larger")
            await wait_until(lambda: s.desktop.overlay.mark and s.desktop.overlay.mark.large)
            await write("increase saturation")
            await wait_until(lambda: "in control" in p.last_note)
            assert not any(e.kind == "dispatch" for e in s.trace.snapshot())
            assert backup == project.read_bytes()
            await compose()
            d.key("Alt_L", "h")
            await wait_until(lambda: s.gate.enabled and not desk.composing)
            await write("turn it up slowly")
            await wait_until(lambda: s.actions.moving and s.actions.moving.after >= 1.15, 4)
            await compose()
            await wait_until(lambda: s.gate.suspended)
            before = sum(e.kind == "dispatch" for e in s.trace.snapshot())
            await asyncio.sleep(0.32)
            await write("there")
            await wait_until(lambda: "held at" in p.last_note)
            assert before == sum(e.kind == "dispatch" for e in s.trace.snapshot())
            assert not s.gate.paused
            frame = await s.obs.fresh()
            amount = frame.find("Saturation").value
            assert amount >= 1.15
            shot("held")
            await write("raise exposure by one")
            await wait_until(lambda: "Exposure 0" in p.last_note)
            await asyncio.sleep(0.48)
            shot("raised")
            await write("undo just that")
            await wait_until(lambda: "Exposure back to" in p.last_note)
            await write("hand it back")
            await wait_until(
                lambda: p.active == "teaching" and not s.gate.enabled and s.desktop.overlay.mark
            )
            assert "Saturation" in p.last_note and "Exposure restored" in p.last_note
            assert project.read_bytes() == backup
            shot("handoff")
            d.key("Control_L", "s")
            await wait_until(lambda: project.read_bytes() != backup)
            await asyncio.sleep(0.36)
            await write("disconnect")
            await asyncio.wait_for(task, 4)
            assert not s.grants and s.gate.paused and desk.closed
        except BaseException:
            print("Practice", p.active, p.last_note, desk.error, flush=True)
            if desk.session:
                print(
                    "Events",
                    [
                        (e.kind, e.data.get("reason"))
                        for e in desk.session.trace.snapshot()
                        if e.kind not in ("frame", "mic")
                    ][-12:],
                    flush=True,
                )
            shot("failed")
            raise
        finally:
            desk.action("leave")
            await task
    checked = await asyncio.to_thread(gradescore.compare, project, source, amount)
    print("Reopened", checked, flush=True)
    assert checked["complete"]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(check(Path(folder)))
