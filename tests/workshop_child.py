"""Private keyboard-only rehearsal of preview, drawing, takeover and explicit file save."""

from __future__ import annotations

import asyncio
import contextlib
import json
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from lab.environment import Driver, wait_until
from lab.stationscore import NS
from lab.studio import application
from lab.workshop import practice, workshop


async def check(app, driver, folder, interrupt):
    path = folder / ("early.svg" if interrupt else "later.svg")
    journal = path.with_suffix(".events")
    seed = 117 if interrupt else 323
    async with workshop(app, seed, 345, path, journal, keep=True) as table:

        async def record():
            await table.check.wait()
            await table.enable()
            await table.draw.wait()
            from aftertouch.types import Refused

            try:
                await table.execute()
            except Refused as error:
                if not interrupt:
                    raise
                await table.finish(str(error))
                return
            assert not interrupt
            await table.finish()

        task = asyncio.create_task(record())
        await wait_until(table.panel.action.hasFocus)
        try:
            assert not path.exists() and not table.session and not journal.exists()
            driver.key("space")
            await wait_until(lambda: table.panel.phase == "ready" or task.done(), 8)
            if task.done():
                await task
            session = table.session
            assert session.teaching and not session.gate.enabled and session.muted
            assert not journal.exists() and table.panel.count == 0
            driver.key("space")
            if interrupt:
                await wait_until(lambda: table.panel.count == 2 and session.gate.held, 6)
                driver.key("F2")
            await asyncio.wait_for(task, 8)
            events = [json.loads(line) for line in journal.read_text().splitlines()]
            assert not table.session and not session.gate.enabled and not session.gate.held
            assert not path.exists()
            if interrupt:
                assert table.panel.phase == "held" and table.panel.count == 2
                assert sum(row["event"] == "stroke" for row in events) in (2, 3)
                assert not any(row.get("tool") == "Broad" for row in events)
                assert not any(
                    e.kind == "dispatch" and e.epoch >= session.gate.epoch
                    for e in session.trace.snapshot()
                )
            else:
                assert table.panel.phase == "done" and table.panel.count == 6
                assert sum(row["event"] == "stroke" for row in events) == 6
                driver.key("Control_L", "s")
                await wait_until(lambda: '"save"' in journal.read_text())
                saved = path.read_bytes()
                assert len(ET.fromstring(saved).findall(NS + "g")) == 6
                assert not path.stat().st_mode & 0o077
                # A path swapped out under a running editor must not be followed.
                previous = path.with_suffix(".bak")
                path.replace(previous)
                untouched = path.with_suffix(".other")
                untouched.write_bytes(b"keep")
                path.symlink_to(untouched)
                driver.key("Control_L", "z")
                await wait_until(lambda: '"undo"' in journal.read_text())
                driver.key("Control_L", "s")
                driver.key("F5")
                await asyncio.sleep(0.1)
                assert untouched.read_bytes() == b"keep" and previous.read_bytes() == saved
                recorded = journal.read_text()
                assert '"open"' not in recorded and recorded.count('"save"') == 1
            driver.key("Alt_L", "q")
            await wait_until(table.leave.is_set)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


async def main():
    from aftertouch.types import Refused

    app = application()
    operator = Driver()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "claimed.svg"
            target.write_text("existing")
            try:
                await practice(app, 120, 0, target)
            except Refused:
                pass
            else:
                raise AssertionError("Existing document accepted")
            for stop in (True, False):
                await check(app, operator, root, stop)
            assert target.read_text() == "existing"
            print(
                "Verified preview, F2 interrupt, six strokes, explicit SVG save and replacement refusal",
                flush=True,
            )
    finally:
        operator.close()


if __name__ == "__main__":
    asyncio.run(main())
