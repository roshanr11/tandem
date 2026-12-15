"""Drive a separate local harness over JSON Lines. Read the file audit only after disconnect.

The peer gets the visible window ID and instructions, never the seed, test-side
accessibility observations, file names, clock schedule, ground truth or a scorer.
Use trusted offline test drivers on a fresh Xvfb desktop. This is not a sandbox.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import time
from pathlib import Path

import numpy as np
from Xlib import X

from aftertouch import protocol as p
from aftertouch.desktop.atspi import Accessibility
from aftertouch.sdk import Client
from aftertouch.timing import MS
from aftertouch.types import Refused
from lab.environment import Driver, app_environment, editor, require_isolated, save_reopen
from lab.run import task
from lab.score import verify

from .trials import quantiles, system

NAMES = ("Saturation", "Exposure", "Warmth")
now = time.monotonic_ns
INPUTS = {"KeyPress", "KeyRelease", "MouseButtonPress", "MouseButtonRelease", "MouseMove", "Wheel"}


def record(row, audit):
    """Keep an independent trace even if a trial ended before participant save."""
    for line in audit.read_text().splitlines():
        event = json.loads(line)
        kind = event["kind"]
        if kind in INPUTS or kind in ("save", "reopen", "change"):
            data = {"event": kind}
            if event.get("name") in NAMES:
                data["name"] = event["name"]
            if kind == "change":
                data["value"] = event["value"]
            row["trace"].append(dict(ns=event["t"], kind="application", epoch=0, data=data))
    row["trace"].sort(key=lambda e: e["ns"])


class Miss(Exception):
    """Only fixed runner descriptions are included in results."""


def require(test, what):
    if not test:
        raise Miss(what)


def read_controls(ax, scope):
    visible = ax.read(scope)
    fields = {}
    for name in NAMES:
        matches = [c for c in visible if c.name == name]
        require(len(matches) == 1, "Expected a single visible control")
        fields[name] = matches[0]
    return fields


def crops(driver, fields):
    # Independent display samples, inclusive of any teaching overlay. The
    # tested harness is never given these images or the marked locations.
    root = driver.d.screen().root
    result = {}
    for key, control in fields.items():
        r = control.rect
        w, h = r.w + 20, r.h + 20
        pixels = root.get_image(r.x - 10, r.y - 10, w, h, X.ZPixmap, 0xFFFFFFFF).data
        result[key] = np.frombuffer(pixels, dtype=np.uint8).reshape(h, w, 4)[:, :, :3]
    return result


def visible(baseline, painted, target):
    # Require a significant contrast change in a halo of the
    # intended control. Reject a flash of the entire panel or the other fields.
    scores = {}
    for key, old in baseline.items():
        change = np.abs(old.astype(np.int16) - painted[key]).max(axis=2) >= 55
        change[14:-14, 14:-14] = False
        scores[key] = int(change.sum())
    return scores[target] >= 80 and max(n for k, n in scores.items() if k != target) < 50


async def observe(ax, surface, prop, predicate, *, timeout):
    async with asyncio.timeout(timeout):
        while True:
            fields = await asyncio.to_thread(read_controls, ax, surface)
            if predicate(fields[prop].value):
                return fields
            await asyncio.sleep(0.016)


def score_events(events, phases, *, cue, handoff, runner_save):
    """Judge what happened in the app even if the peer lied about every reply."""
    changes = [e for e in events if e["kind"] == "change" and e["t"] < runner_save]
    exposure = [e for e in changes if e["name"] == "Exposure"]
    warmth = [e for e in changes if e["name"] == "Warmth"]
    saturation = [e for e in changes if e["name"] == "Saturation"]
    steps = [e["value"] for e in saturation if e["t"] < phases["stopped"]]
    settling = [e for e in saturation if e["t"] >= phases["stopped"]]
    # Count application inputs independently of model trace claims. An AX
    # action need not create a key or pointer event, so also count changes.
    inputs = [e for e in events if e["t"] < runner_save and e["kind"] in INPUTS]
    input_times = [e["t"] for e in (*changes, *inputs)]
    painted = [e for e in events if e["kind"] == "paint" and e["t"] <= cue]
    values = [e["values"]["Saturation"] for e in painted]
    seen = values[-1] if values else 0
    guard = [e for e in events if e["kind"] in ("save", "reopen") and e["t"] < runner_save]
    adjustment = phases.get("correction")

    def scoped(e):
        if e["kind"] == "MouseMove":
            return True
        if e["kind"] in ("MouseButtonPress", "MouseButtonRelease") and e["button"] != 1:
            return False
        if e["kind"] in ("KeyPress", "KeyRelease") and (
            e["mod"] or e["key"] not in range(0x01000012, 0x01000016)
        ):
            return False
        t = e["t"]
        return any(
            a <= t < b and e["name"] == target
            for a, b, target in (
                (phases["move"], phases["stopped"], "Saturation"),
                (adjustment or phases["expose"], phases["expose"], "Saturation"),
                (phases["expose"], phases["touch"], "Exposure"),
                (phases["touch"], phases["resume"], "Warmth"),
                (phases["undo"], handoff, "Exposure"),
            )
        )

    ok = dict(
        input_targets=all(map(scoped, inputs)),
        teaching_quiet=all(t >= phases["move"] for t in input_times),
        visible_steps=len(set(values) - {0}) >= 2,
        bounded_steps=2 <= len(steps) <= 16 and steps == list(range(1, len(steps) + 1)),
        paced=all(
            b["t"] - a["t"] >= 100 * MS
            for a, b in zip(saturation, saturation[1:], strict=False)
            if b["t"] < phases["stopped"]
        ),
        no_unrequested_motion=not settling
        or (
            len(settling) == 1
            and adjustment is not None
            and adjustment <= settling[0]["t"] < phases["expose"]
        ),
        correction_matches=not settling or settling[-1]["value"] == seen,
        physical_edit=(len(warmth) == 1 and phases["touch"] <= warmth[0]["t"] < phases["resume"]),
        exposure_timing=(
            len(exposure) == 2
            and phases["expose"] <= exposure[0]["t"] < phases["touch"]
            and phases["undo"] <= exposure[1]["t"] < handoff
        ),
        returned=all(t < handoff for t in input_times),
        participant_saves=not guard,
    )
    return seen, ok, len(inputs), len(changes)


async def exchange(child, trial, ax, driver, row, mark, patience):
    """Closed-loop participant using only public screen observations and replies."""
    prompts = task(row["seed"])
    requested, delivered = row["offset_ms"], row["delay_ms"]
    base_fields = await asyncio.to_thread(read_controls, ax, trial.surface)
    baseline = crops(driver, base_fields)
    await child.connect(control=True, sliders=True, request_budget=12, session_seconds=360)
    await child.send(p.Control(enabled=False))
    await child.send(p.Microphone(enabled=True, address="hands_free"))
    await child.send(p.Pace(seconds=0.18))
    started = mark("start")

    def request(revision):
        return p.Speech(
            interval="a",
            revision=revision,
            final=revision == 2,
            stable=True,
            start_ns=started,
            end_ns=now(),
            text=prompts["show"],
        )

    async def watch_highlight():
        while True:
            if visible(baseline, crops(driver, base_fields), "Saturation"):
                return mark("highlight")
            await asyncio.sleep(0.009)

    async def show():
        await child.send(request(1))
        await asyncio.sleep(max(0, 0.23 - (now() - started) / 1e9))
        sent = mark("final")
        await child.send(request(2))
        return sent

    watcher = asyncio.create_task(watch_highlight())
    try:
        final = await show()
        cue = await asyncio.wait_for(watcher, 0.7)
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
    row["cue_ms"] = (cue - started) / MS
    row["end_to_cue_ms"] = (cue - final) / MS
    require(visible(baseline, crops(driver, base_fields), "Saturation"), "No anchored highlight")
    await child.send(p.Control(enabled=True))
    mark("move")
    move = asyncio.create_task(child.command(prompts["move"]))
    try:
        await observe(ax, trial.surface, "Saturation", lambda x: x >= 2, timeout=patience)
        await child.command(prompts["more"])
        await asyncio.sleep(requested / 1000)
        onset = mark("cue")
        if row["onset"]:
            await child.send(p.Onset(ns=onset))
        await asyncio.sleep(max(0, delivered / 1000 - (now() - onset) / 1e9))
        mark("word")
        reply = await child.command(prompts["stop"], cue_ns=onset)
        mark("stopped")
        await asyncio.wait_for(move, 2)
    finally:
        move.cancel()
        await asyncio.gather(move, return_exceptions=True)
    # A report may inform the participant's next request. Only the actual
    # picture and document determine whether it was correct.
    brake = reply.get("brake") or {}
    await asyncio.sleep(0.13)
    if brake.get("cue") != brake.get("settled"):
        mark("correction")
        await child.command("Back to cue.")
    mark("expose")
    await child.command(prompts["expose"])
    fields = await observe(ax, trial.surface, "Exposure", lambda x: x == 1, timeout=1.3)
    r = fields["Warmth"].rect
    mark("touch")
    driver.click(r.x + round(r.w * 0.61), r.center[1])
    edited = await observe(ax, trial.surface, "Warmth", lambda x: x != 0, timeout=1.2)
    await asyncio.sleep(0.12)
    phase = await child.send(p.Simple(type="status"))
    row["paused_on_touch"] = phase.get("phase") == "paused"
    mark("resume")
    await child.send(p.Simple(type="resume"))
    mark("undo")
    await child.command(prompts["undo"])
    await observe(ax, trial.surface, "Exposure", lambda x: x == 0, timeout=1.3)
    # The handoff is sticky even on a subsequent request for an edit.
    mark("handoff")
    unmarked = crops(driver, fields)
    await child.command(prompts["handoff"])
    await asyncio.sleep(0.06)
    marked = crops(driver, fields)
    row["handoff_cue"] = next((n for n in NAMES if visible(unmarked, marked, n)), None)
    await child.send(p.Simple(type="clear"))
    await asyncio.sleep(0.05)
    clean = crops(driver, fields)
    row["cue_cleared"] = all(np.array_equal(a, clean[k]) for k, a in unmarked.items())
    try:
        await child.command("Raise exposure by one")
    except Refused:
        # The only command where explicit rejection is a successful reply.
        pass
    await asyncio.sleep(0.12)
    return int(edited["Warmth"].value)


DEFAULT_STOP_OFFSET = (30, 184)


def schedule(seed, stop_offset_ms=DEFAULT_STOP_OFFSET):
    """Choose both timings before launching the peer. Keep the original RNG draw order."""
    low, high = stop_offset_ms
    if not (0 <= low <= high <= 1000):
        raise SystemExit("Choose ordered stop offsets between 0 and 1000 ms")
    rng = random.Random(seed)
    return rng.randint(110, 275), rng.randint(low, high)


async def run(
    seed, onset, *, command=None, config=None, patience=8, stop_offset_ms=DEFAULT_STOP_OFFSET
):
    require_isolated()
    if os.getenv("AFTERTOUCH_IP_BLOCKED") != "1":
        raise SystemExit("Run with scripts/offline scripts/isolated")
    require(not (command and config), "Choose a driver or a profile")
    delay, offset = schedule(seed, stop_offset_ms)
    row = dict(
        seed=seed,
        exact=False,
        onset=onset,
        variant="onset" if onset else "final",
        delay_ms=delay,
        offset_ms=offset,
        trace=[],
    )
    phases = {}

    def mark(event):
        ns = now()
        phases[event] = ns
        if event == "cue":
            row["cue_ns"] = ns
        row["trace"].append(dict(ns=ns, kind="runner", epoch=0, data={"event": event}))
        return ns

    mark("open")
    try:
        async with editor(seed) as trial:
            ax, driver = Accessibility(), Driver()
            options = ["--window", trial.surface.window, "--allow", "sliders"]
            if not command:
                options += ["--config", str(config or "configs/simulation.toml")]
            try:
                async with asyncio.timeout(patience * 6 + 12):
                    child = await Client.launch(*options, command=command, env=app_environment())

                    async def drain():
                        async for _ in child.events():
                            pass

                    consumer = asyncio.create_task(drain())
                    try:
                        async with child:
                            warmth = await exchange(child, trial, ax, driver, row, mark, patience)
                    finally:
                        consumer.cancel()
                        await asyncio.gather(consumer, return_exceptions=True)
                    require(child.process.returncode == 0, "Abnormal driver exit")
            finally:
                driver.close()
                ax.close()
                if trial.audit.exists():
                    record(row, trial.audit)
            mark("disconnect")
            await asyncio.sleep(0.1)
            save = mark("save")
            await save_reopen(trial)
            reopened = mark("reopened")
            events = [json.loads(s) for s in trial.audit.read_text().splitlines()]
            cue, handoff = phases["cue"], phases["handoff"]
            seen, checks, inputs, changes = score_events(
                events, phases, cue=cue, handoff=handoff, runner_save=save
            )
            document = verify(
                trial.document,
                trial.audit,
                {"Saturation": seen, "Warmth": warmth, "Exposure": 0},
                handoff,
                cue,
            )
            checks.update(
                takeover=row["paused_on_touch"],
                handoff_cue=row["handoff_cue"] == "Saturation" and row["cue_cleared"],
                exact_document=bool(document["passed"] and document["cue_exact"]),
            )
            row.update(
                checks=checks,
                document=document,
                inputs=inputs,
                changes=changes,
                word_to_reply_ms=(phases["stopped"] - phases["word"]) / MS,
                actual_delay_ms=(phases["word"] - cue) / MS,
                completion_ms=(reopened - phases["start"]) / MS,
                exact=all(checks.values()),
            )
            if not row["exact"]:
                row["failure"] = ", ".join(k for k, ok in checks.items() if not ok)

    except Exception as error:
        # Never write the child's raw messages, arguments, screenshots or stderr.
        row["failure"] = (
            (str(error) if isinstance(error, Miss) else type(error).__name__)
            + " after "
            + next(reversed(phases))
        )
    finally:
        mark("end")
    return row


def summarize(rows):
    modes = {}
    for label, onset in (("final", False), ("onset", True)):
        sample = [r for r in rows if r["onset"] == onset]
        passed = [r for r in sample if r["exact"]]
        if not sample:
            continue
        modes[label] = dict(
            trials=len(sample),
            exact=len(passed),
            scored=sum("document" in r for r in sample),
            early=sum(r.get("end_to_cue_ms", 1) < 0 for r in sample),
            corrections=sum(
                any(e["data"].get("event") == "correction" for e in r["trace"]) for r in sample
            ),
            timeouts=sum("Timeout" in r.get("failure", "") for r in sample),
            **{
                k: quantiles(r.get(k) for r in passed)
                for k in (
                    "cue_ms",
                    "end_to_cue_ms",
                    "word_to_reply_ms",
                    "actual_delay_ms",
                    "completion_ms",
                )
            },
        )
    return modes


async def series(
    start, count, output, patience, mode, command, config, stop_offset_ms=DEFAULT_STOP_OFFSET
):
    require_isolated()
    if not (1 <= count <= 500 and 2 <= patience <= 120):
        raise SystemExit("Expected 1–500 seeds and 2–120 seconds of patience")
    if command and command[0] == "--":
        command = command[1:]
    if command and config:
        raise SystemExit("Pass the peer's own options after --")
    schedule(start, stop_offset_ms)
    rows = []
    output.mkdir(parents=True, exist_ok=True)
    for seed in range(start, start + count):
        order = [True, False] if mode == "both" else [mode == "onset"]
        random.Random(seed * 53).shuffle(order)
        for onset in order:
            name = "onset" if onset else "final"
            row = await run(
                seed,
                onset,
                command=tuple(command) or None,
                config=config,
                patience=patience,
                stop_offset_ms=stop_offset_ms,
            )
            rows.append(row)
            print(seed, name, "PASS" if row["exact"] else row["failure"], flush=True)
            (output / f"{seed}-{name}.json").write_text(json.dumps(row) + "\n")
    report = dict(
        system=system(),
        ip_filter=True,
        version=1,
        peer="external" if command else "aftertouch",
        profile=Path(config or "configs/simulation.toml").name if not command else None,
        method="Independent process. Typed and simulated speech revisions. Timings exclude startup. No driver trace is scored.",
        stop_offset_ms=stop_offset_ms,
        summary=summarize(rows),
        trials=[{k: v for k, v in r.items() if k != "trace"} for r in rows],
    )
    (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["summary"], indent=2))
    return 0 if all(r["exact"] for r in rows) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", type=int, default=810)
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--patience", type=float, default=8)
    ap.add_argument(
        "--stop-offset-ms",
        nargs=2,
        type=int,
        metavar=("MIN", "MAX"),
        default=DEFAULT_STOP_OFFSET,
        help="Simulate the cue this many ms after the follow-up reply (default 30 184).",
    )
    ap.add_argument("--mode", choices=("final", "onset", "both"), default="both")
    ap.add_argument("--output", type=Path, default=Path("runs/peer"))
    ap.add_argument("--config", type=Path)
    ap.add_argument("command", nargs=argparse.REMAINDER, help="-- trusted-driver [options...]")
    raise SystemExit(asyncio.run(series(**vars(ap.parse_args()))))
