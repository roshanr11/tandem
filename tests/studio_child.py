"""Exercise the bar from outside Qt using only keyboard and pointer events."""

from __future__ import annotations

import asyncio

from aftertouch.config import Profile
from lab.environment import Driver, editor, wait_until
from lab.studio import Desk, application


async def check():
    app = application()
    desk = Desk(app)
    d = Driver()
    async with editor(48, staged=True) as trial:
        task = asyncio.create_task(desk.practice(trial, Profile()))
        try:
            await wait_until(lambda: desk.pump is not None)
            p = desk.panel

            def click(widget):
                pos = widget.mapToGlobal(widget.rect().center())
                d.click(pos.x(), pos.y())

            async def type_it(text):
                if not desk.composing or not p.entry.hasFocus():
                    d.key("F2")
                    await wait_until(lambda: desk.composing and p.entry.hasFocus())
                for char in text:
                    d.key("space" if char == " " else char)
                try:
                    await wait_until(lambda: p.entry.text() == text)
                except TimeoutError as err:
                    raise AssertionError(
                        (
                            p.entry.text(),
                            p.last_note,
                            p.active,
                            p.entry.hasFocus(),
                            desk.composing,
                            desk.error,
                        )
                    ) from err
                assert p.submit_button.isEnabled()
                d.key("Return")
                await wait_until(lambda: not p.entry.text())

            await wait_until(p.delegate.hasFocus)
            assert desk.session is None
            d.key("space")
            await wait_until(lambda: desk.attached)
            s = desk.session
            assert not s.gate.enabled and s.muted and s.teaching
            assert p.park.isEnabled()
            d.key("Alt_L", "p")
            await wait_until(lambda: desk.backdrop.rest is not None)
            at = desk.backdrop.rest
            pos = d.d.screen().root.query_pointer()
            assert (pos.root_x, pos.root_y) == (at.x(), at.y())
            assert not trial.surface.bounds.contains((at.x(), at.y()))
            assert "parked" in p.last_note and not s.gate.enabled

            def sent():
                return sum(e.kind == "dispatch" for e in s.trace.snapshot())

            before = s.actions.pace
            await type_it("slower")
            expected = min(0.7, before * 1.35)
            await wait_until(lambda: p.period.text() == f"{expected * 1000:.0f} ms pause")
            assert s.actions.pace == expected
            assert p.pace.value() == round(100 * expected)
            await type_it("raise saturation by one")
            await wait_until(lambda: "in control" in p.last_note)
            assert sent() == 0
            # No delay after F2. Lost or leaked characters change either the
            # command or the editor's independent log, even in teaching mode.
            for _ in range(4):
                old_requests = s.usage["requests"]
                d.key("F2")
                for ch in "show me saturation":
                    d.key("space" if ch == " " else ch)
                d.key("Return")
                await wait_until(
                    lambda old_requests=old_requests: (
                        "Highlighted" in p.last_note
                        and s.usage["requests"] > old_requests
                        and p.active == "teaching"
                    )
                )
                assert '"KeyPress"' not in trial.audit.read_text()
            assert s.desktop.overlay.mark and sent() == 0
            click(p.delegate)
            await wait_until(lambda: s.gate.enabled)
            pos = d.d.screen().root.query_pointer()
            desk.action("park")
            after = d.d.screen().root.query_pointer()
            assert not p.park.isEnabled() and (pos.root_x, pos.root_y) == (
                after.root_x,
                after.root_y,
            )
            assert "My turn" in p.last_note
            await type_it("turn it up slowly")
            await wait_until(lambda: s.actions.moving and s.actions.moving.after >= 2)
            d.key("F2")
            await wait_until(lambda: s.gate.suspended)
            count = sent()
            await asyncio.sleep(0.37)
            assert count == sent()
            await type_it("there")
            await wait_until(lambda: "held at" in p.last_note)
            assert count == sent() and not s.gate.paused
            await type_it("raise exposure by one")
            await wait_until(lambda: "Exposure 0" in p.last_note)
            assert sent() == count + 1

            d.key("F2")
            await wait_until(p.entry.hasFocus)
            desk.on_event("transcript", {"text": "raise exposure by one", "final": True})
            d.key("Return")
            await asyncio.sleep(0.2)
            assert not p.submit_button.isEnabled() and count + 1 == sent()
            d.key("Control_L", "a")
            await type_it("restore exposure")
            await wait_until(lambda: "back to" in p.last_note)
            assert sent() == count + 2
            assert (await s.obs.fresh()).find("Exposure").value == 0

            d.key("F2")
            await wait_until(p.entry.hasFocus)
            d.key("Escape")
            d.key("Escape")
            await wait_until(lambda: p.active == "paused")
            d.key("Control_L", "period")
            await asyncio.sleep(0.1)
            assert s.gate.paused
            click(p.stop)
            await wait_until(lambda: p.active == "ready")

            click(p.options)
            await wait_until(p.settings.isVisible)
            click(p.large)
            await wait_until(p.large.isChecked)
            click(p.strong)
            await wait_until(p.strong.isChecked)
            click(p.still)
            await wait_until(lambda: p.mic.quiet)
            click(p.options)
            await wait_until(lambda: not p.settings.isVisible())
            d.move(*trial.surface.bounds.center)
            await wait_until(lambda: s.gate.paused and p.active == "paused")
            await type_it("resume")
            await wait_until(lambda: p.active == "ready")
            d.key("F2")
            await wait_until(p.entry.hasFocus)
            d.key("Alt_L", "h")
            await wait_until(lambda: s.teaching)
            assert not s.gate.enabled
            # The summary follows the first fresh frame after release.
            await wait_until(lambda: "restored" in p.last_note)
            await type_it("disconnect")
            await asyncio.wait_for(task, timeout=3)
            assert s.muted and s.gate.paused and not s.grants and desk.closed
        finally:
            desk.action("leave")
            await task
            d.close()


if __name__ == "__main__":
    asyncio.run(check())
