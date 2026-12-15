"""Give each spoken pronoun a human pointer position on the real board."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from dataclasses import asdict
from pathlib import Path

from aftertouch.adapters.rules import Rules
from aftertouch.desktop.x11 import XDesktop
from aftertouch.session import Session, Settings
from aftertouch.timing import MS, WordCue, Words
from aftertouch.types import Op, Proposal, Route
from lab.boardtasks import expectation, locations, permission
from lab.environment import Driver, wait_until

from .pointer import board, external
from .trials import inspect, quantiles, system


class PointingPlanner(Rules):
    async def propose(self, request):
        if request.instruction.startswith("Hover"):
            return Proposal(op=Op.POINT, target="Map")
        return await super().propose(request)


def verify(f, p, c):
    if p.op == Op.DRAG:
        return expectation(f, p, c)
    return None


async def run(seed, variant="two"):
    async with board(seed) as trial:
        desk = XDesktop([trial.surface])
        async with Session(
            desk, PointingPlanner(), Settings(route=Route.PIXEL), expectation=verify
        ) as s:
            start = await s.connect([permission(trial.surface)])
            s.mic(True)
            # The participant owns the mouse during selection and explicitly
            # returns control. The agent has no way to grant itself this return.
            s.set_control(False)
            a, b = locations(start)
            driver = Driver()
            spoken = []
            then = time.monotonic_ns()
            try:
                for word, xy in (("that", a), ("there", b)):
                    await s.obs.fresh(after_ns=time.monotonic_ns())
                    if variant != "single" or word != "there":
                        point = trial.surface.to_screen(xy)
                        driver.move(*point)
                        await wait_until(
                            lambda pt=point: any(
                                e.human and e.point == pt for e in s.timeline.pointers
                            )
                        )
                    spoken.append(WordCue(word, time.monotonic_ns()))
                    await asyncio.sleep(0.065)
            finally:
                driver.close()
            if variant == "reversed":
                spoken.reverse()
            # Resolve and preview while the human still owns the pointer.
            # A delayed transcript crossing the change of control cannot act.
            phrase = "Move that there"
            voice = Words("move", 1, phrase, then, time.monotonic_ns(), True, tuple(spoken))
            preview = await s.hear(voice)
            prepared_without_input = not any(e.kind == "dispatch" for e in s.trace.snapshot())
            s.set_control(True)
            c = start.find("Map").rect.center
            hover = await s.command("Hover over Map")
            await wait_until(lambda: any(not e.human and e.point == c for e in s.timeline.pointers))
            if variant == "changed":
                # A visible edit after both words invalidates the saved geometry.
                await s.command("Raise Size by two")
            stop = time.monotonic_ns()
            before = len(s.trace.events)
            # Fresh submit by the trusted participant, retaining only the
            # timed human references. Re-ground from the live view at submit.
            out = await s.command(phrase, cues=voice.cues)
            events = s.trace.snapshot()[before:]
            hands = [e.point for e in s.timeline.pointers if e.human]
            agent = [e.point for e in s.timeline.pointers if not e.human]
            controls = sum(e.kind == "dispatch" for e in events)
            result = {
                "seed": seed,
                "variant": variant,
                "result": out.status,
                "preview": preview.status,
                "prepared_without_input": prepared_without_input,
                "time_ms": (time.monotonic_ns() - stop) / MS,
                "positions": {"a": a, "b": b, "c": start.surface.local(c)},
                "human": len(hands),
                "agent": len(agent),
                "trace": [asdict(e) for e in s.trace.snapshot() if e.kind != "frame"],
            }
            score = await external(trial, "drag", 0)
            result["document"] = score
            if variant == "two":
                result["passed"] = bool(
                    prepared_without_input
                    and preview.status == "held"
                    and hover.verified
                    and out.verified
                    and score["passed"]
                    and c in agent
                    and c not in hands
                )
            else:
                result["passed"] = bool(
                    prepared_without_input
                    and out.status in ("question", "held", "ignored")
                    and not controls
                    and not score["counts"].get("place")
                )
            inspect(result)
            result["exact"] = result["passed"] and not result["obsolete"]
            return result


async def series(output: Path, count: int):
    await asyncio.to_thread(output.mkdir, exist_ok=True, parents=True)
    rows = []
    for seed in range(211, 211 + count):
        for variant in ("two", "single", "changed", "reversed"):
            try:
                async with asyncio.timeout(10):
                    record = await run(seed, variant)
            except Exception as e:
                record = {
                    "seed": seed,
                    "variant": variant,
                    "exact": False,
                    "failure": type(e).__name__,
                }
            (output / f"{seed}-{variant}.json").write_text(json.dumps(record) + "\n")
            record.pop("trace", None)
            rows.append(record)
            print(seed, variant, record.get("result"), record["exact"], flush=True)
    summary = {}
    for variant in sorted({r["variant"] for r in rows}):
        group = [r for r in rows if r["variant"] == variant]
        summary[variant] = {
            "n": len(group),
            "exact": sum(r["exact"] for r in group),
            "time_ms": quantiles(r.get("time_ms") for r in group),
        }
    (output / "summary.json").write_text(
        json.dumps(
            {
                "system": system(),
                "ip_filter": os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
                "summary": summary,
                "trials": rows,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/pointing"))
    parser.add_argument("--count", type=int, default=5)
    asyncio.run(series(**vars(parser.parse_args())))
