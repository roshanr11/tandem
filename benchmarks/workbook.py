"""Which tools can a person find from a description, in a real workbook?

No spreadsheet data, model prose or screenshots in the score. The fixture
and the expected labels are English. No tasks authorize any input.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter
from pathlib import Path

from aftertouch.config import load
from aftertouch.desktop.tools import ToolDesktop
from aftertouch.policy import Grant
from aftertouch.session import Session
from lab.environment import Driver, require_isolated
from lab.sheet import accepts_tools, open_sheet

CASES = {
    "development": (
        ("How do I add these up?", "Sum"),
        ("How can I turn this into a graph?", "Chart..."),
        ("How do I show these as percentages?", "Percentage"),
        ("How do I make the amounts look like money?", "Accounting"),
        ("How can I sort the biggest first?", "Sort Descending"),
        ("How do I show fewer decimal places?", "Decrease Precision"),
        ("How do I show more decimal places?", "Increase Precision"),
        ("How do I make a list from small to large?", "Sort Ascending"),
        ("How do I edit the numbers?", ""),
        ("How do I sort this list?", ""),
        ("How do I show two decimal places?", ""),
        ("How can I freeze the first row?", ""),
    ),
    "transfer": (
        ("How do I see what all the baskets come to?", "Sum"),
        ("How do I compare these columns with bars?", "Chart..."),
        ("How can I show half as fifty percent?", "Percentage"),
        ("How can I mark the prices with dollar signs?", "Accounting"),
        ("How do I put the highest amounts at the top?", "Sort Descending"),
        ("How can I bring the cheapest fruit to the top?", "Sort Ascending"),
        ("How can I see one extra digit after the decimal point?", "Increase Precision"),
        ("How do I group the digits so large numbers are easier to read?", "Thousands Separator"),
        ("How can I put the names in the middle of each cell?", "Center"),
        ("How do I draw a box around part of the sheet?", "Rectangle"),
        ("How can I make a little tick box?", "Checkbox"),
        ("How do I draw a round shape?", "Ellipse"),
        ("How do I change this spreadsheet?", ""),
        ("How can I sort the fruit?", ""),
        ("How do I spell check a report?", ""),
        ("How do I put a password on this file?", ""),
        ("How do I rotate a picture?", ""),
        ("How do I remove all the rows?", ""),
    ),
    "mixed": (
        ("How can I stick a link into a cell?", "Hyperlink..."),
        ("How do I put a line under the heading?", "Underline"),
        ("How do I make the text lean to one side?", "Italic"),
        ("How can I get a raised 2 to write a squared number?", "Superscript"),
        ("How do I make a little 2 sit below the line?", "Subscript"),
        ("How can I draw a straight stroke?", "Line"),
        ("How do I find the button for making an oval?", "Ellipse"),
        ("How do I push the writing away from the left edge?", "Increase Indentation"),
        ("How can I mark the right direction with a pointy line?", "Arrow"),
        ("How do I get a look at the page before printing?", "Print Preview"),
        ("How can I improve this table?", ""),
        ("How do I highlight duplicates?", ""),
        ("How do I make a backup in the cloud?", ""),
        ("How do I show all the prices to 3 decimals?", ""),
        ("How do I sort this column by price?", ""),
        ("How do I get an average for each stall?", ""),
        ("How do I hide this tab?", ""),
        ("How can I change the paper size?", ""),
    ),
}


async def run(profiles, group):
    require_isolated()
    scores = []
    async with open_sheet(429) as sheet:
        original = sheet.document.read_bytes()
        driver = Driver()
        try:
            driver.focus(sheet.surface)
        finally:
            driver.close()
        for source in profiles:
            profile = load(source)
            planner = profile.planner.create()
            if not accepts_tools(profile, planner):
                await planner.close()
                raise ValueError("Use a local labels-only profile in this benchmark.")
            rows = []
            host = ToolDesktop(sheet.surface)
            async with Session(host, planner, settings=profile.settings()) as session:
                first = await session.connect([Grant(sheet.surface)])
                assert session.teaching and not session.gate.enabled
                assert first.focused and not first.digest and first.image.size == (1, 1)
                for question, expected in CASES[group]:
                    if expected and not first.find(expected):
                        raise ValueError(
                            f"Expected control unavailable in this version: {expected}"
                        )
                    start = time.monotonic_ns()
                    answer = await session.command(question)
                    elapsed = (time.monotonic_ns() - start) / 1_000_000
                    mark = host.overlay.mark
                    step = session.step
                    cue = mark.owner[0] if mark and mark.owner else ""
                    if not answer.status == "guided":
                        result = "unavailable"
                    elif cue:
                        result = "match" if cue == expected else "wrong_cue"
                    elif step and step.question:
                        result = "miss" if expected else "asked"
                    else:
                        result = "unavailable"
                    assert not step or not step.edit
                    assert sheet.document.read_bytes() == original
                    assert not any(e.kind == "dispatch" for e in session.trace.snapshot())
                    rows.append(
                        dict(
                            question=question,
                            expected=expected,
                            cue=cue,
                            result=result,
                            choices=list(step.explore.titles) if step and step.explore else [],
                            ms=round(elapsed, 1),
                        )
                    )
                    print(source.stem, len(rows), result, cue, round(elapsed), flush=True)
                    await session.command("end guide")
                    await session.command("clear cue")
                scores.append(
                    dict(
                        profile=source.name,
                        controls=len(first.controls),
                        completed_inferences=len(getattr(planner, "history", ())),
                        dispatches=0,
                        counts=dict(Counter(item["result"] for item in rows)),
                        cases=rows,
                    )
                )
    return {"suite": group, "scores": scores}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", type=Path, nargs="+")
    parser.add_argument("--suite", choices=CASES, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with args.output.open("x") as f:
        json.dump(asyncio.run(run(args.profiles, args.suite)), f, indent=2)
        f.write("\n")
