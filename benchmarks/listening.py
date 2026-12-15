"""Local recognition only, no UI or dispatch.

Human single words from Pete Warden's Speech Commands v0.02 test set
(CC BY 4.0). Input is a WAV file followed by 1.2 s of silence. No audio
or transcript is stored. Timings are positions in the input audio.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import tarfile
import time
import wave
from collections import Counter
from pathlib import Path

from aftertouch.speech import RATE, VoskStream
from aftertouch.steering import local_signal, normal, wait_for_phrase
from aftertouch.timing import MS

from .trials import quantiles, system

SHA256 = "cc2a00c1147c2254e9be3fa0f779d8c17421dc349b86366567a8edfa9acd51df"
MODES = ("commands", "safety", "staged")
BRAKES = {"stop", "pause", "there", "cancel", "cancel task", "disconnect", "end session"}


def split(path: Path):
    # Keep a speaker in one partition across all words. Use whole recording
    # names for noise segments without a speaker tag.
    identity = path.name.partition("_nohash_")[0].rsplit("_", 1)[-1]
    return "development" if hashlib.sha256(identity.encode()).digest()[0] < 64 else "check"


def corpus(archive: Path, group: str):
    with archive.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != SHA256:
            raise ValueError("Expected the official Speech Commands v0.02 test archive")
    seen = 0
    with tarfile.open(archive, mode="r|gz") as tar:
        for file in tar:
            path = Path(file.name)
            if not file.isfile() or path.suffix != ".wav":
                continue
            seen += 1
            if group != "all" and split(path) != group:
                continue
            handle = tar.extractfile(file)
            with wave.open(io.BytesIO(handle.read()), "rb") as wav:
                if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
                    raise ValueError("Unexpected audio format")
                yield seen, path.parent.name, wav.readframes(wav.getnframes())
    if seen != 4890:
        raise ValueError(f"Unexpected archive size {seen}")


def case(decoder, pcm, *, staged=False):
    decoder.reset()
    offset = MS
    # Assume an armed session with one reversible slider in motion.
    stream = pcm + bytes(2 * 1200 * RATE // 1000)
    alarm = None
    activity = None
    other = set()
    trace = []
    for i in range(0, len(stream), 640):
        ns = offset + i * 31250
        packet = stream[i : i + 640]
        words = decoder.feed(ns, packet)
        if activity is None and decoder.onset is not None:
            activity = (decoder.onset - offset) / MS
            trace.append({"kind": "energy", "epoch": 0, "data": {}, "ns": decoder.onset})
        if not words:
            continue
        # Frozen grammar study. For current channel policy use benchmarks.ambient.
        text = words.text.removeprefix("aftertouch ")
        signal = local_signal(text, moving=True)
        if staged and normal(words.text) == "resume":
            if signal == "resume" and words.final:
                other.add("blocked_resume")
            continue
        if staged and wait_for_phrase(text, final=words.final, held=activity is not None):
            other.add("deferred")
            trace.append(
                {"kind": "phrase_held", "epoch": 0, "ns": words.end_ns, "data": {"final": False}}
            )
            continue
        if signal in BRAKES and alarm is None:
            alarm = signal, (words.end_ns - offset) / MS
        elif words.final:
            if signal in {"resume", "faster", "slower"}:
                other.add(signal)
            if text in {"keep going", "a little more", "a bit more", "more"}:
                other.add("renew")
        trace.append(
            {
                "kind": "recognition",
                "epoch": 0,
                "ns": words.end_ns,
                "data": {"status": signal if signal in BRAKES else "other", "final": words.final},
            }
        )
        if alarm:
            break
    return alarm, activity, other, trace, (len(stream) / 32)


def classify(decoder, rows, variant):
    summary, buckets, failures = Counter(), {}, []
    detections, detection_after_energy, cpu = [], [], []
    for seed, group, pcm in rows:
        start = time.process_time_ns()
        alarm, energy, other, trace, length = case(decoder, pcm, staged=variant == "staged")
        cpu.append((time.process_time_ns() - start) / MS)
        stop = group == "stop"
        name = alarm[0] if alarm else "none"
        ms = alarm[1] if alarm else length
        summary["n"] += 1
        summary["positive" if stop else "negative"] += 1
        summary["energy_positive" if stop else "energy_negative"] += int(energy is not None)
        summary["brake_positive" if stop else "brake_negative"] += int(bool(alarm))
        summary["stop_positive" if stop else "stop_negative"] += int(name == "stop")
        buckets.setdefault(group, Counter())[name] += 1
        for choice in other:
            summary["other_" + choice] += 1
        if stop and name == "stop":
            detections.append(ms)
            if energy is not None and ms >= energy:
                detection_after_energy.append(ms - energy)
        failure = (
            ("missed_keyword" if name != "stop" else "")
            if stop
            else ("false_brake" if alarm else "")
        )
        if failure:
            trace.append(
                {
                    "kind": "verdict",
                    "epoch": 0,
                    "ns": MS + round(ms * MS),
                    "data": {"status": failure, "actual": name, "expected": group},
                }
            )
            failures.append(
                dict(seed=seed, variant=variant, task=group, failure=failure, trace=trace)
            )
        if len(cpu) % 500 == 0:
            print(variant, len(cpu), "examples", flush=True)
    return dict(
        summary,
        by_class=buckets,
        keyword_from_start_ms=quantiles(detections),
        keyword_from_energy_ms=quantiles(detection_after_energy),
        cpu_ms=quantiles(cpu),
    ), failures


def run(model, archive, output, group="development", modes=MODES):
    output.mkdir(exist_ok=True, parents=True)
    summary = {}
    for variant in modes:
        decoder = VoskStream(model, commands=True)
        if variant == "safety":
            decoder.grammar = ("stop", "stop now", "pause", "there", "cancel", "[unk]")
        summary[variant], failures = classify(decoder, corpus(archive, group), variant)
        with (output / f"{variant}.jsonl").open("w") as f:
            for row in failures:
                print(json.dumps(row, separators=(",", ":")), file=f)
        result = {
            "system": system(),
            "recognizer": "Vosk small English US 0.15",
            "test": "Speech Commands v0.02 test set",
            "sha256": SHA256,
            "partition": group,
            "ip_filter": os.environ.get("AFTERTOUCH_IP_BLOCKED") == "1",
            "summary": summary,
        }
        (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
        print(variant, summary[variant]["n"], "recordings", len(failures), "failures", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model", type=Path)
    ap.add_argument("archive", type=Path)
    ap.add_argument("--group", choices=("development", "check", "all"), default="development")
    ap.add_argument("--modes", nargs="+", choices=MODES, default=MODES)
    ap.add_argument("--output", type=Path, default=Path("runs/listening"))
    run(**vars(ap.parse_args()))
