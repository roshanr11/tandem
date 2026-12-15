"""Screen unrelated audiobook speech for accidental instructions.

A conservative listening test. Each recognizer interval starts with the
same slider and action history as benchmarks.ambient. An energy hold could
already have stopped movement. No app receives input. The test measures
eligibility, not attempts in a real home, sibling speech or mic quality.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import tarfile
import time
from collections import Counter
from itertools import groupby
from pathlib import Path

import soundfile

from aftertouch.speech import RATE, VoskStream
from aftertouch.timing import MS

from .ambient import RISK, VARIANTS, decode, disposition
from .listening import BRAKES
from .trials import quantiles, system

CHECKSUMS = {
    "test-clean": ("39fde525e59672dc6d1551919b1478f724438a95aa55f874b576be21967e6c23", 2620),
    "dev-clean": ("76f87d090650617fca0cac8f88b9416e0ebf80350acb97b343a85fa903728ab3", 2703),
}


def corpus(archive, group):
    checksum, n = CHECKSUMS[group]
    with archive.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != checksum:
            raise ValueError("Expected the official OpenSLR LibriSpeech archive")
    seen = 0
    with tarfile.open(archive, "r|gz") as tar:
        for entry in tar:
            if not entry.isfile() or not entry.name.endswith(".flac"):
                continue
            seen += 1
            with io.BytesIO(tar.extractfile(entry).read()) as f:
                samples, rate = soundfile.read(f, dtype="int16")
                if samples.ndim != 1 or rate != RATE:
                    raise ValueError("Unexpected recording format")
                yield seen, samples.astype("<i2", copy=False).tobytes()
    if seen != n:
        raise ValueError(f"Expected {n} files, found {seen}")


def run(model, archive, group, output):
    output.mkdir(exist_ok=True, parents=True)
    d = VoskStream(model, commands=True)
    stats = {k: Counter() for k in VARIANTS}
    cpu = []
    total = 0
    with (output / "failures.jsonl").open("w") as f:
        for seed, pcm in corpus(archive, group):
            total += len(pcm) // 2
            start = time.process_time_ns()
            events, holding = decode(d, pcm)
            cpu.append((time.process_time_ns() - start) / MS)
            groups = [list(g) for _, g in groupby(events, key=lambda e: e[0].interval)]
            for mode in VARIANTS:
                st = stats[mode]
                st["recordings"] += 1
                st["energy_hold"] += int(holding)
                risk = brake = False
                for i, interval in enumerate(groups):
                    st["intervals"] += 1
                    status, trace = disposition(interval, mode)
                    st["result_" + status] += 1
                    if status in BRAKES:
                        brake = True
                    if status in RISK:
                        risk = True
                        row = dict(
                            seed=seed,
                            task=f"reading-{i}",
                            variant=mode,
                            failure="would_enable",
                            trace=trace,
                        )
                        print(json.dumps(row, separators=(",", ":")), file=f)
                st["recordings_with_brake"] += int(brake)
                st["recordings_would_enable"] += int(risk)
            if seed % 200 == 0:
                print(
                    seed,
                    round(total / RATE / 60, 1),
                    "min",
                    [x["recordings_would_enable"] for x in stats.values()],
                    flush=True,
                )

    data = dict(
        system=system(),
        ip_filter=os.environ.get("AFTERTOUCH_IP_BLOCKED") == "1",
        recognizer="Vosk small English US 0.15",
        test="OpenSLR LibriSpeech",
        partition=group,
        sha256=CHECKSUMS[group][0],
        audio_seconds=round(total / RATE, 3),
        summary=stats,
        scope="Eligibility in a fresh renewable gesture for each recognized interval. No dispatch.",
        decoder_cpu_ms=quantiles(cpu),
    )
    (output / "summary.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", type=Path)
    p.add_argument("archive", type=Path)
    p.add_argument("--group", choices=tuple(CHECKSUMS), default="dev-clean")
    p.add_argument("--output", type=Path, default=Path("runs/reading"))
    run(**vars(p.parse_args()))
