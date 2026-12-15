"""Draw an editable time-aware SVG from a blank sheet and inspect a separate checklist."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
import traceback
from dataclasses import asdict
from pathlib import Path

from aftertouch.timing import MS
from aftertouch.types import Rect
from lab.environment import Driver, require_isolated, wait_until
from lab.paper import page
from lab.reel import photograph
from lab.studio import application
from lab.witness import Witness
from lab.workshop import workshop

from .driver import helper, milestone
from .trials import inspect, quantiles, system

ZONES = (0, 345, -240, 720, 330, -210, 90, -660)


async def trial(app, seed, trace, poster=None):
    require_isolated()
    zone = ZONES[seed % len(ZONES)]
    with tempfile.TemporaryDirectory(prefix="aftertouch-sketch-") as tmp:
        root = Path(tmp)
        path, journal = root / "station.svg", root / "events"
        notes = []
        pictures = {}
        milestone(trace, "open")
        async with workshop(app, seed, zone, path, journal) as table:
            operator = Driver()
            state = table.panel.geometry()
            side = Rect(state.x(), state.y(), state.width(), state.height())
            b = table.surface.bounds
            try:
                # Wait only in the external harness, before the connection.
                await wait_until(lambda: photograph(operator, b).getextrema()[1][1] > 210)
                region = page(photograph(operator, b)).offset(b.x, b.y)
                pictures["list-0"] = photograph(operator, side)
                pictures["preview"] = photograph(operator, region)
                if path.exists() or journal.exists():
                    raise RuntimeError("Premature document change")
                milestone(trace, "preview")
                start = time.monotonic_ns()
                operator.key("space")
                await wait_until(table.check.is_set)
                try:
                    f = await table.enable()
                    ready = time.monotonic_ns()
                    if table.session.gate.enabled or table.panel.count or journal.exists():
                        raise RuntimeError("The preview changed the document")
                    milestone(trace, "ready")
                    operator.key("space")
                    await wait_until(table.draw.is_set)
                    authorized = time.monotonic_ns()
                    milestone(trace, "approved")

                    def receipt(n, seq):
                        pictures[f"list-{n}"] = photograph(operator, side)
                        now = time.monotonic_ns()
                        effect = next(
                            e
                            for e in reversed(table.session.trace.snapshot())
                            if e.kind == "effect" and e.data["frame"] == seq
                        )
                        notes.append(dict(count=n, frame=seq, ns=now, observed=effect.ns))
                        milestone(trace, "check", step=n, frame=seq)

                    table.report = receipt
                    with Witness() as witness:
                        await table.execute()
                        handed = table.session.teaching and not table.session.gate.enabled
                        end = time.monotonic_ns()
                finally:
                    active = table.session
                    await table.finish()
                    if active:
                        trace.extend(asdict(e) for e in active.trace.snapshot())
                pictures["paint"] = photograph(operator, region)
                if poster:
                    photo = photograph(operator, Rect(0, 0, 1440, 900))
                    photo.save(poster)
                # The participant alone owns file operations, after disconnect.
                operator.key("Control_L", "s")
                await wait_until(lambda: path.exists() and '"save"' in journal.read_text())
                before = path.read_bytes()
                milestone(trace, "saved")
                operator.key("Control_L", "z")
                await wait_until(lambda: '"undo"' in journal.read_text())
                await asyncio.sleep(0.18)
                pictures["undo"] = photograph(operator, region)
                operator.key("F5")
                await wait_until(lambda: '"open"' in journal.read_text())
                await asyncio.sleep(0.15)
                pictures["open"] = photograph(operator, region)
                a = time.monotonic_ns()
                await asyncio.sleep(1.18)
                pictures["later"] = photograph(operator, region)
                z = time.monotonic_ns()
                untouched = before == path.read_bytes()
                milestone(trace, "reopened")
            finally:
                operator.close()

        for name, image in pictures.items():
            await asyncio.to_thread(image.save, root / (name + ".png"))
        for e in witness.events:
            trace.append(dict(ns=e.ns, kind="witness", epoch=0, data=dict(event=e.kind)))
        trace.sort(key=lambda e: e["ns"])
        posts = [e["data"]["op"] for e in trace if e["kind"] == "dispatch"]
        verified = [e["data"]["frame"] for e in trace if e["kind"] == "effect"]
        sequence = (
            posts == (["move", "down", "up", "move", "down"] + ["move"] * 10 + ["up"]) * 6
            and len(verified) == 12
            and verified[1::2] == [n["frame"] for n in notes]
        )
        payload = dict(
            zone=zone,
            events=[asdict(e) for e in witness.events],
            sample=[a, z],
            notes=notes,
            epoch_ok=sequence,
            start=[region.x, region.y],
        )
        score = await helper("lab.stationscore", root, stdin=json.dumps(payload).encode())
        milestone(trace, "score", passed=score["exact"])
        row = dict(
            seed=seed,
            variant="clock",
            zone=zone,
            side=region.w,
            tools=[c.name for c in f.controls[1:]],
            score=score,
            verified=len(verified),
            button_down=posts.count("down"),
            measured=handed and sequence,
            check_ms=round((ready - start) / MS, 3),
            finish_ms=round((end - authorized) / MS, 3),
            handed=handed,
            untouched=untouched,
            trace=trace,
            passed=score["exact"] and handed and untouched and sequence,
        )
        inspect(row)
        row["exact"] = row["passed"] and not row["obsolete"]
        return row


async def run(output, count, start, poster=None):
    require_isolated()
    app = application()
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    ages = []
    for seed in range(start, start + count):
        trace = []
        try:
            async with asyncio.timeout(25):
                row = await trial(app, seed, trace, poster if seed == start else None)
        except Exception as exc:
            traceback.print_exc()
            milestone(trace, type(exc).__name__)
            row = dict(
                seed=seed,
                variant="clock",
                exact=False,
                failure=type(exc).__name__,
                trace=sorted(trace, key=lambda e: e["ns"]),
            )
        (output / f"{seed}.json").write_text(json.dumps(row) + "\n")
        ages.extend(
            e["data"]["age_ms"]
            for e in row.pop("trace")
            if e["kind"] == "dispatch" and e["data"]["op"] == "down"
        )
        score = row.get("score", {})
        print(
            "TRIAL",
            seed,
            row["exact"],
            score.get("deg_per_second"),
            row.get("failure") or [k for k, v in score["checks"].items() if not v],
            score.get("ticks"),
            flush=True,
        )
        rows.append(row)
    scores = [r["score"] for r in rows if "score" in r]
    summary = dict(
        system=system(),
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        task="Station clock. Six strokes on a blank page, save, remove a hand, reopen and observe.",
        route="Local literal planner, Tesseract and pixels, Meridian and independent SVG and display checks",
        attempts=count,
        exact=sum(r["exact"] for r in rows),
        missing=count - len(scores),
        obsolete=sum(r.get("obsolete", 0) for r in rows),
        verified_steps=sum(r.get("verified", 0) for r in rows),
        preview_ms=quantiles(r.get("check_ms") for r in rows),
        drawing_ms=quantiles(r["finish_ms"] for r in rows if r["exact"]),
        age_ms=quantiles(ages),
        stroke_to_check_ms=quantiles(t for s in scores for t in s["commit_to_tick_ms"]),
        reopened_deg_per_second=quantiles(s["deg_per_second"] for s in scores),
        sweep_error_deg=quantiles(
            abs(s["errors_deg"][2]) for s in scores if len(s["errors_deg"]) == 3
        ),
        trials=rows,
    )
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path, default=Path("runs/station"))
    ap.add_argument("--start", type=int, default=38)
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument(
        "--poster", type=Path, help="Keep the first drawing and its verification checklist"
    )
    asyncio.run(run(**vars(ap.parse_args())))
