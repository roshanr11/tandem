"""Change which shot counts in a real Kdenlive Clip Monitor.

Generator, external input witness and scorer are separate from the
planner. The planner gets each ordinary, cropped-to-window input only.
Run with ./scripts/offline ./scripts/isolated --wide python -m benchmarks.clips
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import tempfile
import time
import traceback
from dataclasses import asdict
from pathlib import Path

from aftertouch.steering import direct_request
from aftertouch.timing import MS
from examples.balloons import Look, Scan
from lab.clip_host import search
from lab.environment import app_environment, require_isolated
from lab.reel import monitor, photograph
from lab.witness import Witness

from .driver import helper, milestone
from .trials import inspect, quantiles, system


def direction(seed, subject, companion):
    first = [
        f"Find a {subject} balloon",
        f"Pause on the {subject} balloon",
        f"Look for a {subject} hot air balloon",
    ][seed % 3]
    second = [
        f"Actually, find the {subject} balloon beside a {companion} one",
        f"Now look for {subject} and {companion} together",
        f"I mean the shot with both a {subject} and a {companion} balloon",
        f"Pause when you see a {companion} balloon next to the {subject} one",
    ][seed % 4]
    return [first, second], {
        direct_request(first): frozenset([subject]),
        direct_request(second): frozenset([subject, companion]),
    }


def interaction(events, steps, rect):
    if len(events) != 2 * sum(steps):
        return False
    for down, up in zip(events[::2], events[1::2], strict=True):
        if (
            down.kind != "down"
            or up.kind != "up"
            or down.detail != 1
            or up.detail != 1
            or down.point != up.point
            or not rect.contains(down.point)
            or down.point[1] != rect.center[1]
        ):
            return False
    return True


async def trial(seed, trace, mode="optical", inventory=False, full_window=False):
    require_isolated()
    milestone(trace, "generate")
    with tempfile.TemporaryDirectory(prefix="aftertouch-film-") as directory:
        root = Path(directory)
        path = root / (("Crosswind", "Updraft", "Far shore", "First light")[seed % 4] + ".mp4")
        manifest = await helper("lab.flight", path, "--seed", seed)
        prompts, goals = direction(seed, manifest["subject"], manifest["companion"])
        if len(goals) != 2 or "" in goals:
            raise ValueError("Invalid goal")
        milestone(trace, "open")
        pictures = []
        statuses, messages, steps, times = [], [], [], []
        async with monitor(path, seed) as (surface, lane, clip, operator):
            milestone(trace, "ready")
            if mode == "optical":
                planner = Scan()
            else:
                from aftertouch.adapters.vision import Vision

                model = Vision(
                    "llama", mode, socket=os.getenv("AFTERTOUCH_LLAMA_SOCKET", ""), side=352
                )
                planner = Look(model, inventory=inventory)
            with Witness() as witness:
                async with search(
                    surface,
                    lane,
                    clip,
                    planner,
                    goals,
                    planner_seconds=30,
                    lease_seconds=144,
                    monitor_only=not full_window,
                ) as s:
                    start = time.monotonic_ns()
                    try:
                        for i, instruction in enumerate(prompts):
                            milestone(trace, "request", number=i + 1)
                            before = time.monotonic_ns()
                            outcome = await s.command(instruction)
                            times.append(round((time.monotonic_ns() - before) / MS, 3))
                            steps.append(outcome.steps)
                            messages.append(outcome.message)
                            statuses.append(outcome.status)
                            a = photograph(operator, clip.rect)
                            left = photograph(operator, lane.rect)
                            await asyncio.sleep(0.38)
                            b = photograph(operator, clip.rect)
                            right = photograph(operator, lane.rect)
                            pictures.append((a, b, left, right))
                            milestone(trace, "screen checked", number=i + 1)
                        end = time.monotonic_ns()
                        await s.handoff()
                        handed = s.teaching and not s.gate.enabled
                    finally:
                        trace.extend(asdict(e) for e in s.trace.snapshot())
        # Synthetic pixels only, retained just for the scoring subprocess.
        for i, photos in enumerate(pictures):
            for k, image in zip(("before", "after", "head", "settled"), photos, strict=True):
                await asyncio.to_thread(image.save, root / f"{i}-{k}.png")
        for event in witness.events:
            trace.append(
                dict(
                    ns=event.ns,
                    epoch=0,
                    kind="witness",
                    data=dict(event=event.kind, in_lane=lane.rect.contains(event.point)),
                )
            )
        trace.sort(key=lambda e: e["ns"])
        score = await helper("lab.clipscore", root, path.name, stdin=json.dumps(manifest).encode())
        milestone(trace, "score", passed=score["exact"])
        valid = interaction(witness.events, steps, lane.rect)
        posts = [e["data"]["op"] for e in trace if e["kind"] == "dispatch"]
        checks = dict(
            status=statuses == ["verified", "verified"],
            handoff=handed,
            film=score["exact"],
            inputs=valid,
            actions=posts == ["move", "down", "up"] * sum(steps),
        )
        row = dict(
            seed=seed,
            variant=mode,
            subject=manifest["subject"],
            companion=manifest["companion"],
            window=surface.bounds.xywh,
            steps=steps,
            checks=checks,
            statuses=statuses,
            messages=messages,
            button_down=sum(ev.kind == "down" for ev in witness.events),
            inference=[asdict(call) for call in getattr(planner, "history", ())],
            shots=score,
            elapsed_ms=times,
            session_ms=(end - start) / MS,
            passed=all(checks.values()),
            trace=trace,
        )
        inspect(row)
        row["exact"] = row["passed"] and row["obsolete"] == 0
        return row


async def run(output, count, start, mode, inventory=False, full_window=False):
    require_isolated()
    await asyncio.to_thread(output.mkdir, parents=True, exist_ok=True)
    child = await asyncio.create_subprocess_exec(
        "kdenlive", "--version", stdout=asyncio.subprocess.PIPE, env=app_environment()
    )
    version, _ = await child.communicate()
    rows = []
    age, effects, plans = [], [], []
    for seed in range(start, start + count):
        trace = []
        try:
            async with asyncio.timeout(85 if mode == "optical" else 352):
                row = await trial(seed, trace, mode, inventory, full_window)
        except Exception as e:
            traceback.print_exc()
            milestone(trace, type(e).__name__)
            row = dict(
                seed=seed,
                variant=mode,
                exact=False,
                failure=type(e).__name__,
                trace=sorted(trace, key=lambda e: e["ns"]),
            )
        (output / f"{seed}-{mode}.json").write_text(json.dumps(row) + "\n")
        for e in row.pop("trace"):
            data = e["data"]
            if e["kind"] == "dispatch" and data["op"] == "down":
                age.append(data["age_ms"])
            if e["kind"] == "effect":
                effects.append(data["observed_ms"])
            if e["kind"] == "proposal":
                plans.append(data["delay_ms"])
        print(
            "TRIAL",
            seed,
            row["exact"],
            row.get("statuses", row.get("failure")),
            row.get("steps"),
            row.get("elapsed_ms"),
            row.get("checks"),
            flush=True,
        )
        rows.append(row)
    result = dict(
        system=system(),
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        application=version.decode().strip(),
        capture="window" if full_window else "monitor",
        mode=mode,
        perception="HSV" if mode == "optical" else ("inventory" if inventory else "binary"),
        task="Find a balloon. Refine the request to a pair. Kdenlive Clip Monitor, RGB and XRecord audit.",
        attempts=count,
        exact=sum(r["exact"] for r in rows),
        missing=sum("failure" in r for r in rows),
        obsolete=sum(r.get("obsolete", 0) for r in rows),
        button_down=sum(r.get("button_down", 0) for r in rows),
        wrong_verified=sum(
            status == "verified" and not shot["exact"]
            for r in rows
            if "shots" in r
            for status, shot in zip(r["statuses"], r["shots"]["checks"], strict=True)
        ),
        first_ms=quantiles(r["elapsed_ms"][0] for r in rows if r["exact"]),
        revised_ms=quantiles(r["elapsed_ms"][1] for r in rows if r["exact"]),
        frame_age_ms=quantiles(age),
        observe_effect_ms=quantiles(effects),
        planner_ms=quantiles(plans),
        trials=rows,
    )
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    if not all(shutil.which(x) for x in ["kdenlive", "ffmpeg", "tesseract"]):
        raise SystemExit("Requires Kdenlive, ffmpeg and English Tesseract")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/clips"))
    parser.add_argument("--start", type=int, default=610)
    parser.add_argument("--count", type=int, default=2)
    parser.add_argument(
        "--mode", choices=("optical", "qwen3-vl-2b", "smol500", "smol256"), default="optical"
    )
    parser.add_argument(
        "--inventory",
        action="store_true",
        help="Ask for the visible colors before comparing them with the request",
    )
    parser.add_argument(
        "--full-window",
        action="store_true",
        help="Capture the entire selected window for comparison",
    )
    asyncio.run(run(**vars(parser.parse_args())))
