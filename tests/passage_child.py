"""Keyboard-only rehearsal of a hint, delegated course, F2 correction and handoff."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from aftertouch.config import Profile
from aftertouch.types import Rect
from lab.chart_host import open_chart, positions
from lab.environment import Driver, wait_until
from lab.reel import photograph
from lab.studio import Desk, application


async def check(*, folder=None):
    app = application()
    desk = Desk(app, passage=True)
    d = Driver()
    with tempfile.TemporaryDirectory() as tmp:
        journal = Path(tmp) / "moves.jsonl"
        async with open_chart(716, staged=True, journal=journal) as game:
            task = asyncio.create_task(desk.practice(game, Profile()))
            try:
                await wait_until(lambda: desk.pump is not None)
                p = desk.panel

                def moves():
                    return [json.loads(line) for line in journal.read_text().splitlines()]

                async def snap(name):
                    if folder:
                        await asyncio.sleep(0.12)
                        screen = photograph(d, Rect(0, 0, 1440, 900))
                        await asyncio.to_thread(screen.save, Path(folder) / f"{name}.png")

                async def submit(text):
                    if not desk.composing:
                        d.key("F2")
                        await wait_until(lambda: desk.composing and p.entry.hasFocus())
                    for ch in text:
                        d.key("space" if ch == " " else ch)
                    await wait_until(lambda: p.entry.text() == text)
                    d.key("Return")
                    await wait_until(lambda: not p.entry.text())

                await wait_until(p.delegate.hasFocus)
                assert not desk.attached
                d.key("space")
                await wait_until(lambda: desk.attached and desk.composing, limit=6)
                s = desk.session
                assert s.teaching and s.muted and not s.gate.enabled
                await submit("show me the next move")
                await wait_until(lambda: "Highlighted" in p.last_note)
                assert len(moves()) == 1
                mark = s.desktop.overlay.mark
                assert mark and mark.rect.w == 20 and "Down to A5" in p.last_note
                assert "next move" in p.entry.placeholderText()
                await snap("chart-hint")
                await submit("move right")
                await wait_until(lambda: "enable steering" in p.last_note)
                assert len(moves()) == 1 and p.delegate.text() == "Allow arrows"
                d.key("F2")
                await wait_until(p.entry.hasFocus)
                d.key("Alt_L", "h")
                await wait_until(lambda: s.gate.enabled)
                await submit("sail to the beacon")
                await wait_until(lambda: len(moves()) == 4)
                d.key("F2")
                await wait_until(lambda: desk.composing and p.entry.hasFocus())
                n = len(moves())
                await asyncio.sleep(0.44)
                assert len(moves()) == n == 4
                opposite = dict(up="down", down="up", left="right", right="left")
                key = opposite[moves()[-1]["key"]]
                await submit("move " + key)
                await wait_until(lambda: "one step" in p.last_note)
                assert len(moves()) == 5 and moves()[-1]["boat"] == moves()[-3]["boat"]
                await submit("reach the gold beacon")
                await wait_until(lambda: "Found and checked" in p.last_note, limit=14)
                assert moves()[-1]["boat"] == moves()[0]["goal"]
                assert positions(await s.obs.fresh()).boat == tuple(moves()[0]["goal"])
                await submit("my turn")
                await wait_until(lambda: s.teaching and not s.gate.enabled)
                await snap("chart-arrival")
                size = len(moves())
                d.key(opposite[moves()[-1]["key"]].title())
                await wait_until(lambda: len(moves()) > size)
                assert len(moves()) == size + 1 and not s.gate.enabled
                await submit("disconnect")
                await asyncio.wait_for(task, timeout=3)
                assert s.muted and s.gate.paused and not s.grants and desk.closed
                print(f"Reached the beacon. {size - 1} moves. One manual return.")
            except Exception:
                if hasattr(desk, "panel"):
                    print(desk.panel.last_note, desk.panel.active, desk.error, file=sys.stderr)
                raise
            finally:
                desk.action("leave")
                await task
                d.close()


if __name__ == "__main__":
    asyncio.run(check(folder=sys.argv[1] if len(sys.argv) == 2 else None))
