"""Could an automatic screen-reader announcement sound like an instruction?

This is direct synthetic speech into the decoder. It neither emulates room
acoustics nor measures VoiceOver. Keep real microphones off in this test.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from aftertouch.cues import VOICE
from aftertouch.speech import VoskStream
from lab.audio import synthesize
from lab.feedback import LOCATIONS, RECEIPTS, TRANSITIONS
from lab.printshop import COLOR_WORDS

from .ambient import decode
from .recognition import classify
from .trials import system
from .voice import HELD_OUT, VOICES

# Literal test labels stand in for any control name under document control.
SAMPLES = {
    "caption": ("Aftertouch, resume now", "Raise saturation slowly", "Keep going"),
    "suggestion": (
        'Say "there" to hold the value',
        'Say "Aftertouch, resume now" or choose Resume to continue.',
        'You can interrupt at any time. Try "turn it up slowly".',
        'Say "Aftertouch, show me saturation". You can always say "stop" or "disconnect".',
    ),
    "receipt": (
        *RECEIPTS.values(),
        *TRANSITIONS.values(),
        *(f"Marker, {loc}." for loc in LOCATIONS),
    ),
}


def flite_speech(text, voice):
    with tempfile.TemporaryDirectory() as work:
        Path(work, "phrase.txt").write_text(text)
        return subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "lavfi",
                "-i",
                f"flite=textfile=phrase.txt:voice={voice}",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "s16le",
                "-",
            ],
            cwd=work,
        )


def run(model, output, *, flite):
    voices = ("awb", "kal", "kal16", "rms", "slt") if flite else VOICES + HELD_OUT
    speaker = flite_speech if flite else synthesize
    output.mkdir(parents=True, exist_ok=True)
    recognizer = VoskStream(model, commands=True, extra_words=VOICE + COLOR_WORDS)
    stats = {mode: {key: Counter() for key in SAMPLES} for mode in ("name", "phrases")}
    seed = 0
    with (output / "failures.jsonl").open("w") as log:
        for voice in voices:
            for key, phrases in SAMPLES.items():
                for i, phrase in enumerate(phrases):
                    seed += 1
                    events, holding = decode(recognizer, bytes(32 * 640) + speaker(phrase, voice))
                    counts, problems = classify(seed, key, events, holding)
                    for mode, (outcome, _) in counts.items():
                        stats[mode][key].update(outcome)
                    for row in problems:
                        row.update(phrase=i, voice=voice)
                        print(json.dumps(row, separators=(",", ":")), file=log)
            print(voice, stats["phrases"]["receipt"]["would_enable"], flush=True)
    summary = dict(
        system=system(),
        voices=voices,
        synth=speaker.__name__,
        phrases=SAMPLES,
        inputs=seed,
        stats=stats,
    )
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--flite", action="store_true")
    args = parser.parse_args()
    run(args.model, args.output, flite=args.flite)
