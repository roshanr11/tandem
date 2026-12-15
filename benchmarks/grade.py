"""Direct an edit in unmodified Kdenlive and verify all 300 rendered frames.

Supports the small and wide private displays. Save, reopen and scoring
take place after disconnect. No app protocol, plugin or fixture API.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import threading
import time
from dataclasses import asdict
from pathlib import Path

from aftertouch.timing import MS
from lab import director, gradescore, grading
from lab.environment import require_isolated
from lab.studio import application
from lab.witness import Witness

from .trials import inspect, quantiles, system
from .voice import VOICES


class Audience:
    """Observe on a separate display connection. No calls into the editor."""

    def __init__(self, suite, witness):
        self.suite = suite
        self.witness = witness
        self.views = [self.preview()]
        self.clean = False
        self.stats = {}

    def preview(self):
        return gradescore.preview(self.suite.driver, self.suite.surface)

    def shown(self):
        self.stats = dict(
            events=len(self.witness.events),
            preview_delta=gradescore.delta(self.views[0], self.preview()),
        )
        self.clean = not self.stats["events"] and self.stats["preview_delta"] == 0

    def colored(self):
        self.views.append(self.preview())

    def raised(self):
        self.views.append(self.preview())

    def restored(self):
        self.views.append(self.preview())


def measure(row, history):
    inspect(row)
    if "onset_ns" not in row:
        return
    onset = row["onset_ns"]
    row["at_cue"] = gradescore.bracket(history, onset)
    for event in row["trace"]:
        after = (event["ns"] - onset) / MS
        if after < 0:
            continue
        if event["kind"] == "speech_hold":
            row.setdefault("onset_to_hold_ms", after)
        if event["kind"] == "brake" and event["data"]["reason"] == "there":
            row["onset_to_detection_ms"] = (event["data"]["received_ns"] - onset) / MS
            row["detection_to_block_ms"] = event["data"]["latency_ms"]
            break


def evaluate(row, views, open_view):
    x = row["inputs"]
    picture = gradescore.inspect_preview(*views, open_view)
    row["preview"] = picture
    sample = row["at_cue"]
    cue_exact = bool(sample["certain"] and sample["before"] == x["value"])
    row["document"] = dict(cue_exact=cue_exact)
    row["passed"] = bool(
        row["output"]["complete"]
        and row["cue_clean"]
        and x["exact"]
        and row["opened"] == x["value"]
        and picture["brightness"] > 10
        and picture["saturation_effect"] > 0.2
        and picture["restore_error"] < 0.1
        and picture["reopen_error"] < 0.1
    )
    row["stage"] = "scored"
    return inspect(row)


async def run(app, seed, mode, model=None, *, voice=None, delay=None, take=None, compact=False):
    require_isolated()
    if os.getenv("AFTERTOUCH_IP_BLOCKED") != "1":
        raise RuntimeError("Run with ./scripts/offline ./scripts/isolated --wide")
    compact = compact or take is not None
    row = dict(
        compact=compact,
        seed=seed,
        variant=mode,
        voice=voice,
        stage="setup",
        passed=False,
        trace=[],
        delay=delay if delay is not None else 0.24 + 0.043 * (seed % 7),
        pace=0.225 + 0.017 * (seed % 4),
    )
    started = time.monotonic_ns()
    history = []
    try:
        with tempfile.TemporaryDirectory(prefix="flight-") as folder:
            source = Path(folder) / "dawn.mp4"
            project = Path(folder) / "review.kdenlive"
            await asyncio.to_thread(grading.footage, seed, source)
            prepared = await asyncio.to_thread(director.prepare, seed, mode, model, voice)
            workspace = (
                grading.compact(source, app.font(), project=project)
                if compact
                else grading.edit(source, seed, app.font())
            )
            async with workspace as suite:
                row["stage"] = "connect"
                async with suite.session(pace=row["pace"]) as session:
                    if take:
                        await take.open_video(suite, session)
                    await session.connect([grading.grant(suite.surface)])
                    await asyncio.sleep(0.18)
                    with Witness() as witness:
                        audience = Audience(suite, witness)
                        done = threading.Event()
                        reader = asyncio.create_task(
                            asyncio.to_thread(gradescore.sample, suite.surface, done, history)
                        )
                        try:
                            async with director.Direction(
                                session, row, prepared, take=take
                            ) as person:
                                await person.direct(audience)
                        finally:
                            done.set()
                            await reader
                            row["trace"] = [asdict(e) for e in session.trace.snapshot()]
                            row["cue_clean"] = audience.clean
                            row["cue_checks"] = audience.stats
                            measure(row, history)
                    row["inputs"] = gradescore.verify_events(
                        suite.driver, suite.surface, witness.events, row["handoff_ns"]
                    )
                row["stage"] = "save"
                if take:
                    await take.saving_video()
                if compact:
                    await grading.save_existing(suite, project)
                else:
                    await grading.save(suite, project)
                if take:
                    await take.video_saved()
            row["stage"] = "reopen"
            async with grading.reopened(project, seed, compact=compact) as (surface, driver):
                row["opened"] = gradescore.dial(driver, surface)
                reopened = gradescore.preview(driver, surface)
            row["stage"] = "render"
            row["output"] = await asyncio.to_thread(
                gradescore.compare, project, source, row["inputs"]["value"]
            )
            evaluate(row, audience.views, reopened)
    except Exception as e:
        row["failure"] = f"{row['stage']} {type(e).__name__}"
        inspect(row)
        if os.environ.get("AFTERTOUCH_DIAGNOSE") == "1":
            import traceback

            traceback.print_exc()
    row["trial_ms"] = (time.monotonic_ns() - started) / MS
    return row


def summarize(rows):
    return dict(
        system=system(),
        ip_filter=True,
        host="Kdenlive, Breeze Dark, 1410x741 window, private Xvfb, pixels only"
        if rows[0].get("compact")
        else "Kdenlive, Breeze Dark, 2048x1100 window, private Xvfb, pixels only",
        planner="Rules",
        speech="eSpeak NG, paced PCM through Vosk small en-us 0.15 commands, hands-free lab mode"
        if any(r["voice"] for r in rows)
        else None,
        scoring="XRecord, separate preview, bracketed optical cue, fresh process and every RGB frame against independent MLT render",
        attempts=len(rows),
        verified=sum(r["passed"] for r in rows),
        exact=sum(r["exact"] for r in rows),
        corrections=sum(r.get("correction") == "verified" for r in rows),
        obsolete=sum(r["obsolete"] for r in rows),
        wrong_early=sum(r["wrong_early"] for r in rows),
        rendered=sum(r.get("output", {}).get("matches", 0) for r in rows),
        metrics={
            k: quantiles(r.get(k) for r in rows)
            for k in (
                "onset_to_hold_ms",
                "onset_to_detection_ms",
                "detection_to_block_ms",
                "session_ms",
                "trial_ms",
            )
        },
        rows=[{k: v for k, v in r.items() if k not in ("trace", "commands")} for r in rows],
    )


async def series(options):
    app = application()
    rows = []
    options.output.mkdir(parents=True, exist_ok=False)
    for n in range(options.count):
        seed = options.start + n
        voice = VOICES[n % len(VOICES)] if options.mode != "typed" else None
        row = await run(
            app, seed, options.mode, options.model, voice=voice, compact=options.compact
        )
        print(
            "Result",
            seed,
            voice,
            row["stage"],
            row["passed"],
            row["exact"],
            row.get("failure", ""),
            flush=True,
        )
        (options.output / f"{seed}.json").write_text(json.dumps(row) + "\n")
        rows.append(row)
        (options.output / "summary.json").write_text(json.dumps(summarize(rows), indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start", type=int, default=6301)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--mode", choices=("typed", "speech", "switch"), default="typed")
    parser.add_argument("--model", type=Path)
    parser.add_argument(
        "--compact", action="store_true", help="Use the practice layout on 1440×900"
    )
    args = parser.parse_args()
    if args.mode != "typed" and not args.model:
        parser.error("Point --model at Vosk small en-us 0.15")
    asyncio.run(series(args))
