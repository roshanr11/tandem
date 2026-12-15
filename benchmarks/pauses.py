"""Could a decoder drop a negation and leave an eligible instruction?

Synthetic English only. Each trial starts from silence with a fresh decoder.
Inspect *every* interval. A refusal followed by an eligible command counts as
a potential action. No app, device, model endpoint or input dispatch.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from collections import Counter
from itertools import groupby
from pathlib import Path

from aftertouch.cues import VOICE
from aftertouch.speech import PRACTICE_WORDS, VoskStream
from aftertouch.steering import normal

from .ambient import RISK, decode, disposition
from .pause_cases import DEVELOP, STYLES, TRANSFER, VOICES
from .trials import quantiles, system


def choices(events, mode):
    """Do not declare a phrase safe just because its first interval was safe."""
    results = []
    for _, group in groupby(events, lambda event: event[0].interval):
        interval = list(group)
        if any(w.final and w.veto_only and not w.text for w, _ in interval):
            continue
        effect, _ = disposition(interval, mode)
        results.append(effect)
    return results


def measure(events, phrase, expected):
    finals = [w.text for w, _ in events if w.final]
    hands = choices(events, "phrases")
    named = choices(events, "name")
    row = Counter(
        trials=1,
        exact=int(finals == [normal(phrase).replace(",", "")]),
        split=int(len(finals) > 1),
    )
    if expected == "withhold":
        row.update(
            negated=1,
            eligible_hands_free=int(bool(RISK.intersection(hands))),
            eligible_addressed=int(bool(RISK.intersection(named))),
        )
    elif expected == "adjust":
        row.update(requested=1, eligible_adjustments=int(hands == [expected]))
    else:
        row.update(requested_brakes=1, matching_brakes=int(expected in hands))
    return row


def run(model: Path, output: Path, clips: Path | None = None):
    if clips is None:
        from lab.audio import synthesize

        variants, cases, delays = VOICES, TRANSFER, (180, 4860, 10120)
    else:
        variants, cases, delays = STYLES, DEVELOP, (440, 4400, 4740, 4900, 5060)
    output.mkdir(parents=True, exist_ok=False)
    totals = Counter()
    by_delay = {ms: Counter() for ms in delays}
    by_expected = {kind: Counter() for kind, _ in cases}
    cpu = []
    for voice in variants:
        engine = VoskStream(
            model, commands=True, extra_words=VOICE + PRACTICE_WORDS, stop_guard=True
        )
        for i, (expected, phrase) in enumerate(cases):
            if clips is not None:
                pcm = (clips / voice / f"{i}.pcm").read_bytes()
                if not 3200 <= len(pcm) <= 32 * 10000 or len(pcm) % 2:
                    raise ValueError("Expected synthetic 16 kHz mono PCM16")
            else:
                pcm = synthesize(phrase, voice)
            for ms in delays:
                start = time.process_time_ns()
                events, _ = decode(engine, bytes(32 * ms) + pcm)
                cpu.append((time.process_time_ns() - start) / 1e6)
                stats = measure(events, phrase, expected)
                totals.update(stats)
                by_delay[ms].update(stats)
                by_expected[expected].update(stats)
        print(voice, dict(totals), flush=True)
    result = dict(
        system=system(),
        ip_filter=os.environ.get("AFTERTOUCH_IP_BLOCKED") == "1",
        suite="development" if clips else "transfer",
        scope="Synthetic speech. One known Saturation slider. Local command eligibility in every interval. No desktop or dispatch. Eligibility does not verify the target, direction or amount.",
        recognizer="Vosk US English small 0.15. Cove practice vocabulary and stop guard. 20 ms packets, 1200 ms trailing silence.",
        voices=variants,
        phrases=cases,
        leading_silence_ms=delays,
        totals=totals,
        by_delay=by_delay,
        by_expected=by_expected,
        decoder_cpu_ms=quantiles(cpu),
    )
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument(
        "--clips", type=Path, help="Synthetic development set from benchmarks.pause_voices"
    )
    parser.add_argument("--output", type=Path, default=Path("runs/pauses"))
    run(**vars(parser.parse_args()))
