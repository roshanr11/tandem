"""Follow a film at its native speed. Score each round once and change the mark condition."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
import traceback
from dataclasses import asdict
from pathlib import Path

from Xlib import XK

from aftertouch.desktop.x11 import XDesktop
from aftertouch.labels import Follow
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.types import Control, Mark, Rect, Role, Route
from examples.referee import Referee, Scoring
from lab.environment import Driver, process, require_isolated, wait_until
from lab.reel import photograph
from lab.witness import Witness

from .driver import helper, milestone
from .trials import inspect, quantiles, system

RULES = (("mark only sun wins", "sun"), ("mark only moon wins", "moon"), ("mark only ties", "tie"))


class Header:
    def read(self, surface, image):
        w = image.width
        rect = Rect(
            surface.bounds.x + round(w * 0.469),
            surface.bounds.y + round(w * 0.038),
            round(w * 0.056),
            round(w * 0.079),
        )
        return (Control("Round", Role.LABEL, rect, ref="round"),)


async def trial(seed, trace, poster=None):
    require_isolated()
    width = (640, 800, 960)[seed // 3 % 3]
    first, later = RULES[seed % 3], RULES[(seed + 1 + seed // 9 % 2) % 3]
    change = 4 if seed % 2 else 9
    requests = [first[1]] * change + [later[1]] * (9 - change)
    milestone(trace, "generate")
    with tempfile.TemporaryDirectory(prefix="aftertouch-rounds-") as directory:
        root = Path(directory)
        path, journal = root / "film.mp4", root / "screen.jsonl"
        manifest = await helper("lab.versus", path, "--seed", seed)
        milestone(trace, "open")
        labels = []
        totals = {"sun": 0, "moon": 0, "tie": 0}
        example = None
        async with process(
            sys.executable, "-m", "lab.playback", str(path), str(journal), "--width", str(width)
        ) as surface:
            operator = Driver()
            try:
                operator.focus(surface)
                space = operator.d.keysym_to_keycode(XK.string_to_keysym("space"))
                desktop = XDesktop([surface], pixel_only=True, visual=Header())
                plan = Follow(surface.bounds, Referee(), frozenset(totals), RULES, count=9, fps=14)
                settings = Settings(fps=18, route=Route.PIXEL, lease_seconds=25)
                with Witness() as witness:
                    async with Session(desktop, Scoring(), settings) as session:
                        frame = await session.connect([Grant(surface, follow=plan)])
                        header = frame.find("Round")

                        def update(kind, data):
                            nonlocal example
                            if kind != "label":
                                return
                            ns = time.monotonic_ns()
                            totals[data["value"]] += 1
                            caption = f"Sun {totals['sun']}–{totals['moon']} Moon"
                            if data["marked"]:
                                caption += " ★"
                            desktop.overlay.draw(
                                Mark(
                                    surface,
                                    header.rect,
                                    caption,
                                    tint="gold" if data["marked"] else "mint",
                                    owner=header.identity,
                                )
                            )
                            # Read actual display pixels outside the model's window capture.
                            actual = photograph(operator, surface.bounds)
                            visible = time.monotonic_ns()
                            crop = actual.crop((0, 0, width, round(width * 0.14)))
                            colors = dict(
                                (color, count) for count, color in crop.getcolors(1000000)
                            )
                            labels.append(
                                dict(
                                    data,
                                    ns=ns,
                                    visible_ns=visible,
                                    gold=colors.get((255, 210, 127), 0) >= 1200,
                                    mint=colors.get((145, 235, 214), 0) >= 1200,
                                )
                            )
                            if poster and data["marked"] and example is None:
                                example = actual

                        session.on_update = update
                        try:
                            milestone(trace, "start")
                            active = asyncio.create_task(session.command(first[0]))
                            await wait_until(
                                lambda: (
                                    any(e.kind == "label_read" for e in session.trace.snapshot())
                                    or active.done()
                                )
                            )
                            operator.key("space")
                            if change < 9:
                                await wait_until(lambda: len(labels) >= change or active.done(), 18)
                            statuses = []
                            if change < 9 and len(labels) == change and not active.done():
                                milestone(trace, "change", after=change)
                                new = asyncio.create_task(session.command(later[0]))
                                statuses.append((await active).status)
                                active = new
                            result = await active
                            statuses.append(result.status)
                            await wait_until(
                                lambda: journal.exists() and "finished" in journal.read_text(), 25
                            )
                            held = session.teaching and not session.gate.enabled
                        finally:
                            trace.extend(asdict(e) for e in session.trace.snapshot())
                    cleared = desktop.overlay.mark is None
            finally:
                operator.close()
        if example is not None:
            example.save(poster)
        payload = dict(
            segments=manifest["segments"],
            labels=labels,
            requests=requests,
            inputs=[asdict(e) for e in witness.events],
            space=space,
        )
        score = await helper("lab.versusscore", journal, stdin=json.dumps(payload).encode())
        for event in witness.events:
            trace.append(dict(ns=event.ns, kind="witness", epoch=0, data=dict(event=event.kind)))
        trace.sort(key=lambda e: e["ns"])
        milestone(trace, "score", passed=score["exact"])
        operations = [e for e in trace if e["kind"] == "dispatch"]
        events = [e for e in trace if e["kind"] == "label"]
        passed = (
            score["exact"]
            and len(events) == 9
            and not operations
            and held
            and cleared
            and statuses == (["observed"] if change == 9 else ["stopped", "observed"])
        )
        row = dict(
            seed=seed,
            width=width,
            variant="shapes",
            score=score,
            requests=requests,
            labels=labels,
            statuses=statuses,
            message=result.message,
            read_only=held,
            changed=change < 9,
            cleared=cleared,
            dispatched=len(operations),
            passed=passed,
            reads=sum(e["kind"] == "label_read" for e in trace),
            late=sum(e["kind"] == "label_late" for e in trace),
            trace=trace,
        )
        inspect(row)
        row["exact"] = passed and not row["obsolete"]
        return row


async def run(output, count, start, poster=None):
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for seed in range(start, start + count):
        trace = []
        try:
            async with asyncio.timeout(45):
                row = await trial(seed, trace, poster if seed == start else None)
        except Exception as exc:
            traceback.print_exc()
            milestone(trace, type(exc).__name__)
            row = dict(
                seed=seed,
                variant="shapes",
                exact=False,
                failure=type(exc).__name__,
                trace=sorted(trace, key=lambda e: e["ns"]),
            )
        (output / f"{seed}.json").write_text(json.dumps(row) + "\n")
        print(
            "TRIAL",
            seed,
            row["exact"],
            row.get("statuses", row.get("failure")),
            row.get("message"),
            row.get("score", {}).get("checks"),
            flush=True,
        )
        row.pop("trace")
        for item in row.get("labels", ()):
            item.pop("ns")
            item.pop("visible_ns")
        rows.append(row)
    scores = [r["score"] for r in rows if "score" in r]
    summary = dict(
        system=system(),
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        task="Live rock, paper, scissors. Mark only a chosen result. Change after round four on odd seeds.",
        presentation="ffmpeg H.264, Qt at 25 fps, XComposite 18 fps, local shape reader at up to 14 fps",
        attempts=count,
        exact=sum(r["exact"] for r in rows),
        incomplete=count - len(scores),
        revised=sum(r["exact"] and r["changed"] for r in rows),
        replays=sum(s["replays"] for s in scores),
        observations=sum(len(r.get("labels", [])) for r in rows),
        requested=sum(s["wanted"] for s in scores),
        notes=sum(s["marks"] for s in scores),
        inputs=sum(r.get("dispatched", 0) for r in rows),
        reads=sum(r.get("reads", 0) for r in rows),
        reveal_to_visible_ms=quantiles(ms for s in scores for ms in s["reveal_to_visible_ms"]),
        trials=rows,
    )
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path, default=Path("runs/versus"))
    ap.add_argument("--start", type=int, default=901)
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--poster", type=Path, help="Save one synthetic marked frame for inspection")
    asyncio.run(run(**vars(ap.parse_args())))
