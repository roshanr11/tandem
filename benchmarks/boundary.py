"""Estimate timing uncertainty near one visible slider step.

One physical GUI traversal supplies several consecutive transitions. Each
transition is scored once. The millisecond sweep reuses the observation series
and must not be reported as independent voice trials.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import time
from dataclasses import asdict
from pathlib import Path

from aftertouch.adapters.rules import Rules
from aftertouch.desktop.x11 import XDesktop
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.timing import MS
from lab.environment import editor, wait_until

from .trials import quantiles, system


def transitions(paints, series):
    """Score relative to the external preview event, never available to the planner."""
    rows = []
    for e in paints:
        at = e["t"]
        n = e["values"]["Saturation"]
        old = [t for t, v in series if v == n - 1 and abs(t - at) < 55 * MS]
        new = [t for t, v in series if v == n and abs(t - at) < 55 * MS]
        a = (max(old) - at) / MS if old else None
        b = (min(new) - at) / MS if new else None
        matched = bool(old and new and a < b)
        rows.append(
            dict(
                step=n,
                prior_ms=a,
                next_ms=b,
                matched=matched,
                midpoint_ms=(a + b) / 2 if matched else None,
            )
        )
    return rows


async def run(seed):
    # Keep the speed and direction independent of the plan's response time.
    rng = random.Random(seed)
    pace, delay = rng.uniform(0.115, 0.169), rng.choice((0, 0, 9, 23))
    async with editor(seed, delay) as trial:
        async with Session(XDesktop([trial.surface]), Rules(), Settings(pace=pace)) as s:
            await s.connect([Grant(trial.surface, True, sliders=True, disposable=True)])
            action = asyncio.create_task(s.command("Raise saturation gradually"))
            await wait_until(
                lambda: action.done() or (s.actions.moving and s.actions.moving.after >= 11), 4
            )
            await asyncio.sleep(0.042)
            series = list(s.actions.moving.rendered) if s.actions.moving else []
            frames = [
                (x.ns, v)
                for x in s.timeline.samples
                for (label, _ref), v in x.values.items()
                if label == "Saturation"
            ]
            await s.stop("there", cue_ns=time.monotonic_ns())
            await action
            events = [json.loads(line) for line in trial.audit.read_text().splitlines()]
            paints = []
            n = 0
            for e in events:
                if e["kind"] == "paint" and e["values"]["Saturation"] > n:
                    n = e["values"]["Saturation"]
                    if 2 <= n <= 11:
                        paints.append(e)
            return {
                "seed": seed,
                "delay_ms": delay,
                "pace_ms": pace * 1000,
                "thumb": transitions(paints, series),
                "frames": transitions(paints, frames),
                "trace": [
                    asdict(e)
                    for e in s.trace.snapshot()
                    if e.kind in ("step", "brake", "scope_lost", "settled", "dispatch")
                ],
            }


def summary(rows):
    result = {}
    for source in ("frames", "thumb"):
        events = [e for r in rows for e in r.get(source, [])]
        valid = [e for e in events if e["matched"]]
        result[source] = {
            "transitions": len(events),
            "matched": len(valid),
            "missed_steps": len(rows) * 10 - len(valid),
            "before_qt": sum(e["next_ms"] < 0 for e in valid),
            "frame_already_changed": sum(e["prior_ms"] > 0 for e in valid),
            "distance_to_transition_ms": quantiles(e["next_ms"] - e["prior_ms"] for e in valid),
            "prior_ms": quantiles(e["prior_ms"] for e in valid),
            "next_ms": quantiles(e["next_ms"] for e in valid),
            "absolute_previous_sample_error_ms": quantiles(abs(e["next_ms"]) for e in valid),
            "absolute_nearest_sample_error_ms": quantiles(abs(e["midpoint_ms"]) for e in valid),
            "midpoint_ms": quantiles(e["midpoint_ms"] for e in valid),
            "split_at_qt": sum(e["prior_ms"] <= 0 < e["next_ms"] for e in valid),
        }
    return result


async def measure(count, start, output):
    output.mkdir(exist_ok=True, parents=True)
    rows = []
    for seed in range(start, start + count):
        try:
            async with asyncio.timeout(14):
                row = await run(seed)
        except Exception as exc:
            row = {"seed": seed, "failure": type(exc).__name__}
        print(seed, len(row.get("thumb", [])), row.get("failure", ""), flush=True)
        (output / f"{seed}.json").write_text(json.dumps(row) + "\n")
        row.pop("trace", None)
        rows.append(row)
    result = dict(
        hardware=system(),
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        summary=summary(rows),
        trials=rows,
    )
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--count", type=int, default=20)
    ap.add_argument("--start", type=int, default=517)
    ap.add_argument("--output", type=Path, default=Path("runs/boundary"))
    asyncio.run(measure(**vars(ap.parse_args())))
