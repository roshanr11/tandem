"""Exercise a reported “there” between two readings in the real private editor.

The delay is scripted. The samples, buttons, desktop actions, saved values,
and pixels are real. No access to correction tokens or hidden editor state.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path

from Xlib import X
from Xlib.ext import xtest

from aftertouch.config import Profile

from .environment import Driver, editor, require_isolated, save_reopen, wait_until
from .score import verify
from .studio import Desk, application


async def check(capture: Path | None = None):
    require_isolated()
    app = application()
    desk = Desk(app)
    driver = Driver()
    if capture:
        await asyncio.to_thread(capture.mkdir, mode=0o700, parents=True, exist_ok=False)

    def center(button):
        assert button.isEnabled() and button.isVisible()
        return button.mapToGlobal(button.rect().center())

    def click(button):
        point = center(button)
        driver.click(point.x(), point.y())

    async with editor(48, staged=True) as trial:
        task = asyncio.create_task(desk.practice(trial, Profile()))
        try:
            await wait_until(lambda: desk.pump is not None)
            bar = desk.panel
            await wait_until(bar.delegate.hasFocus)
            click(bar.delegate)
            await wait_until(lambda: desk.attached and bar.active == "teaching")
            click(bar.delegate)
            await wait_until(lambda: bar.active == "ready")
            session = desk.session

            def posts():
                return sum(e.kind == "dispatch" for e in session.trace.snapshot())

            checks = []
            previous = 0
            for side in ("earlier", "later", "keep"):
                bar.dock(side == "later")
                await asyncio.sleep(0.08)
                if side == "keep":
                    point = center(bar.name)
                    driver.move(point.x(), point.y())
                    xtest.fake_input(driver.d, X.ButtonPress, 1)
                    driver.d.sync()
                    await wait_until(lambda: bar.drag is not None)
                    driver.move(point.x() + 32, point.y() - 60)
                    await wait_until(lambda: bar.docked is None)
                    xtest.fake_input(driver.d, X.ButtonRelease, 1)
                    driver.d.sync()
                    await wait_until(lambda: bar.drag is None)
                    assert center(bar.name) != point
                stop = center(bar.stop)
                initial = posts()
                driver.key("F2")
                await wait_until(bar.entry.hasFocus)
                for char in "raise saturation slowly":
                    driver.key("space" if char == " " else char)
                driver.key("Return")
                await wait_until(
                    lambda initial=initial: session.actions.moving and posts() >= initial + 3
                )
                moving = session.actions.moving
                await wait_until(
                    lambda moving=moving, previous=previous: moving.after >= previous + 3
                )
                # Pick the transition, independently of when the screen paint
                # occurred. Let the runtime resolve the two values itself.
                optical = list(moving.rendered)
                pair = next(
                    (
                        (a[0], b[0])
                        for a, b in zip(optical, optical[1:], strict=False)
                        if a[1] == previous + 1 and b[1] == previous + 2
                    ),
                    None,
                )
                if not pair or pair[1] - pair[0] > 68_000_000:
                    raise AssertionError("Missing a close optical pair")
                cue = sum(pair) // 2
                desk.generation += 1
                receipt = session.brake_now("there", cue_ns=cue)
                await desk.settle(receipt, desk.generation)
                try:
                    await wait_until(
                        lambda: bar.sample_box.isVisible() and bar.sample_box.isEnabled()
                    )
                except TimeoutError as exc:
                    settled = next(
                        (
                            event.data
                            for event in reversed(session.trace.snapshot())
                            if event.kind == "settled" and event.epoch == receipt.epoch
                        ),
                        {},
                    )
                    flags = dict(
                        side=side,
                        gap_ms=round((pair[1] - pair[0]) / 1e6, 1),
                        brake_ms=round((receipt.brake_ns - cue) / 1e6, 1),
                        visible=bar.sample_box.isVisible(),
                        enabled=bar.sample_box.isEnabled(),
                        paused=session.gate.paused,
                        superseded=session.gate.epoch != receipt.epoch,
                        settled=settled.get("known"),
                        bracketed=settled.get("bracketed"),
                        sample_ms=settled.get("sample_age_ms"),
                        next_ms=settled.get("next_age_ms"),
                    )
                    raise AssertionError(f"Reading controls unavailable: {flags}") from exc
                await asyncio.sleep(0.1)
                assert center(bar.stop) == stop
                before = posts()
                values = {
                    k: float(b.text().split()[-1])
                    for k, b in bar.sample_buttons.items()
                    if b.isVisible()
                }
                assert values["earlier"] == previous + 1 and values["later"] == previous + 2
                assert values["keep"] == previous + before - initial
                selected = bar.sample_buttons[side]
                if capture and side == "earlier":
                    assert app.primaryScreen().grabWindow(0).save(str(capture / "readings.png"))
                if side == "later":
                    driver.key("F2")
                    await wait_until(bar.entry.hasFocus)
                    driver.key("Alt_L", "r")
                    await wait_until(bar.sample_buttons["earlier"].hasFocus)
                    driver.key("Tab")
                    await wait_until(selected.hasFocus)
                    assert posts() == before
                    driver.key("space")
                else:
                    click(selected)
                await wait_until(lambda: not bar.sample_box.isVisible() and bar.active == "ready")
                await asyncio.sleep(0.1)
                assert center(bar.stop) == stop
                result = await session.obs.fresh(after_ns=time.monotonic_ns())
                assert result.find("Saturation").value == values[side]
                assert posts() - before == int(side != "keep")
                checks.append(dict(chosen=side, options=values, new_posts=posts() - before))
                previous = values[side]

            click(bar.delegate)
            await wait_until(lambda: bar.active == "teaching")
            handed = time.monotonic_ns()
            await save_reopen(trial)
            evidence = verify(
                trial.document,
                trial.audit,
                {"Saturation": previous, "Exposure": 0, "Warmth": 0},
                handed,
                handed,
            )
            assert all(
                evidence["checks"][k]
                for k in (
                    "properties",
                    "image",
                    "saved",
                    "reopened",
                    "no_global_undo",
                    "no_secondary",
                )
            )
            click(bar.leave)
            await asyncio.wait_for(task, 4)
            assert desk.closed and not session.grants
            return {
                "seed": 48,
                "cue": "scripted midpoint between two real optical readings",
                "driver": "X11 keyboard and mouse on a private desktop",
                "choices": checks,
                "stable_stop": ["bottom", "top", "manually placed"],
                "reopened": evidence["settings"],
                "max_channel_error": evidence["max_channel_error"],
                "disconnected": True,
            }
        finally:
            desk.action("leave")
            await task
            driver.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(check(args.capture)), indent=2))
