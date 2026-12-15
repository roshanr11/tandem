"""Exercise the practice bar with continuous audio through a private PortAudio device.

Use scripts/offline scripts/isolated. The operator connects and enables editing
and speech through normal widgets. A separate speaker thread delivers audio in
real time. No calls to a command, decoder or speech injection API by the driver.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

from aftertouch.config import Profile
from aftertouch.timing import MS
from lab.audio import synthesize
from lab.environment import Driver, editor, save_reopen, wait_until
from lab.loopback import microphone
from lab.studio import Desk, application

from .trials import inspect, quantiles, system
from .voice import HELD_OUT, VOICES

# Named mode is the default. Stop, settle and disconnect always work without a name.
PHRASES = {
    "guide": "show me saturation",
    "start": "turn it up slowly",
    "extend": "keep going",
    "there": "there",
    "exposure": "raise exposure by one",
    "resume": "resume now",
    "undo": "restore exposure",
    "handoff": "hand it back",
    "leave": "disconnect",
}


def recordings(voice, hands_free, coached, brief):
    phrases = {**PHRASES, "fresh": "raise saturation slowly"}
    if coached:
        phrases.update(
            fresh="bring it up slowly", exposure="increase exposure by one", correct="back to cue"
        )
    if brief:
        phrases["extend"] = "a bit more" if hands_free else "more"
    return {
        name: synthesize(
            ("" if hands_free or name in {"there", "leave"} else "after touch ") + phrase, voice
        )
        for name, phrase in phrases.items()
    }


def measure(row, session):
    events = session.trace.snapshot()
    row["trace"] = [asdict(event) for event in events]
    row["packets"] = sum(event.kind == "mic" for event in events)
    row["posts"] = sum(event.kind == "dispatch" for event in events)
    if "there" not in row["source_ns"]:
        return
    source = row["source_ns"]["there"]
    relevant = [e for e in events if e.ns >= source]
    hold = next((e for e in relevant if e.kind == "speech_hold"), None)
    brake = next((e for e in relevant if e.kind == "brake" and e.data["reason"] == "there"), None)
    if hold:
        row["onset_to_hold_ms"] = (hold.ns - source) / MS
        row["fifo_to_hold_ms"] = (hold.ns - row["fifo_ns"]["there"]) / MS
        row["estimated_onset_to_hold_ms"] = hold.data["onset_to_hold_ms"]
    if brake:
        row["onset_to_detection_ms"] = (brake.data["received_ns"] - source) / MS
        row["detection_to_block_ms"] = brake.data["latency_ms"]


async def attempt(app, device, model, seed, voice, pcm, hands_free, repeat):
    desk = Desk(app, model=model)
    user = Driver()
    row = dict(
        seed=seed,
        variant="phrases" if hands_free else "name",
        voice=voice,
        passed=False,
        source_ns={},
        fifo_ns={},
        repeated=False,
        delivered=[],
        stage="open",
    )
    seen = row["source_ns"]
    async with editor(seed, staged=True) as trial:
        task = asyncio.create_task(desk.practice(trial, Profile()))
        source = None
        try:
            await wait_until(lambda: desk.pump is not None)
            bar = desk.panel

            def click(widget):
                pos = widget.mapToGlobal(widget.rect().center())
                user.click(pos.x(), pos.y())

            async def say(name, check, *, limit=6):
                row["stage"] = name
                seen[name], row["fifo_ns"][name] = await device.play(pcm[name])
                await wait_until(
                    lambda: (
                        task.done()
                        or check()
                        or source.failure
                        or (repeat and name == "start" and "Please repeat" in bar.last_note)
                    ),
                    limit,
                )
                if repeat and name == "start" and "Please repeat" in bar.last_note:
                    # An additional user utterance, allowed only after the
                    # refusal is visible. The original audio is never retried.
                    row["repeated"] = True
                    await asyncio.sleep(0.25)
                    seen["fresh"], row["fifo_ns"]["fresh"] = await device.play(pcm["fresh"])
                    await wait_until(lambda: task.done() or check() or source.failure, limit)
                if not check():
                    raise AssertionError("Session ended early")
                row["delivered"].append(name)

            await wait_until(bar.delegate.hasFocus)
            user.key("space")
            await wait_until(lambda: desk.attached)
            s = desk.session
            if hands_free:
                click(bar.options)
                await wait_until(bar.settings.isVisible)
                click(bar.hands_free)
                await wait_until(bar.hands_free.isChecked)
                click(bar.options)
                await wait_until(lambda: not bar.settings.isVisible())
            row["stage"] = "microphone"
            click(bar.mic)
            await wait_until(lambda: desk.voice and bar.mic.live and not desk.loading, 8)
            source = desk.voice
            await asyncio.sleep(0.5)
            await say("guide", lambda: s.desktop.overlay.mark and "Highlighted" in bar.last_note)
            row["teaching_clean"] = not any(e.kind == "dispatch" for e in s.trace.snapshot())
            click(bar.delegate)
            await wait_until(lambda: s.gate.enabled)
            await say("start", lambda: s.actions.moving and s.actions.moving.after >= 2)
            await say("extend", lambda: "Continuing briefly" in bar.last_note)
            await asyncio.sleep(0.18 + 0.017 * (seed % 4))
            await say("there", lambda: "held at" in bar.last_note and not s.gate.paused)
            # A word may trigger a brake on a partial. Allow time for the tail
            # and a natural endpoint. There is no decoder reset by the test.
            await asyncio.sleep(0.74)
            if "correct" in pcm and (
                "Restore cue" in bar.hint.text() or "earlier sample" in bar.hint.text()
            ):
                row["offered"] = True
                await say(
                    "correct",
                    lambda: (
                        "Saturation back to" in bar.last_note
                        or "Saturation already at" in bar.last_note
                    ),
                )
            after_hold = await s.obs.fresh()
            saturation = int(after_hold.find("Saturation").value)
            await say("exposure", lambda: "Exposure 0" in bar.last_note)
            row["stage"] = "takeover"
            warmth = (await s.obs.fresh()).find("Warmth").rect
            user.click(warmth.x + round(0.59 * warmth.w), warmth.center[1])
            await wait_until(lambda: s.gate.paused and bar.active == "paused")
            await asyncio.sleep(0.28)
            await say("resume", lambda: bar.active == "listening" and not s.gate.paused)
            expected = {
                "Saturation": saturation,
                "Exposure": 0,
                "Warmth": int((await s.obs.fresh()).find("Warmth").value),
            }
            await say("undo", lambda: "Exposure back to" in bar.last_note)
            await say("handoff", lambda: not s.gate.enabled and "restored" in bar.last_note)
            handoff = time.monotonic_ns()
            await say("leave", task.done)
            await task
            row["stage"] = "save"
            row["off"] = s.muted and not s.grants and source.terminated and source.device is None
            await save_reopen(trial)
            score = await asyncio.to_thread(
                subprocess.check_output,
                [
                    sys.executable,
                    "-m",
                    "lab.score",
                    str(trial.document),
                    str(trial.audit),
                    json.dumps(expected),
                    str(handoff),
                    str(seen["there"]),
                ],
                text=True,
            )
            row["document"] = json.loads(score)
            row["total_ms"] = (time.monotonic_ns() - seen["guide"]) / MS
            row["stage"] = "scored"
            row["passed"] = row["document"]["passed"] and row["off"] and row["teaching_clean"]
        except (AssertionError, TimeoutError, OSError, ValueError) as exc:
            row["failure"] = f"{row['stage']} {type(exc).__name__}"
            if source:
                row["mic_failed"] = source.failure
                row["wrong_final"] = desk.panel.transcript != PHRASES.get(row["stage"])
        finally:
            desk.action("leave")
            await task
            if desk.session:
                measure(row, desk.session)
            user.close()
    inspect(row)
    if not row["exact"] and "failure" not in row:
        row["failure"] = "check saved state and cue time"
    return row


async def series(args, device):
    app = application()
    args.output.mkdir(parents=True, exist_ok=True)
    rows = []
    choices = HELD_OUT if args.held_out else VOICES
    cache = {}
    for i in range(args.count):
        seed = args.start + i
        voice = choices[i % len(choices)]
        if voice not in cache:
            cache[voice] = await asyncio.to_thread(
                recordings, voice, args.hands_free, args.coached, args.brief
            )
        row = await attempt(
            app, device, args.model, seed, voice, cache[voice], args.hands_free, args.repeat_overlap
        )
        print(seed, voice, row["exact"], row["stage"], row.get("fifo_to_hold_ms"), flush=True)
        rows.append(row)
        (args.output / f"{seed}.json").write_text(json.dumps(row) + "\n")
    summary = dict(
        system=system(),
        local_only=True,
        ASR="Vosk small en-us 0.15, practice window",
        source="eSpeak NG to PulseAudio pipe source, ALSA pulse plugin, PortAudio",
        name_required=not args.hands_free,
        coached=args.coached,
        brief=args.brief,
        cue_offers=sum(bool(r.get("offered")) for r in rows),
        cue_answers=sum("correct" in r["delivered"] for r in rows),
        seed=args.start,
        attempts=len(rows),
        reopened=sum(r.get("document", {}).get("passed", False) for r in rows),
        exact=sum(r["exact"] for r in rows),
        obsolete=sum(r["obsolete"] for r in rows),
        feeds=device.blocks,
        max_feed_lag_ms=device.lag_ns / MS,
        max_speech_lag_ms=device.speech_lag_ns / MS,
        prompt_recovery=args.repeat_overlap,
        repetitions=sum(r["repeated"] for r in rows),
        metrics={
            k: quantiles(r.get(k) for r in rows)
            for k in (
                "fifo_to_hold_ms",
                "estimated_onset_to_hold_ms",
                "onset_to_hold_ms",
                "onset_to_detection_ms",
                "detection_to_block_ms",
                "total_ms",
            )
        },
        rows=[
            {
                k: r.get(k)
                for k in (
                    "seed",
                    "voice",
                    "stage",
                    "packets",
                    "posts",
                    "exact",
                    "off",
                    "teaching_clean",
                    "failure",
                    "mic_failed",
                    "offered",
                    "repeated",
                    "fifo_to_hold_ms",
                )
            }
            for r in rows
        ],
    )
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--start", type=int, default=9801)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--hands-free", action="store_true")
    parser.add_argument("--held-out", action="store_true")
    parser.add_argument("--repeat-overlap", action="store_true")
    parser.add_argument("--brief", action="store_true", help="Use a shorter continuation request")
    parser.add_argument(
        "--coached",
        action="store_true",
        help="Alternate wording and a spoken correction if offered",
    )
    with microphone() as source:
        asyncio.run(series(parser.parse_args(), source))
