"""Matched model trials on the ordinary editor task. No remote profiles by default."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import time
from dataclasses import replace
from pathlib import Path

from aftertouch.config import load
from lab.run import run

from .trials import cpu, inspect, quantiles, summarize, system


def describe(profile):
    # Publish configuration without local paths, credentials, or plugin options.
    planner = profile.planner
    safe = ("side", "labels_only", "sliders_only", "threads", "timeout", "port", "delay")
    return {
        "planner": {
            "adapter": planner.adapter,
            "model": planner.model,
            "options": {
                k: v
                for k, v in planner.options.items()
                if k in safe and type(v) in (bool, float, int)
            },
        },
        "session": profile.session,
    }


async def trials(
    paths: list[Path], output: Path, seeds: list[int], consent=None, *, unfamiliar=False
):
    await asyncio.to_thread(output.mkdir, parents=True, exist_ok=True)
    records = []
    profiles = {p.stem: load(p) for p in paths}
    for seed in seeds:
        order = list(profiles)
        rng = random.Random(seed)
        delay, offset = rng.randint(110, 275), rng.randint(30, 184)
        rng.shuffle(order)
        for variant in order:
            profile = profiles[variant]
            provider = profile.planner.create()
            settings = replace(profile.settings(), autocorrect=True)
            if not provider.capabilities.local and (
                settings.local_only or consent != provider.capabilities.destination
            ):
                await provider.close()
                raise SystemExit(
                    "Explicit consent required for " + provider.capabilities.destination
                )
            print(seed, variant, flush=True)
            then, initial = time.monotonic(), cpu()
            try:
                async with asyncio.timeout(5 * settings.lease_seconds + 30):
                    row = await run(
                        seed,
                        planner=provider,
                        settings=settings,
                        stall=False,
                        verbose=True,
                        delay_ms=delay,
                        offset_ms=offset,
                        consent=consent,
                        pointer=profile.mouse(),
                        unfamiliar=unfamiliar,
                    )
            except Exception as err:
                row = {"seed": seed, "passed": False, "failure": type(err).__name__, "trace": []}
            if profile.planner.adapter in ("llama-guide", "ollama-guide"):
                row["routes"] = dict(provider.calls)
            row.update(
                variant=variant,
                delay_ms=delay,
                offset_ms=offset,
                elapsed=time.monotonic() - then,
                cpu_seconds=cpu() - initial,
            )
            inspect(row)
            (output / f"{seed:04d}-{variant}.json").write_text(json.dumps(row) + "\n")
            records.append(row)
            print("exact" if row["exact"] else row.get("failure", "mismatch"), flush=True)
            results = {
                "hardware": system(),
                "seeds": seeds,
                "ip_filter": os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
                "unfamiliar": unfamiliar,
                "profiles": {path.stem: describe(profiles[path.stem]) for path in paths},
                "summary": summarize(records),
                "trials": [{k: v for k, v in r.items() if k != "trace"} for r in records],
            }
            for name, metric in results["summary"].items():
                if unfamiliar:
                    metric["language"] = {}
                    for mode, indirect in (("named", False), ("described", True)):
                        subset = [
                            r
                            for r in records
                            if r["variant"] == name
                            and r.get("variation", {}).get("indirect") is indirect
                        ]
                        metric["language"][mode] = dict(
                            attempts=len(subset),
                            grounded=sum(r.get("grounded", False) for r in subset),
                            exact=sum(r["exact"] for r in subset),
                        )
                for k in (
                    "elapsed_ms",
                    "request_bytes",
                    "input_tokens",
                    "output_tokens",
                    "server_ms",
                ):
                    metric[k] = quantiles(
                        entry[k]
                        for r in records
                        if r["variant"] == name
                        for entry in r.get("inference", [])
                    )
            (output / "summary.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, default=Path("runs/models"))
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--start", type=int, default=101)
    parser.add_argument("--consent")
    parser.add_argument("--unfamiliar", action="store_true")
    options = parser.parse_args()
    asyncio.run(
        trials(
            options.profiles,
            options.output,
            list(range(options.start, options.start + options.count)),
            options.consent,
            unfamiliar=options.unfamiliar,
        )
    )
