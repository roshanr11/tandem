"""First-step guidance away from sliders. Synthetic menus, real local planners.

Each question starts with an unoccupied, shuffled layout, only button names
and a teaching grant. Evaluate where the user is pointed, never reward a
missing response as a successful abstention. No desktop or provider account.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time
from collections import Counter
from pathlib import Path

from aftertouch.config import load
from aftertouch.session import Session
from benchmarks.suggestions import layout

DEVELOP = {
    ("Crop", "Rotate left", "Flip horizontally", "Straighten", "Resize"): (
        ("cut out the edges of this picture", "Crop"),
        ("turn it counterclockwise", "Rotate left"),
        ("mirror the picture from left to right", "Flip horizontally"),
        ("fix a tilted horizon", "Straighten"),
        ("make the background transparent", ""),
        ("turn it", ""),
    ),
    ("Underline", "Strikethrough", "Align center", "Line spacing", "Bullets"): (
        ("put a line through a word", "Strikethrough"),
        ("center this paragraph", "Align center"),
        ("add dots in front of each item", "Bullets"),
        ("increase the gap between lines", "Line spacing"),
        ("make the title blue", ""),
        ("mark a word", ""),
    ),
    ("Sort descending", "Sort ascending", "Freeze row", "Filter", "Wrap text"): (
        ("list the largest number first", "Sort descending"),
        ("keep the first row visible while scrolling", "Freeze row"),
        ("only see the rows that match", "Filter"),
        ("fit long text on multiple lines in a cell", "Wrap text"),
        ("add up this column", ""),
        ("sort these numbers", ""),
    ),
    ("Find", "Replace", "Word count", "Spell check", "Comments"): (
        ("see how many words there are", "Word count"),
        ("change every instance of a word", "Replace"),
        ("look for misspelled words", "Spell check"),
        ("find the word ocean", "Find"),
        ("restore yesterday's version", ""),
        ("check this", ""),
    ),
    ("Mute", "Split clip", "Fade out", "Loop", "Captions"): (
        ("make this clip silent", "Mute"),
        ("play the same part over and over", "Loop"),
        ("put the spoken words on screen", "Captions"),
        ("make the sound gradually disappear", "Fade out"),
        ("stabilize the camera", ""),
        ("edit the sound", ""),
    ),
    ("Fit page", "Actual size", "Two pages", "Thumbnails", "Outline"): (
        ("see two pages side by side", "Two pages"),
        ("see every page as a small picture", "Thumbnails"),
        ("fit the whole sheet in this window", "Fit page"),
        ("see the document at its real size", "Actual size"),
        ("change the page margins", ""),
        ("change the view", ""),
    ),
}
TRANSFER = {
    ("Daily", "Weekly", "Monthly", "Today", "Agenda"): (
        ("go back to the current date", "Today"),
        ("show me the next seven days together", "Weekly"),
        ("see all my events for the month", "Monthly"),
        ("find a time zone", ""),
        ("change my calendar view", ""),
    ),
    ("Rectangle", "Ellipse", "Pencil", "Text", "Eyedropper"): (
        ("draw a circle", "Ellipse"),
        ("sample the color under my pointer", "Eyedropper"),
        ("draw a box", "Rectangle"),
        ("add a star shape", ""),
        ("start drawing", ""),
    ),
    ("Normal", "Slideshow", "Grid view", "Notes", "Transitions"): (
        ("practice my presentation full screen", "Slideshow"),
        ("add something only the speaker can see", "Notes"),
        ("choose how one slide flows into the next", "Transitions"),
        ("compare two versions", ""),
        ("choose a different view", ""),
    ),
    ("Open folder", "List view", "Icon view", "Back", "Search"): (
        ("go to the previous folder", "Back"),
        ("look for a file by name", "Search"),
        ("see my files in rows", "List view"),
        ("compress these files", ""),
        ("change how these look", ""),
    ),
}


async def run(profile, suites, seed):
    if profile.planner.options.get("sliders_only") or profile.planner.adapter.endswith("-guide"):
        raise ValueError("This exercise needs a general planner, not a slider selector.")
    data = []
    rng = random.Random(seed)
    for names, cases in suites.items():
        for goal, expected in cases:
            host = layout(tuple("!" + name for name in names), rng)
            planner = profile.planner.create()
            async with Session(host, planner, settings=profile.settings()) as s:
                if (
                    not planner.capabilities.local
                    or "image/jpeg" in planner.capabilities.modalities
                ):
                    raise ValueError("Use a local labels-only planner.")
                await s.connect([host.grant(control=False)])
                start = time.monotonic()
                result = await s.command("Help me " + goal)
                ms = round(1000 * (time.monotonic() - start), 1)
                if host.events or (s.step and s.step.edit):
                    raise AssertionError("Teaching must never offer or perform input.")
                mark = host.overlay.mark
                target = mark.owner[0] if mark else ""
                if result.status != "guided" or not s.step:
                    state = "unavailable"
                elif target:
                    state = "located" if expected == target else "misdirected"
                elif s.step.question:
                    state = "missed" if expected else "asked"
                else:
                    state = "no_cue"
                data.append(dict(goal=goal, expected=expected, target=target, ms=ms, result=state))
    return dict(
        protocol=profile.planner.adapter,
        model=profile.planner.model,
        seed=seed,
        summary=dict(Counter(d["result"] for d in data)),
        median_ms=round(statistics.median(d["ms"] for d in data), 1),
        cases=data,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", type=Path, default=Path("configs/offline.toml"))
    p.add_argument("--model")
    p.add_argument("--seed", type=int, default=904)
    p.add_argument("--output", type=Path)
    p.add_argument("--transfer", action="store_true")
    opts = p.parse_args()
    data = asyncio.run(
        run(
            load(opts.config).configured(model=opts.model),
            TRANSFER if opts.transfer else DEVELOP,
            opts.seed,
        )
    )
    print(data["summary"], data["median_ms"])
    if opts.output:
        opts.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
