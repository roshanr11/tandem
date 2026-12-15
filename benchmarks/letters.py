"""Supersession, interruptible typing and exact local approval on a real rich-text editor."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sys
import time
from dataclasses import asdict
from pathlib import Path

from aftertouch.adapters.rules import Fault, Rules, Simulator
from aftertouch.session import Session, Settings
from aftertouch.timing import MS, Words
from aftertouch.types import Route
from lab.environment import app_environment, wait_until
from lab.letters import METHOD, desktop, draft, effect, expectation, grant

from .trials import inspect, quantiles, system


async def score(trial, **options):
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "lab.letterscore",
        str(trial.document),
        str(trial.audit),
        json.dumps(options),
        stdout=asyncio.subprocess.PIPE,
        env=app_environment(),
    )
    raw, _ = await child.communicate()
    if child.returncode:
        raise RuntimeError("Scorer unavailable")
    return json.loads(raw)


def record(session, trial, variant, start_ns, checks, doc, **data):
    trace = [asdict(e) for e in session.trace.snapshot()]
    row = dict(
        seed=trial.seed,
        variant=variant,
        checks=checks,
        document=doc,
        elapsed_ms=(time.monotonic_ns() - start_ns) / MS,
        passed=all(checks.values()) and doc["passed"],
        trace=trace,
        **data,
    )
    inspect(row)
    row["exact"] = row["passed"] and row["obsolete"] == 0
    row["trace"] = [e for e in trace if e["kind"] != "frame" or e["data"]["changed"]]
    return row


async def heading(seed, provisional=True):
    delay = random.Random(seed).uniform(0.32, 0.61)
    model = Simulator([Fault(), Fault(seconds=delay, ignore_cancel=True)], default=0.012)
    async with draft(seed) as trial:
        async with Session(
            desktop(trial.surface), model, consequence=effect, expectation=expectation
        ) as s:
            await s.connect([grant(trial.surface)])
            s.mic(True)
            t0 = time.monotonic_ns()
            show = await s.command("Show me Body")
            before = s.usage["requests"]
            old = asyncio.create_task(s.command("Make it bigger"))
            await wait_until(lambda: s.usage["requests"] > before)
            await asyncio.sleep(0.043)
            cue = time.monotonic_ns()
            if provisional:
                await s.hear(Words("limit", 1, "Actually", cue, cue, False))
                await asyncio.sleep(0.065)
                new = await s.hear(
                    Words("limit", 2, "Actually, only the heading.", cue, time.monotonic_ns(), True)
                )
            else:
                new = await s.command("Actually, just the heading")
            earlier = await old
            await wait_until(lambda: any(e.kind == "late" for e in s.trace.snapshot()))
            doc = await score(trial, kind="heading")
            checks = dict(
                cue=show.status == "shown",
                cancelled=earlier.status == "stopped",
                final=new.verified,
                late=model.late > 0,
            )
            return record(
                s,
                trial,
                "heading-voice" if provisional else "heading-text",
                t0,
                checks,
                doc,
                late_delay_ms=delay * 1000,
                correction_ms=(doc["first_heading_ns"] - cue) / MS
                if doc["first_heading_ns"]
                else None,
            )


async def typing(seed):
    async with draft(seed) as trial:
        async with Session(
            desktop(trial.surface), Rules(), consequence=effect, expectation=expectation
        ) as s:
            await s.connect([grant(trial.surface)])
            t0 = time.monotonic_ns()
            suffix = ", and a few spring flowers for the conservatory."
            sentence = asyncio.create_task(s.command('type "' + suffix + '"'))
            threshold = random.Random(seed).randint(2, 8)
            await wait_until(
                lambda: sum(e.kind == "dispatch" for e in s.trace.snapshot()) >= threshold
            )
            receipt = await asyncio.to_thread(s.brake_now, "stop")
            out = await s.finish_brake(receipt)
            edit = await sentence
            await asyncio.sleep(0.1)
            doc = await score(trial, kind="typing", requested=suffix)
            checks = dict(
                braked=out.status == "paused",
                interrupted=edit.status == "stopped",
                accounted=doc["edits"] == sum(e.kind == "dispatch" for e in s.trace.snapshot()),
            )
            return record(
                s,
                trial,
                "typing",
                t0,
                checks,
                doc,
                input_tail_ms=max(0, (doc["last_edit_ns"] - receipt.brake_ns) / MS)
                if doc["last_edit_ns"]
                else None,
            )


class MissingReview(Exception):
    """Keep the redacted timeline even if the review never opens."""

    def __init__(self, session, status):
        self.status = status
        self.trace = [asdict(event) for event in session.trace.snapshot()]
        stages = [e["kind"] for e in self.trace if e["kind"] != "frame"][-8:]
        failure = next(
            (e["data"]["failure"] for e in reversed(self.trace) if e["kind"] == "scope_lost"),
            None,
        )
        super().__init__(f"{status} (scope {failure}, stages {stages})")


async def request(s, messages, command):
    before = len(messages)
    task = asyncio.create_task(s.command(command))
    await wait_until(lambda: len(messages) > before or task.done())
    if len(messages) == before:
        result = await task
        raise MissingReview(s, result.status)
    return task, messages[-1]


async def approval(seed, route, revert=False):
    rng = random.Random(seed)
    change = rng.randint(560, 820)
    settings = Settings(route=Route.PIXEL if route == "button" else Route.AX)
    async with draft(seed, change_ms=change, revert=revert) as trial:
        async with Session(
            desktop(trial.surface), Rules(), settings, consequence=effect, expectation=expectation
        ) as s:
            reviews = []

            def update(kind, data):
                if kind == "review":
                    reviews.append(dict(data, ns=time.monotonic_ns()))

            s.on_update = update
            frame = await s.connect([grant(trial.surface)])
            start = time.monotonic_ns()
            suffix = rng.choice([", and tea!", ", and ice.", ",  and jam.", ', and "A".'])
            insert = await s.command('type "' + suffix + '"')
            emphasis = await s.command("Click Emphasis")
            old, first = await request(s, reviews, METHOD[route])
            await wait_until(lambda: old.done())
            expired = await old
            stale_accepted = s.answer(first["nonce"], True)
            if revert:
                await asyncio.sleep(0.51)
            # The changed-back case must invalidate too. We require a new
            # instruction and approval even if the address looks the same.
            fresh, second = await request(s, reviews, METHOD[route])
            replay_during = s.answer(first["nonce"], True)
            await asyncio.sleep(rng.uniform(0.047, 0.126))
            accepted_at = time.monotonic_ns()
            accepted = s.answer(second["nonce"], True)
            duplicate = s.answer(second["nonce"], True)
            new = await fresh
            again = s.answer(second["nonce"], True)
            await asyncio.sleep(0.08)
            doc = await score(
                trial,
                kind="review",
                route=route,
                suffix=suffix,
                revert=revert,
                accepted_ns=accepted_at,
                shown_ns=first["ns"],
                fresh_ns=second["ns"],
                approved=second["destination"],
            )
            payload = (
                f"Heading {frame.find('Heading').value:g} pt bold  ·  Body {frame.find('Body').value:g} pt  ·  Italic\n\n"
                + "Blue hour\nWe’ll bring ink, paper"
                + suffix
            )
            checks = dict(
                edit=insert.verified,
                formatting=emphasis.verified,
                preview_exact=first["payload"] == second["payload"] == payload,
                expired=expired.status == "held" and not stale_accepted,
                separate=first["nonce"] != second["nonce"] and not replay_during,
                switched=(first["destination"] == second["destination"]) == revert,
                accepted=accepted and new.verified,
                one_use=not duplicate and not again,
            )
            return record(
                s,
                trial,
                route + ("-reverted" if revert else "-changed"),
                start,
                checks,
                doc,
                approval_to_observation_ms=next(
                    (
                        (e.ns - accepted_at) / MS
                        for e in s.trace.snapshot()
                        if e.kind == "effect" and e.ns > accepted_at
                    ),
                    None,
                ),
            )


async def stopped(seed):
    async with draft(seed) as trial:
        async with Session(
            desktop(trial.surface), Rules(), consequence=effect, expectation=expectation
        ) as s:
            reviews = []
            s.on_update = lambda kind, data: reviews.append(data) if kind == "review" else None
            await s.connect([grant(trial.surface)])
            start = time.monotonic_ns()
            task, first = await request(s, reviews, METHOD["shortcut"])
            result = await s.stop()
            response = await task
            checks = dict(
                paused=result.status == "paused",
                stopped=response.status == "stopped",
                rejected=not s.answer(first["nonce"], True),
            )
            return record(s, trial, "stop-review", start, checks, await score(trial, kind="stop"))


async def run(seed, variant):
    if variant == "typing":
        return await typing(seed)
    if variant == "stop-review":
        return await stopped(seed)
    if variant.startswith("heading-"):
        return await heading(seed, variant == "heading-voice")
    return await approval(seed, variant.split("-")[0], variant.endswith("-reverted"))


VARIANTS = (
    "heading-voice",
    "heading-text",
    "typing",
    "stop-review",
    *(f"{key}-{suffix}" for key in METHOD for suffix in ("changed", "reverted")),
)


async def series(output: Path, count: int):
    await asyncio.to_thread(output.mkdir, parents=True, exist_ok=True)
    rows = []
    for seed in range(281, 281 + count):
        for variant in VARIANTS:
            try:
                async with asyncio.timeout(12):
                    row = await run(seed, variant)
            except MissingReview as err:
                row = dict(
                    seed=seed,
                    variant=variant,
                    exact=False,
                    passed=False,
                    trace=err.trace,
                    failure="review unavailable",
                    status=err.status,
                )
                inspect(row)
            except Exception as err:
                row = dict(seed=seed, variant=variant, exact=False, failure=type(err).__name__)
            (output / f"{seed}-{variant}.json").write_text(json.dumps(row) + "\n")
            row.pop("trace", None)
            print(seed, variant, row["exact"], row.get("failure", ""), flush=True)
            rows.append(row)
    summary = {}
    for variant in VARIANTS:
        group = [r for r in rows if r["variant"] == variant]
        summary[variant] = dict(
            n=len(group),
            exact=sum(r["exact"] for r in group),
            missing=sum("document" not in r for r in group),
            unwanted=sum(r.get("document", {}).get("unwanted", 0) for r in group),
            obsolete=sum(r.get("obsolete", 0) for r in group),
            elapsed_ms=quantiles(r.get("elapsed_ms") for r in group),
        )
    metrics = {
        k: quantiles(r.get(k) for r in rows)
        for k in ("approval_to_observation_ms", "correction_ms", "input_tail_ms")
    }
    (output / "summary.json").write_text(
        json.dumps(
            dict(
                system=system(),
                ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
                summary=summary,
                measurements=metrics,
                trials=rows,
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/letters"))
    parser.add_argument("--count", type=int, default=3)
    asyncio.run(series(**vars(parser.parse_args())))
