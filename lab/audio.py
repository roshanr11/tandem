"""Synthetic speech through real streaming ASR and the desktop session."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path

from aftertouch.adapters.rules import Rules
from aftertouch.config import load
from aftertouch.desktop.x11 import XDesktop
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.speech import VoiceInput, VoskStream
from aftertouch.steering import Channel, local_signal
from aftertouch.timing import MS
from aftertouch.types import Route

from .environment import Driver, editor, save_reopen, wait_until
from .stream import ClockedInput, MeteredVoice


def synthesize(text: str, voice="en-us") -> bytes:
    wav = subprocess.check_output(["espeak-ng", "-v", voice, "-s", "145", "--stdout", text])
    return subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-ar", "16000", "-ac", "1", "-f", "s16le", "-"],
        input=wav,
    )


def check_keywords(model: Path):
    decoder = VoskStream(model, commands=True)
    rows = []
    for voice in ("en-us", "en-gb", "en-us+f3", "en-us+m2", "en-gb+f4"):
        for utterance in (
            "there",
            "stop",
            "a bit more",
            "raise exposure by one",
            "undo exposure",
            "I like the light on the water",
            "a little more",
            "keep going",
        ):
            decoder.reset()
            pcm = synthesize(utterance, voice)
            detections = []
            for i in range(0, len(pcm), 640):
                words = decoder.feed(1 + i * 31250, pcm[i : i + 640])
                if words and local_signal(words.text, moving=True) in ("there", "stop"):
                    detections.append([words.text, (words.end_ns - 1) / MS])
            final = decoder.feed(1 + len(pcm) * 31250, b"", finish=True)
            rows.append(
                {
                    "voice": voice,
                    "synthetic": utterance,
                    "first": detections[0] if detections else None,
                    "final": final.text if final else "",
                }
            )
    return rows


async def run(
    model: Path,
    *,
    mixed=False,
    hold=True,
    seed=47,
    verbose=True,
    voice="en-us",
    guided=True,
    profile=None,
    presenter=None,
    continuous=False,
    gap=0.0,
):
    # Synthesizing in advance keeps the real-time measurements independent of TTS startup.
    script = [
        "show me saturation",
        "raise saturation slowly",
        "more",
        "there",
        "raise exposure by one",
        "undo exposure",
        "my turn",
        "disconnect",
    ]
    resume = "resume now"
    if guided:
        script[1] = "turn it up slowly"
        script[2] = "keep going"
        script[5] = "restore exposure"
        script[6] = "hand it back"
    clips = {s: synthesize(s, voice) for s in [*script, resume]}
    recognizer = VoskStream(model, commands=True)
    planner = profile.planner.create() if profile else Rules()
    settings = profile.settings() if profile else Settings()
    if not planner.capabilities.local or not settings.local_only or settings.route == Route.DEXTER:
        await planner.close()
        raise ValueError("Use a local AX or pixel profile for this speech test")
    settings = replace(settings, pace=0.25, autocorrect=True)
    result = {
        "synthetic": True,
        "asr": "Vosk small en-us 0.15",
        "voice": voice,
        "hold": hold,
        "guided": guided,
        "planner": planner.capabilities.name,
        "route": settings.route.value,
        "mixed": mixed,
        "continuous": continuous,
        "gap": gap,
        "seed": seed,
        "commands": [],
    }
    async with editor(seed, staged=presenter is not None) as trial:
        desktop = XDesktop([trial.surface], pixel_only=settings.route == Route.PIXEL)
        async with Session(desktop, planner, settings) as session:
            if presenter:
                await presenter.open(session)
            await session.connect([Grant(trial.surface, True, sliders=True, disposable=True)])
            if continuous:
                if presenter or gap < 0 or gap > 5:
                    raise ValueError("Use a gap of 0 to 5 seconds without a presenter")
                microphone = MeteredVoice(session, recognizer, Channel(True, True), synthetic=True)
                microphone.hold_on_voice = hold
                await microphone.start(stream_factory=ClockedInput)
                stream = microphone.device
            else:
                session.mic(True)
                microphone = VoiceInput(session, recognizer, Channel(True, True))
                microphone.hold_on_voice = hold
            if presenter:
                await presenter.listening()
            begin = time.monotonic_ns()

            async def speak(text, wait=True):
                if presenter:
                    await presenter.before_utterance()
                if verbose:
                    print("Speaking", text, flush=True)
                if continuous:
                    if gap:
                        await asyncio.sleep(gap)
                    item = {"spoken": text}
                    result["commands"].append(item)
                    start = await stream.play(clips[text])
                    try:
                        if not wait:
                            await wait_until(
                                lambda: any(
                                    w.final and w.start_ns >= start - 5 * MS
                                    for w in microphone.synthetic_words
                                ),
                                2,
                            )
                            return
                        interval, answer = await microphone.answer_after(
                            start, settings.lease_seconds + 2 if profile else 3
                        )
                        item["outcome"] = asdict(answer)
                        if verbose:
                            print("  ", answer.message, flush=True)
                        return answer
                    finally:
                        microphone.transcript(item, start)

                recognizer.reset()
                interval = recognizer.interval
                pcm = clips[text]
                start = time.monotonic_ns()
                if presenter:
                    presenter.audio(start, pcm, text)
                decoded = []
                for i in range(0, len(pcm), 640):
                    packet = pcm[i : i + 640]
                    ns = start + i * 31250
                    end = ns + len(packet) * 31250
                    await asyncio.sleep(max(0, (end - time.monotonic_ns()) / 1e9))
                    session.trace.add(
                        "mic", session.gate.epoch, start_ns=ns, duration_ms=len(packet) / 32
                    )
                    words = await asyncio.to_thread(microphone.feed, ns, packet)
                    if words:
                        decoded.append([words.text, (time.monotonic_ns() - start) / MS])
                last = recognizer.feed(time.monotonic_ns(), b"", finish=True)
                if last:
                    microphone.handle(last)
                item = {"spoken": text, "partial": decoded, "final": last.text if last else ""}
                result["commands"].append(item)
                if not wait:
                    return
                async with asyncio.timeout(settings.lease_seconds + 2):
                    while True:
                        utterance, outcome = await microphone.answers.get()
                        if utterance == interval:
                            item["outcome"] = asdict(outcome)
                            if verbose:
                                print("  ", outcome.message, flush=True)
                            return outcome

            try:
                show = await speak(script[0])
                if show.status != "shown":
                    raise AssertionError("No spoken cue")
                if presenter:
                    await presenter.after_cue()
                await speak(script[1], False)
                await wait_until(
                    lambda: (
                        session.actions.moving is not None and session.actions.moving.after >= 2
                    ),
                    settings.lease_seconds + 2 if profile else 2,
                )
                if mixed:
                    result["typed_more"] = asdict(await session.command("A bit more."))
                    await asyncio.sleep(0.6)
                else:
                    if (await speak(script[2])).status != "renewed":
                        raise AssertionError("No spoken continuation")
                if presenter:
                    await presenter.before_there()
                await asyncio.sleep(0.18)
                stop = await speak("there")
                if not stop.brake or stop.brake.cue is None:
                    raise AssertionError("Missing cue measurement")
                result["brake"] = {**asdict(stop.brake), "estimate": stop.brake.estimate}
                result["cue_status"] = stop.status
                if stop.status != "stopped" or session.gate.paused:
                    raise AssertionError("Paused on an uncertain cue")
                expose = (
                    await session.command("Raise exposure by 1")
                    if mixed
                    else await speak(script[4])
                )
                if not expose.verified:
                    raise AssertionError("Exposure did not change")
                if presenter:
                    await presenter.exposed()
                f = await session.obs.fresh()
                warmth = f.find("Warmth")
                if presenter:
                    await presenter.participant()
                driver = Driver()
                try:
                    driver.click(warmth.rect.x + round(0.59 * warmth.rect.w), warmth.rect.center[1])
                finally:
                    driver.close()
                await wait_until(lambda: session.gate.paused)
                await asyncio.sleep(0.2)
                if (await speak(resume)).status != "ready":
                    raise AssertionError("Spoken resume failed")
                after = await session.obs.fresh()
                expected = {
                    "Saturation": int(stop.brake.estimate),
                    "Exposure": 0,
                    "Warmth": int(after.find("Warmth").value),
                }
                if not (await speak(script[5])).verified:
                    raise AssertionError("Exposure did not restore")
                if (await speak(script[6])).status != "handoff":
                    raise AssertionError("Handoff failed")
                handoff = time.monotonic_ns()
                if presenter:
                    await presenter.handoff()
                await session.command("clear cue")
                await speak("disconnect")
                if session.grants:
                    raise AssertionError("Disconnect failed")
                if presenter:
                    await presenter.saving()
                await save_reopen(trial, presenter=presenter)
                result["completion_ms"] = (time.monotonic_ns() - begin) / MS
                events = session.trace.snapshot()
                brake = next(e for e in events if e.kind == "brake" and e.data["reason"] == "there")
                keyword = next(e for e in events if e.kind == "local_keyword")
                result["onset_to_detection_ms"] = keyword.data["onset_to_detection_ms"]
                result["detection_to_block_ms"] = brake.data["latency_ms"]
                holds = [e.data["onset_to_hold_ms"] for e in events if e.kind == "speech_hold"]
                result["onset_to_hold_ms"] = holds[-1] if holds else None
                cue = brake.data["received_ns"] - round(keyword.data["onset_to_detection_ms"] * MS)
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
                        str(cue),
                    ],
                    text=True,
                )
                result["document"] = json.loads(score)
                result["passed"] = result["document"]["passed"] and result["document"]["cue_exact"]
            except (AssertionError, TimeoutError) as err:
                result["passed"] = False
                result["failure"] = str(err) or "timeout"
            finally:
                microphone.close()
                if continuous:
                    result["blocks"] = stream.blocks
                    result["worst_source_lag_ms"] = stream.lag_ns / MS
                    result["input_failure"] = microphone.failure
                if presenter:
                    await presenter.finish(result)
                result["requests"] = session.usage["requests"]
                if hasattr(planner, "history"):
                    result["inference"] = [asdict(i) for i in planner.history]
                    result["model"] = planner.model
                result["trace"] = [asdict(e) for e in session.trace.snapshot()]
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model", type=Path)
    ap.add_argument("--keyword-only", action="store_true")
    ap.add_argument("--mixed", action="store_true")
    ap.add_argument(
        "--continuous", action="store_true", help="No recognizer resets or forced endpoints"
    )
    ap.add_argument(
        "--gap", type=float, default=0, help="Extra pause between continuous phrases in seconds"
    )
    ap.add_argument("--keywords", action="store_true")
    ap.add_argument("--output", type=Path)
    ap.add_argument("--config", type=Path, help="Local planner profile")
    ap.add_argument("--seed", type=int, default=47)
    ap.add_argument("--voice", default="en-us")
    ap.add_argument("--short", action="store_true", help="Original, uncoached phrases")
    args = ap.parse_args()
    data = (
        check_keywords(args.model)
        if args.keywords
        else asyncio.run(
            run(
                args.model,
                mixed=args.mixed,
                continuous=args.continuous,
                gap=args.gap,
                hold=not args.keyword_only,
                voice=args.voice,
                guided=not args.short,
                seed=args.seed,
                profile=load(args.config) if args.config else None,
            )
        )
    )
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(json.dumps(data, indent=2) + "\n")
    if not args.keywords:
        print("PASS" if data["passed"] else "FAIL", data.get("failure", ""))
        raise SystemExit(0 if data["passed"] else 1)
    print("Evaluated", len(data), "synthetic utterances")
