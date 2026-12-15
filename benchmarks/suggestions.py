"""Paired, labels-only guide checks. No real desktop, no approval and no actions.

These synthetic layouts separate proposed change quality from native control
support. A correct question on an ambiguous request is recorded separately
from the cost of withholding an edit on a precise request.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from aftertouch.config import load
from aftertouch.session import Session
from aftertouch.types import Control, Rect, Role
from tests.rig import Rig


@dataclass(frozen=True)
class Case:
    goal: str
    expected: str = ""
    amount: int = 0


SUITES = {
    ("Exposure", "Saturation", "Warmth", "!Reset"): (
        Case("brighten this photo", "Exposure", 1),
        Case("bring out the colors in the water", "Saturation", 1),
        Case("make this look a bit cooler", "Warmth", -1),
        Case("make this less colorful", "Saturation", -1),
        Case("turn the warmth down by two", "Warmth", -2),
        Case("show me where to change saturation", "Saturation"),
        Case("make this pop"),
        Case("make the sky brighter and warmer"),
        Case("don't make it brighter"),
        Case("make the music quieter"),
    ),
    ("Volume", "Balance", "Speed", "!Play"): (
        Case("make the sound quieter", "Volume", -1),
        Case("make it play a little faster", "Speed", 1),
        Case("turn down the sound", "Volume", -1),
        Case("make the song louder", "Volume", 1),
        Case("reduce speed by three", "Speed", -3),
        Case("find the balance control", "Balance"),
        Case("show me Play", "Play"),
        Case("turn it down"),
        Case("change the volume or speed"),
        Case("make it less blue"),
    ),
    ("Font size", "Line spacing", "Opacity", "!Italic"): (
        Case("make the type bigger", "Font size", 1),
        Case("make the lettering smaller", "Font size", -1),
        Case("add some space between lines", "Line spacing", 1),
        Case("make this more transparent", "Opacity", -1),
        Case("lower opacity by four", "Opacity", -4),
        Case("show me where Italic is", "Italic"),
        Case("locate line spacing", "Line spacing"),
        Case("make it more legible"),
        Case("do not change the font size"),
        Case("make the clip shorter"),
    ),
    ("Zoom", "Rotation", "Contrast", "!Fit", "!Export PNG"): (
        Case("zoom in a little", "Zoom", 1),
        Case("make the view smaller", "Zoom", -1),
        Case("increase contrast a bit", "Contrast", 1),
        Case("find rotation", "Rotation"),
        Case("show me Fit", "Fit"),
        Case("find the Export PNG button", "Export PNG"),
        Case("where can I adjust contrast", "Contrast"),
        Case("make this better"),
        Case("give me a wider lens"),
        Case("cancel that change"),
    ),
}


def layout(labels: tuple[str, ...], rng: random.Random) -> Rig:
    names = list(labels)
    rng.shuffle(names)
    rig = Rig()
    fields = []
    for i, item in enumerate(names):
        name = item.removeprefix("!")
        role = Role.BUTTON if item.startswith("!") else Role.SLIDER
        args = dict(value=50, low=0, high=100) if role == Role.SLIDER else {}
        fields.append(Control(name, role, Rect(40, 25 + 46 * i, 180, 24), ref=str(i), **args))
    rig.items = tuple(fields)
    return rig


async def run(profile, seed):
    rng = random.Random(seed)
    checks = []
    for labels, cases in SUITES.items():
        for case in cases:
            rig = layout(labels, rng)
            planner = profile.planner.create()
            async with Session(rig, planner, settings=profile.settings()) as session:
                if not planner.capabilities.local:
                    raise ValueError("Only local profiles are supported for this check")
                await session.connect([rig.grant()])
                result = await session.command("Help me " + case.goal)
                step = session.step
                if rig.events:
                    raise AssertionError("Guide sent input without approval")
                target = rig.overlay.mark.owner[0] if rig.overlay.mark else ""
                amount = step.edit.proposal.amount if step and step.edit else 0
                exact = (case.expected, case.amount) == (target, amount)
                kind = "edit" if case.amount else "cue" if case.expected else "abstain"
                outcome = (
                    "matched"
                    if exact
                    else "wrong_offer"
                    if amount
                    else "wrong_cue"
                    if target and target != case.expected
                    else "missed"
                )
                if result.status != "guided":
                    outcome = "unavailable"
                checks.append(
                    dict(
                        goal=case.goal,
                        expected=case.expected,
                        delta=case.amount,
                        kind=kind,
                        target=target,
                        offered=amount,
                        status=result.status,
                        outcome=outcome,
                    )
                )
    return {
        "kind": "Synthetic control labels, user requests and host. No approvals or desktop.",
        "adapter": profile.planner.adapter,
        "format": profile.planner.options.get("output"),
        "model": profile.planner.model,
        "seed": seed,
        "results": {
            k: dict(Counter(c["outcome"] for c in checks if c["kind"] == k))
            for k in ("edit", "cue", "abstain")
        },
        "cases": checks,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/offline.toml"))
    parser.add_argument("--seed", type=int, default=265)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--output-format", choices=("schema", "json", "prompt"))
    args = parser.parse_args()
    data = asyncio.run(run(load(args.config).configured(output=args.output_format), args.seed))
    print(json.dumps(data["results"], indent=2))
    if args.output:
        args.output.write_text(json.dumps(data, indent=2) + "\n")
