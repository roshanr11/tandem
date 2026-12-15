"""Check the cost of remembering out-of-vocabulary partials on intended phrases.

Synthetic English, fixed command set, fresh decoder state per phrase. A
clean, exact endpoint tests address eligibility only. No desktop attached.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path

from aftertouch.cues import VOICE
from aftertouch.speech import VoskStream
from aftertouch.steering import Address, Channel
from lab.audio import synthesize
from lab.printshop import COLOR_WORDS

from .ambient import decode
from .trials import system
from .voice import HELD_OUT, VOICES

COMMANDS = (
    "show me saturation",
    "raise saturation slowly",
    "turn it up slowly",
    "keep going",
    "a bit more",
    "there",
    "stop",
    "right there",
    "raise exposure by one",
    "undo exposure",
    "restore exposure",
    "back to cue",
    "resume now",
    "hand it back",
    "my turn",
    "disconnect",
    "go faster",
    "lower that",
    "reduce saturation",
    "raise lightness by one",
    "undo lightness",
    "restore lightness",
    "earlier sample",
    "later sample",
)


def compare(goal, events):
    channel = Channel(True, True)
    finals = [w for w, _ in events if w.final]
    exact = [w.text for w in finals] == [goal]
    before = exact and channel.address(goal, True)[0] == Address.COMMAND
    after = (
        before and channel.address(goal, True, uncertain=finals[0].uncertain)[0] == Address.COMMAND
    )
    return Counter(
        n=1,
        exact=int(exact),
        before=int(before),
        after=int(after),
        unknown=int(any(w.uncertain for w, _ in events)),
        question_cost=int(before and not after),
    )


def run(model, output):
    output.mkdir(parents=True, exist_ok=True)
    voices = VOICES + HELD_OUT
    decoders = {
        "commands": VoskStream(model, commands=True),
        "inspector": VoskStream(model, commands=True, extra_words=VOICE + COLOR_WORDS),
    }
    counts = {name: Counter() for name in decoders}
    by_command = {command: Counter() for command in COMMANDS}
    failures = []
    for i, voice in enumerate(voices):
        for j, goal in enumerate(COMMANDS):
            pcm = bytes(32 * 640) + synthesize(goal, voice)
            for name, recognizer in decoders.items():
                if name == "commands" and "lightness" in goal:
                    continue
                events, _ = decode(recognizer, pcm)
                c = compare(goal, events)
                counts[name].update(c)
                by_command[goal].update(c)
                if not c["after"]:
                    failures.append(
                        dict(
                            seed=i * len(COMMANDS) + j,
                            variant=name,
                            task=goal,
                            voice=voice,
                            failure="question" if c["exact"] else "transcription",
                            trace=[
                                dict(kind="sound", epoch=0, ns=1_000_000, data={"synthetic": True}),
                                *(
                                    dict(
                                        kind="recognition",
                                        epoch=0,
                                        ns=w.end_ns,
                                        data=dict(
                                            final=w.final,
                                            exact=w.text == goal,
                                            uncertain=w.uncertain,
                                        ),
                                    )
                                    for w, _ in events
                                ),
                            ],
                        )
                    )
        print(voice, counts, flush=True)
    result = dict(
        system=system(),
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        scope="Eligibility of exact final transcripts. No planner or desktop. eSpeak NG, 145 wpm.",
        lead_ms=640,
        tail_ms=1200,
        voices=voices,
        recognizer="Vosk small en-us 0.15",
        totals={k: sum(c[k] for c in counts.values()) for k in counts["commands"]},
        by_grammar=counts,
        by_command=by_command,
    )
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    with (output / "failures.jsonl").open("w") as f:
        for row in failures:
            print(json.dumps(row, separators=(",", ":")), file=f)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--output", type=Path, default=Path("runs/phrases"))
    run(**vars(parser.parse_args()))
