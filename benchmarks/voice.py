"""Paired real-time ASR trials. Run under scripts/offline scripts/isolated."""

import argparse
import asyncio
import json
import os
import random
from pathlib import Path

from lab.audio import run

from .trials import quantiles, system

VOICES = ("en-us", "en-gb", "en-us+f3", "en-us+m2", "en-gb+f4")


HELD_OUT = (
    "en-gb-scotland",
    "en-gb-x-gbclan",
    "en-gb-x-rp",
    "en-gb-x-gbcwmd",
    "en-us+f1",
    "en-gb+f5",
    "en-us+m5",
    "en-us+m7",
    "en-gb+m3",
    "en-us+f4",
)


async def series(
    model: Path, count: int, output: Path, *, held_out=False, guided=True, continuous=False, gap=0.0
):
    await asyncio.to_thread(output.mkdir, parents=True, exist_ok=True)
    rows = []
    voices = HELD_OUT if held_out else VOICES
    for i in range(len(voices) if held_out else count):
        order = ["onset"] if held_out or continuous else ["onset", "keyword", "mixed"]
        seed = i + (301 if held_out else 47)
        random.Random(seed).shuffle(order)
        voice = voices[i % len(voices)]
        for mode in order:
            print(seed, voice, mode, end=" ", flush=True)
            try:
                async with asyncio.timeout(55):
                    trial = await run(
                        model,
                        mixed=mode == "mixed",
                        hold=mode != "keyword",
                        seed=seed,
                        verbose=False,
                        voice=voice,
                        guided=guided,
                        continuous=continuous,
                        gap=gap,
                    )
            except Exception as error:
                trial = {"passed": False, "failure": type(error).__name__}
            trial.update(seed=seed, mode=mode, voice=voice)
            (output / f"{seed}-{mode}.json").write_text(json.dumps(trial) + "\n")
            for k in ("trace", "document", "commands"):
                trial.pop(k, None)
            if "brake" in trial:
                b = trial["brake"]
                trial["absolute_overshoot"] = (
                    abs(b["settled"] - b["cue"]) if b["settled"] is not None else None
                )
            rows.append(trial)
            print("PASS" if trial["passed"] else trial.get("failure", "mismatch"), flush=True)
    summary = {}
    for mode in order:
        sample = [t for t in rows if t["mode"] == mode]
        summary[mode] = {
            "passed": sum(x["passed"] for x in sample),
            "attempted": len(sample),
            **{
                k: quantiles(x.get(k) for x in sample)
                for k in (
                    "onset_to_hold_ms",
                    "onset_to_detection_ms",
                    "detection_to_block_ms",
                    "absolute_overshoot",
                )
            },
        }
    result = {
        "system": system(),
        "continuous": continuous,
        "gap": gap,
        "ip_filter": os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        "summary": summary,
        "trials": rows,
    }
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--held-out", action="store_true")
    parser.add_argument("--short", action="store_true")
    parser.add_argument(
        "--continuous", action="store_true", help="Continuous input with no forced endpoints"
    )
    parser.add_argument("--gap", type=float, default=0)
    parser.add_argument("--output", type=Path, default=Path("runs/voice"))
    args = parser.parse_args()
    if args.count > 0:
        asyncio.run(
            series(
                args.model,
                args.count,
                args.output,
                held_out=args.held_out,
                guided=not args.short,
                continuous=args.continuous,
                gap=args.gap,
            )
        )
