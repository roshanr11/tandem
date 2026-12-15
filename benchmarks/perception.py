"""Measure scoped capture, accessibility collection and idle cost on private X11."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import resource
import time
from pathlib import Path

from aftertouch.adapters.rules import Rules
from aftertouch.desktop.x11 import XDesktop
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.timing import MS
from lab.environment import editor
from lab.letters import desktop, draft

from .trials import quantiles, system


def sample(host, surface, iterations):
    frames = []
    initial = None
    for i in range(iterations + 2):
        cpu = time.process_time_ns()
        start = time.monotonic_ns()
        view = host.capture(surface)
        if not view.focused or not view.controls:
            raise ValueError("Expected visible focused controls")
        elapsed = time.monotonic_ns() - start
        row = dict(
            total_ms=elapsed / MS,
            controls_ms=(view.ns - view.controls_ns) / MS,
            pixels_ms=(start + elapsed - view.ns) / MS,
            host_cpu_ms=(time.process_time_ns() - cpu) / MS,
            elements=len(view.controls),
        )
        if i == 0:
            initial = row
        if i >= 2:
            frames.append(row)
    return dict(cold=initial, warm={k: quantiles(r[k] for r in frames) for k in frames[0]})


async def idle(seconds):
    # Measure the *runtime* process. Other components, such as the graphical
    # app and X server, are deliberately outside this CPU measurement.
    async with editor(121) as trial:
        desk = XDesktop([trial.surface])
        rows = {}
        async with Session(desk, Rules(), Settings()) as s:

            async def stage(name):
                trace = s.trace
                begin_cpu = time.process_time_ns()
                start = time.monotonic_ns()
                await asyncio.sleep(seconds)
                elapsed = time.monotonic_ns() - start
                cpu = time.process_time_ns() - begin_cpu
                events = [e for e in trace.snapshot() if e.ns >= start]
                rows[name] = dict(
                    elapsed_s=elapsed / 1e9,
                    host_cpu_s=cpu / 1e9,
                    percent_of_one_core=100 * cpu / elapsed,
                    frames=sum(e.kind == "frame" for e in events),
                    observations=sum(e.kind == "observation" for e in events),
                    plans=sum(e.kind == "plan" for e in events),
                    dispatches=sum(e.kind == "dispatch" for e in events),
                    maximum_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                )

            await stage("disconnected")
            await s.connect([Grant(trial.surface)])
            await stage("teaching")
            await s.stop()
            await stage("paused")
            await s.disconnect()
            await stage("closed")
        return rows


async def measure(iterations, output, idle_seconds):
    result = {"hardware": system(), "ip_filter": os.getenv("AFTERTOUCH_IP_BLOCKED") == "1"}
    if idle_seconds > 0:
        result["idle"] = await idle(idle_seconds)
    for name, application in (("Cove", editor), ("Postscript", draft)):
        async with application(121) as trial:
            host = desktop(trial.surface) if name == "Postscript" else XDesktop([trial.surface])
            try:
                row = await asyncio.to_thread(sample, host, trial.surface, iterations)
                result[name] = row
                print(name, row["warm"], flush=True)
            finally:
                host.close()
    await asyncio.to_thread(output.parent.mkdir, parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--iterations", type=int, default=128)
    ap.add_argument("--idle-seconds", type=float, default=0)
    ap.add_argument("--output", type=Path, default=Path("runs/perception.json"))
    asyncio.run(measure(**vars(ap.parse_args())))
