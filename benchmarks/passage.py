"""From directions to delegation and back, using a real window and actual arrow keys."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import tempfile
import time
import traceback
from dataclasses import asdict
from pathlib import Path

from aftertouch.session import Session, Settings
from aftertouch.timing import MS
from aftertouch.types import Route
from examples.pilot import Pilot
from lab.chart_host import GOALS, chart_desktop, expected_move, open_chart, positions
from lab.environment import Driver, require_isolated, wait_until
from lab.reel import photograph
from lab.witness import Witness

from .driver import helper, milestone
from .trials import inspect, quantiles, system

REVERSE = {"left": "right", "right": "left", "up": "down", "down": "up"}


def choose(seen, seed):
    x, y = seen.boat
    options = [
        d
        for d, (i, j) in (
            ("up", (x, y - 1)),
            ("down", (x, y + 1)),
            ("left", (x - 1, y)),
            ("right", (x + 1, y)),
        )
        if 0 <= i < 10 and 0 <= j < 7 and (i, j) not in seen.reefs
    ]
    return options[seed % len(options)]


async def play(s, first, op, witness, seed, trace):
    def now():
        return time.monotonic_ns()

    def moves():
        return sum(e.kind == "navigation" for e in s.trace.snapshot())

    def last_arrow():
        return next(witness.arrow(e) for e in reversed(witness.events) if e.kind == "key")

    opening = choose(positions(first), seed)
    initial = [opening, REVERSE[opening]]
    turn = 5 + seed % 3
    began = now()
    milestone(trace, "literal")
    one = await s.command("Move " + initial[0])
    two = await s.command("Press " + initial[1] + " arrow")
    milestone(trace, "delegate")
    running = asyncio.create_task(s.command(GOALS[seed % len(GOALS)]))
    try:
        await wait_until(lambda: moves() >= 4 or running.done(), limit=5)
        pace = await s.command("Go faster")
        milestone(trace, "pace", seconds=s.actions.pace)
        await wait_until(lambda: moves() >= 2 + turn or running.done(), limit=8)
        # A person observes the boat and requests one step straight back.
        # Use the last actual key and never look at the game journal here.
        reverse = REVERSE[last_arrow()]
        correction_ns = now()
        milestone(trace, "correction", key=reverse)
        literal = await s.command("One step " + reverse)
        partial = await running
    finally:
        if not running.done():
            await s.stop()
            await asyncio.gather(running, return_exceptions=True)
    milestone(trace, "delegate_again")
    finish = await s.command("Please " + GOALS[(seed + 3) % len(GOALS)])
    end = now()
    handoff_ns = now()
    await s.handoff()
    manual = [REVERSE[last_arrow()], last_arrow()]
    milestone(trace, "manual")
    # The human can move away, ask for another route without re-arming
    # and then move back. The refused request must produce no arrow.
    op.key(manual[0].title())
    await asyncio.sleep(0.14)
    refused = await s.command("reach the beacon")
    op.key(manual[1].title())
    await asyncio.sleep(0.22)
    log = [one, two, pace, partial, literal, finish, refused]
    checks = dict(
        accepted=all(out.status == "verified" for out in (one, two, literal, finish)),
        single=one.steps == two.steps == literal.steps == 1,
        steering=partial.status == "stopped" and partial.steps == turn,
        handoff=not s.gate.enabled and s.teaching and refused.status == "held",
        pace=pace.status == "pace" and abs(s.actions.pace - s.settings.pace * 0.75) < 0.001,
    )
    controls = dict(
        initial=initial,
        turn=turn,
        correction_ns=correction_ns,
        handoff_ns=handoff_ns,
        reverse=reverse,
        manual=manual,
    )
    return dict(
        checks=checks,
        elapsed_ms=(end - began) / MS,
        status=[out.status for out in log],
        steps=[out.steps for out in log],
        messages=[out.message for out in log],
    ), controls


async def trial(seed, trace):
    require_isolated()
    milestone(trace, "start")
    with tempfile.TemporaryDirectory(prefix="aftertouch-chart-") as folder:
        root = Path(folder)
        async with open_chart(seed, journal=root / "play.jsonl") as game:
            surface = game.surface
            op = Driver()
            try:
                op.focus(surface)
                settings = Settings(route=Route.PIXEL, pace=0.32, fps=15, lease_seconds=32)
                with Witness() as witness:
                    desktop, scope = await chart_desktop(surface)
                    async with Session(desktop, Pilot(), settings, expectation=expected_move) as s:
                        try:
                            first = await s.connect([scope])
                            outcome, controls = await play(s, first, op, witness, seed, trace)
                            picture = photograph(op, surface.bounds)
                        finally:
                            trace.extend(asdict(ev) for ev in s.trace.snapshot())
                    controls["events"] = []
                    for e in witness.events:
                        row = dict(event=e.kind, direction=witness.arrow(e))
                        controls["events"].append(row)
                        trace.append(dict(ns=e.ns, epoch=0, kind="witness", data=row))
            finally:
                op.close()
        await asyncio.to_thread(picture.save, root / "final.png")
        score = await helper("lab.passagescore", root, stdin=json.dumps(controls).encode())
    trace.sort(key=lambda e: e["ns"])
    milestone(trace, "score", passed=score["exact"])
    posts = [e["data"]["op"] for e in trace if e["kind"] == "dispatch"]
    verified = sum(e["kind"] == "navigation" for e in trace)
    outcome["checks"]["agent"] = posts == ["key"] * score["moves"] and verified == len(posts)
    result = dict(
        seed=seed,
        variant="pixel",
        window=surface.bounds.xywh,
        **outcome,
        score=score,
        trace=trace,
        passed=all(outcome["checks"].values()) and score["exact"],
    )
    inspect(result)
    result["exact"] = result["passed"] and not result["obsolete"]
    return result


async def run(output, count, start):
    require_isolated()
    await asyncio.to_thread(output.mkdir, parents=True, exist_ok=True)
    rows = []
    ages, locks = [], []
    for seed in range(start, start + count):
        trace = []
        try:
            async with asyncio.timeout(55):
                row = await trial(seed, trace)
        except Exception as exc:
            traceback.print_exc()
            milestone(trace, type(exc).__name__)
            row = dict(
                seed=seed,
                variant="pixel",
                exact=False,
                failure=type(exc).__name__,
                trace=sorted(trace, key=lambda e: e["ns"]),
            )
        (output / f"{seed}-pixel.json").write_text(json.dumps(row) + "\n")
        for e in row.pop("trace"):
            if e["kind"] == "dispatch":
                ages.append(e["data"]["age_ms"])
                locks.append(e["data"]["post_ms"])
        print(
            seed, row["exact"], row.get("checks", row.get("failure")), row.get("score"), flush=True
        )
        rows.append(row)

    valid = [r for r in rows if r["exact"]]
    summary = dict(
        system=system(),
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        task="Two literal arrows, delegate, accelerate, reverse one, delegate again, two human moves.",
        attempts=count,
        exact=len(valid),
        missing=sum("failure" in row for row in rows),
        efficient=sum(r["score"]["efficient"] for r in valid),
        faster=sum(
            statistics.median(r["score"]["slow_ms"]) > statistics.median(r["score"]["faster_ms"])
            for r in valid
        ),
        obsolete=sum(r.get("obsolete", 0) for r in rows),
        agent_keys=len(ages),
        frame_age_ms=quantiles(ages),
        host_post_ms=quantiles(locks),
        verified_ms=quantiles(r["elapsed_ms"] for r in valid),
        slower_period_ms=quantiles(t for r in valid for t in r["score"]["slow_ms"]),
        faster_period_ms=quantiles(t for r in valid for t in r["score"]["faster_ms"]),
        correction_ms=quantiles(r["score"]["correction_ms"] for r in valid),
        trials=rows,
    )
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/passage"))
    parser.add_argument("--count", type=int, default=2)
    parser.add_argument("--start", type=int, default=2301)
    asyncio.run(run(**vars(parser.parse_args())))
