"""Measure real X Record receipt to dispatch cutoff on a private desktop.

The participant is another XTEST client, not a physical switch or a human.
The two-second, cancellation-resistant planner stall is injected locally.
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

from aftertouch.adapters.rules import Fault, Simulator
from aftertouch.desktop.x11 import XDesktop
from aftertouch.session import Session, Settings
from aftertouch.timing import MS, Words
from aftertouch.types import Phase, Route
from lab.boardtasks import LayoutPlanner, permission, prompts
from lab.environment import Driver, wait_until

from .pointer import board
from .trials import quantiles, system


class Stalled(LayoutPlanner):
    def __init__(self, route):
        super().__init__(route)
        self.active = asyncio.Event()

    async def propose(self, request):
        if request.partial:
            self.active.set()
            return await Simulator([Fault(seconds=2, ignore_cancel=True)]).propose(request)
        return await super().propose(request)


def participant(driver, kind, surface):
    ns = time.monotonic_ns()
    if kind == "escape":
        driver.key("Escape")
        driver.key("Escape")
    else:
        driver.move(surface.bounds.x + 72, surface.bounds.y + 303)
    return ns


async def one(seed, mode):
    rng = random.Random(seed * 41)
    route = Route.PIXEL if mode == "drag" else Route.AX
    trigger = "escape" if mode == "drag" or seed % 2 else "motion"
    planner = Stalled(route)
    async with board(seed) as trial:
        desk = XDesktop([trial.surface])
        async with Session(desk, planner, Settings(route=route, pace=0.11)) as s:
            await s.connect([permission(trial.surface)])
            s.mic(True)
            instruction = prompts(seed)[1]["drag"][0] if mode == "drag" else "Raise Size slowly"
            command = asyncio.create_task(s.command(instruction))
            await wait_until(
                lambda: (
                    bool(s.gate.held)
                    if mode == "drag"
                    else (s.actions.moving and s.actions.moving.after >= 1)
                )
            )
            when = time.monotonic_ns()
            await s.hear(Words("pending", 1, "a bit more", when, when, False))
            await asyncio.wait_for(planner.active.wait(), 1)
            delay = rng.randint(4, 111 if mode == "drag" else 210)
            await asyncio.sleep(delay / 1000)
            if command.done() or s.gate.paused or (mode == "drag" and not s.gate.held):
                raise AssertionError("Stopped before injection")
            actor = Driver()
            try:
                start = participant(actor, trigger, trial.surface)
            finally:
                actor.close()
            await wait_until(lambda: s.gate.paused and s.phase == Phase.PAUSED)
            await asyncio.wait_for(command, 1)
            # A second, ordinary command before an explicit resume must have no effect.
            blocked = (await s.command("raise size by one")).status
            await asyncio.sleep(0.095)
            events = s.trace.snapshot()
            first = next(e for e in events if e.kind == "brake" and e.ns >= start)
            ack = next(e for e in events if e.kind == "ack" and e.epoch == first.epoch)
            double = next(
                (e for e in events if e.kind == "brake" and e.data["reason"] == "escape"), None
            )
            cutoff = first.data["blocked_ns"]
            obsolete = sum(e.kind == "dispatch" and e.ns >= cutoff for e in events)
            audit = [json.loads(line) for line in trial.audit.read_text().splitlines()]
            prior = [e for e in audit if e["ns"] <= cutoff and e["kind"] in ("size", "place")]
            effects = [e for e in audit if e["ns"] > cutoff and e["kind"] in ("size", "place")]
            after_ack = [e for e in effects if e["ns"] >= ack.ns]
            file = json.loads(trial.document.read_text())
            cleanups = sum(e.kind == "cleanup" for e in events)
            drops = sum(e["kind"] == "place" for e in audit)
            free = not any(desk.buttons()) and not s.gate.held and not s.gate.cleanup_failed
            needed = 1 if mode == "drag" else 0
            checks = {
                "interrupted": first.data["reason"] in ("takeover", "escape")
                and (trigger != "escape" or bool(double)),
                "paused": blocked == "paused",
                "no_new_input": not obsolete,
                "released": free and cleanups == needed,
                "cleanup_accounted": drops == needed,
                "no_secondary": all(e.get("button", 0) in (0, 1) for e in audit),
            }
            row = {
                "seed": seed,
                "mode": mode,
                "trigger": trigger,
                "injected_delay_ms": delay,
                "checks": checks,
                "passed": all(checks.values()),
                "blocked_ms": first.data["latency_ms"],
                "injection_to_block_ms": (cutoff - start) / MS,
                "receipt_to_ack_ms": (ack.ns - first.data["received_ns"]) / MS,
                "double_escape_ms": double.data["latency_ms"] if double else None,
                "old_posts": obsolete,
                "cleanup": cleanups,
                "drop_commits": drops,
                "effects_after_block": len(effects),
                "effects_after_ack": len(after_ack),
                "last_effect_after_block_ms": (effects[-1]["ns"] - cutoff) / MS
                if effects
                else None,
                "before": prior[-1]["size"] if prior else 0,
                "settled": file["size"],
                "arrived": file["arrived"],
                "late": False,
            }
            if mode == "slider":
                row["additional_steps"] = row["settled"] - row["before"]
    return row, s.trace


async def series(output, count, start=901):
    output.mkdir(exist_ok=True, parents=True)
    records = []
    pending = []
    for seed in range(start, start + count):
        for mode in ("slider", "drag"):
            try:
                async with asyncio.timeout(10):
                    row, trace = await one(seed, mode)
                pending.append((row, trace))
            except Exception as e:
                row = {"seed": seed, "mode": mode, "passed": False, "failure": type(e).__name__}
            records.append(row)
            print(
                seed,
                mode,
                "PASS" if row["passed"] else row.get("failure") or row["checks"],
                flush=True,
            )
    for row, trace in pending:
        try:
            await wait_until(lambda trace=trace: any(e.kind == "late" for e in trace.snapshot()), 3)
            row["late"] = True
        except TimeoutError:
            row["passed"] = False
        events = [asdict(e) for e in trace.snapshot() if e.kind != "frame"]
        (output / f"{row['seed']}-{row['mode']}.json").write_text(
            json.dumps({**row, "trace": events}) + "\n"
        )
    summary = {}
    for mode in ("slider", "drag", "all"):
        rows = [r for r in records if r["mode"] == mode or mode == "all"]
        summary[mode] = {
            "attempts": len(rows),
            "passed": sum(r["passed"] for r in rows),
            "late": sum(bool(r.get("late")) for r in rows),
            **{
                key: quantiles(r.get(key) for r in rows)
                for key in (
                    "blocked_ms",
                    "injection_to_block_ms",
                    "receipt_to_ack_ms",
                    "double_escape_ms",
                    "last_effect_after_block_ms",
                    "additional_steps",
                )
            },
            **{
                key: sum(r.get(key, 0) for r in rows)
                for key in (
                    "old_posts",
                    "cleanup",
                    "effects_after_ack",
                    "effects_after_block",
                    "drop_commits",
                )
            },
        }
    result = {
        "system": system(),
        "ip_filter": os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        "summary": summary,
        "trials": records,
    }
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(summary["all"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/brake"))
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--start", type=int, default=901)
    asyncio.run(series(**vars(parser.parse_args())))
