"""Optional streaming speech. Audio is mono signed PCM16 LE, 16 kHz, never spooled."""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import queue
import re
import threading
import time
import uuid
from array import array
from collections.abc import AsyncIterator
from pathlib import Path
from typing import TYPE_CHECKING

from .adapters.base import Capabilities
from .steering import (
    CORRECT,
    DOWN,
    SHOW,
    UP,
    Address,
    Channel,
    SpeechSequence,
    clause,
    direct_request,
    local_signal,
    slider_names,
    wait_for_phrase,
)
from .timing import MS, SECOND, WordCue, Words
from .types import Refused

if TYPE_CHECKING:
    from .session import Session

RATE = 16000
# A recognizer endpoint is not proof of a pause in the physical sound.
# Count quiet samples, never callback or thread scheduling gaps.
_QUIET_GAP = RATE * 32 // 100
COMMANDS = (
    "after touch",
    "stop",
    "pause",
    "resume",
    "resume now",
    "resume control",
    "hand it back",
    "restore exposure",
    "cancel",
    "disconnect",
    "end session",
    "mute",
    "there",
    "right there",
    "that is enough",
    "slower",
    "faster",
    "go ahead",
    "back to cue",
    "keep going",
    "a bit more",
    "a little more",
    "more",
    "my turn",
    "show me what you changed",
    "take over",
    "clear",
    "clear cue",
    "switch to the other window",
    "show me",
    "where is",
    "point to",
    "turn it up slowly",
    "turn it down slowly",
    "raise",
    "increase",
    "lower",
    "less",
    "reduce",
    "bring it up slowly",
    "a little",
    "by one",
    "by two",
    "by three",
    "by five",
    "by ten",
    "undo",
    "actually undo just that",
    "undo only",
    "restore",
    "saturation",
    "exposure",
    "warmth",
    "undo exposure",
    "restore exposure",
    "raise exposure by one",
    "increase saturation slowly",
    "show me saturation",
    "adjust",
    "gradually",
    "slowly",
    "please",
    "[unk]",
)


# A negative word must be representable, and cannot vanish on a later
# revision. Keep the independent stop grammar fixed.
_NEGATIVES = ("please don't", "do not", "never", "not yet", "not now", "wait", "no")


# Extra vocabulary for the interactive Linux bar. The short benchmark
# grammar stays available so historical speech trials remain reproducible.
PRACTICE_WORDS = (
    "tandem",
    "guide me",
    "help me",
    "next step",
    "show me around",
    "what can i do here",
    "improve this picture",
    "show option one",
    "show option two",
    "show option three",
    "what does saturation do",
    "what does this do",
    "can you explain that",
    "what else is here",
    "next control",
    "end tour",
    "check again",
    "end guide",
    "make it warmer",
    "make it cooler",
    "make this brighter",
    "make it darker",
    "then bring out the colors",
    "how do i make the colors pop",
    "can you show me how to make the colors pop",
    "undo just that",
)


def voice_energy(pcm: bytes) -> bool:
    samples = memoryview(pcm).cast("h")
    return sum(x * x for x in samples) > len(samples) * 230**2


class _VoskPass:
    """One independent decoder and a bounded short-sound buffer."""

    def __init__(self, model, grammar: tuple[str, ...]):
        self.model, self.grammar = model, grammar
        self.reset()

    def _decoder(self):
        from vosk import KaldiRecognizer

        args = (json.dumps(self.grammar),) if self.grammar else ()
        return KaldiRecognizer(self.model, RATE, *args)

    def _new_decoder(self):
        self.decoder = self._decoder()
        self.decoder.SetWords(True)
        self.stream_start = None

    def reset(self):
        self._new_decoder()
        self._cut = False
        self.sequence = SpeechSequence()
        self._next()

    def _restart(self):
        # Rotating a decoder must not clear a prior negative fragment.
        sequence = self.sequence
        self.reset()
        self.sequence = sequence

    def _next(self):
        self.interval = uuid.uuid4().hex
        self.onset = None
        self.revision = 0
        self.previous = ""
        self.uncertain = False
        self.directions = 0
        self.quiet_samples = 0
        self._candidate: bytearray | None = bytearray() if self.grammar else None

    def forget_audio(self):
        self._candidate = None

    def _veto_only(self) -> str:
        """Rescore a missed short sound without leading silence. Never issue an edit."""
        if not self._candidate or self.revision:
            return ""
        local = self._decoder()
        audio = bytes(self._candidate)
        self._candidate = None
        result = local.Result() if local.AcceptWaveform(audio) else local.FinalResult()
        text = json.loads(result).get("text", "").strip()
        signal = local_signal(text, moving=True)
        return signal if signal in ("stop", "pause", "cancel", "there") else ""

    def finish_brake_interval(self, interval: str) -> bool:
        """Acknowledge silence after an irreversible local veto.

        A normal instruction always waits for the recognizer's own endpoint.
        After a partial brake we already sealed the interval. Drain its tail,
        then allow a new interval without waiting for a second final veto.
        Require real quiet samples, never just a gap in callback delivery.
        """
        if interval != self.interval or self.quiet_samples < _QUIET_GAP:
            return False
        self._restart()
        return True

    def feed(self, ns: int, pcm: bytes, *, finish=False) -> Words | None:
        if len(pcm) > RATE or len(pcm) % 2:
            raise ValueError("Expected up to 500 ms of PCM16")
        if (
            pcm
            and self.grammar
            and self.onset is None
            and not self.revision
            and not self.uncertain
            and self.quiet_samples >= 2 * RATE
        ):
            # Long idle runs can make Kaldi split the next instruction
            # mid-word. Start a fresh decoder during confirmed quiet only.
            # Keep the interval and any veto tracking outside the decoder.
            self._new_decoder()
            self.quiet_samples = 0
        if pcm and self.stream_start is None:
            self.stream_start = ns
        if pcm:
            if voice_energy(pcm):
                # If the preceding endpoint cut through speech, this may be
                # the rest of a negated instruction. It can only veto.
                self.uncertain |= self._cut
                self.quiet_samples = 0
                if self.onset is None:
                    self.onset = ns
            else:
                self.quiet_samples += len(pcm) // 2
                if self.quiet_samples >= _QUIET_GAP:
                    self._cut = False
            if self.onset is not None and self._candidate is not None:
                if len(self._candidate) + len(pcm) <= RATE * 2 * 2:
                    self._candidate.extend(pcm)
                else:
                    self._candidate = None
        if finish:
            result = self.decoder.FinalResult()
            final = True
        else:
            final = bool(self.decoder.AcceptWaveform(pcm))
            result = self.decoder.Result() if final else self.decoder.PartialResult()
        parsed = json.loads(result)
        text = parsed.get("text" if final else "partial", "").strip()
        text = re.sub(r"^after touch\b", "aftertouch", text)
        # An unknown token can vanish on the last revision. Preserve the
        # uncertainty through the endpoint, independently of the words.
        self.uncertain |= "[unk]" in text or (self._cut and bool(text))
        conflict = False
        if self.grammar:
            # An ambiguous direction can also disappear before the final
            # transcript. Only a marked, complete correction resolves that
            # conflict. Unknown audio is never cleared this way.
            request = direct_request(text)
            direction = int(bool(UP.search(request))) | (2 if DOWN.search(request) else 0)
            self.directions |= direction
            corrected = final and CORRECT.search(text) and direction in (1, 2)
            conflict = self.directions == 3 and not corrected
        withhold = self.grammar and self.sequence.withhold(
            self.interval, text, final, uncertain=self.uncertain or conflict
        )
        if text:
            self._candidate = None
        elif (
            self.grammar
            and self.onset is not None
            and not self.previous
            and not finish
            and (final or self.quiet_samples >= RATE * 60 // 100)
        ):
            # A missed sound can otherwise pin onset to a previous utterance
            # forever. Blank speech stays unactionable and the next interval
            # begins with a fresh timestamp. Only a veto may be recovered.
            words = Words(
                self.interval,
                self.revision + 1,
                self._veto_only(),
                self.onset,
                ns + len(pcm) * MS // 32,
                True,
                veto_only=True,
            )
            cut = self.quiet_samples < _QUIET_GAP
            self._restart()
            self._cut = cut
            return words
        if not final and text == self.previous:
            return None
        if not text and not self.previous and (not final or self.onset is None):
            if final:
                self._next()
            return None
        self.revision += 1
        self.previous = text
        start, end = self.onset or ns, ns + len(pcm) * MS // 32
        cues = []
        if final and self.stream_start is not None:
            for item in parsed.get("result", ()):
                if item.get("word") in ("that", "this", "there"):
                    center = self.stream_start + round((item["start"] + item["end"]) * SECOND / 2)
                    if start <= center <= end:
                        cues.append(WordCue(item["word"], center))
        words = Words(
            self.interval,
            self.revision,
            text,
            start,
            end,
            final,
            tuple(cues[:3]),
            uncertain=bool(self.uncertain or conflict or withhold),
        )
        if final:
            self._cut = bool(self.grammar and not finish and self.quiet_samples < _QUIET_GAP)
            self._next()
        return words


class VoskStream(_VoskPass):
    """One mutable transcript per interval. A second pass may only stop input."""

    capabilities = Capabilities(
        "vosk",
        ("pcm16/16000/mono",),
        "word revisions",
        "monotonic ns",
        "local reset",
        "in process",
        16000 * 15,
        50,
        True,
        "on device",
    )

    _stop_pass: _VoskPass | None = None
    _stopped = ""
    _detected = ""

    def __init__(
        self, path: Path, *, commands=False, extra_words: tuple[str, ...] = (), stop_guard=False
    ):
        if not (path / "am" / "final.mdl").is_file():
            raise Refused("Provision a local Vosk model first")
        import vosk

        vosk.SetLogLevel(-1)
        model = vosk.Model(str(path))
        choices = ("earlier sample", "later sample")
        # A fixed recognition grammar limits dependence on new task vocabulary.
        # Share the immutable model but never share decoder or waveform history.
        if stop_guard and commands and extra_words:
            self._stop_pass = _VoskPass(model, COMMANDS + choices)
        vocabulary = COMMANDS + extra_words + _NEGATIVES + choices if commands else ()
        super().__init__(model, vocabulary)

    def reset(self):
        super().reset()
        if self._stop_pass:
            self._stop_pass.reset()
        self._stopped = self._detected = ""

    def forget_audio(self):
        super().forget_audio()
        if self._stop_pass:
            self._stop_pass.forget_audio()

    def feed(self, ns: int, pcm: bytes, *, finish=False) -> Words | None:
        if not self._stop_pass:
            return super().feed(ns, pcm, finish=finish)
        active, revision, onset = self.interval, self.revision, self.onset
        sealed = self._stopped == active
        veto = self._stop_pass.feed(ns, pcm, finish=finish)
        words = super().feed(ns, pcm, finish=finish)
        if sealed:
            return None
        if (
            not veto
            or self._detected == veto.interval
            or local_signal(veto.text, moving=True) != "stop"
        ):
            return words
        self._detected = veto.interval
        if words:
            primary = local_signal(words.text, moving=True)
            if primary in ("disconnect", "end session", "stop") or (
                words.final and primary == "mute"
            ):
                return words
        # Never publish the second transcript, an adjustment or a resume.
        # Seal the primary interval even when the two endpoints disagree.
        self._stopped = active
        return Words(
            active, revision + 1, "stop", onset or veto.start_ns, veto.end_ns, True, veto_only=True
        )

    async def stream(self, chunks: AsyncIterator[tuple[int, bytes]]) -> AsyncIterator[Words]:
        async for ns, chunk in chunks:
            words = await asyncio.to_thread(self.feed, ns, chunk)
            if words:
                yield words
        last = await asyncio.to_thread(self.feed, time.monotonic_ns(), b"", finish=True)
        if last:
            yield last


def packet_start_ns(received_ns: int, frames: int, clock) -> int:
    """Timestamp the oldest sample, in the session clock.

    PortAudio's host clock has an unrelated origin. Only take its difference.
    A provider can report no ADC time or less than one packet of latency.
    Never use that to move speech forward across a local control change.
    """
    minimum = frames * SECOND // RATE
    adc = getattr(clock, "inputBufferAdcTime", 0.0)
    current = getattr(clock, "currentTime", 0.0)
    if adc and current:
        age = current - adc
        if math.isfinite(age) and age > 0:
            # Keep invalid or stalled values on the stale side of the guard.
            return received_ns - max(minimum, round(min(2.0, age) * SECOND))
    return received_ns - minimum


def cue_ready(words: Words, timeline) -> bool:
    """A second decoder revision does not imply a stable object name."""
    if words.revision < 2 or words.final or words.uncertain or timeline is None:
        return False
    request = clause(words.text)
    if SHOW.search(request):
        return True
    old = timeline.words.get(words.interval)
    if not old or old.uncertain or old.final or not timeline.latest:
        return False
    names = slider_names(request, timeline.latest)
    if not names:
        return True
    previous = clause(old.text)
    return (
        len(names) == 1
        and names == slider_names(previous, timeline.latest)
        and (request == previous or request.startswith(previous + " "))
    )


class VoiceInput:
    """Feed physical microphone chunks or pace a synthetic waveform through the same path."""

    def __init__(self, session: Session, recognizer: VoskStream, channel: Channel):
        self.session = session
        self.recognizer = recognizer
        self.channel = channel
        self.loop = asyncio.get_running_loop()
        self.buffer: queue.Queue[tuple[int, bytes] | None] = queue.Queue(maxsize=30)
        self.worker: threading.Thread | None = None
        self.device = None
        self.terminated = False
        self.failure: str | None = None
        self._reading = asyncio.Event()
        self._activated = False
        self._physical = False
        self._stream_seen = False
        self._quiet_since = 0
        self.level = 0.0
        self.blocked_interval = ""
        self.held_interval = ""
        self.answers: asyncio.Queue = asyncio.Queue(maxsize=10)
        self._tasks: set[asyncio.Task] = set()

    def _deliver(self, words: Words, address: Address, receipt=None):
        if self.terminated or self.session.muted:
            return

        async def deliver():
            if self.terminated or self.session.muted:
                return
            if receipt:
                self.session._seal(words.interval)
                self.session._emit(
                    "transcript",
                    interval=words.interval,
                    text=words.text,
                    final=True,
                    revision=words.revision,
                )
                result = await self.session.finish_brake(receipt)
            else:
                ready = cue_ready(words, getattr(self.session, "timeline", None))
                result = await self.session.hear(words, address=address, stable=ready)
            if result.status not in ("ignored", "listening"):
                if self.answers.full():
                    self.answers.get_nowait()
                self.answers.put_nowait((words.interval, result))

        task = asyncio.create_task(deliver())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def handle(self, words: Words):
        if self.terminated or self.session.muted or self.blocked_interval == words.interval:
            return
        channel = self.channel
        moving = bool(self.session.actions.moving)
        address, text = channel.address(words.text, moving, uncertain=words.uncertain)
        if address == Address.AMBIENT:
            if words.final and getattr(self.session, "_audio_shared", False):
                self.loop.call_soon_threadsafe(self.session.end_unaddressed, words.start_ns)
            return
        words = Words(
            words.interval,
            words.revision,
            text,
            words.start_ns,
            words.end_ns,
            words.final,
            words.cues,
            words.veto_only,
            words.uncertain,
        )
        signal = local_signal(text, moving=moving)
        receipt = None
        if signal == "cancel task":
            signal = "cancel"
        if signal in ("stop", "pause", "there", "cancel") and not (
            signal == "there"
            and wait_for_phrase(text, final=words.final, held=self.session.gate.suspended)
        ):
            # Call the synchronous gate directly on the decoder thread.
            self.blocked_interval = words.interval
            detected = self.session.clock.now()
            receipt = self.session.brake_now(
                signal, cue_ns=words.start_ns, received_ns=detected, veto_only=words.veto_only
            )
            self.session.trace.add(
                "local_keyword",
                receipt.epoch,
                onset_to_detection_ms=(detected - words.start_ns) / MS,
                recovered=words.veto_only,
            )
        elif "[unk]" in text and address == Address.COMMAND:
            # Never trim uncertain words into an affirmative instruction.
            if not words.final:
                return
            words = Words(words.interval, words.revision, "", words.start_ns, words.end_ns, True)
        self.loop.call_soon_threadsafe(self._deliver, words, address, receipt)

    hold_on_voice = True

    def feed(self, ns: int, pcm: bytes):
        if self.terminated or self.failure:
            return None
        if getattr(self.session, "_audio_shared", False):
            self.loop.call_soon_threadsafe(self.session.live_chunk, ns, pcm)
        # The energy hold is due on this packet even when decoding it is
        # slow. Keep the fallback below for recognizers with their own VAD.
        if (
            self.hold_on_voice
            and self.channel.armed
            and isinstance(self.recognizer, VoskStream)
            and self.recognizer.onset is None
            and self.recognizer.interval not in (self.blocked_interval, self.held_interval)
            and voice_energy(pcm)
        ):
            self.held_interval = self.recognizer.interval
            self.session.voice_onset(ns)
        words = self.recognizer.feed(ns, pcm)
        if self.terminated or self.failure:
            return None
        if (
            self.hold_on_voice
            and self.channel.armed
            and self.recognizer.onset is not None
            and self.recognizer.interval not in (self.blocked_interval, self.held_interval)
        ):
            self.held_interval = self.recognizer.interval
            self.session.voice_onset(self.recognizer.onset)
        if words:
            self.handle(words)
        if (
            self.blocked_interval
            and isinstance(self.recognizer, VoskStream)
            and self.recognizer.finish_brake_interval(self.blocked_interval)
        ):
            self.session.trace.add("brake_endpoint", self.session.gate.epoch)
        return words

    packet_timeout = 0.65

    def _fail(self, message):
        """The callback and decoder can only remove authority, even after a late error."""
        if self.terminated or self.failure:
            return
        self.failure = message
        self.session.interrupt("host")
        self.loop.call_soon_threadsafe(self.close)

    def _decode(self):
        try:
            while not self.terminated:
                try:
                    item = self.buffer.get(timeout=self.packet_timeout)
                except queue.Empty:
                    self._fail("Audio stopped arriving. Check the input device.")
                    break
                if item is None:
                    break
                ns, pcm = item
                if self.session.muted:
                    continue
                self.session.trace.add(
                    "mic", self.session.gate.epoch, start_ns=ns, duration_ms=len(pcm) / 32
                )
                if self.session.clock.now() - ns > 450 * MS:
                    self._fail("Speech processing fell behind. Try typing.")
                    break
                samples = array("h", pcm)
                self.level = min(1.0, sum(abs(x) for x in samples) / (len(samples) * 3100))
                self.feed(ns, pcm)
        except Exception:
            self._fail("Local speech recognition failed. Type or restart the microphone.")

    def _callback(self, data, frames, clock, status):
        if self.terminated or self.failure:
            return
        if status or not frames or len(data) != frames * 2:
            self._fail("Audio was interrupted. Check the input device.")
            return
        if not self._stream_seen:
            self._stream_seen = True
            self.loop.call_soon_threadsafe(self._reading.set)
        if not self._activated or self.session.muted:
            return
        end = time.monotonic_ns()
        ns = packet_start_ns(end, frames, clock)
        if end - ns > 450 * MS:
            self._fail("Delayed audio. Check the input device.")
            return
        packet = bytes(data)
        if self.hold_on_voice and self.channel.armed and voice_energy(packet):
            # A stalled decoder must never delay the brake. Coalesce contiguous
            # energy and keep the decoder's own interval check as a fallback.
            if not self._quiet_since or ns - self._quiet_since >= 160 * MS:
                self.session.voice_onset(ns)
            self._quiet_since = end
        try:
            self.buffer.put_nowait((ns, packet))
        except queue.Full:
            self._fail("Speech processing fell behind. Try typing.")

    async def start(self, *, stream_factory=None, timeout=2.0):
        """Explicit mic opt-in. Require real callbacks, even if all samples are zero."""
        if self.device or self.terminated or self._physical or not self.channel.armed:
            raise Refused("Create a fresh armed voice input")
        self.session.bind_microphone(self._release)
        self._physical = True

        def allocate():
            factory = stream_factory
            if factory is None:
                import sounddevice

                factory = sounddevice.RawInputStream
            return factory(
                samplerate=RATE, blocksize=320, channels=1, dtype="int16", callback=self._callback
            )

        def release_late(done):
            if not done.cancelled() and done.exception() is None:
                with contextlib.suppress(Exception):
                    done.result().close()

        assigned = False
        opening = self.loop.run_in_executor(None, allocate)
        try:
            async with asyncio.timeout(timeout):
                stream = await asyncio.shield(opening)
                if self.terminated:
                    raise Refused("Microphone opening cancelled")
                self.device = stream
                assigned = True
                self.device.start()
                await self._reading.wait()
            if self.terminated or self.failure or not self._stream_seen:
                raise Refused(self.failure or "Microphone opening cancelled")
            self.worker = threading.Thread(target=self._decode, daemon=True, name="local speech")
            self.session.mic(True)
            self._activated = True
            self.worker.start()
        except BaseException as exc:
            if not assigned:
                opening.add_done_callback(release_late)
            self.close()
            if isinstance(exc, TimeoutError):
                raise Refused("No audio samples. Check your input device.") from exc
            raise

    def close(self):
        if self.terminated:
            return
        if self._physical:
            # The session owns the release callback, including during startup.
            self.session.mic(False)
        else:
            if not self.session.muted:
                self.session.mic(False)
            self._release()

    def _release(self):
        self.terminated = True
        self._reading.set()
        self._activated = False
        self.level = 0.0
        if isinstance(self.recognizer, VoskStream):
            self.recognizer.forget_audio()
        while not self.buffer.empty():
            with contextlib.suppress(queue.Empty):
                self.buffer.get_nowait()
        self.buffer.put_nowait(None)
        for task in self._tasks:
            if task is not asyncio.current_task():
                task.cancel()
        if self.device:
            device, self.device = self.device, None
            device.close()
        # Never join a stuck decoder on the UI or stop path. All late callbacks
        # see terminated before they can enqueue commands.
