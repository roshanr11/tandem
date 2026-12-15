"""A test participant for a change of mind in a stock video editor.

Use typed commands, local speech or a change of modality. The commands are
submitted through Session and the normal speech callback. The participant
never issues raw GUI input during the grant.
"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import asdict

from aftertouch.cues import VOICE
from aftertouch.speech import VoskStream, voice_energy
from aftertouch.steering import Channel
from aftertouch.timing import MS

from .audio import synthesize
from .environment import wait_until
from .stream import ClockedInput, MeteredVoice

LINES = {
    "show": "show me saturation",
    "move": "turn it up slowly",
    "renew": "keep going",
    "brake": "there",
    "correct": "back to cue",
    "try": "raise exposure by one",
    "restore": "restore exposure",
    "handoff": "hand it back",
    "end": "disconnect",
}
ALTERNATE = {
    "show": ("Show me where to adjust saturation.", "Where is saturation?"),
    "move": ("Okay, you do it. Bring it up slowly.", "Increase saturation slowly"),
    "renew": ("A bit more.", "Keep going."),
    "try": ("Now raise exposure by one.", "Increase exposure by 1."),
    "restore": ("Actually, undo just that. Keep the color.", "Undo exposure."),
    "handoff": ("Show me what you changed. I'll do the next one.", "Hand it back."),
}


def prepare(seed, mode, model, voice):
    rng = random.Random(seed)
    spoken = (
        set(LINES)
        if mode == "speech"
        else {"brake", "correct", "try", "handoff", "end"}
        if mode == "switch"
        else set()
    )
    lines = dict(LINES)
    lines.update(
        {step: rng.choice(choices) for step, choices in ALTERNATE.items() if step not in spoken}
    )
    if seed % 2 == 0:
        lines["renew"] = "a bit more"
    if seed % 4 == 2:
        lines["brake"] = "right there"
    clips = {step: synthesize(lines[step], voice) for step in sorted(spoken)}
    model = VoskStream(model, commands=True, extra_words=VOICE) if spoken else None
    return lines, clips, model


class Direction:
    def __init__(self, session, row, prepared, *, take=None):
        self.session = session
        self.row = row
        self.lines, self.clips, self.recognizer = prepared
        self.mic = None
        self.take = take
        self.typing = None
        self.row["commands"] = []

    async def __aenter__(self):
        if self.recognizer:
            self.mic = MeteredVoice(
                self.session, self.recognizer, Channel(armed=True, hands_free=True), synthetic=True
            )
            await self.mic.start(stream_factory=ClockedInput)
            self.stream = self.mic.device
            if self.take:
                self.take.voice = self.mic
                await self.take.listening()
        self.row["start_ns"] = time.monotonic_ns()
        return self

    async def __aexit__(self, *args):
        if self.mic:
            self.mic.close()
            self.row["blocks"] = self.stream.blocks
            self.row["worst_source_lag_ms"] = self.stream.lag_ns / MS
            self.row["input_failure"] = self.mic.failure
        if self.typing:
            await self.typing

    async def ask(self, step):
        row = self.row
        row["stage"] = step
        start = time.monotonic_ns()
        text = self.lines[step]
        spoken = step in self.clips
        item = dict(step=step, spoken=spoken, command=text)
        row["commands"].append(item)
        if spoken:
            pcm = self.clips[step]
            start = await self.stream.play(pcm)
            if self.take:
                self.take.audio(start, pcm, text)
            if step == "brake":
                row["onset_ns"] = start + next(
                    i * 31250 for i in range(0, len(pcm), 640) if voice_energy(pcm[i : i + 640])
                )
            try:
                if step == "move":
                    await wait_until(
                        lambda: any(
                            w.final and w.start_ns >= start - 5 * MS
                            for w in self.mic.synthetic_words
                        ),
                        3,
                    )
                    return
                _, answer = await self.mic.answer_after(start, 4.2)
            finally:
                self.mic.transcript(item, start)
        elif step == "move":
            self.typing = asyncio.create_task(self.session.command(text))
            return
        else:
            if step == "brake":
                row["onset_ns"] = start
            answer = await self.session.command(text)
        item["answer"] = asdict(answer)
        item["latency_ms"] = (time.monotonic_ns() - start) / MS
        return answer

    async def direct(self, participant):
        s = self.session
        row = self.row
        cue = await self.ask("show")
        assert cue.status == "shown" and s.desktop.overlay.mark, "No cue"
        await asyncio.sleep(1.2 if self.take else 0.12)
        participant.shown()
        await self.ask("move")
        await wait_until(lambda: s.actions.moving and s.actions.moving.after >= 1.10, 3)
        more = await self.ask("renew")
        assert more.status == "renewed", "Gesture not renewed"
        if self.take:
            self.take.panel.message("Continuing briefly. Say “there” to hold.")
        await asyncio.sleep(row["delay"])
        held = await self.ask("brake")
        assert held.status == "stopped" and held.brake and not s.gate.paused, "No verified stop"
        stop = held.brake
        row["held"] = asdict(stop)
        assert stop.settled is not None, "Unknown settled value"
        if stop.cue is not None and stop.cue != stop.settled:
            await asyncio.sleep(0.77 if self.mic else 0.12)
            fixed = await self.ask("correct")
            row["correction"] = fixed.status
            assert fixed.verified, "No verified correction"
        await asyncio.sleep(0.81 if self.mic else 0.22)
        participant.colored()
        raised = await self.ask("try")
        assert raised.verified, "No verified exposure change"
        await asyncio.sleep(1.35 if self.take else 0.36)
        participant.raised()
        restore = await self.ask("restore")
        assert restore.verified, "No verified restoration"
        await asyncio.sleep(0.93 if self.take else 0.37)
        participant.restored()
        handoff = await self.ask("handoff")
        assert handoff.status == "handoff" and not s.gate.enabled, "No handoff"
        row["handoff_ns"] = time.monotonic_ns()
        await asyncio.sleep(1.65 if self.take else 0.25)
        await self.ask("end")
        assert not s.grants and (not self.mic or self.stream.shutdown.is_set()), (
            "Session still active"
        )
        row["session_ms"] = (time.monotonic_ns() - row["start_ns"]) / MS
