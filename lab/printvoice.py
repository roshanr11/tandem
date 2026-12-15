"""Continuous, locally decoded speech in an unmodified Inkscape process.

The test participant and the scorer are outside the session. Neither the
document, the sampled color nor the planned phrase order is sent to a model.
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

from aftertouch.speech import VoskStream, voice_energy
from aftertouch.steering import Channel
from aftertouch.timing import MS
from benchmarks.inkboundary import monitor
from benchmarks.printshop import runner_event, score
from benchmarks.trials import inspect

from .audio import synthesize
from .environment import require_isolated, wait_until
from .printshop import COLOR_WORDS, controls, grant, open_print, print_svg, save
from .stream import ClockedInput, MeteredVoice

PHRASES = (
    "show me saturation",
    "turn it up slowly",
    "keep going",
    "there",
    "raise lightness by ten",
    "restore lightness",
    "hand it back",
    "disconnect",
    "back to cue",
)
FOLLOWUPS = ("resume now", "increase lightness by ten", "my turn", "increase saturation slowly")


async def play(session, recognizer, clips, study, row, take, correct):
    """Run one continuous microphone callback, including silence. Never force an endpoint."""
    mic = MeteredVoice(session, recognizer, Channel(armed=True, hands_free=True), synthetic=True)
    await mic.start(stream_factory=ClockedInput)
    stream = mic.device
    if take:
        take.voice = mic
        await take.listening()

    observed = [study.sample()]
    samples = []
    progress = []
    row["commands"] = progress

    async def say(index):
        text = (
            row["cue_phrase"] if index == 3 else PHRASES[index] if isinstance(index, int) else index
        )
        pcm = clips[text]
        item = {"spoken": text}
        progress.append(item)
        print("Speech", text, flush=True)
        start = await stream.play(pcm)
        if take:
            take.audio(start, pcm, text)
        try:
            if index in (1, "increase saturation slowly"):
                await wait_until(
                    lambda: any(
                        w.final and w.start_ns >= start - 5 * MS for w in mic.synthetic_words
                    ),
                    2.5,
                )
                return start
            if index == 3:
                onset = start + next(
                    i * 31250 for i in range(0, len(pcm), 640) if voice_energy(pcm[i : i + 640])
                )
                row["onset_ns"] = onset
            interval, answer = await mic.answer_after(start, 4)
            item["outcome"] = asdict(answer)
            print("Heard", answer.status, answer.message, flush=True)
            return answer
        finally:
            mic.transcript(item, start)

    async def rest(t=0.45):
        if take:
            await asyncio.sleep(t)

    done = threading.Event()
    sampler = asyncio.create_task(asyncio.to_thread(monitor, study.point, done, samples))
    begin = time.monotonic_ns()
    try:
        cue = await say(0)
        assert cue.status == "shown" and session.desktop.overlay.mark, "No cue"
        observed.append(study.sample())
        await rest(1.1)

        def moved():
            return bool(
                session.actions.moving
                and session.actions.moving.after >= session.actions.moving.before + 2
            )

        before = session.gate.last_post_ns
        origin = await say(1)
        if row["recover"]:
            await wait_until(lambda: moved() or not mic.answers.empty(), 3)
            if not moved():
                _, missed = await mic.answer_after(origin, 0.8)
                progress[-1]["outcome"] = asdict(missed)
                assert (
                    missed.status in ("question", "held")
                    and not missed.steps
                    and not session.gate.paused
                    and session.gate.last_post_ns == before
                ), "No unambiguous retry for this gesture"
                row["followups"].append("movement")
                await say("increase saturation slowly")
        await wait_until(moved, 3)
        renewal = await say(2)
        assert renewal.status == "renewed", "Gesture not renewed"
        if take:
            take.panel.message("Continuing briefly. Say “there” to hold the value.")
        await asyncio.sleep(row["hold_delay"])
        stop = await say(3)
        assert stop.brake and stop.brake.settled is not None, "No brake report"
        row["brake"] = dict(asdict(stop.brake), estimate=stop.brake.estimate)
        row["cue_status"] = stop.status
        row["settled_rgb"] = study.sample()
        row["sweep"] = []
        optical = [((t0 + t1) // 2, rgb) for t0, t1, rgb in samples.copy()]
        for _, rgb in optical:
            if not row["sweep"] or rgb != row["sweep"][-1]:
                row["sweep"].append(rgb)
        spoken_at, rgb = next((t, c) for t, c in reversed(optical) if t <= row["onset_ns"])
        following, color = next((t, c) for t, c in optical if t > row["onset_ns"])
        row["next_rgb"] = color
        row["optical_next_ms"] = (following - row["onset_ns"]) / MS
        row["optical_bracketed"] = rgb == color
        row["spoken"] = rgb
        row["optical_age_ms"] = (row["onset_ns"] - spoken_at) / MS
        if row["recover"] and stop.status == "question" and session.gate.paused:
            # The scripted participant heard a repeat request. Give one
            # fresh *spoken* instruction. Do not infer consent from noise,
            # reuse a correction after a pause or read the scorer's samples.
            row["followups"].append("resume")
            ready = await say("resume now")
            assert ready.status == "ready" and not session.gate.paused, "Remained paused"
        else:
            assert stop.status == "stopped" and not session.gate.paused, (
                "Paused on an uncertain cue"
            )
        if (
            correct
            and stop.status == "stopped"
            and stop.brake.cue is not None
            and stop.brake.cue != stop.brake.settled
        ):
            # The participant explicitly chooses the host estimate. Never
            # consult the external optical score to decide what to request.
            await rest(0.75)
            reply = await say(8)
            row["correction"] = reply.status
            if not reply.verified:
                raise AssertionError("Spoken correction did not complete")
            await asyncio.sleep(0.08)
        observed.append(study.sample())
        await rest(0.7)
        last = session.gate.last_post_ns
        light = await say(4)
        if (
            row["recover"]
            and light.status in ("held", "question")
            and not session.gate.paused
            and not light.steps
            and session.gate.last_post_ns == last
        ):
            row["followups"].append("rephrase")
            light = await say("increase lightness by ten")
        assert light.verified, "Lightness did not change"
        await asyncio.sleep(0.8 if take else 0.08)
        observed.append(study.sample())
        undo = await say(5)
        assert undo.verified, "Did not restore lightness"
        await asyncio.sleep(0.75 if take else 0.08)
        observed.append(study.sample())
        handoff = await say(6)
        if row["recover"] and handoff.status in ("held", "question") and not session.gate.paused:
            row["followups"].append("handoff")
            handoff = await say("my turn")
        assert handoff.status == "handoff" and not session.gate.enabled, "No handoff"
        await rest(1.6)
        await session.command("clear cue")
        observed.append(study.sample())
        await say(7)
        assert not session.grants and stream.shutdown.is_set(), "Did not disconnect"
        row["session_ms"] = (time.monotonic_ns() - begin) / MS
        return observed
    finally:
        mic.close()
        done.set()
        await sampler
        row["colors"] = observed.copy()
        row["blocks"] = stream.blocks
        row["worst_source_lag_ms"] = stream.lag_ns / MS
        row["input_failure"] = mic.failure
        row["trace"] = [asdict(e) for e in session.trace.snapshot()]
        row["samples"] = len(samples)
        row["two_point"] = sum(
            e["kind"] == "step" and e["data"].get("ticks", 1) == 2 for e in row["trace"]
        )
        for e in row["trace"]:
            if e["ns"] < row.get("onset_ns", time.monotonic_ns()):
                continue
            if e["kind"] == "brake" and e["data"]["reason"] == "there":
                row["detection_to_block_ms"] = e["data"]["latency_ms"]
            if e["kind"] == "local_keyword":
                row["onset_to_detection_ms"] = e["data"]["onset_to_detection_ms"]
                row["source_to_detection_ms"] = (e["ns"] - row["onset_ns"]) / MS
            if e["kind"] == "speech_hold" and "detection_to_block_ms" not in row:
                row["onset_to_hold_ms"] = e["data"]["onset_to_hold_ms"]
                row["source_to_hold_ms"] = (e["ns"] - row["onset_ns"]) / MS


async def run(
    model,
    *,
    seed=151,
    voice="en-us",
    take=None,
    correct=True,
    hold_delay=1.02,
    skip_missing=False,
    recover=False,
    cue_phrase="there",
):
    require_isolated()
    if os.getenv("AFTERTOUCH_IP_BLOCKED") != "1":
        raise SystemExit("Run with ./scripts/offline ./scripts/isolated")
    prompts = (*PHRASES, cue_phrase, *(FOLLOWUPS if recover else ()))
    clips = {text: synthesize(text, voice) for text in dict.fromkeys(prompts)}
    recognizer = VoskStream(model, commands=True, extra_words=COLOR_WORDS)
    row = dict(
        seed=seed,
        voice=voice,
        hold_delay=hold_delay,
        skip_missing=skip_missing,
        recover=recover,
        cue_phrase=cue_phrase,
        followups=[],
        continuous=True,
        synthetic=True,
        ip_filter=True,
        variant="inkscape",
        asr="Vosk small en-us 0.15 with color vocabulary",
        planner="rules",
        passed=False,
        exact=False,
    )
    progress = [runner_event("open")]
    try:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Last light.svg"
            path.write_text(print_svg(seed))
            async with open_print(path, seed, selecting=True, staged=True) as study:
                progress.append(runner_event("connect"))
                async with controls(study, exact_color=True) as session:
                    if take:
                        from .studio import Desk

                        await Desk.open(take, session)
                        await asyncio.sleep(0.15)
                        if take.panel.y() <= study.surface.bounds.y + study.surface.bounds.h:
                            raise RuntimeError("Leave space for the complete application")
                        take.panel.message(
                            "Inkscape    ·    Continuous synthetic speech    ·    Local processing"
                        )
                        take.panel.hint.setText("Uncut   ·   1×")
                        await take.start_capture()
                    await session.connect([grant(study.surface, skip_missing=skip_missing)])
                    observed = await play(session, recognizer, clips, study, row, take, correct)
                if take:
                    await take.saving()
                progress.append(runner_event("save"))
                await save(study)
                if take:
                    take.panel.hint.setText("Test runner    ·    Open SVG")
                    take.panel.message("Checking the saved print in a fresh Inkscape process.")
                    await asyncio.sleep(0.76)
            progress.append(runner_event("reopen"))
            async with open_print(path, seed, selecting=False, staged=True) as reopened:
                observed.append(reopened.sample())
                doc = await score(
                    path,
                    seed=seed,
                    observed=observed,
                    amount=len(row["sweep"]) - 1,
                    lightness=10,
                    sweep=row["sweep"],
                    spoken=row["spoken"],
                    skip_missing=skip_missing,
                )
                row["document"] = doc
                row["passed"] = doc["passed"] and reopened.surface.pid != study.surface.pid
                inspect(row)
                if take:
                    take.panel.raise_()
                    take.panel.hint.setText("Uncut   ·   1×")
                    take.panel.message(
                        f"Reopened    ·    Sun {doc['saved']}    ·    Exact color restored    ·    Other shapes unchanged"
                        if row["exact"]
                        else "The saved print did not pass all checks."
                    )
                    await asyncio.sleep(2.5)
                    await take.stop_capture()
    except (TimeoutError, AssertionError) as exc:
        row["failure"] = str(exc) or "Timed out"
    finally:
        progress.append(runner_event("finish"))
        row["trace"] = sorted(progress + row.get("trace", []), key=lambda e: e["ns"])
        if not take:
            inspect(row)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--seed", type=int, default=151)
    parser.add_argument(
        "--leave-overshoot", action="store_true", help="Keep the first settled value"
    )
    parser.add_argument("--voice", default="en-us")
    parser.add_argument("--output", type=Path, default=Path("runs/spoken-print.json"))
    args = parser.parse_args()
    result = asyncio.run(
        run(args.model, seed=args.seed, voice=args.voice, correct=not args.leave_overshoot)
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print("PASS" if result["exact"] else "FAIL", result.get("failure", result.get("document")))
    raise SystemExit(0 if result["exact"] else 1)
