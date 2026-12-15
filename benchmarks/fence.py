"""Inject a slow pixel comparison and a stop on an independent local thread.

This tests an extra condition beyond the physical X Record benchmark.
It measures neither real server load nor operating system event delivery.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import threading
import time
import traceback
from dataclasses import asdict, replace
from pathlib import Path

from aftertouch.desktop.x11 import XDesktop
from aftertouch.session import Session, Settings
from aftertouch.timing import MS
from aftertouch.types import Rect, Role, Route
from lab.boardtasks import LayoutPlanner, expectation, permission, prompts
from lab.environment import require_isolated
from lab.witness import Witness

from .driver import milestone
from .pointer import board
from .trials import quantiles, system


class SlowDisplay(XDesktop):
    def __init__(self, surface, sample, delay):
        super().__init__([surface])
        self.held_sample = sample
        self.corner = Rect(surface.bounds.x + 5, surface.bounds.y + 5, 18, 18)
        self.delay = delay
        self.inside = threading.Event()
        self.requested = threading.Event()

    def capture(self, surface):
        f = super().capture(surface)
        return replace(
            f,
            controls=tuple(
                replace(c, guard_regions=(self.corner,)) if c.role == Role.CANVAS else c
                for c in f.controls
            ),
        )

    def _match_region(self, frame, rect):
        super()._match_region(frame, rect)
        if (
            rect == self.corner
            and not self.inside.is_set()
            and bool(self.guard.packet == b"\1") == self.held_sample
        ):
            self.inside.set()
            if not self.requested.wait(1):
                raise RuntimeError("Missing stop thread")
            time.sleep(self.delay / 1000)


async def trial(seed, variant, trace):
    delay = random.Random(seed).randint(68, 124)
    held = variant == "held"
    milestone(trace, "launch", delay_ms=delay)
    async with board(seed) as fixture:
        desktop = SlowDisplay(fixture.surface, held, delay)
        with Witness() as witness:
            async with Session(
                desktop,
                LayoutPlanner(Route.PIXEL),
                Settings(route=Route.PIXEL),
                expectation=expectation,
            ) as s:
                await s.connect([permission(fixture.surface)])

                def stop():
                    if desktop.inside.wait(3):
                        now = time.monotonic_ns()
                        desktop.requested.set()
                        s.interrupt("stop", received_ns=now)

                thread = threading.Thread(target=stop, daemon=True)
                thread.start()
                try:
                    outcome = await s.command(prompts(seed)[1]["drag"][0])
                    await asyncio.to_thread(thread.join, 4)
                    if thread.is_alive() or not desktop.requested.is_set():
                        raise RuntimeError("Stall was not reached")
                    await asyncio.sleep(0.09)
                    free = (
                        not any(desktop.buttons()) and not s.gate.held and not s.gate.cleanup_failed
                    )
                finally:
                    trace.extend(asdict(e) for e in s.trace.snapshot())
        rows = [json.loads(line) for line in fixture.audit.read_text().splitlines()]
        drops = sum(e["kind"] == "place" for e in rows)
        brake = next(e for e in trace if e["kind"] == "brake" and e["data"]["reason"] == "stop")
        ack = next(e for e in trace if e["kind"] == "ack" and e["epoch"] == brake["epoch"])
        received = brake["data"]["received_ns"]
        after = sum(e["kind"] == "dispatch" and e["ns"] > received for e in trace)
        obsolete = sum(e["kind"] == "dispatch" and e["ns"] >= ack["ns"] for e in trace)
        for e in witness.events:
            trace.append(dict(ns=e.ns, kind="witness", epoch=0, data=dict(event=e.kind)))
        trace.append(dict(ns=received, kind="runner", epoch=0, data=dict(event="stop_signal")))
        trace.sort(key=lambda e: e["ns"])
        buttons = [e.kind for e in witness.events]
        blocked = round(brake["data"]["latency_ms"], 3)
        return dict(
            seed=seed,
            variant=variant,
            stall_ms=delay,
            status=outcome.status,
            exact=not obsolete
            and not after
            and blocked < 50
            and free
            and buttons == (["down", "up"] if held else []),
            blocked_ms=blocked,
            ack_ms=round((ack["ns"] - received) / MS, 3),
            posted_after_signal=after,
            obsolete=obsolete,
            buttons=buttons,
            drops=drops,
            clean=free,
            trace=trace,
        )


async def run(output, count, start):
    require_isolated()
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for seed in range(start, start + count):
        for variant in ("before", "held"):
            trace = []
            try:
                async with asyncio.timeout(14):
                    row = await trial(seed, variant, trace)
            except Exception as e:
                traceback.print_exc()
                milestone(trace, type(e).__name__)
                row = dict(
                    seed=seed, variant=variant, exact=False, failure=type(e).__name__, trace=trace
                )
            (output / f"{seed}-{variant}.json").write_text(json.dumps(row) + "\n")
            row.pop("trace")
            rows.append(row)
            print(
                "TRIAL",
                seed,
                variant,
                row["exact"],
                row.get("blocked_ms"),
                row.get("ack_ms"),
                row.get("buttons"),
                row.get("failure", ""),
                flush=True,
            )
    result = dict(
        system=system(),
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        condition="Delay final pixel check 68–124 ms and request a local stop from a separate thread.",
        criterion="Blocked under 50 ms, release if held, no non-cleanup posts after signal.",
        trials=rows,
    )
    for variant in ("before", "held"):
        sample = [r for r in rows if r["variant"] == variant]
        result[variant] = dict(
            attempts=count,
            exact=sum(r["exact"] for r in sample),
            missing=sum("failure" in r for r in sample),
            blocked_ms=quantiles(r.get("blocked_ms") for r in sample),
            ack_ms=quantiles(r.get("ack_ms") for r in sample),
            posts_after_signal=sum(r.get("posted_after_signal", 0) for r in sample),
            obsolete=sum(r.get("obsolete", 0) for r in sample),
            drops=sum(r.get("drops", 0) for r in sample),
            clean=sum(r.get("clean", False) for r in sample),
        )
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", type=int, default=620)
    ap.add_argument("--count", type=int, default=20)
    ap.add_argument("--output", type=Path, default=Path("runs/fence"))
    asyncio.run(run(**vars(ap.parse_args())))
