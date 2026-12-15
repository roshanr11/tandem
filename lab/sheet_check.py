"""External participant for a disposable spreadsheet, with an independent save check.

Run through scripts/isolated. Only the test has an input device or a path to
the file. The assistant's host receives only filtered menu and toolbar names.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import gzip
import io
import json
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from aftertouch.config import load
from aftertouch.policy import Grant
from aftertouch.types import Role

from .environment import Driver, app_environment, require_isolated, verify_lesson_layout, wait_until
from .sheet import NAMESPACE, open_sheet
from .studio import Desk, application


def cells(payload: bytes) -> dict[tuple[int, int], str]:
    root = ET.fromstring(gzip.decompress(payload))
    return {
        (int(node.attrib["Row"]), int(node.attrib["Col"])): node.text or ""
        for node in root.iter("{" + NAMESPACE + "}Cell")
    }


def verify(original: bytes, document: Path):
    before = cells(original)
    after = cells(document.read_bytes())
    result = (7, 1)
    assert result not in before
    assert after.pop(result).casefold() == "=sum(b3:b7)"
    assert before == after
    expected = sum(int(before[row, 1]) for row in range(2, 7))
    # Start another process to open and calculate the actual saved workbook.
    export = document.with_suffix(".csv")
    subprocess.run(
        ["ssconvert", str(document), str(export)], env=app_environment(), check=True, timeout=10
    )
    rows = list(csv.reader(io.StringIO(export.read_text())))
    actual = int(rows[7][1])
    assert actual == expected
    return {
        "cell": "B8",
        "formula": "=SUM(B3:B7)",
        "original_cells_unchanged": len(before),
        "expected": expected,
        "reopened": actual,
    }


async def check(seed=429, capture: Path | None = None, *, keyboard=False):
    require_isolated()
    if not shutil.which("ssconvert"):
        raise SystemExit("Install gnumeric with ssconvert for the spreadsheet check.")
    app = application()
    desk = Desk(app, sheet=True)
    driver = Driver()
    if capture:
        await asyncio.to_thread(capture.mkdir, mode=0o700, parents=True, exist_ok=False)

    async def snap(title):
        verify_lesson_layout(p, trial.surface)
        if capture:
            await asyncio.sleep(0.13)
            if not app.primaryScreen().grabWindow(0).save(str(capture / (title + ".png"))):
                raise OSError("Failed to save the isolated practice view.")

    async def click(widget):
        verify_lesson_layout(p, trial.surface)
        assert widget.isVisible() and widget.isEnabled()
        point = widget.mapToGlobal(widget.rect().center())
        driver.click(point.x(), point.y())
        await asyncio.sleep(0.05)

    try:
        async with open_sheet(seed) as trial:
            initial = trial.document.read_bytes()
            task = asyncio.create_task(desk.practice(trial, load(None)))
            try:
                await wait_until(lambda: desk.pump or task.done(), 8)
                if task.done():
                    await task
                p = desk.panel
                await wait_until(p.delegate.hasFocus)
                assert desk.session is None
                assert p.lesson_note.isVisible() and not p.entry.isVisible()
                await snap("start")
                if keyboard:
                    driver.key("Alt_L", "h")
                else:
                    await click(p.delegate)
                await wait_until(lambda: desk.attached and p.active == "teaching" or task.done(), 6)
                if task.done():
                    await task
                session = desk.session
                assert (
                    session.grant == Grant(trial.surface)
                    and session.teaching
                    and not session.gate.enabled
                )
                assert not p.mic.isVisible() and not p.park.isVisible() and not p.guide.isVisible()
                assert p.delegate.text() == "Disconnect"
                assert p.stop.isEnabled() and not p.lesson_note.isVisible()
                assert not p.apply.isVisible()
                await wait_until(p.entry.hasFocus)
                await snap("connected")

                async def ask(question):
                    if keyboard:
                        driver.key("F6")
                    else:
                        await click(p.entry)
                    await wait_until(p.entry.hasFocus)
                    start = time.monotonic()
                    for letter in question:
                        if letter.isupper() or letter == "?":
                            driver.key("Shift_L", "slash" if letter == "?" else letter.lower())
                        else:
                            driver.key("space" if letter == " " else letter)
                    driver.key("Return")
                    await wait_until(lambda: p.active == "teaching" and p.guide_box.isVisible(), 6)
                    return round((time.monotonic() - start) * 1000, 1)

                if keyboard:
                    driver.key("Control_L", "period")
                else:
                    await ask("help me format these numbers")
                    assert p.question and not session.desktop.overlay.mark
                    assert {b.text().split("  ")[-1] for b in p.topics if b.isVisible()} == {
                        "Money",
                        "Percent",
                        "Group digits",
                    }
                    await snap("choose")
                    requests = session.usage["requests"]
                    money = next(b for b in p.topics if "Money" in b.text())
                    await click(money)
                    await wait_until(
                        lambda: session.desktop.overlay.mark and p.active == "teaching", 4
                    )
                    assert session.desktop.overlay.mark.owner[0] == "Accounting"
                    assert requests == session.usage["requests"]
                    await click(p.advance)
                    await wait_until(lambda: not p.guide_box.isVisible())
                    await click(p.stop)
                await wait_until(lambda: p.active == "paused")
                verify_lesson_layout(p, trial.surface)
                assert not session.desktop.overlay.mark
                if keyboard:
                    await wait_until(p.entry.hasFocus)
                    for letter in "resume":
                        driver.key(letter)
                    driver.key("Return")
                else:
                    await click(p.stop)
                await wait_until(lambda: p.active == "teaching")
                assert not session.gate.enabled and not session.desktop.overlay.mark
                elapsed = await ask("How do I add these up?")
                mark = session.desktop.overlay.mark
                latest = session.timeline.latest
                total = latest.find("Sum")
                assert total and mark and total.rect == mark.rect and mark.owner[0] == "Sum"
                assert latest.mode == "labels" and not latest.digest and latest.image.size == (1, 1)
                assert all(
                    c.role in {Role.MENU, Role.BUTTON} and c.content is None
                    for c in latest.controls
                )
                assert not session.step.edit and not p.apply.isVisible()
                assert trial.document.read_bytes() == initial
                assert p.detail.text() == desk.sheet_hint and "Baskets sold" in desk.sheet_hint
                await snap("sum")
                if keyboard:
                    driver.key("F6")
                    driver.key("Alt_L", "h")
                else:
                    await click(p.delegate)
                await wait_until(lambda: p.active == "disconnected" and not desk.attached)
                assert not session.grants and not session.gate.enabled
                assert not session.desktop.overlay.mark
                # The assistant has disconnected. An outside participant
                # follows the instructions with the keyboard or toolbar.
                assert p.lesson_note.isVisible() and "∑" in p.lesson_note.text()
                assert not p.entry.isVisible() and not p.delegate.isVisible()
                await snap("handoff")
                if keyboard:
                    # Type only after handoff. These are the keys for the
                    # literal example shown beside the disposable exercise.
                    assert "=SUM(B3:B7)" in p.lesson_note.text()
                    for char in "=SUM(B3:B7)":
                        if char in "():":
                            driver.key("Shift_L", {"(": "9", ")": "0", ":": "semicolon"}[char])
                        elif char.isupper():
                            driver.key("Shift_L", char.lower())
                        else:
                            driver.key("equal" if char == "=" else char)
                        await asyncio.sleep(0.025)
                    await asyncio.sleep(0.14)
                else:
                    x, y = total.rect.x + total.rect.w // 2, total.rect.y + total.rect.h // 2
                    driver.click(x, y)
                    await asyncio.sleep(0.25)
                    driver.key("Up")
                    for _ in range(4):
                        driver.key("Shift_L", "Up")
                    await asyncio.sleep(0.15)
                await snap("range")
                driver.key("Return")
                await asyncio.sleep(0.16)
                driver.key("Control_L", "s")
                await wait_until(
                    lambda: trial.document.is_file() and trial.document.read_bytes() != initial
                )
                await asyncio.sleep(0.23)
                observed = await asyncio.to_thread(verify, initial, trial.document)
                if capture:
                    # Show the formula and the value in the same unedited view.
                    driver.key("Control_L", "Home")
                    for _ in range(7):
                        driver.key("Down")
                    driver.key("Right")
                    # Gnumeric recalculates its selection summary on idle.
                    await asyncio.sleep(0.75)
                    await snap("finished")
                if keyboard:
                    driver.key("F6")
                    await wait_until(p.leave.hasFocus)
                    assert not session.grants and not desk.attached
                    driver.key("Alt_L", "q")
                else:
                    await click(p.leave)
                await asyncio.wait_for(task, 4)
                inputs = sum(e.kind == "dispatch" for e in session.trace.snapshot())
                assert not inputs
                return {
                    "system": "stock Gnumeric in an isolated X11 desktop",
                    "seed": seed,
                    "scope": "menu headings and toolbar buttons",
                    "actions_by_tandem": inputs,
                    "visible_labels": len(latest.controls),
                    "format": None if keyboard else "Money → Accounting",
                    "topic_extra_requests": None if keyboard else 0,
                    "stop_and_resume": "teaching only",
                    "request": "How do I add these up?",
                    "cue": "Sum",
                    "time_from_first_key_ms": elapsed,
                    "interaction": "keyboard" if keyboard else "pointer and keyboard",
                    "after_disconnect": "external participant typed the example formula and saved"
                    if keyboard
                    else "external participant clicked Sum, selected the cells and saved",
                    **observed,
                }
            finally:
                if not task.done():
                    desk.exit.set()
                    await task
    finally:
        driver.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=429)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--keyboard", action="store_true")
    parser.add_argument("--report", type=Path, help="Write JSON to a new file instead of stdout")
    args = parser.parse_args()
    report = json.dumps(
        asyncio.run(check(args.seed, args.capture, keyboard=args.keyboard)), indent=2
    )
    if args.report:
        with args.report.open("x", encoding="utf-8") as target:
            print(report, file=target)
    else:
        print(report)
