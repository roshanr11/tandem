"""Operate the real practice bar from outside Qt and verify the reopened image.

This is an isolated test participant. Only app-visible buttons are pressed.
It has no access to an approval token, the model or a dispatch API.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path

from aftertouch.config import Profile, load

from .environment import (
    Driver,
    editor,
    require_isolated,
    save_reopen,
    verify_lesson_layout,
    wait_until,
)
from .score import verify
from .studio import Desk, application

REQUEST = "make it warmer then bring out the colors"


async def check(
    profile: Profile,
    seed=48,
    capture: Path | None = None,
    pace=0.0,
    *,
    tour=False,
    clarify=False,
    follow=False,
    topics=False,
):
    require_isolated()
    if follow and clarify:
        raise ValueError("The clarification exercise includes control. Run it separately.")
    if clarify and profile.planner.adapter != "rules":
        raise ValueError("This check expects the local command question.")
    app = application()
    desk = Desk(app)
    d = Driver()
    if capture:
        await asyncio.to_thread(capture.mkdir, mode=0o700, parents=True, exist_ok=False)
    calls = []
    times = []
    observations = []
    start = time.monotonic()

    async def picture(name):
        await asyncio.sleep(0.08 + pace)
        verify_lesson_layout(p, trial.surface)
        if capture:
            screen = app.primaryScreen().grabWindow(0)
            if not screen.save(str(capture / f"{name}.png")):
                raise OSError("The practice desktop could not be recorded.")

    async def click(widget):
        verify_lesson_layout(p, trial.surface)
        if not widget.isVisible() or not widget.isEnabled():
            raise ValueError("The required user action is unavailable.")
        pos = widget.mapToGlobal(widget.rect().center())
        if pace:
            # Keep the external test pointer visible between decisions.
            # Use the same private X11 device as for the actual click.
            start = d.d.screen().root.query_pointer()
            for i in range(1, 17):
                t = i / 16
                f = t * t * (3 - 2 * t)
                d.move(
                    round(start.root_x + f * (pos.x() - start.root_x)),
                    round(start.root_y + f * (pos.y() - start.root_y)),
                )
                await asyncio.sleep(1 / 50)
            await asyncio.sleep(0.14)
        d.click(pos.x(), pos.y())
        await asyncio.sleep(0.05)

    async with editor(seed, staged=True) as trial:
        task = asyncio.create_task(desk.practice(trial, profile))
        try:
            await wait_until(lambda: desk.pump or task.done(), 8)
            if task.done():
                await task
            p = desk.panel
            await wait_until(p.delegate.hasFocus)
            if pace:
                await asyncio.sleep(pace)
            await click(p.delegate)
            await wait_until(lambda: desk.attached and p.active == "teaching")
            chosen = []

            async def choose_topic(phase, title, expected):
                stop = p.stop.mapToGlobal(p.stop.rect().center())
                await click(p.guide)
                await wait_until(lambda: p.guide.isChecked() and p.entry.hasFocus())
                for ch in "improve this picture":
                    d.key("space" if ch == " " else ch)
                d.key("Return")
                await wait_until(
                    lambda: p.guide_box.isVisible() and p.active == phase,
                    profile.settings().planner_seconds + 5,
                )
                if not p.question or p.apply.isVisible() or not p.menu_id:
                    await picture(f"missed-topics-{phase}")
                    raise AssertionError("Expected a question, with a choice of topics.")
                await picture(f"topics-{phase}")
                count = desk.session.usage["requests"]
                topic = next(b for b in p.topics if b.isVisible() and b.text().endswith(title))
                if p.stop.mapToGlobal(p.stop.rect().center()) != stop:
                    raise AssertionError("Stop moved when the question appeared")
                started = time.monotonic()
                await click(topic)
                await wait_until(lambda: p.advance.text() == "Finish" and p.active == phase)
                mark = desk.session.desktop.overlay.mark
                if (
                    not mark
                    or mark.owner[0] != expected
                    or expected not in p.advice.accessibleName()
                    or p.apply.isVisible()
                    or count != desk.session.usage["requests"]
                    or p.menu_id
                    or p.stop.mapToGlobal(p.stop.rect().center()) != stop
                    or any(e.kind == "dispatch" for e in desk.session.trace.snapshot())
                ):
                    raise AssertionError(
                        "A topic can only highlight and explain the chosen control."
                    )
                chosen.append(
                    dict(
                        phase=phase,
                        topic=title,
                        control=expected,
                        wait_ms=round(1000 * (time.monotonic() - started), 2),
                    )
                )
                await picture(f"explained-{phase}")
                await click(p.advance)
                await wait_until(lambda: not p.guide_box.isVisible())

            if tour:
                await click(p.tour)
                viewed = set()
                for index in range(3):
                    await wait_until(
                        lambda index=index: (
                            p.guide_box.isVisible()
                            and p.active == "teaching"
                            and p.step_count.text().startswith(f"Control {index + 1} of ")
                        )
                    )
                    await picture(f"tour-{index + 1}")
                    mark = desk.session.desktop.overlay.mark
                    if (
                        not mark
                        or mark.owner[0] in viewed
                        or mark.owner[0] not in p.advice.accessibleName()
                        or p.apply.isVisible()
                        or desk.session.usage["requests"]
                        or any(e.kind == "dispatch" for e in desk.session.trace.snapshot())
                    ):
                        raise AssertionError("A tour must point to distinct controls without input")
                    viewed.add(mark.owner[0])
                    if (p.advance.text() == "Finish") != (index == 2):
                        raise AssertionError("The three-control tour should lead to a clear finish")
                    await click(p.advance)
                await wait_until(lambda: not p.guide_box.isVisible())
                if viewed != {"Warmth", "Saturation", "Exposure"}:
                    raise AssertionError("Expected the three real picture controls")
            if topics:
                await click(p.entry)
                await wait_until(p.entry.hasFocus)
                d.key("Control_L", "a")
                prompt = "the picture looks too dark"
                for ch in prompt:
                    d.key("space" if ch == " " else ch)
                await wait_until(lambda: p.entry.text() == prompt)
                d.key("Return")
                await wait_until(lambda: p.guide_box.isVisible() and p.active == "teaching")
                await picture("hint")
                mark = desk.session.desktop.overlay.mark
                if (
                    not mark
                    or mark.owner[0] != "Exposure"
                    or "raising" not in p.advice.accessibleName()
                    or p.apply.isVisible()
                    or desk.session.usage["requests"]
                    or any(e.kind == "dispatch" for e in desk.session.trace.snapshot())
                ):
                    raise AssertionError("A description should only highlight Exposure")
                await click(p.advance)
                await wait_until(lambda: not p.guide_box.isVisible())
                await choose_topic("teaching", "Color intensity", "Saturation")
            if pace:
                await asyncio.sleep(pace)
            if not follow:
                await click(p.delegate)
                await wait_until(lambda: p.active == "ready")
                if topics:
                    await choose_topic("ready", "Warm or cool", "Warmth")
            if clarify:
                await click(p.guide)
                await wait_until(lambda: p.guide.isChecked() and p.entry.hasFocus())
                for ch in "improve this picture":
                    d.key("space" if ch == " " else ch)
                d.key("Return")
                await wait_until(lambda: p.advance.text() == "Answer" and p.active == "ready")
                await picture("question")
                if p.apply.isVisible() or not p.advance.isVisible():
                    raise AssertionError("A question must offer only an answer.")
                count = desk.session.usage["requests"]
                await click(p.advance)
                await wait_until(p.entry.hasFocus)
                if count != desk.session.usage["requests"]:
                    raise AssertionError("Answer must let the user type first.")
                for ch in "raise exposure by one":
                    d.key("space" if ch == " " else ch)
                d.key("Return")
                await wait_until(lambda: p.apply.isVisible() and p.active == "ready")
                await picture("reply")
                if p.change.text() != "Exposure  0 → 1" or any(
                    e.kind == "dispatch" for e in desk.session.trace.snapshot()
                ):
                    raise AssertionError(
                        "An answer must stay a suggestion even when edits are enabled."
                    )
                await click(p.dismiss)
                await wait_until(lambda: not p.guide_box.isVisible())
            if pace:
                await asyncio.sleep(pace / 2)
            await click(p.guide)
            await wait_until(lambda: p.guide.isChecked() and p.entry.hasFocus())
            for ch in REQUEST:
                d.key("space" if ch == " " else ch)
                if pace:
                    await asyncio.sleep(0.03)
            await wait_until(lambda: p.entry.text() == REQUEST)
            await picture("goal")
            anchor = p.stop.mapToGlobal(p.stop.rect().center())
            requests_before = desk.session.usage["requests"]
            d.key("Return")

            def posts():
                return sum(e.kind == "dispatch" for e in desk.session.trace.snapshot())

            phase = "teaching" if follow else "ready"
            for step, control in enumerate(("Warmth", "Saturation")):
                before = time.monotonic()
                await wait_until(
                    lambda step=step: (
                        (
                            p.guide_box.isVisible()
                            and p.active == phase
                            and p.step_count.text() == f"Step {step + 1} of 2"
                            and p.again.isVisible()
                        )
                        or p.active == "paused"
                    ),
                    profile.settings().planner_seconds + 5,
                )
                times.append(round((time.monotonic() - before) * 1000, 2))
                await picture(f"step-{step + 1}")
                if p.stop.mapToGlobal(p.stop.rect().center()) != anchor:
                    raise AssertionError("Stop moved during review")
                if follow:
                    mark = desk.session.desktop.overlay.mark
                    if not mark or mark.owner[0] != control or posts() or p.apply.isVisible():
                        raise AssertionError("Expected a manual step on the visible control.")
                    d.key("F2")
                    await wait_until(p.entry.hasFocus)
                    for ch in "what does this do":
                        d.key("space" if ch == " " else ch)
                    d.key("Return")
                    await wait_until(
                        lambda control=control: (
                            f"“{control}” is a slider" in p.advice.accessibleName()
                            and p.active == phase
                        )
                    )
                    await picture(f"explanation-{step + 1}")
                    if desk.session.desktop.overlay.mark != mark or posts() or p.apply.isVisible():
                        raise AssertionError("The explanation changed the task or offered input.")
                    if not trial.surface.bounds.encloses(mark.rect):
                        raise AssertionError("The cue is outside the practice editor.")
                    # Both controls start with a centered thumb. Use the mouse
                    # to focus that thumb and press Right once in the editor.
                    d.click(*mark.rect.center)
                    await asyncio.sleep(0.08)
                    tick = time.monotonic()
                    d.key("Right")
                    try:
                        await wait_until(
                            lambda control=control: (
                                f"“{control}” moved from 0 to 1" in p.advice.accessibleName()
                            )
                        )
                    except TimeoutError:
                        await picture(f"missed-{step + 1}")
                        raise
                    observations.append(round((time.monotonic() - tick) * 1000, 1))
                    await picture(f"observed-{step + 1}")
                    if (
                        posts()
                        or p.apply.isVisible()
                        or p.active != phase
                        or p.stop.mapToGlobal(p.stop.rect().center()) != anchor
                        or desk.session.usage["requests"] != requests_before + step + 1
                        or p.step_count.text() != f"Step {step + 1} of 2"
                    ):
                        raise AssertionError("Practice must await the user's decision.")
                    calls.append(control)
                    await click(p.advance)
                    continue
                if posts() != step:
                    raise AssertionError("Input preceded local review")
                if not p.apply.isVisible() or p.change.text() != f"{control}  0 → 1":
                    raise AssertionError(
                        f"Expected a one-step {control} preview. Edit was withheld."
                    )
                await click(p.apply)
                await wait_until(
                    lambda: (
                        p.guide_box.isVisible() and not p.again.isVisible() and p.active == "ready"
                    )
                )
                if posts() != step + 1:
                    raise AssertionError("Expected a single observed dispatch")
                calls.append(control)
                await picture(f"verified-{step + 1}")
                await click(p.advance)
            await wait_until(lambda: not p.guide_box.isVisible())
            if not follow:
                await click(p.delegate)
            await wait_until(lambda: p.active == "teaching")
            handed = time.monotonic_ns()
            await picture("handoff")
            await save_reopen(trial)
            await picture("reopened")
            expected = {"Warmth": 1, "Saturation": 1, "Exposure": 0}
            evidence = verify(trial.document, trial.audit, expected, handed, handed)
            checks = {
                k: evidence["checks"][k]
                for k in (
                    "properties",
                    "image",
                    "saved",
                    "reopened",
                    "no_global_undo",
                    "no_secondary",
                )
            }
            edits = [
                event
                for row in trial.audit.read_text().splitlines()
                if (event := json.loads(row))["kind"] == "change" and event["t"] < handed
            ]
            if follow:
                checks["only_external_edits"] = [e["name"] for e in edits] == calls and posts() == 0
            else:
                checks["only_reviewed_edits"] = [e["name"] for e in edits] == calls and posts() == 2
            checks["painted"] = not evidence["unpainted_changes"]
            requests = desk.session.usage["requests"]
            await click(p.leave)
            await asyncio.wait_for(task, 4)
            checks["disconnected"] = desk.closed and not desk.session.grants
            return {
                "seed": seed,
                "request": REQUEST,
                "input": "private X11 keyboard and mouse",
                "profile": profile.planner.adapter,
                "model": profile.planner.model,
                "requests": requests,
                "tour_controls": sorted(viewed) if tour else [],
                "answered_and_declined": clarify,
                "explored": chosen,
                "approved": [] if follow else calls,
                "followed": calls if follow else [],
                "readback_ms": observations,
                "checks": checks,
                "settings": evidence["settings"],
                "observed_wait_ms": times,
                "elapsed_s": round(time.monotonic() - start, 3),
                "passed": all(checks.values()),
            }
        finally:
            desk.action("leave")
            await task
            d.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/offline.toml"))
    parser.add_argument(
        "--tour", action="store_true", help="Explore the picture before allowing edits"
    )
    parser.add_argument(
        "--clarify", action="store_true", help="Answer a question and decline an edit"
    )
    parser.add_argument(
        "--follow", action="store_true", help="Use the visible sliders in teaching mode"
    )
    parser.add_argument("--topics", action="store_true", help="Explore a control by its effect")
    parser.add_argument("--seed", type=int, default=48)
    parser.add_argument(
        "--capture", type=Path, help="Write the fresh, isolated practice desktop only"
    )
    parser.add_argument(
        "--pace", type=float, default=0, help="Pause after each user decision in seconds"
    )
    opts = parser.parse_args()
    result = asyncio.run(
        check(
            load(opts.config),
            opts.seed,
            opts.capture,
            opts.pace,
            tour=opts.tour,
            clarify=opts.clarify,
            follow=opts.follow,
            topics=opts.topics,
        )
    )
    print(json.dumps(result, indent=2))
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
