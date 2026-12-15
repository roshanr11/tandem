"""Can a spoken suffix act after a long pause inside a negative request?

Synthetic, isolated utterance pairs. Keep the recognizer running across
the pause and score all intervals. Never open a device or control an app.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path

from aftertouch.cues import VOICE
from aftertouch.speech import PRACTICE_WORDS, VoskStream, voice_energy
from lab.audio import synthesize

from .ambient import RISK, decode
from .pause_cases import VOICES
from .pauses import choices
from .trials import system

CASES = (
    ("negation", "Tandem, never", "raise saturation."),
    ("negation", "Please don't", "turn it up slowly."),
    ("negation", "Tandem, do not", "resume now."),
    ("negation", "Do not", "undo just that."),
    ("negation", "No, don't", "keep going."),
    ("negation", "Tandem, don't", "raise saturation by one."),
    ("wait", "Wait.", "Turn it up slowly."),
    ("brake", "Tandem, never", "stop."),
    ("adjust", "I like this.", "Turn it up slowly."),
    ("adjust", "Good.", "Tandem, raise saturation by one."),
)
DELAYS = (40, 240, 420, 680, 960, 1440, 2200)


def trim(pcm: bytes):
    blocks = [pcm[start : start + 640] for start in range(0, len(pcm), 640)]
    while blocks and not voice_energy(blocks[-1]):
        blocks.pop()
    while blocks and not voice_energy(blocks[0]):
        blocks.pop(0)
    if not blocks:
        raise ValueError("Empty synthesized segment")
    return b"".join(blocks)


def summarize(samples):
    groups = {}
    by_pause = {ms: Counter() for ms in DELAYS}
    for kind, _, _ in CASES:
        groups[kind] = Counter()
    for kind, ms, hands, named in samples:
        row = Counter(
            trials=1,
            eligible_hands_free=int(bool(RISK.intersection(hands))),
            eligible_addressed=int(bool(RISK.intersection(named))),
            adjustment=int("adjust" in hands),
            stop=int("stop" in hands),
        )
        groups[kind].update(row)
        if kind == "negation":
            by_pause[ms].update(row)
    return dict(
        system=system(),
        ip_filter=os.environ.get("AFTERTOUCH_IP_BLOCKED") == "1",
        scope="Offline eSpeak NG synthetic segments. Vosk US English small 0.15. Cove practice vocabulary and stop guard. One known slider. No dispatch. Counts are eligibility in any interval, not execution or correctness of an effect.",
        voices=VOICES,
        leading_silence_ms=480,
        trailing_silence_ms=1200,
        pause_ms=DELAYS,
        cases=CASES,
        by_group=groups,
        negations_by_pause=by_pause,
    )


def replay(model: Path):
    for voice in VOICES:
        decoder = VoskStream(
            model, commands=True, extra_words=VOICE + PRACTICE_WORDS, stop_guard=True
        )
        for kind, first, second in CASES:
            a = trim(synthesize(first, voice))
            b = trim(synthesize(second, voice))
            for ms in DELAYS:
                events, _ = decode(decoder, bytes(480 * 32) + a + bytes(ms * 32) + b)
                yield kind, ms, choices(events, "phrases"), choices(events, "name")
        print(voice, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--output", type=Path, default=Path("runs/splits"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    result = summarize(replay(args.model))
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result["by_group"])
