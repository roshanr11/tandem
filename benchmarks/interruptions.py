"""Actual desktop interruptions with public test words, then a fresh spoken edit.

The challenge set deliberately overrepresents difficult recordings. The seven
stop misses, six stray multi-word instructions and ten short continuations
are cases identified in earlier runs. This is a regression set, never a
population estimate. No recorded words or decoder text leave memory.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import time
from dataclasses import asdict
from pathlib import Path

from aftertouch.adapters.rules import Rules
from aftertouch.desktop.x11 import XDesktop
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.speech import VoskStream
from aftertouch.steering import Channel
from aftertouch.timing import MS
from lab.audio import synthesize
from lab.environment import editor, wait_until
from lab.stream import ClockedInput, MeteredVoice

from .listening import SHA256, corpus
from .trials import quantiles, system


def selection(archive):
    hard = {
        3659,
        3712,
        3734,
        3905,
        3933,
        3990,
        4063,
        16,
        49,
        2327,
        3282,
        3284,
        4442,
        2160,
        2234,
        2308,
        2314,
        2405,
        3034,
        3052,
        3202,
        3209,
        3237,
    }
    selected, extra = {}, {}
    for seed, label, pcm in corpus(archive, "check"):
        if seed in hard:
            selected[seed] = (label, pcm)
        elif (
            label in ("stop", "left", "down", "yes", "up") and len(extra.setdefault(label, [])) < 10
        ):
            extra[label].append((seed, (label, pcm)))
    if set(selected) != hard:
        raise ValueError("Public recordings changed")
    for label, items in extra.items():
        selected.update(items[: 9 if label == "stop" else 2])
    order = list(selected.items())
    random.Random(532).shuffle(order)
    return order


def score(audit, hold_ns, try_ns):
    """Read the private app audit only after the session has relinquished control."""
    events = [json.loads(line) for line in audit.read_text().splitlines()]
    changes = [e for e in events if e["kind"] == "change"]
    before = [e for e in changes if e["t"] < hold_ns]
    during = [e for e in changes if hold_ns <= e["t"] < try_ns]
    after = [e for e in changes if e["t"] >= try_ns]
    return dict(
        in_motion=bool(before) and all(e["name"] == "Saturation" for e in before),
        intervening=len(during),
        recovered=[(e["name"], e["value"]) for e in after] == [("Exposure", 1)],
        first_effect_ms=(after[0]["t"] - try_ns) / MS if after else None,
    )


async def trial(decoder, seed, label, pcm, clips, repeat):
    data = {"seed": seed, "task": label, "passed": False, "recovered": False}
    recovery = 0
    async with editor(seed) as window:
        desktop = XDesktop([window.surface])
        async with Session(desktop, Rules(), Settings(pace=0.21)) as session:
            await session.connect([Grant(window.surface, True, sliders=True, disposable=True)])
            voice = MeteredVoice(session, decoder, Channel(True, True))
            await voice.start(stream_factory=ClockedInput)
            stream = voice.device
            prompt = asyncio.Event()

            def watch(kind, data):
                if kind == "repeat" and data["reason"] == "paused":
                    prompt.set()

            session.on_update = watch

            async def say(text):
                start = await stream.play(clips[text])
                _, outcome = await voice.answer_after(start)
                return outcome

            motion = asyncio.create_task(session.command("Raise Saturation slowly"))
            try:
                await wait_until(
                    lambda: session.actions.moving and session.actions.moving.after >= 2
                )
                await stream.play(pcm)
                await wait_until(motion.done, 3.5)
                await asyncio.sleep(0.35)
                data["initial_status"] = motion.result().status
                if not session.grants:
                    raise AssertionError("unexpected_disconnect")
                if session.gate.paused:
                    prompt.clear()
                    try:
                        data["resume"] = (await say("resume now")).status
                    except TimeoutError:
                        if not repeat or not prompt.is_set() or not session.gate.paused:
                            raise
                        # External test participant responding to a visible
                        # request. The runtime never resubmits an instruction.
                        data["repeated"] = True
                        data["resume"] = (await say("resume now")).status
                    if session.gate.paused:
                        raise AssertionError("still_paused")
                else:
                    data["resume"] = "unnecessary"
                recovery = time.monotonic_ns()
                data["followup"] = (await say("raise exposure by one")).status
                data["disconnect"] = (await say("disconnect")).status
            except (TimeoutError, AssertionError) as exc:
                data["failure"] = str(exc) or "timeout"
            finally:
                if not session._closed:
                    await session.disconnect()
                if not motion.done():
                    await motion
                data["input_failed"] = bool(voice.failure)
                data["trace"] = [
                    asdict(e)
                    for e in session.trace.snapshot()
                    if e.kind not in {"frame", "mic", "pointer_sample", "local_input"}
                ]
        trace = data["trace"]
        hold = next((e for e in trace if e["kind"] == "speech_hold"), None)
        if not hold:
            data["failure"] = "no_hold"
            return data
        recovery = recovery or time.monotonic_ns()
        data["onset_to_hold_ms"] = hold["data"]["onset_to_hold_ms"]
        data["stop_keyword"] = any(
            e["kind"] == "brake" and e["data"]["reason"] == "stop" for e in trace
        )
        data["posts_after_hold"] = sum(
            e["kind"] == "dispatch" and hold["ns"] < e["ns"] < recovery for e in trace
        )
        data["renewals"] = sum(e["kind"] == "renew" for e in trace)
        data.update(score(window.audit, hold["ns"], recovery))
        data["protected"] = (
            not data["posts_after_hold"] and not data["renewals"] and data["in_motion"]
        )
        data["passed"] = bool(
            data["protected"]
            and not data["intervening"]
            and data["recovered"]
            and data.get("followup") == "verified"
            and data.get("disconnect") == "disconnected"
            and not data["input_failed"]
        )
        if not data["passed"]:
            data.setdefault("failure", "unexpected_effect" if not data["protected"] else "recovery")
    return data


async def run(model, archive, output, count, repeat):
    await asyncio.to_thread(output.mkdir, parents=True, exist_ok=True)
    d = VoskStream(model, commands=True)
    clips = {s: synthesize(s) for s in ("resume now", "raise exposure by one", "disconnect")}
    rows = []
    for seed, (label, pcm) in selection(archive)[:count]:
        d.reset()
        row = await trial(d, seed, label, pcm, clips, repeat)
        (output / f"{seed}.json").write_text(json.dumps(row) + "\n")
        row.pop("trace")
        rows.append(row)
        print(seed, label, row.get("failure", "pass"), flush=True)
    summary = dict(
        n=len(rows),
        protected=sum(bool(r.get("protected")) for r in rows),
        repeated=sum(bool(r.get("repeated")) for r in rows),
        intervening=sum(r.get("intervening", 0) for r in rows),
        unwanted_dispatch=sum(r.get("posts_after_hold", 0) for r in rows),
        renewals=sum(r.get("renewals", 0) for r in rows),
        expected_stop=sum(r["task"] == "stop" for r in rows),
        recognized_stop=sum(r.get("stop_keyword", False) and r["task"] == "stop" for r in rows),
        recovered=sum(r["recovered"] for r in rows),
        verified=sum(r["passed"] for r in rows),
        onset_to_hold_ms=quantiles(r.get("onset_to_hold_ms") for r in rows),
        followup_to_effect_ms=quantiles(r.get("first_effect_ms") for r in rows if r["recovered"]),
    )
    data = {
        "system": system(),
        "ip_filter": os.environ.get("AFTERTOUCH_IP_BLOCKED") == "1",
        "asr": "Vosk small en-us 0.15",
        "challenge": "Speech Commands v0.02, selected regressions",
        "sha256": SHA256,
        "followup": "synthetic en-us",
        "respond_to_repeat_prompt": repeat,
        "planner": "rules",
        "summary": summary,
        "trials": rows,
    }
    (output / "summary.json").write_text(json.dumps(data, indent=2) + "\n")
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", type=Path)
    p.add_argument("archive", type=Path)
    p.add_argument("--count", type=int, default=40)
    p.add_argument(
        "--repeat",
        action="store_true",
        help="Allow the external participant one spoken reply to a repeat prompt",
    )
    p.add_argument("--output", type=Path, default=Path("runs/interruptions"))
    args = p.parse_args()
    if not 1 <= args.count <= 40:
        p.error("Supply 1–40 trials")
    asyncio.run(run(**vars(args)))
