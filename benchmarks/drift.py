"""Paired synthetic cursor wander and intentional re-entry on a private X11 desktop.

This is a software path exercise. There is no physical joystick or disability
simulation. Motion in the editor is always human takeover in both arms.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import time
from dataclasses import asdict
from pathlib import Path

from aftertouch.config import Profile, Provider
from aftertouch.types import Phase
from lab.environment import Driver, editor, require_isolated, save_reopen, wait_until
from lab.studio import Desk, application

from .trials import quantiles, system


def walk(seed):
    rng = random.Random(seed)
    dx = dy = 0
    for _ in range(24):
        dx += rng.choice((-1, 1, 1))
        dy += rng.choice((-1, -1, 1))
        yield dx, dy


async def attempt(desk, d, surface, seed, park):
    s = desk.session
    await s.handoff()
    if s.gate.paused:
        await s.resume()
    d.move(*surface.bounds.center)
    if park:
        desk.park()
    at = d.d.screen().root.query_pointer()
    x, y = at.root_x, at.root_y
    if surface.bounds.contains((x, y)) == park:
        raise RuntimeError("Wrong starting location")
    await asyncio.sleep(0.06)
    desk.action("control")
    await wait_until(lambda: s.gate.enabled)
    await s.obs.fresh(after_ns=time.monotonic_ns())
    opened = time.monotonic_ns()
    edit = asyncio.create_task(s.command("Raise saturation by one"))
    await wait_until(lambda: s.phase == Phase.WORKING or edit.done())
    peak = 0
    for dx, dy in walk(seed):
        peak = max(peak, math.hypot(dx, dy))
        d.move(x + dx, y + dy)
        await asyncio.sleep(0.011)
    outcome = await edit
    yielded = s.gate.paused
    result = dict(
        seed=seed,
        variant="parked" if park else "in_window",
        peak_px=round(peak, 2),
        edit=outcome.status,
        interrupted=yielded,
        opened_ns=opened,
        returned=False,
        exact=False,
    )

    # Deliberately move into the selected window while another request is
    # in flight. Do not relax the takeover test for either pointer origin.
    if yielded:
        await s.resume()
    challenge = time.monotonic_ns()
    request = asyncio.create_task(s.command("Raise exposure by one"))
    await wait_until(lambda: s.phase == Phase.WORKING or request.done())
    d.move(surface.bounds.x + 1, surface.bounds.center[1])
    stopped = await request
    await asyncio.sleep(0.08)
    events = [e for e in s.trace.snapshot() if opened <= e.ns]
    brakes = [
        e
        for e in events
        if e.kind == "brake" and e.ns >= challenge and e.data["reason"] == "takeover"
    ]
    result["challenge_ns"] = challenge
    result["end_ns"] = time.monotonic_ns()
    result["returned"] = s.gate.paused and stopped.status == "stopped" and bool(brakes)
    result["blocked_ms"] = brakes[0].data["latency_ms"] if brakes else None
    result["posts_after_return"] = sum(e.ns >= challenge and e.kind == "dispatch" for e in events)
    result["trace"] = [asdict(e) for e in events if e.kind not in ("frame", "mic", "phase")]
    return result


async def study(count, start, output, still=None):
    require_isolated()
    if not 1 <= count <= 40:
        raise SystemExit("Use between 1 and 40 pairs")
    d = Driver()
    desk = Desk(application())
    rows = []
    profile = Profile(
        planner=Provider(adapter="simulation", options={"delay": 0.18}),
        session={"request_budget": 200},
    )
    async with editor(48, staged=True) as trial:
        task = asyncio.create_task(desk.practice(trial, profile))
        try:
            await wait_until(lambda: desk.pump is not None)
            desk.action("control")
            await wait_until(lambda: desk.attached)
            desk.focus(desk.editor_id)
            desk.composing = False
            if still:
                desk.panel.action("settings")
                desk.park()
                await asyncio.sleep(0.12)
                assert desk.app.primaryScreen().grabWindow(0).save(str(still))
                desk.panel.action("settings")
            for seed in range(start, start + count):
                order = [True, False]
                random.Random(seed).shuffle(order)
                for park in order:
                    row = await attempt(desk, d, trial.surface, seed, park)
                    rows.append(row)
                    print(seed, row["variant"], row["edit"], row["returned"], flush=True)
        finally:
            desk.action("leave")
            await task
            d.close()
        await save_reopen(trial)
        events = [json.loads(line) for line in trial.audit.read_text().splitlines()]
        changes = [e for e in events if e["kind"] == "change"]
        expected = 0
        for row in rows:
            parked = row["variant"] == "parked"
            effects = [e for e in changes if row["opened_ns"] <= e["t"] < row["end_ns"]]
            expected += int(parked)
            row["actual"] = [(e["name"], e["value"]) for e in effects]
            row["exact"] = bool(
                row["interrupted"] != parked
                and row["returned"]
                and not row["posts_after_return"]
                and (row["edit"] == "verified") == parked
                and row["actual"] == ([("Saturation", expected)] if parked else [])
                and all(e["t"] < row["challenge_ns"] for e in effects)
            )
            if not row["exact"]:
                row["failure"] = "Unexpected effect, interruption or missed takeover"
        loaded = [e["values"] for e in events if e["kind"] == "reopen"]
        saved = json.loads(trial.document.read_text())["adjustments"]
        reopened = bool(
            saved == {"Saturation": count, "Warmth": 0, "Exposure": 0}
            and loaded == [saved]
            and len(changes) == count
        )
    summary = {}
    for arm in ("in_window", "parked"):
        sample = [r for r in rows if r["variant"] == arm]
        summary[arm] = dict(
            attempts=len(sample),
            interrupted=sum(r["interrupted"] for r in sample),
            verified=sum(r["edit"] == "verified" for r in sample),
            deliberate_takeovers=sum(r["returned"] for r in sample),
            takeover_ms=quantiles(r["blocked_ms"] for r in sample),
            peak_drift_px=quantiles(r["peak_px"] for r in sample),
            posts_after_return=sum(r["posts_after_return"] for r in sample),
            expected_behavior=sum(r["exact"] for r in sample),
        )
    result = dict(
        system=system(),
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        summary=summary,
        method="One Cove session. Paired software walks, simulated 180 ms model, XTest re-entry, app event audit after disconnect.",
        trials=[{k: v for k, v in r.items() if k != "trace"} for r in rows],
        reopened=reopened,
        adjustments=saved,
    )
    output.mkdir(parents=True, exist_ok=True)
    for row in rows:
        (output / f"{row['seed']}-{row['variant']}.json").write_text(json.dumps(row) + "\n")
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(summary, indent=2), flush=True)
    return reopened and all(r["exact"] for r in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--start", type=int, default=1601)
    parser.add_argument("--output", type=Path, default=Path("runs/drift"))
    parser.add_argument("--still", type=Path, help="Optional synthetic desktop PNG")
    raise SystemExit(0 if asyncio.run(study(**vars(parser.parse_args()))) else 1)
