"""Paired pixel reads from a still Kdenlive clip. No agent actions or changes."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from aftertouch.desktop.x11 import XDesktop
from aftertouch.navigation import unchanged
from aftertouch.timing import MS
from lab.clip_host import visible_monitor
from lab.environment import require_isolated
from lab.reel import monitor
from lab.ruler import ClipMonitor

from .driver import helper
from .trials import quantiles, system


def compare(surface, lane, clip, count, seed):
    sample = visible_monitor(surface, lane)
    regions = {"window": surface.bounds, "monitor": sample}
    reads = {k: [] for k in regions}
    costs = {k: [] for k in regions}
    identical = 0
    excluded = 0
    rng = random.Random(seed)
    with ExitStack() as context:
        clients = {}
        for key in regions:
            host = XDesktop(
                [surface],
                pixel_only=True,
                visual=ClipMonitor(),
                region=None if key == "window" else sample,
            )
            context.callback(host.close)
            clients[key] = host
        for index in range(-2, count):
            pair = {}
            for key in rng.sample(sorted(regions), 2):
                start = time.monotonic_ns()
                start_cpu = time.thread_time_ns()
                view = clients[key].capture(surface)
                duration = (time.monotonic_ns() - start) / MS
                cpu = (time.thread_time_ns() - start_cpu) / MS
                pair[key] = view
                if index >= 0:
                    reads[key].append(duration)
                    costs[key].append(cpu)
            if index >= 0:
                full, part = pair["window"], pair["monitor"]
                identical += int(
                    full.controls == part.controls == (lane, clip)
                    and unchanged(full, part, (lane.rect, *lane.guard_regions))
                )
                diff = part.image.copy()
                local = sample.offset(-surface.bounds.x, -surface.bounds.y)
                diff.paste((0, 0, 0), (local.x, local.y, local.x + local.w, local.y + local.h))
                excluded += int(diff.getbbox() is None)
    result = dict(
        system=system(),
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        seed=seed,
        application="Kdenlive Clip Monitor, paused on first frame",
        method="Two warmup pairs. Random order within each pair. Includes X capture and pixel grounder.",
        count=count,
        equal_controls_and_guard_regions=identical,
        outside_blank=excluded,
    )
    for k, rect in regions.items():
        result[k] = dict(
            size=[rect.w, rect.h],
            bgrx_bytes=4 * rect.w * rect.h,
            ready_ms=quantiles(reads[k]),
            capture_thread_cpu_ms=quantiles(costs[k]),
            over_140_ms=sum(t > 140 for t in reads[k]),
        )
    result["faster"] = sum(a < b for a, b in zip(reads["monitor"], reads["window"], strict=True))
    return result


async def run(output, count, seed):
    require_isolated()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "First light.mp4"
        await helper("lab.flight", path, "--seed", seed)
        async with monitor(path, seed) as (surface, lane, clip, _):
            summary = await asyncio.to_thread(compare, surface, lane, clip, count, seed)
        await asyncio.to_thread(output.parent.mkdir, parents=True, exist_ok=True)
        output.write_text(json.dumps(summary, indent=2) + "\n")
        print(summary)
        if (
            summary["outside_blank"] != count
            or summary["equal_controls_and_guard_regions"] != count
        ):
            raise SystemExit("The two views disagree. Check the selected pixels.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/monitor.json"))
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--seed", type=int, default=711)
    asyncio.run(run(**vars(parser.parse_args())))
