"""Matched Wayfinder trials. With --dexter, keep rejected packets for offline analysis."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from aftertouch.adapters.dexter import configured
from aftertouch.desktop.x11 import XDesktop
from aftertouch.session import Session, Settings
from aftertouch.timing import MS
from aftertouch.types import Route
from lab.boardtasks import LayoutPlanner, expectation, locations, permission, prompts
from lab.environment import Driver, Trial, app_environment, process

from .trials import cpu, inspect, quantiles, system


@asynccontextmanager
async def board(seed, *, vanish=False, noop=False, shift=False):
    with tempfile.TemporaryDirectory(prefix="wayfinder-") as folder:
        base = Path(folder)
        doc, audit = base / "route.json", base / "events.jsonl"
        # The previous trial can leave the pointer on a hover trigger. Park
        # it away from the app before mapping, not just after launch.
        before = Driver()
        try:
            before.move(9, 7)
        finally:
            before.close()
        async with process(
            sys.executable,
            "-m",
            "lab.board",
            str(doc),
            str(audit),
            "--seed",
            str(seed),
            *(["--vanish"] if vanish else []),
            *(["--noop"] if noop else []),
            *(["--shift"] if shift else []),
        ) as surface:
            d = Driver()
            rng = random.Random(892 + seed)
            try:
                d.focus(surface)
                d.move(
                    surface.bounds.x + rng.randint(370, 590),
                    surface.bounds.y + rng.randint(280, 450),
                )
            finally:
                d.close()
            yield Trial(doc, audit, surface, seed)


class TrialModel:
    """Reuse weights, never the last gesture's history. Only for synthetic tests."""

    measure = True

    def __init__(self, worker):
        self.worker = worker
        self.cursor_hint = worker.cursor_hint
        self.capabilities = worker.capabilities
        self.records = []

    async def warm(self, size):
        await self.worker.warm(size)

    async def predict(self, token, goal, samples):
        result = await self.worker.predict(token, goal, samples)
        self.records.append(
            {
                "frame": samples[-1].seq,
                "source": samples[-1].state,
                **result.model_dump(exclude={"session_id"}),
            }
        )
        return result

    async def reset(self, token, state):
        await self.worker.reset(token, state)
        if self.records:
            self.records[-1]["accepted"] = state

    async def close(self):
        # Deliberately keep a single process across matched synthetic trials.
        if self.worker.active:
            await self.worker.reset(self.worker.active, None)


async def external(trial, task, amount):
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "lab.boardscore",
        str(trial.document),
        str(trial.audit),
        task,
        str(amount),
        stdout=asyncio.subprocess.PIPE,
        env=app_environment(),
    )
    response, _ = await proc.communicate()
    if proc.returncode:
        raise RuntimeError("Scorer failed")
    return json.loads(response)


async def attempt(trial, task, route, instructions, worker=None):
    desk = XDesktop([trial.surface])
    pointer = TrialModel(worker) if route == Route.DEXTER else None
    options = Settings(route=route, lease_seconds=65, early=False)
    async with Session(
        desk, LayoutPlanner(route), options, pointer=pointer, expectation=expectation
    ) as sess:
        frame = await sess.connect([permission(trial.surface)])
        reference = None
        if pointer:
            if task == "drag":
                reference = locations(frame)[0]
            elif task == "hover":
                reference = frame.surface.local(frame.find("Layers").rect.center)
            else:
                handle = desk.calibrate(frame, frame.find("Size"))
                reference = frame.surface.local(handle.point_for(handle.value))
        start = time.monotonic_ns()
        outcomes = []
        for instruction in instructions:
            outcome = await sess.command(instruction)
            outcomes.append(outcome.status)
            if not outcome.verified:
                break
        elapsed = (time.monotonic_ns() - start) / MS
        row = {
            "start_ns": start,
            "attempt_ms": elapsed,
            "outcomes": outcomes,
            "visible": len(outcomes) == len(instructions)
            and all(s == "verified" for s in outcomes),
            "trace": [asdict(e) for e in sess.trace.snapshot() if e.kind != "frame"],
        }
        if pointer:
            row["predictions"] = pointer.records
            if pointer.records:
                record = pointer.records[0]
                row["inference_ms"] = record["inference_ms"]
                w, h = frame.image.size
                aim = (record["rows"][-1][0] * w, record["rows"][-1][1] * h)
                row["first_batch_endpoint_px"] = round(math.dist(reference, aim), 2)
                row["predicted_secondary"] = any(r[3] >= 0.5 for r in record["rows"])
        row["abort"] = next(
            (e["data"]["reason"] for e in row["trace"] if e["kind"] == "pointer_abort"), None
        )
        row["posts"] = sum(e["kind"] == "dispatch" for e in row["trace"])
        return row


async def run(seed, task, route, *, worker=None, recover=True):
    amount, script = prompts(seed)
    async with board(seed) as trial:
        row = await attempt(trial, task, route, script[task], worker)
        # A separate process reads the saved state, including after a failed attempt.
        row["document"] = await external(trial, task, amount)
        row.update(
            passed=bool(row["document"]["passed"] and row["visible"]),
            seed=seed,
            task=task,
            variant=route.value,
        )
        if row["document"].get("effect_ns"):
            row["to_effect_ms"] = (row["document"]["effect_ns"] - row["start_ns"]) / MS
        # Recovery is an explicit second request after no input at all. A
        # failed verification or partial drag never triggers an automatic retry.
        if recover and route == Route.DEXTER and not row["visible"] and row["posts"] == 0:
            begin = time.monotonic_ns()
            fallback = await attempt(trial, task, Route.AX, script[task])
            row["recovery_ms"] = (time.monotonic_ns() - begin) / MS
            row["recovered"] = bool(
                fallback["visible"] and (await external(trial, task, amount))["passed"]
            )
            row["fallback"] = fallback["outcomes"]
        inspect(row)
        # Wayfinder scores a visible goal and exact file state instead of a spoken cue.
        row["exact"] = row["passed"] and not row["obsolete"]
        return row


def summarize(rows):
    result = {}
    for task, variant in sorted({(r["task"], r["variant"]) for r in rows}):
        group = [r for r in rows if r["task"] == task and r["variant"] == variant]
        out = result[f"{task}/{variant}"] = {
            "attempts": len(group),
            "exact": sum(r.get("exact", False) for r in group),
            "stale_predictions": sum(r.get("abort") == "late" for r in group),
            "secondary_predictions": sum(bool(r.get("predicted_secondary")) for r in group),
            "invalid_dispatch": sum(r.get("obsolete", 0) for r in group),
            "posts": sum(r.get("posts", 0) for r in group),
            "recoveries": sum(bool(r.get("recovered")) for r in group),
            "recovery_attempts": sum("recovered" in r for r in group),
            "failures": [
                [r["seed"], r.get("failure") or r.get("abort") or r["outcomes"]]
                for r in group
                if not r.get("exact")
            ],
        }
        for key in (
            "attempt_ms",
            "to_effect_ms",
            "inference_ms",
            "recovery_ms",
            "first_batch_endpoint_px",
            "cpu_seconds",
        ):
            out[key] = quantiles(r.get(key) for r in group)
    return result


async def series(output, count, *, dexter=False, start=641, threads=3, cursor_hint=False):
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    routes = [Route.AX, Route.PIXEL]
    worker = None
    if dexter:
        worker = configured({"threads": threads, "cursor_hint": cursor_hint}, measure=True)
        routes.append(Route.DEXTER)
    try:
        if worker:
            print("Warming Dexter", flush=True)
            await worker.warm((1024, 768))
            print(worker.stats, flush=True)
        for seed in range(start, start + count):
            playlist = [(task, route) for task in ("slider", "drag", "hover") for route in routes]
            random.Random(seed + 32).shuffle(playlist)
            for task, route in playlist:
                initial = cpu()
                try:
                    async with asyncio.timeout(145):
                        row = await run(seed, task, route, worker=worker)
                except Exception as problem:
                    row = {
                        "seed": seed,
                        "task": task,
                        "variant": route.value,
                        "failure": type(problem).__name__,
                        "passed": False,
                        "exact": False,
                    }
                row["cpu_seconds"] = cpu() - initial
                (output / f"{seed}-{task}-{route.value}.json").write_text(json.dumps(row) + "\n")
                rows.append(row)
                print(
                    seed,
                    task,
                    route.value,
                    "exact"
                    if row["exact"]
                    else row.get("failure") or row.get("abort") or row.get("outcomes"),
                    flush=True,
                )
                summary = {
                    "hardware": system(),
                    "ip_filter": os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
                    "dexter": worker.stats if worker else None,
                    "summary": summarize(rows),
                    "trials": [
                        {k: v for k, v in r.items() if k not in ("trace", "start_ns")} for r in rows
                    ],
                }
                (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    finally:
        if worker:
            await worker.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/wayfinder"))
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--start", type=int, default=641)
    parser.add_argument("--dexter", action="store_true")
    parser.add_argument("--threads", type=int, default=3)
    parser.add_argument(
        "--cursor-hint", action="store_true", help="Bind a cursor tip to measured pointer state"
    )
    args = parser.parse_args()
    asyncio.run(series(**vars(args)))
