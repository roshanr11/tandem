"""Compare a local color patch, full frames and an independently sampled Inkscape canvas.

No ASR in this experiment. Count one transition per actual visible color step,
never report a simulated sweep over cue times as independent interactions.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import tempfile
import threading
import time
import traceback
from dataclasses import asdict
from itertools import pairwise
from pathlib import Path

from aftertouch.timing import MS
from lab.environment import Driver, require_isolated, wait_until
from lab.printshop import controls, grant, open_print, swatch
from lab.seaclock import pigment, print_svg
from lab.svgscore import hls, next_color

from .printshop import runner_event
from .trials import quantiles, system


def monitor(point, done, trail):
    """One solid test patch on the private display. No session or planner access."""
    external = Driver()
    try:
        while not done.is_set():
            t0 = time.monotonic_ns()
            rgb = swatch(external, point)
            trail.append((t0, time.monotonic_ns(), rgb))
            done.wait(0.0018)
    finally:
        external.close()


def measure_readout(start, end, step, readings, previous):
    """First confirmed step and last preceding value, relative to the canvas."""
    near = [(t, v) for t, v in readings if start - 240 * MS < t < end + 240 * MS]
    observed = next((t for t, v in near if v == step), None)
    if observed is None:
        return {}
    # An unknown value at the boundary cannot be interpolated over.
    prior = next(((t, v) for t, v in reversed(near) if t < observed), None)
    result = dict(
        previous_error_ms=(observed - (start + end) / 2) / MS,
        late_ms=max(0, observed - end) / MS,
        early_ms=max(0, start - observed) / MS,
    )
    if prior and prior[1] == previous:
        gap = (observed - prior[0]) / MS
        result["gap_ms"] = gap
        result["nearest_error_ms"] = result["previous_error_ms"] - gap / 2
    return result


def evaluate(seed, canvas, frames, patches, *, skip_missing):
    expected = pigment(seed)
    n = round(hls(expected)[2] * 100)
    rows = []
    for (t0, _, old), (_, t1, new) in pairwise(canvas):
        if new == old:
            continue
        # The canvas is scored independently of the agent's step count.
        previous = n
        color, n = next_color(old, skip_missing=skip_missing)
        if old != expected or new != color:
            raise ValueError("Unexpected change on the print")
        rows.append(
            dict(
                step=n,
                stride=n - previous,
                canvas_gap_ms=(t1 - t0) / MS,
                frames=measure_readout(t0, t1, n, frames, previous),
                patch=measure_readout(t0, t1, n, patches, previous),
            )
        )
        expected = new
    return rows


async def run(seed, trace, steps=9, *, skip_missing=False):
    require_isolated()
    pace = random.Random(seed).uniform(0.164, 0.248)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "Light study.svg"
        path.write_text(print_svg(seed))
        trace.append(runner_event("open"))
        async with open_print(path, seed, selecting=True) as study:
            async with controls(study, exact_color=True) as session:
                frame = await session.connect([grant(study.surface, skip_missing=skip_missing)])
                control = frame.find("Saturation")
                assert control and control.stepper
                session.actions.pace = pace
                samples = []
                done = threading.Event()
                sampler = asyncio.create_task(
                    asyncio.to_thread(monitor, study.point, done, samples)
                )
                try:
                    await wait_until(lambda: len(samples) >= 4, 1)
                    action = asyncio.create_task(session.command("Raise saturation gradually"))

                    def reached():
                        running = session.actions.moving
                        return action.done() or (running and len(running.samples) > steps)

                    await wait_until(reached, 4)
                    if action.done():
                        raise AssertionError((await action).message)
                    # Simulate a deliberate typing hold while collecting the
                    # first stable readings after the last change.
                    session.composing(time.monotonic_ns())
                    await asyncio.sleep(0.14)
                    move = session.actions.moving
                    if not move:
                        raise AssertionError("Motion expired")
                    patches = move.readings(session.desktop.motion_token)
                    tags = {session.desktop.motion_token(c) for c in move.samples.values()}
                    raw = move.rendered.copy()
                    validated = bool(patches)
                    frames = [
                        (f.ns, f.values[move.key])
                        for f in session.timeline.samples
                        if move.key in f.values and f.surface == study.surface
                    ]
                    await session.stop("there")
                    await action
                finally:
                    done.set()
                    await sampler
                    trace.extend(
                        asdict(e)
                        for e in session.trace.snapshot()
                        if e.kind not in ("frame", "mic")
                    )
                rows = evaluate(seed, samples, frames, patches, skip_missing=skip_missing)
                return dict(
                    seed=seed,
                    variant="inkboundary",
                    pace_ms=pace * 1000,
                    transitions=rows,
                    canvas_samples=len(samples),
                    patch_samples=len(raw),
                    validated=validated,
                    frames=len(frames),
                    unlabeled=sum(v not in tags for _, v in raw),
                    exact=validated
                    and len(rows) == steps
                    and all("nearest_error_ms" in r["patch"] for r in rows),
                )


def summarize(rows):
    events = [e for r in rows for e in r.get("transitions", ())]
    result = dict(
        attempts=len(rows),
        complete=sum(r["exact"] for r in rows),
        transitions=len(events),
        two_point=sum(r["stride"] == 2 for r in events),
        canvas_gap_ms=quantiles(e["canvas_gap_ms"] for e in events),
        patch_samples=sum(r.get("patch_samples", 0) for r in rows),
        unlabeled=sum(r.get("unlabeled", 0) for r in rows),
    )
    for source in ("frames", "patch"):
        valid = [e[source] for e in events if e[source]]
        both = [v for v in valid if "nearest_error_ms" in v]
        result[source] = dict(
            observed=len(valid),
            bracketed=len(both),
            gap_ms=quantiles(v["gap_ms"] for v in both),
            first_seen_ms=quantiles(v["previous_error_ms"] for v in valid),
            absolute_previous_error_ms=quantiles(abs(v["previous_error_ms"]) for v in valid),
            midpoint_ms=quantiles(v["nearest_error_ms"] for v in both),
            absolute_nearest_error_ms=quantiles(abs(v["nearest_error_ms"]) for v in both),
            over_20ms_late=sum(v["late_ms"] > 20 for v in valid),
            over_20ms_early=sum(v["early_ms"] > 20 for v in valid),
        )
    return result


async def series(count, start, output, skip_missing):
    require_isolated()
    output.mkdir(exist_ok=True, parents=True)
    rows = []
    for seed in range(start, start + count):
        trace = []
        try:
            async with asyncio.timeout(15):
                row = await run(seed, trace, skip_missing=skip_missing)
        except Exception as exc:
            traceback.print_exc()
            trace.append(runner_event(type(exc).__name__))
            row = dict(
                variant="inkboundary",
                seed=seed,
                exact=False,
                failure=str(exc) or type(exc).__name__,
            )
        (output / f"{seed}.json").write_text(json.dumps(dict(row, trace=trace)) + "\n")
        print(
            seed,
            row.get("patch_samples"),
            row.get("unlabeled"),
            row.get("failure", row["exact"]),
            flush=True,
        )
        rows.append(row)
    result = dict(
        system=system(),
        skip_missing=skip_missing,
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        summary=summarize(rows),
        trials=rows,
    )
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--skip-missing", action="store_true")
    ap.add_argument("--count", type=int, default=20)
    ap.add_argument("--start", type=int, default=6101)
    ap.add_argument("--output", type=Path, default=Path("runs/inkboundary"))
    asyncio.run(series(**vars(ap.parse_args())))
