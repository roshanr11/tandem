"""Optical + XML round trips in a real installation of Inkscape, using disposable prints."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import shutil
import sys
import tempfile
import time
import traceback
from dataclasses import asdict
from pathlib import Path

from aftertouch.timing import MS
from lab.environment import app_environment, require_isolated
from lab.printshop import controls, grant, open_print, save
from lab.seaclock import print_svg

from .trials import inspect, quantiles, system


async def score(path, **options):
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "lab.svgscore",
        str(path),
        json.dumps(options),
        stdout=asyncio.subprocess.PIPE,
        env=app_environment(),
    )
    raw, _ = await child.communicate()
    if child.returncode:
        raise RuntimeError("Scorer unavailable")
    return json.loads(raw)


def runner_event(stage):
    return dict(ns=time.monotonic_ns(), epoch=0, kind="runner", data={"event": stage})


async def run(seed, *, amount=1, exact_color=False, runner=None):
    require_isolated()
    runner = [] if runner is None else runner
    runner.append(runner_event("setup"))
    names = ["Beacon", "Dawning", "Fair light", "Glint"]
    commands = [
        ("Show me saturation", "Where is saturation?")[seed % 2],
        f"{('Raise saturation', 'Bring it up', 'Increase saturation')[seed % 3]} by {amount}",
        ("Raise lightness by one", "Increase lightness by one")[seed % 2],
        ("Undo lightness", "Actually, undo just that. Keep the color.")[seed % 2],
        "Show me what you changed. I'll do the next one.",
    ]
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / (names[seed % len(names)] + ".svg")
        path.write_text(print_svg(seed))
        async with open_print(path, seed, selecting=True) as study:
            runner.append(runner_event("ready"))
            observed = [study.sample()]
            states = []
            messages = []
            elapsed = []
            async with controls(study, exact_color=exact_color) as s:
                await s.connect([grant(study.surface)])
                start = time.monotonic_ns()
                for i, instruction in enumerate(commands):
                    before = time.monotonic_ns()
                    runner.append(runner_event(f"request {i + 1}"))
                    res = await s.command(instruction)
                    elapsed.append(round((time.monotonic_ns() - before) / MS, 3))
                    states.append(res.status)
                    messages.append(res.message)
                    await asyncio.sleep(0.076)
                    observed.append(study.sample())
                    if i == 0:
                        cue = s.desktop.overlay.mark
                        target = s.timeline.latest.find("Saturation")
                        anchored = bool(cue and target and cue.rect == target.rect)
                handoff = s.teaching and not s.gate.enabled
                end = time.monotonic_ns()
                trace = [asdict(ev) for ev in s.trace.snapshot()]
            runner.append(runner_event("save"))
            await save(study)
        runner.append(runner_event("reopen"))
        async with open_print(path, seed, selecting=False) as reopened:
            observed.append(reopened.sample())
            distinct = study.surface.pid != reopened.surface.pid
        runner.append(runner_event("score"))
        total = time.monotonic_ns() - start
        doc = await score(path, seed=seed, amount=amount, observed=observed)
        actions = [ev["data"]["op"] for ev in trace if ev["kind"] == "dispatch"]
        checks = dict(
            anchored=anchored,
            steps=states == ["shown", "verified", "verified", "verified", "handoff"],
            posts=(
                actions == ["set"] * 3
                or (exact_color and actions == ["set", "set", "restore_group"])
            ),
            handoff=handoff,
            reopened=distinct,
        )
        row = dict(
            seed=seed,
            variant="print",
            amount=amount,
            checks=checks,
            document=doc,
            statuses=states,
            messages=messages,
            group_restores=actions.count("restore_group"),
            steps_ms=elapsed,
            session_ms=(end - start) / MS,
            reopened_ms=total / MS,
            passed=all(checks.values()) and doc["passed"],
            trace=trace,
        )
        inspect(row)
        row["exact"] = row["passed"] and not row["obsolete"]
        row["trace"] = sorted(
            runner + [e for e in trace if e["kind"] != "frame" or e["data"]["changed"]],
            key=lambda e: e["ns"],
        )
        return row


async def series(output, count, start, amount, exact_color):
    require_isolated()
    await asyncio.to_thread(output.mkdir, parents=True, exist_ok=True)
    version = await asyncio.create_subprocess_exec(
        "inkscape", "--version", stdout=asyncio.subprocess.PIPE, env=app_environment()
    )
    raw, _ = await version.communicate()
    rows, ages, effects = [], [], []
    for seed in range(start, start + count):
        runner = []
        try:
            async with asyncio.timeout(22):
                row = await run(seed, amount=amount, exact_color=exact_color, runner=runner)
        except Exception as err:
            traceback.print_exc()
            runner.append(runner_event(type(err).__name__))
            row = dict(
                seed=seed, variant="print", exact=False, failure=type(err).__name__, trace=runner
            )
        (output / f"{seed}-print.json").write_text(json.dumps(row) + "\n")
        for e in row.pop("trace", []):
            if e["kind"] == "dispatch":
                ages.append(e["data"]["age_ms"])
            if e["kind"] == "effect":
                effects.append(e["data"]["observed_ms"])
        print(
            "TRIAL",
            seed,
            row["exact"],
            row.get("statuses", row.get("failure")),
            row.get("document", {}).get("colors"),
            flush=True,
        )
        rows.append(row)
    docs = [r["document"] for r in rows if "document" in r]
    result = dict(
        system=system(),
        platform=platform.freedesktop_os_release()["PRETTY_NAME"],
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        application=raw.decode().strip(),
        method="Local Rules, typed input, AT-SPI Value. Independent RGB and XML checks.",
        exact_color=exact_color,
        group_restores=sum(r.get("group_restores", 0) for r in rows),
        attempts=count,
        exact=sum(r["exact"] for r in rows),
        missing=count - len(docs),
        verified=sum(r.get("checks", {}).get("steps", False) for r in rows),
        obsolete=sum(r.get("obsolete", 0) for r in rows),
        undo_drift=sum(d["max_undo_error"] > 0 for d in docs),
        age_ms=quantiles(ages),
        effect_ms=quantiles(effects),
        session_ms=quantiles(r.get("session_ms") for r in rows),
        through_reopen_ms=quantiles(r.get("reopened_ms") for r in rows),
        trials=rows,
    )
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    if not shutil.which("inkscape"):
        raise SystemExit("Install Inkscape with GTK and accessibility support")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--start", type=int, default=150)
    parser.add_argument("--amount", type=int, choices=(1, 2, 3, 4), default=1)
    parser.add_argument("--output", type=Path, default=Path("runs/printshop"))
    parser.add_argument(
        "--exact-color",
        action="store_true",
        help="Permit exact undo through the matching visible RGBA field",
    )
    asyncio.run(series(**vars(parser.parse_args())))
