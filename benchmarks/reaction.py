"""Randomized visible target, changed intention, late layout and duplicate-label benchmark.

Run in ./scripts/isolated. Participant timing and planner delay are simulated.
The window, paint, control activation and saved palette are real.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from aftertouch.adapters.rules import Simulator
from aftertouch.desktop.x11 import XDesktop
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.timing import MS, Words
from aftertouch.types import Op, Role, Route
from lab.environment import Driver, Trial, app_environment, process

from .trials import inspect, quantiles, system

# Public task vocabulary and output oracle. Never sent to the planner.
SWATCHES = {
    "Fern": "#41765C",
    "Lagoon": "#16787D",
    "Poppy": "#CF5233",
    "Cobalt": "#214B93",
    "Plum": "#773F68",
    "Ochre": "#CD9325",
}
VARIANTS = ("serial", "concurrent", "early", "prepared", "direct")
SITUATIONS = ("still", "moving", "correction", "duplicate", "late")


def task(seed, situation):
    rng = random.Random(seed + 742)
    delay = rng.uniform(0.22, 0.29)
    goal, old = rng.sample(list(SWATCHES), 2)
    verb = rng.choice(("Choose", "Click", "Press", "Tap"))
    final = f"{verb} {goal}"
    partial = f"{verb} {old}" if situation == "correction" else final
    if situation == "late":
        partial = verb
    if situation == "correction":
        final = f"Actually, {final}"
    end = rng.randint(785, 899)
    change = 0
    if situation in ("moving", "duplicate"):
        change = rng.randint(553, 691)
    elif situation == "late":
        change = end + rng.randint(75, 117)
    return dict(partial=partial, final=final, target=goal, shift=change, delay=delay, final_ms=end)


@asynccontextmanager
async def proof(seed, spec, situation):
    with tempfile.TemporaryDirectory(prefix="pigment-") as folder:
        doc = Path(folder) / "proof.json"
        audit = Path(folder) / "inputs.jsonl"
        async with process(
            sys.executable,
            "-m",
            "lab.proof",
            str(doc),
            str(audit),
            "--seed",
            str(seed),
            "--shift",
            str(spec["shift"]),
            *(["--duplicate", spec["target"]] if situation == "duplicate" else []),
        ) as surface:
            yield Trial(doc, audit, surface, seed)


def expectation(frame, p, c):
    if p.op == Op.CLICK and c and c.role == Role.BUTTON:

        def selected(after):
            button = after.find(c.name, Role.BUTTON)
            return bool(
                button
                and button.checked is True
                and after.digest != frame.digest
                and after.find("Clear " + c.name, Role.BUTTON)
            )

        return selected
    return None


async def score(trial, **spec):
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "lab.proofscore",
        str(trial.document),
        str(trial.audit),
        json.dumps(spec),
        stdout=asyncio.subprocess.PIPE,
        env=app_environment(),
    )
    raw, _ = await proc.communicate()
    if proc.returncode:
        raise RuntimeError("Scoring unavailable")
    return json.loads(raw)


async def wait_for(t0, ms):
    await asyncio.sleep(max(0, (t0 + ms * MS - time.monotonic_ns()) / 1e9))


async def run(seed, situation, variant):
    spec = task(seed, situation)
    async with proof(seed, spec, situation) as trial:
        planner = Simulator(default=spec["delay"])
        settings = Settings(
            serial=variant == "serial",
            early=variant in ("prepared", "direct", "early"),
            reuse_drafts=variant in ("prepared", "direct"),
            request_budget=4,
            route=Route.PIXEL if variant == "direct" else Route.AX,
        )
        host = XDesktop([trial.surface])
        async with Session(host, planner, settings, expectation=expectation) as s:
            await s.connect(
                [
                    Grant(
                        trial.surface,
                        control=True,
                        disposable=True,
                        approved_controls=frozenset(SWATCHES),
                        follow_layout=frozenset(SWATCHES),
                    )
                ]
            )
            # A participant starts the timer after cold accessibility
            # registration, while the assistant is in teaching mode.
            s.set_control(False)
            d = Driver()
            try:
                d.focus(trial.surface)
                d.move(9, 5)
                d.key("F6")
                start = time.monotonic_ns()
            finally:
                d.close()
            await wait_for(start, 100)
            s.set_control(True)
            s.mic(True)
            await wait_for(start, 155)
            onset = time.monotonic_ns()
            await s.hear(
                Words("p", 1, spec["partial"], onset, onset, False), stable=situation != "late"
            )
            await wait_for(start, spec["final_ms"])
            final = time.monotonic_ns()
            outcome = await s.hear(Words("p", 2, spec["final"], onset, final, True))
            observed = time.monotonic_ns()
            # Allow a late application callback to expose a second activation.
            await asyncio.sleep(0.09)
            trace = [asdict(e) for e in s.trace.snapshot()]
            proposals = [
                e["ns"] for e in trace if e["kind"] == "proposal" and not e["data"]["partial"]
            ]
            cue_times = [e["ns"] for e in trace if e["kind"] == "cue" and e["data"]["early"]]
            doc = await score(
                trial,
                target=spec["target"],
                ink=SWATCHES[spec["target"]],
                situation=situation,
                onset_ns=onset,
                final_ns=final,
                arrived_ns=proposals[0] if proposals else 0,
            )
            posts = [e for e in trace if e["kind"] == "dispatch"]
            ambiguous = situation == "duplicate"
            status = (
                outcome.status in ("held", "question") and not posts
                if ambiguous
                else outcome.verified
            )
            row = dict(
                variant=variant,
                seed=seed,
                situation=situation,
                trace=trace,
                document=doc,
                status=outcome.status,
                passed=status and doc["passed"],
                requests=s.usage["requests"],
                cue_ns=final,
                verified_ms=(observed - onset) / MS if outcome.verified else None,
                reaction_ms=doc["visible_to_selection_ms"],
                end_ms=doc["final_to_selection_ms"],
                onset_ms=doc["onset_to_selection_ms"],
                early_ms=(cue_times[0] - onset) / MS if cue_times else None,
                proposals=len(proposals),
                model_delay_ms=spec["delay"] * 1000,
                posts=len(posts),
                reground=sum(e["kind"] == "reground" for e in trace),
                interrupted=sum(e["kind"] == "plan_retired" for e in trace),
                changed_cue=sum(e["kind"] == "cue_moved" for e in trace),
                dropped_drafts=sum(e["kind"] == "draft_changed" for e in trace),
                early_posts=sum(e["ns"] < final for e in posts),
                frames_during_speech=sum(
                    e["kind"] == "frame" and onset < e["ns"] < final for e in trace
                ),
            )
            inspect(row)
            # A retracted cue is a cost. Report it separately from an unwanted edit.
            row["exact"] = row["passed"] and not row["obsolete"] and not row["early_posts"]
            return row


def summarize(rows):
    summary = {}
    for variant in dict.fromkeys(row["variant"] for row in rows):
        group = [r for r in rows if r["variant"] == variant]
        summary[variant] = dict(
            n=len(group),
            exact=sum(r["exact"] for r in group),
            missing=sum("document" not in r for r in group),
            wrong=sum(r.get("document", {}).get("wrong", 0) for r in group),
            repeated=sum(r.get("document", {}).get("repeated", 0) for r in group),
            **{
                key: sum(r.get(key, 0) for r in group)
                for key in (
                    "early_posts",
                    "obsolete",
                    "requests",
                    "frames",
                    "sent",
                    "early_cues",
                    "reground",
                    "interrupted",
                    "changed_cue",
                    "wrong_early",
                    "reused",
                    "dropped_drafts",
                    "frames_during_speech",
                )
            },
            **{
                key: quantiles(r.get(key) for r in group if r["exact"])
                for key in ("reaction_ms", "end_ms", "onset_ms", "early_ms", "verified_ms")
            },
            by_condition={
                condition: dict(
                    n=len(s),
                    exact=sum(r["exact"] for r in s),
                    end_ms=quantiles(r.get("end_ms") for r in s if r["exact"]),
                )
                for condition in SITUATIONS
                if (s := [r for r in group if r["situation"] == condition])
            },
        )
    return summary


async def series(output, count, start, variants, situations):
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for seed in range(start, start + count):
        order = [(v, t) for v in variants for t in situations]
        random.Random(seed).shuffle(order)
        for variant, situation in order:
            try:
                async with asyncio.timeout(12):
                    row = await run(seed, situation, variant)
            except Exception as error:
                row = dict(
                    variant=variant,
                    seed=seed,
                    situation=situation,
                    exact=False,
                    failure=type(error).__name__,
                )
            (output / f"{seed}-{variant}-{situation}.json").write_text(json.dumps(row) + "\n")
            row.pop("trace", None)
            print(
                seed,
                variant,
                situation,
                row["exact"],
                row.get("failure", row.get("status", "")),
                [k for k, v in row.get("document", {}).get("checks", {}).items() if not v],
                flush=True,
            )
            rows.append(row)
        result = dict(
            system=system(),
            ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
            summary=summarize(rows),
            trials=rows,
        )
        (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--count", type=int, default=5)
    ap.add_argument("--start", type=int, default=768)
    ap.add_argument("--variants", nargs="+", choices=VARIANTS, default=VARIANTS)
    ap.add_argument("--situations", nargs="+", choices=SITUATIONS, default=SITUATIONS)
    ap.add_argument("--output", type=Path, default=Path("runs/reaction"))
    asyncio.run(series(**vars(ap.parse_args())))
