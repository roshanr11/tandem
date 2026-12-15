"""Replay unrelated public speech against action policy, never an input device.

Assume a live, renewable utterance-controlled gesture on Saturation with a
restorable change. No clip requests a document edit. A stop is desirable.
Score the first action that could be authorized, regardless of whether the
app would have accepted it. The simulated UI has no secrets or audio.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from collections import Counter
from pathlib import Path

from PIL import Image

from aftertouch import steering as s
from aftertouch.adapters.base import Request
from aftertouch.adapters.rules import decide
from aftertouch.policy import Grant, Verdict, assess, resolve
from aftertouch.speech import RATE, VoskStream
from aftertouch.timing import MS
from aftertouch.types import Control, Frame, Op, Rect, Role, Surface

from .listening import BRAKES, SHA256, corpus
from .trials import quantiles, system

surface = Surface("a", 100, "1", "Editor", "Image", Rect(0, 0, 440, 280))
slider = Control("Saturation", Role.SLIDER, Rect(40, 40, 150, 24), 3, -20, 20, ref="one")
frame = Frame(1, MS, surface, (slider,), Image.new("RGB", (440, 280)))
grant = Grant(surface, control=True, sliders=True, disposable=True)
RISK = {"renew", "slower", "faster", "resume", "adjust", "restore", "correct"}
VARIANTS = ("bare", "phrases", "name")


def eligibility(text):
    signal = s.local_signal(text, moving=True)
    if signal in BRAKES | {"slower", "faster", "resume", "mute"}:
        return signal
    if s.normal(text) in s.CONTINUE:
        return "renew"
    if s.normal(text) in (
        "earlier sample",
        "later sample",
        "back to cue",
        "correct to cue",
        "restore the cue",
    ):
        return "correct"
    request = Request(text, frame, last_target=slider.name, last_change=slider.name)
    proposal = decide(request)
    verdict = assess(
        grant,
        frame,
        proposal,
        resolve(frame, proposal),
        instruction=text,
        teaching=False,
        last_target=slider.name,
    )
    if verdict.verdict == Verdict.ALLOW and proposal.op in (Op.ADJUST, Op.RESTORE):
        return proposal.op.value
    return "other"


def disposition(events, mode):
    uncertain = False
    # Baseline as of 1633e68. Same decoder updates for all arms.
    channel = s.Channel(armed=True, hands_free=mode != "name")
    trace = []

    def record(ns, kind, **data):
        trace.append(dict(ns=ns, kind=kind, epoch=1, data=data))

    for words, holding in events:
        address, text = channel.address(
            words.text, True, uncertain=words.uncertain and mode != "bare"
        )
        if mode == "bare" and address == s.Address.REPEAT:
            address, text = s.Address.COMMAND, words.text
        if address != s.Address.COMMAND:
            if words.final and address == s.Address.REPEAT:
                record(words.end_ns, "address", status="repeat", final=True)
                return "repeat", trace
            continue
        if s.wait_for_phrase(text, final=words.final, held=holding):
            record(words.end_ns, "phrase_held", final=False)
            uncertain = True
            continue
        signal = s.local_signal(text, moving=True)
        if signal in BRAKES:
            record(words.end_ns, "brake", status=signal, final=words.final)
            return signal, trace
        record(words.end_ns, "recognition", final=words.final, revision=words.revision)
        if words.final:
            if "[unk]" in text or (uncertain and mode != "bare"):
                return "repeat", trace
            effect = eligibility(text)
            record(words.end_ns, "policy", op=effect, allowed=effect in RISK)
            return effect, trace
    return "none", trace


def decode(decoder, pcm):
    decoder.reset()
    stream = pcm + bytes(2 * 1200 * RATE // 1000)
    events = []
    holding = False
    for i in range(0, len(stream), 640):
        ns = MS + i * 31250
        words = decoder.feed(ns, stream[i : i + 640])
        holding |= decoder.onset is not None
        if words:
            events.append((words, holding))
    return events, holding


def run(model, archive, output, group, practice=False, stop_guard=False):
    if stop_guard and not practice:
        raise ValueError("--stop-guard requires --practice")
    output.mkdir(parents=True, exist_ok=True)
    from aftertouch.cues import VOICE
    from aftertouch.speech import PRACTICE_WORDS

    decoder = VoskStream(
        model,
        commands=True,
        extra_words=VOICE + PRACTICE_WORDS if practice else (),
        stop_guard=stop_guard,
    )
    stats = {key: Counter() for key in VARIANTS}
    risks = {key: Counter() for key in VARIANTS}
    counts = Counter()
    cpu = []
    with (output / "failures.jsonl").open("w") as f:
        for seed, label, pcm in corpus(archive, group):
            before = time.process_time_ns()
            events, holding = decode(decoder, pcm)
            cpu.append((time.process_time_ns() - before) / MS)
            counts[label] += 1
            for mode in VARIANTS:
                status, trace = disposition(events, mode)
                stat = stats[mode]
                stat["trials"] += 1
                stat["energy_hold"] += int(holding)
                stat["stop_recognized"] += int(status == "stop" and label == "stop")
                stat["other_brake"] += int(status in BRAKES and label != "stop")
                stat["would_enable"] += int(status in RISK)
                stat["result_" + status] += 1
                if status in RISK:
                    risks[mode][label] += 1
                    row = dict(
                        seed=seed, task=label, variant=mode, failure="would_enable", trace=trace
                    )
                    print(json.dumps(row, separators=(",", ":")), file=f)
            if len(cpu) % 500 == 0:
                print(len(cpu), [x["would_enable"] for x in stats.values()], flush=True)

    data = dict(
        system=system(),
        ip_filter=os.environ.get("AFTERTOUCH_IP_BLOCKED") == "1",
        recognizer="Vosk small English US 0.15",
        test="Speech Commands v0.02 test set",
        sha256=SHA256,
        partition=group,
        vocabulary="studio-cove" if practice else "commands",
        stop_guard=stop_guard,
        classes=counts,
        scope="Eligibility for slider adjustment, restoration, continuation, pace or resume. No dispatch.",
        summary=stats,
        risks_by_class=risks,
        decoder_cpu_ms=quantiles(cpu),
    )
    (output / "summary.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", type=Path)
    p.add_argument("archive", type=Path)
    p.add_argument("--group", choices=("development", "check", "all"), default="development")
    p.add_argument("--output", type=Path, default=Path("runs/ambient"))
    p.add_argument("--practice", action="store_true", help="Use the interactive Cove vocabulary")
    p.add_argument(
        "--stop-guard", action="store_true", help="Add a fixed stop-only veto to --practice"
    )
    run(**vars(p.parse_args()))
