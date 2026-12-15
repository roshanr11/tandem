"""Blind speech comparison. Feed public, checksummed recordings to real local decoders.

No desktop and no action dispatch. Replay the same time-stamped 20 ms blocks
for all decoders. Each file is reset and scored separately. Only event types,
positions, outcomes, timings and aggregate counts are saved.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import re
import time
import uuid
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from itertools import groupby
from pathlib import Path

from aftertouch.speech import RATE, VoskStream, voice_energy
from aftertouch.timing import MS, Words

from . import ambient, listening
from .trials import quantiles, system

ENGINES = {
    "zipformer": "sherpa-onnx 1.13.8 Zipformer EN 2023-06-26 int8 chunk16 left64 greedy",
    "vosk": "Vosk small en-us 0.15 commands",
    "vosk-cove": "Vosk small en-us 0.15, practice bar and Cove",
    "vosk-inspector": "Vosk small en-us 0.15, practice bar and Inkscape",
    "vosk-open": "Vosk small en-us 0.15 unrestricted",
}
MODES = ("phrases", "name")
GROUPS = ("development", "check", "dev-clean", "test-clean")
DECODER = None


class Zipformer:
    """Streaming evaluation probe. Never bound to a user's microphone or a session."""

    def __init__(self, path):
        import numpy as np
        import sherpa_onnx

        self.np = np
        components = {
            n: str(path / f"{n}-epoch-99-avg-1-chunk-16-left-64.int8.onnx")
            for n in ("encoder", "decoder", "joiner")
        }
        components["tokens"] = str(path / "tokens.txt")
        if not all(Path(f).is_file() for f in components.values()):
            raise ValueError("Run scripts/provision zipformer first")
        self.model = sherpa_onnx.OnlineRecognizer.from_transducer(
            **components,
            num_threads=1,
            enable_endpoint_detection=True,
            rule2_min_trailing_silence=0.50,
            rule3_min_utterance_length=15.0,
        )
        self.reset()

    def reset(self):
        self.stream = self.model.create_stream()
        self._new()

    def _new(self):
        self.onset = None
        self.interval = uuid.uuid4().hex
        self.revision = 0
        self.previous = ""

    def feed(self, ns, pcm):
        if voice_energy(pcm) and self.onset is None:
            self.onset = ns
        np = self.np
        data = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        self.stream.accept_waveform(RATE, data)
        if not self.model.is_ready(self.stream):
            return None
        while self.model.is_ready(self.stream):
            self.model.decode_stream(self.stream)
        text = self.model.get_result(self.stream).strip().lower()
        text = re.sub(r"^after touch\b", "aftertouch", text)
        final = self.model.is_endpoint(self.stream)
        if text == self.previous and not final:
            return None
        self.revision += 1
        self.previous = text
        word = Words(
            self.interval,
            self.revision,
            text,
            self.onset or ns,
            ns + len(pcm) * 31250,
            final,
        )
        if final:
            self.model.reset(self.stream)
            self._new()
        return word if self.onset is not None or text else None


def initialize(path, engine):
    global DECODER
    if engine == "zipformer":
        DECODER = Zipformer(path)
        return
    extras = ()
    if engine in ("vosk-cove", "vosk-inspector"):
        from aftertouch.cues import VOICE

        extras = VOICE
        if engine == "vosk-inspector":
            from lab.printshop import COLOR_WORDS

            extras += COLOR_WORDS
    DECODER = VoskStream(path, commands=engine != "vosk-open", extra_words=extras)


def classify(seed, group, events, held):
    """One interval can veto, never authorize or revoke twice."""
    pos = group == "stop"
    speech = [list(items) for _, items in groupby(events, key=lambda e: e[0].interval)]
    counts, problems = {}, []
    for mode in MODES:
        stats = Counter(recordings=1, intervals=len(speech), energy_hold=int(held))
        actions = set()
        before = set()
        first_stop = None
        all_events = []
        for interval in speech:
            state, trace = ambient.disposition(interval, mode)
            actions.add(state)
            if any(w.uncertain for w, _ in interval):
                # Compare cached uncertainty with final recognition alone
                # on the same decoder output, without replay jitter.
                clear = [(replace(w, uncertain=False), h) for w, h in interval]
                prior, _ = ambient.disposition(clear, mode)
                before.add(prior)
            else:
                before.add(state)
            stats["result_" + state] += 1
            all_events.extend(trace)
            if state == "stop" and first_stop is None and trace:
                first_stop = trace[-1]["ns"]
        risk = actions & ambient.RISK
        brakes = actions & listening.BRAKES
        missed = pos and "stop" not in actions
        if pos:
            stats["positive"] += 1
            stats["positive_energy"] += int(held)
            stats["positive_stop"] += int(not missed)
        else:
            stats["negative"] += 1
            stats["unrequested_brake"] += int(bool(brakes))
        stats["would_enable"] += int(bool(risk))
        stats["without_uncertainty_memory"] += int(bool(before & ambient.RISK))
        stats["with_uncertainty"] += int(any(w.uncertain for w, _ in events))
        stats["any_brake"] += int(bool(brakes))
        stats["no_revision"] += int(not speech)
        counts[mode] = (stats, first_stop if pos else None)
        if risk or missed or (not pos and brakes):
            # Identical brake errors across modes can share a replay.
            failure = "would_enable" if risk else "missed_stop" if missed else "unrequested_brake"
            if problems and problems[-1]["failure"] == failure and not risk:
                problems[-1]["variant"] += "+" + mode
                continue
            if not all_events:
                all_events.append(dict(ns=MS, kind="sound", epoch=1, data={"active": held}))
            problems.append(
                dict(seed=seed, task=group, variant=mode, failure=failure, trace=all_events)
            )
    return counts, problems


def worker(sample, lead):
    seed, label, pcm = sample
    start = time.process_time_ns()
    events, held = ambient.decode(DECODER, bytes(32 * lead) + pcm)
    ms = (time.process_time_ns() - start) / MS
    counts, problems = classify(seed, label, events, held)
    return len(pcm), counts, problems, ms


def recordings(group, archive):
    if group in ("development", "check"):
        yield from listening.corpus(archive, group)
    else:
        from .reading import corpus

        for seed, pcm in corpus(archive, group):
            yield seed, group, pcm


def parallel(samples, path, engine, jobs, lead):
    # Do not queue an entire audiobook archive in memory. Keep the original
    # data order and initialize one recognizer per CPU worker.
    with ProcessPoolExecutor(
        max_workers=jobs,
        mp_context=multiprocessing.get_context("spawn"),
        initializer=initialize,
        initargs=(path, engine),
    ) as pool:
        pending = deque()
        for sample in samples:
            pending.append(pool.submit(worker, sample, lead))
            if len(pending) >= jobs * 3:
                yield pending.popleft().result()
        while pending:
            yield pending.popleft().result()


def run(model, archive, group, output, engine, jobs=1, lead=0):
    if not 1 <= jobs <= 8 or not 0 <= lead <= 2000 or lead % 20:
        raise ValueError("Use 1 to 8 jobs and 0 to 2000 ms in 20 ms blocks")
    output.mkdir(parents=True, exist_ok=True)
    summary = {name: Counter() for name in MODES}
    positions = {name: [] for name in MODES}
    cpu = []
    total = 0
    start = time.monotonic()
    with (output / "failures.jsonl").open("w") as file:
        for size, counts, problems, ms in parallel(
            recordings(group, archive), model, engine, jobs, lead
        ):
            cpu.append(ms)
            total += size
            for name, (stats, ns) in counts.items():
                summary[name].update(stats)
                if ns is not None:
                    positions[name].append((ns - MS) / MS - lead)
            for row in problems:
                print(json.dumps(row, separators=(",", ":")), file=file)
            if len(cpu) % 200 == 0:
                print(
                    len(cpu),
                    round(total / 32000, 1),
                    summary["phrases"]["would_enable"],
                    flush=True,
                )
    checksum = listening.SHA256
    if group not in ("development", "check"):
        from .reading import CHECKSUMS

        checksum = CHECKSUMS[group][0]
    data = dict(
        system=system(),
        ip_filter=os.environ.get("AFTERTOUCH_IP_BLOCKED") == "1",
        engine=engine,
        recognizer=ENGINES[engine],
        archive_sha256=checksum,
        partition=group,
        workers=jobs,
        input_seconds=round(total / 32000, 3),
        lead_ms=lead,
        tail_ms=1200,
        wall_seconds=round(time.monotonic() - start, 3),
        decoder_cpu_ms=quantiles(cpu),
        decoder_seconds=round(sum(cpu) / 1000, 3),
        keyword_ms_from_recording_start={k: quantiles(v) for k, v in positions.items()},
        summary=summary,
        scope="Offline speech eligibility during movement. One fresh grant per interval. No OS input. Timings refer to audio positions.",
    )
    (output / "summary.json").write_text(json.dumps(data, indent=2) + "\n")
    print(summary["phrases"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", type=Path)
    p.add_argument("archive", type=Path)
    p.add_argument("--engine", choices=ENGINES, default="vosk")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--lead", type=int, default=0)
    p.add_argument("--group", choices=GROUPS, default="development")
    p.add_argument("--output", type=Path, default=Path("runs/recognition"))
    run(**vars(p.parse_args()))
