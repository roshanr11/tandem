"""The physical mic is optional. No decoder package or device needed here."""

from types import SimpleNamespace

import pytest

from aftertouch.speech import VoiceInput
from aftertouch.steering import Address, Channel
from aftertouch.timing import MS, Timeline, VirtualClock, Words


def test_revise_interval_once_only():
    clock = VirtualClock(1234 * MS)
    t = Timeline(clock)
    assert t.revise(Words("i", 1, "make it", 10, 50, False))
    assert t.revise(Words("i", 2, "no", 10, 650, False))
    assert not t.revise(Words("i", 3, "new", 11, 900, False))
    assert t.revise(Words("i", 4, "only the heading", 10, 1000, True))
    assert not t.revise(Words("i", 5, "both", 10, 2000, True))
    assert list(t.words) == ["i"] and t.words["i"].text == "only the heading"
    clock.advance(31)
    assert not t.revise(Words("old", 1, "more", 10, 700, True))
    t.prune()
    assert not t.words


def test_addressing():
    assert Channel().address("Aftertouch raise exposure", True)[0] == Address.AMBIENT
    channel = Channel(armed=True)
    assert channel.address("raise exposure", True)[0] == Address.AMBIENT
    assert channel.address("Aftertouch, stop", True)[0] == Address.COMMAND
    assert channel.address("there", True)[0] == Address.COMMAND
    assert channel.address("there", False)[0] == Address.AMBIENT
    assert channel.address("unmute", True)[0] == Address.AMBIENT
    content = Channel(armed=True, narrating=True)
    assert content.address("send it", False)[0] == Address.NARRATION
    assert content.address("Aftertouch, send it", False)[0] == Address.COMMAND
    assert content.address("stop", True)[0] == Address.COMMAND


async def test_noise_holds_only_once_per_utterance():
    held = []
    s = SimpleNamespace(muted=False, voice_onset=held.append)
    decoder = SimpleNamespace(onset=1200, interval="noise", feed=lambda *_: None)
    voice = VoiceInput(s, decoder, Channel(armed=True))
    for n in range(10):
        voice.feed(1200 + n, b"")
    decoder.interval = "next"
    decoder.onset = 2400
    voice.feed(2400, b"")
    assert held == [1200, 2400]


async def test_keyword_brakes_sync_and_revised_final_does_not_reenable():
    import asyncio

    receipts = []
    seals = []

    async def finish(receipt):
        assert receipt.epoch == 4
        return SimpleNamespace(status="stopped")

    s = SimpleNamespace(
        muted=False,
        actions=SimpleNamespace(moving=True),
        gate=SimpleNamespace(suspended=False),
        brake_now=lambda reason, **_: receipts.append(reason) or SimpleNamespace(epoch=4),
        clock=VirtualClock(500),
        trace=SimpleNamespace(add=lambda *_args, **_kwargs: None),
        _emit=lambda *_args, **_kwargs: None,
        finish_brake=finish,
        _seal=seals.append,
    )
    voice = VoiceInput(s, None, Channel(armed=True, hands_free=True))
    voice.handle(Words("w", 1, "there", 2, 20, False))
    assert receipts == ["there"] and not seals
    voice.handle(Words("w", 2, "keep going", 2, 50, True))
    interval, _ = await asyncio.wait_for(voice.answers.get(), 1)
    assert interval == "w"
    assert receipts == ["there"] and seals == ["w"]


def test_unaddressed_single_word_never_rearms_hands_free():
    c = Channel(True, True)
    assert c.address("Resume", False)[0] == Address.AMBIENT
    for text in ("Resume now", "resume control", "Aftertouch, resume"):
        assert c.address(text, False)[0] == Address.COMMAND
    for word in ("stop", "there", "pause", "disconnect"):
        assert c.address(word, True)[0] == Address.COMMAND


async def test_compound_cue_is_revisable_only_while_motion_is_blocked():
    import asyncio
    import time

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session, Settings

    from .rig import Rig

    r = Rig()
    async with Session(r, Rules(), Settings(pace=0.24)) as session:
        await session.connect([r.grant()])
        session.mic(True)
        task = asyncio.create_task(session.command("raise saturation slowly"))
        await asyncio.sleep(0.13)
        assert session.actions.moving
        now = time.monotonic_ns()
        assert session.voice_onset(now)
        count = len(r.events)
        stream = VoiceInput(session, None, Channel(True, True))
        stream.handle(Words("i", 1, "right there", now, now, False))
        await asyncio.sleep(0.28)
        assert session.gate.suspended and len(r.events) == count
        assert stream.answers.empty()
        stream.handle(Words("i", 2, "right", now, time.monotonic_ns(), True))
        _, out = await asyncio.wait_for(stream.answers.get(), 2)
        assert out.status in ("question", "held") and session.actions.moving is None
        assert len(r.events) == count
        assert (await task).status == "stopped"
        stream.close()


class Device:
    """A controllable callback source. No device access or microphone permission."""

    def __init__(self, *, activate=True, **options):
        self.callback = options["callback"]
        self.ready = activate
        self.closed = self.started = 0

    def start(self):
        self.started += 1
        if self.ready:
            self.quiet()

    def quiet(self):
        self.callback(bytes(640), 320, None, False)

    def close(self):
        self.closed += 1


def quiet_input(s, feed=lambda *_: None):
    decoder = SimpleNamespace(onset=None, interval="audio", feed=feed)
    voice = VoiceInput(s, decoder, Channel(True))
    voice.packet_timeout = 0.15
    return voice


@pytest.mark.parametrize("trigger", ["input_failure", "disconnect"])
async def test_pending_edit_is_revoked_before_microphone_close_returns(trigger):
    """Hold the writer in preflight until the device is inside close()."""
    import asyncio
    import threading

    from aftertouch.adapters.rules import Rules
    from aftertouch.gate import Block, Blocked, Kind, Stroke
    from aftertouch.session import Session

    from .rig import Rig

    checking = threading.Event()
    closing = threading.Event()
    done = threading.Event()

    class SlowClose(Device):
        finished_in_close = False

        def close(self):
            closing.set()
            self.finished_in_close = done.wait(2)
            super().close()

    def preflight(_):
        checking.set()
        assert closing.wait(2), "Device never reached cleanup"

    # No wall-clock expiry can mask a missing interruption.
    clock = VirtualClock(1234 * MS)
    rig = Rig(clock=clock)
    async with Session(rig, Rules(), clock=clock) as session:
        await session.connect([rig.grant()])
        voice = quiet_input(session)
        voice.packet_timeout = 5
        await voice.start(stream_factory=SlowClose)
        device = voice.device
        ticket = session.gate.begin(rig.surface, 200)
        frame = rig.capture(rig.surface)
        session.gate.post(ticket, frame, frame.controls[0], Stroke(Kind.SET, value=1))
        assert len(rig.events) == 1

        frame = rig.capture(rig.surface)
        rig.before = preflight

        def pending():
            try:
                with pytest.raises(Blocked) as error:
                    session.gate.post(ticket, frame, frame.controls[0], Stroke(Kind.SET, value=2))
                assert error.value.code == Block.REVISION
            finally:
                done.set()

        worker = asyncio.create_task(asyncio.to_thread(pending))
        try:
            assert await asyncio.to_thread(checking.wait, 2)
            if trigger == "disconnect":
                await session.disconnect()
            else:
                device.callback(b"", 0, None, True)
        finally:
            await worker
        assert device.finished_in_close and device.closed == 1
        assert session.muted and session.gate.paused
        assert len(rig.events) == 1 and rig.items[0].value == 1


async def test_silence_is_a_working_microphone_until_the_callbacks_end():
    import asyncio

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session

    from .rig import Rig

    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        source = quiet_input(s)
        await source.start(stream_factory=Device)
        device = source.device
        for _ in range(7):
            device.quiet()
            await asyncio.sleep(0.04)
        assert not s.muted and not s.gate.paused and source.level == 0
        await asyncio.sleep(0.25)
        assert s.muted and s.gate.paused and source.terminated and device.closed == 1
        assert "stopped arriving" in source.failure
        await s.resume()
        device.callback(b"", 0, None, True)
        assert not s.gate.paused
        assert not r.events


async def test_no_startup_audio_means_no_listening():
    from functools import partial

    import pytest

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session
    from aftertouch.types import Refused

    from .rig import Rig

    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        source = quiet_input(s)
        with pytest.raises(Refused, match="No audio samples"):
            await source.start(stream_factory=partial(Device, activate=False), timeout=0.10)
        assert s.muted and source.terminated
        assert not any(
            e.kind == "phase" and e.data["phase"] == "listening" for e in s.trace.snapshot()
        )


async def test_mute_switch_and_disconnect_close_a_real_stream_owner_once():
    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session

    from .rig import Rig

    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        for action in ("mute", "switch", "end"):
            source = quiet_input(s)
            await source.start(stream_factory=Device)
            device = source.device
            if action == "mute":
                s.mic(False)
            elif action == "switch":
                await s.switch(Rules())
                await s.resume()
            else:
                await s.disconnect()
            source.close()
            assert device.closed == 1 and s.muted and source.terminated


async def test_late_open_cannot_turn_on_device_after_disconnect():
    import asyncio
    import threading

    import pytest

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session
    from aftertouch.types import Refused

    from .rig import Rig

    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        source = quiet_input(s)
        entered = threading.Event()
        proceed = threading.Event()
        seen = []

        def make(**options):
            entered.set()
            proceed.wait(1)
            seen.append(Device(**options))
            return seen[0]

        opening = asyncio.create_task(source.start(stream_factory=make))
        assert await asyncio.to_thread(entered.wait, 1)
        await s.disconnect()
        proceed.set()
        with pytest.raises(Refused):
            await opening
        await asyncio.sleep(0)
        assert seen[0].closed == 1 and not seen[0].started and s.muted


async def test_hung_decoder_cannot_keep_control_or_dispatch_late():
    import asyncio
    import threading
    import time

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session

    from .rig import Rig

    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        entered = threading.Event()
        proceed = threading.Event()

        def hang(ns, _):
            entered.set()
            proceed.wait(1)
            return Words("old", 1, "Aftertouch raise saturation", ns, time.monotonic_ns(), True)

        source = quiet_input(s, hang)
        await source.start(stream_factory=Device)
        device = source.device
        device.quiet()
        assert await asyncio.to_thread(entered.wait, 1)
        for _ in range(31):
            device.quiet()
        assert s.gate.paused
        await asyncio.sleep(0.025)
        assert s.muted and device.closed == 1
        await s.resume()
        s.mic(True)
        proceed.set()
        await asyncio.to_thread(source.worker.join, 1)
        await asyncio.sleep(0.10)
        assert not r.events and not s.gate.paused


def test_hands_free_requires_a_phrase_for_authority():
    c = Channel(True, True)
    for token in ("more", "less", "up", "raise", "faster", "undo", "down", "lower"):
        assert c.address(token, True) == (Address.REPEAT, "")
        assert c.address("Aftertouch, " + token, True) == (Address.COMMAND, token)
    for phrase in ("go faster", "raise exposure", "a bit more", "restore exposure"):
        assert c.address(phrase, True) == (Address.COMMAND, phrase)
    for brake in ("pause", "mute", "cancel", "there", "disconnect", "end session"):
        assert c.address(brake, True)[0] == Address.COMMAND
        assert Channel(True).address(brake, True)[0] == Address.COMMAND
    for body in ("down", "less", "exposure"):
        assert Channel(True, dictating=True).address(body, False) == (Address.DICTATION, body)


async def test_retracted_cue_or_unqualified_direction_cannot_restore_motion():
    import asyncio
    import time

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session, Settings

    from .rig import Rig

    for partial, final in (
        ("right there", "keep going"),
        ("right there", "lower exposure"),
        ("", "more"),
        ("", "less"),
    ):
        r = Rig()
        async with Session(r, Rules(), Settings(pace=0.24)) as s:
            await s.connect([r.grant()])
            s.mic(True)
            posted = asyncio.Event()
            r.on_post = lambda stroke, event=posted: event.set()
            task = asyncio.create_task(s.command("raise saturation slowly"))
            await asyncio.wait_for(posted.wait(), 1)
            now = time.monotonic_ns()
            assert s.voice_onset(now)
            count = len(r.events)
            stream = VoiceInput(s, None, Channel(True, True))
            if partial:
                stream.handle(Words("i", 1, partial, now, now, False))
            stream.handle(Words("i", 2, final, now, time.monotonic_ns(), True))
            _, out = await asyncio.wait_for(stream.answers.get(), 2)
            assert out.status == "question"
            assert s.gate.paused and not s.actions.moving
            assert (await task).status == "stopped" and len(r.events) == count
            stream.close()


async def test_audio_callback_beats_slow_decoder_during_a_gesture():
    import asyncio
    import threading

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session, Settings

    from .rig import Rig

    active = threading.Event()
    release = threading.Event()

    class Slow:
        onset = None
        interval = "stalled"

        def feed(self, ns, pcm):
            active.set()
            release.wait(timeout=1.0)
            return None

    r = Rig()
    async with Session(r, Rules(), Settings(pace=0.12)) as s:
        await s.connect([r.grant()])
        voice = VoiceInput(s, Slow(), Channel(True, True))
        await voice.start(stream_factory=Device)
        posted = asyncio.Event()
        r.on_post = lambda stroke: posted.set()
        task = asyncio.create_task(s.command("raise saturation slowly"))
        try:
            await asyncio.wait_for(posted.wait(), 1)
            count = len(r.events)
            voice.device.callback(b"\0\0" * 320, 320, None, None)
            assert await asyncio.to_thread(active.wait, 0.5)
            assert not s.gate.suspended
            voice.device.callback(b"\0\x10" * 320, 320, None, None)
            await asyncio.sleep(0.21)
            assert s.gate.suspended and len(r.events) == count
        finally:
            release.set()
            await s.stop("cancel")
            await task
            voice.close()


async def test_speech_onset_while_one_shot_is_planning():
    import asyncio
    import time

    from aftertouch.adapters.rules import Fault, Simulator
    from aftertouch.session import Session

    from .rig import Rig

    r = Rig()
    async with Session(r, Simulator([Fault(0.15), Fault()])) as s:
        await s.connect([r.grant()])
        s.mic(True)
        task = asyncio.create_task(s.command("raise exposure by one"))
        await asyncio.sleep(0.06)
        start = time.monotonic_ns()
        s.voice_onset(start)
        await task
        assert not r.events
        result = await s.hear(
            Words("c", 1, "actually raise saturation", start, time.monotonic_ns(), True)
        )
        assert result.verified and len(r.events) == 1
        assert r.items[0].value == 1 and r.items[1].value == 0


def test_short_unaddressed_directions_need_context():
    c = Channel(True, True)
    for text in ("less please", "please raise it", "make it bigger", "increase it", "turn it up"):
        assert c.address(text, True)[0] == Address.REPEAT
        assert c.address("Aftertouch, " + text, True)[0] == Address.COMMAND
    for text in (
        "lift saturation",
        "a bit more",
        "turn it up slowly",
        "raise it by one",
        "lower that one",
    ):
        assert c.address(text, True)[0] == Address.COMMAND


def test_second_listen_can_only_recover_a_veto_and_has_no_pcm_afterwards():
    import json

    from aftertouch.speech import VoskStream

    class Decode:
        def __init__(self, text):
            self.text = text

        def AcceptWaveform(self, pcm):
            return False

        def FinalResult(self):
            return json.dumps({"text": self.text})

    for phrase in (
        "go faster",
        "keep going",
        "resume now",
        "raise exposure",
        "disconnect",
        "there",
        "stop",
        "pause",
        "cancel",
    ):
        decoder = object.__new__(VoskStream)
        decoder._candidate = bytearray(640)
        decoder.revision = 0
        decoder._decoder = lambda p=phrase: Decode(p)
        expected = phrase if phrase in ("there", "stop", "pause", "cancel") else ""
        assert decoder._veto_only() == expected
        assert decoder._candidate is None


async def test_veto_only_can_never_edit_or_resume_even_with_a_bad_result():
    import time

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session

    from .rig import Rig

    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        s.mic(True)

        def recovered(text):
            now = time.monotonic_ns()
            return Words(text, 1, text, now, now, True, veto_only=True)

        out = await s.hear(recovered("raise exposure"))
        assert not out.verified and not r.events
        await s.stop()
        await s.hear(recovered("resume now"))
        assert s.gate.paused and not r.events


async def test_old_or_recovered_cue_cannot_apply_automatic_correction():
    import time

    from aftertouch.adapters.rules import Rules
    from aftertouch.executor import Change
    from aftertouch.session import Session, Settings

    from .rig import Rig

    for stale in (False, True):
        r = Rig()
        async with Session(r, Rules(), Settings(autocorrect=True)) as s:
            original = r.items[0]
            r.replace(original, value=4)
            await s.connect([r.grant()])
            s.mic(True)
            cue = time.monotonic_ns()
            change = Change(
                r.surface,
                original,
                0,
                4,
                s.gate.epoch,
                state=r.state,
                origin_ns=cue + (1 if stale else -1),
            )
            change.rendered.extend([(cue - 6 * MS, 2), (cue + MS, 2), (cue + 15 * MS, 4)])
            s.actions.moving = change
            s.actions.history.append(change)
            s.actions.expected = 4
            result = await s.hear(
                Words("a", 1, "there", cue, time.monotonic_ns(), True, veto_only=not stale)
            )
            assert not result.verified and not r.events and r.items[0].value == 4
            if stale:
                assert s.gate.paused
            else:
                assert (await s.command("back to cue")).verified and r.items[0].value == 2


def test_recognizer_completions_are_not_unaddressed_edits():
    c = Channel(True, True)
    for phrase in ("go back", "roll back", "please undo", "more slowly", "a bit less quickly"):
        assert c.address(phrase, True)[0] == Address.REPEAT
        assert c.address("Aftertouch " + phrase, True)[0] == Address.COMMAND
    for phrase in ("undo exposure", "undo just that", "go slower", "a bit more"):
        assert c.address(phrase, True)[0] == Address.COMMAND


async def test_comparative_speed_cannot_increase_the_slider():
    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session
    from aftertouch.steering import slider_directive

    from .rig import Rig

    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        assert (await s.command("show me saturation")).status == "shown"
        for phrase, slower in [
            ("more slowly", True),
            ("less slowly", False),
            ("a little more quickly", False),
            ("less quickly please", True),
        ]:
            before = s.actions.pace
            assert not slider_directive(phrase, "Saturation", restoring=False)
            assert (await s.command(phrase)).status == "pace"
            assert (s.actions.pace > before) is slower
            assert not r.events


def test_uncertainty_lasts_through_final_but_not_next_phrase_after_quiet():
    from aftertouch.speech import VoskStream

    class Decoder:
        def __init__(self):
            self.packet = 0

        def AcceptWaveform(self, pcm):
            self.packet += 1
            return self.packet >= 2

        def PartialResult(self):
            return '{"partial":"[unk]"}'

        def Result(self):
            return '{"text":"reduce saturation"}'

        def SetWords(self, enabled):
            pass

    stream = object.__new__(VoskStream)
    stream.grammar = ("test",)
    stream._decoder = Decoder
    stream.reset()
    pcm = bytes([0, 32]) * 320
    partial = stream.feed(1, pcm)
    # This is a new phrase only when the samples include an actual pause.
    final = stream.feed(20 * MS + 1, bytes(320 * 32))
    later = stream.feed(340 * MS + 1, pcm)
    assert partial.uncertain and final.uncertain and not later.uncertain
    assert final.interval == partial.interval != later.interval
    assert final.text == later.text == "reduce saturation"


def test_unknown_speech_cannot_become_a_task_or_suppress_a_stop():
    for c in (Channel(True, True), Channel(True), Channel(True, dictating=True)):
        for text in ("there", "stop", "cancel", "pause", "mute", "disconnect"):
            assert c.address(text, True, uncertain=True)[0] == Address.COMMAND
        for text in ("lower that", "Aftertouch, lower that", "resume now", "go faster"):
            assert c.address(text, True, uncertain=True)[0] in (Address.AMBIENT, Address.REPEAT)
    assert Channel(True).address("hello", True, uncertain=True)[0] == Address.AMBIENT


async def test_uncertain_interval_is_correctable_without_even_drafting():
    import asyncio
    import time

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session

    from .rig import Rig

    r = Rig()
    async with Session(r, Rules()) as session:
        await session.connect([r.grant()])
        session.mic(True)
        start = time.monotonic_ns()
        partial = Words("q", 1, "lower that", start, start, False, uncertain=True)
        assert (await session.hear(partial, stable=True)).status == "listening"
        await asyncio.sleep(0.04)
        final = Words("q", 2, "reduce saturation", start, time.monotonic_ns(), True, uncertain=True)
        assert (await session.hear(final)).status == "question"
        assert not r.events and not any(e.kind == "plan" for e in session.trace.events)
        assert session.timeline.words["q"].text == "reduce saturation"
        assert (await session.command("raise saturation by one")).verified
        assert len(r.events) == 1


@pytest.mark.parametrize(
    "partial, final, uncertain",
    [
        ("reduce raise", "reduce saturation", True),
        ("raise", "lower saturation", True),
        ("raise", "actually lower saturation", False),
        ("raise", "raise saturation actually lower saturation", False),
        ("raise", "actually raise and lower saturation", True),
        ("[unk] raise", "actually lower saturation", True),
        ("lower", "reduce saturation", False),
    ],
)
def test_contradictory_command_revisions(partial, final, uncertain):
    import json

    from aftertouch.speech import VoskStream

    class Decoder:
        def AcceptWaveform(self, pcm):
            return False

        def PartialResult(self):
            return json.dumps(dict(partial=partial))

        def FinalResult(self):
            return json.dumps(dict(text=final))

        def SetWords(self, enabled):
            pass

    stream = object.__new__(VoskStream)
    stream.grammar = ("test",)
    stream._decoder = Decoder
    stream.reset()
    stream.feed(1, bytes([0, 12]) * 320)
    event = stream.feed(20 * MS + 1, b"", finish=True)
    assert event.final and event.uncertain is uncertain
    assert not stream.directions


async def test_command_spanning_permission_needs_a_fresh_phrase():
    import asyncio
    import time

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session

    from .rig import Rig

    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()], teaching=True)
        s.mic(True)
        s.set_control(True)
        changes = []
        s.on_update = lambda kind, data: changes.append((kind, data))
        boundary = s.gate.speech_after_ns
        await asyncio.sleep(0.01)
        for i, last in enumerate((False, True, True), 1):
            stale = Words(
                "old", i, "raise saturation by one", boundary - 5 * MS, time.monotonic_ns(), last
            )
            assert (await s.hear(stale)).status == "ignored"
        assert "Please repeat" in s.notice and not r.events
        assert [(k, data) for k, data in changes if k == "repeat"] == [
            ("repeat", {"reason": "control"})
        ]
        assert "raise saturation" not in repr(changes)
        now = time.monotonic_ns()
        assert (
            await s.hear(Words("old", 4, "raise saturation by one", now, now, True))
        ).status == "ignored"
        assert not r.events
        result = await s.hear(Words("fresh", 1, "raise saturation by one", now, now, True))
        assert result.verified and len(r.events) == 1


@pytest.mark.parametrize(
    "adc,current,expected",
    [(0, 80, 20), (90, 90.01, 20), (102, 101, 20), (40, 40.096, 96), (float("nan"), 12, 20)],
)
def test_packet_time_uses_device_age_without_assuming_a_shared_epoch(adc, current, expected):
    from aftertouch.speech import packet_start_ns

    clock = SimpleNamespace(inputBufferAdcTime=adc, currentTime=current)
    assert packet_start_ns(900 * MS, 320, clock) == (900 - expected) * MS


async def test_backlogged_adc_interrupts_before_queue_or_transcription():
    import asyncio

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session

    from .rig import Rig

    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        source = quiet_input(s)
        await source.start(stream_factory=Device)
        device = source.device
        clock = SimpleNamespace(inputBufferAdcTime=99.1, currentTime=100.1)
        device.callback(bytes(640), 320, clock, False)
        assert s.gate.paused and "Delayed" in source.failure
        await asyncio.sleep(0.03)
        assert not r.events and source.terminated and device.closed == 1


def test_revised_partial_does_not_flash_a_withdrawn_slider():
    from aftertouch.speech import cue_ready

    from .rig import Rig

    rig = Rig()
    t = Timeline(VirtualClock(500))
    t.latest = rig.capture(rig.surface)
    text = [
        "increase",
        "increase exposure",
        "increase up slowly",
        "increase exposure by",
        "increase exposure by one",
    ]
    ready = []
    for rev, body in enumerate(text, 1):
        w = Words("a", rev, body, 1, 100 + rev, False)
        ready.append(cue_ready(w, t))
        assert t.revise(w)
    assert not ready[1] and not ready[3] and ready[4]
    assert cue_ready(Words("b", 3, "show me saturation", 2, 200, False), t)
    assert not cue_ready(Words("c", 5, "increase exposure by one", 2, 201, False), t)
    assert not cue_ready(
        Words("a", 6, "increase exposure by one", 1, 220, False, uncertain=True), t
    )


@pytest.mark.parametrize("wake", ("Tandem", "Aftertouch"))
def test_guides_need_a_wake_name_in_default_listening(wake):
    from aftertouch.guidance import is_guide
    from aftertouch.speech import PRACTICE_WORDS

    assert "tandem" in PRACTICE_WORDS
    channel = Channel(armed=True)
    for goal in (
        "how do i make the colors pop",
        "help me make it warmer then bring out the colors",
        "next step",
        "show me around",
        "what can i do here",
        "what does saturation do",
        "show option one",
        "show me option three",
        "help me improve this picture",
        "next control",
        "end tour",
        "check again",
        "end guide",
    ):
        assert is_guide(goal)
        assert channel.address(goal, False)[0] == Address.AMBIENT
        addressed = f"{wake}, {goal}"
        assert channel.address(addressed, False) == (Address.COMMAND, goal)
        assert channel.address(addressed, False, uncertain=True)[0] == Address.REPEAT
    for brake in ("stop", "there", "disconnect"):
        assert channel.address(brake, True, uncertain=True)[0] == Address.COMMAND


def test_overshoot_prompt_matches_bounded_speech_vocabulary(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    from aftertouch.speech import VoskStream

    (tmp_path / "am").mkdir()
    (tmp_path / "am" / "final.mdl").touch()
    monkeypatch.setitem(
        sys.modules, "vosk", SimpleNamespace(SetLogLevel=lambda _: None, Model=lambda _: None)
    )
    monkeypatch.setattr(VoskStream, "reset", lambda _: None)
    assert VoskStream(tmp_path, commands=False).grammar == ()
    for extra in ((), ("lightness",), ("make the cue gold",)):
        grammar = VoskStream(tmp_path, commands=True, extra_words=extra).grammar
        assert set(extra).issubset(grammar)
        for phrase in ("earlier sample", "later sample", "back to cue"):
            assert grammar.count(phrase) == 1


async def test_decoder_failure_is_distinct_from_silence_and_cannot_reopen_the_session():
    import asyncio

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session

    from .rig import Rig

    def failed(*args):
        raise OSError("Sensitive device label")

    rig = Rig()
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        closed = asyncio.Event()

        class Input(Device):
            def close(self):
                super().close()
                closed.set()

        source = quiet_input(session, failed)
        await source.start(stream_factory=Input)
        device = source.device
        device.quiet()
        await asyncio.wait_for(closed.wait(), 2)
        assert source.terminated
        assert device.closed == 1 and session.muted and session.gate.paused
        assert "recognition failed" in source.failure
        assert "Sensitive" not in source.failure and "device" not in source.failure
        await session.resume()
        device.quiet()
        assert not session.gate.paused and session.muted and not rig.events


def paired_decoders(monkeypatch, guard, main):
    """Two endpoint schedules. No dependency on a native model or device."""
    import json

    from aftertouch.speech import VoskStream, _VoskPass

    class Decoder:
        def __init__(self, script):
            self.script = iter(script)

        def SetWords(self, enabled):
            pass

        def AcceptWaveform(self, pcm):
            self.text, self.final = next(self.script)
            return self.final

        def PartialResult(self):
            return json.dumps(dict(partial=self.text))

        def Result(self):
            return json.dumps(dict(text=self.text))

    def make(stream):
        return Decoder(main if isinstance(stream, VoskStream) else guard)

    monkeypatch.setattr(_VoskPass, "_decoder", make)
    stream = object.__new__(VoskStream)
    stream.grammar = ("main",)
    stream._stop_pass = _VoskPass(None, ("guard",))
    stream.reset()
    return stream


@pytest.mark.parametrize(
    "other", ["resume now", "disconnect", "keep going", "there", "raise exposure"]
)
def test_second_decoder_can_never_supply_an_instruction(monkeypatch, other):
    stream = paired_decoders(monkeypatch, [(other, True)], [("what does this do", True)])
    word = stream.feed(MS, b"\x00\x11" * 320)
    assert word.text == "what does this do" and word.final and not word.veto_only


def test_second_decoder_seals_the_interval_and_cannot_veto_twice(monkeypatch):
    stream = paired_decoders(
        monkeypatch,
        [("", False), ("stop", False), ("stop now", False), ("stop", True)],
        [("raise", False), ("raise exposure", False), ("raise exposure", True), ("show me", True)],
    )
    loud = b"\x00\x11" * 320
    first = stream.feed(MS, loud)
    word = stream.feed(21 * MS, loud)
    assert word == Words(first.interval, 2, "stop", MS, 41 * MS, True, veto_only=True)
    assert stream.feed(41 * MS, loud) is None
    later = stream.feed(61 * MS, loud)
    assert later.text == "show me" and later.interval != first.interval


@pytest.mark.parametrize("original", ["stop", "disconnect", "end session", "mute"])
def test_regular_emergency_command_keeps_priority(monkeypatch, original):
    stream = paired_decoders(monkeypatch, [("stop", True)], [(original, True)])
    word = stream.feed(MS, b"\x00\x11" * 320)
    assert word.text == original and not word.veto_only


def test_primary_final_cannot_resume_over_a_simultaneous_veto(monkeypatch):
    stream = paired_decoders(monkeypatch, [("stop", False)], [("resume now", True)])
    before = stream.interval
    word = stream.feed(MS, b"\x00\x11" * 320)
    assert word.text == "stop" and word.veto_only and before == word.interval != stream.interval
    stream.reset()
    assert stream._detected == stream._stopped == ""
    assert stream.onset is stream._stop_pass.onset is None
    stream.forget_audio()
    assert stream._candidate is stream._stop_pass._candidate is None


async def test_non_device_speech_also_holds_before_either_decoder(monkeypatch):
    calls = []
    session = SimpleNamespace(voice_onset=lambda ns: calls.append(("hold", ns)))
    stream = paired_decoders(monkeypatch, [("", False)] * 2, [("", False)] * 2)
    for name, decoder in [("primary", stream), ("guard", stream._stop_pass)]:
        old = decoder.decoder.AcceptWaveform

        def accept(pcm, old=old, name=name):
            calls.append((name, None))
            return old(pcm)

        decoder.decoder.AcceptWaveform = accept
    voice = VoiceInput(session, stream, Channel(armed=True))
    voice.feed(MS, b"\x00\x11" * 320)
    voice.feed(21 * MS, b"\x00\x11" * 320)
    assert calls[0] == ("hold", MS)
    assert [name for name, ns in calls].count("hold") == 1
    assert len(calls) == 5


@pytest.mark.parametrize("prefix", ["", "tandem [unk]", "don't", "tandem"])
@pytest.mark.parametrize("next_words", ["raise saturation", "tandem raise exposure", "resume now"])
def test_a_decoder_split_inside_speech_cannot_authorize_the_suffix(monkeypatch, prefix, next_words):
    # A real decoder sometimes ends a silent interval just as speech
    # begins. A callback gap by itself is no evidence of quiet audio.
    script = iter([(prefix, True), (next_words, False), (next_words, True)])
    stream = paired_decoders(monkeypatch, iter([("", False)] * 4), script)
    monkeypatch.setattr(stream, "_veto_only", lambda: "")
    loud = bytes([0, 17]) * 320
    first = stream.feed(MS, loud)
    assert first.final
    for time in (1001, 1021):
        word = stream.feed(time * MS, loud)
        assert word.uncertain and word.interval != first.interval
        for hands_free in (True, False):
            address, _ = Channel(True, hands_free).address(
                word.text, False, uncertain=word.uncertain
            )
            assert address != Address.COMMAND


@pytest.mark.parametrize("phrase", ["stop", "pause", "disconnect", "there"])
def test_a_split_can_still_withdraw_authority(monkeypatch, phrase):
    stream = paired_decoders(monkeypatch, [("", False)] * 2, [("[unk]", True), (phrase, True)])
    loud = bytes([0, 17]) * 320
    stream.feed(MS, loud)
    words = stream.feed(21 * MS, loud)
    address, text = Channel(True, False).address(words.text, True, uncertain=words.uncertain)
    assert address == Address.COMMAND and text == phrase


def test_real_silence_separates_a_new_command_from_an_unclear_endpoint(monkeypatch):
    stream = paired_decoders(
        monkeypatch,
        [("", False)] * 5,
        [("[unk]", True), ("", False), ("raise exposure", False), ("raise exposure", True)],
    )
    loud = bytes([0, 17]) * 320
    assert stream.feed(MS, loud).uncertain
    assert stream.feed(21 * MS, bytes(2 * 16 * 400)) is None
    fresh = stream.feed(421 * MS, loud)
    assert not fresh.uncertain
    final = stream.feed(441 * MS, bytes(2 * 16 * 400))
    assert final.final and not final.uncertain and final.interval == fresh.interval


@pytest.mark.parametrize("negative", ["no", "never", "don't", "do not", "wait", "not"])
def test_dropped_negative_revision_never_turns_into_an_instruction(monkeypatch, negative):
    stream = paired_decoders(
        monkeypatch,
        [("", False)] * 2,
        [(f"tandem {negative} raise", False), ("tandem raise saturation", True)],
    )
    first = stream.feed(MS, bytes([0, 17]) * 320)
    final = stream.feed(21 * MS, bytes(400 * 32))
    assert first.uncertain and final.uncertain
    assert Channel(True).address(final.text, False, uncertain=final.uncertain)[0] == Address.REPEAT


def test_idle_refresh_leaves_every_active_interval_in_place(monkeypatch):
    from aftertouch.speech import _VoskPass

    class IdleDecoder:
        def SetWords(self, enabled):
            pass

        def AcceptWaveform(self, pcm):
            return False

        def PartialResult(self):
            return '{"partial":""}'

    monkeypatch.setattr(_VoskPass, "_decoder", lambda _self: IdleDecoder())
    stream = _VoskPass(None, ("command",))
    original, interval = stream.decoder, stream.interval
    for i in range(100):
        assert stream.feed(MS + i * 20 * MS, bytes(640)) is None
    assert stream.decoder is original
    assert stream.feed(2001 * MS, bytes(640)) is None
    assert stream.interval == interval and stream.decoder is not original
    assert stream.stream_start == 2001 * MS
    active = stream.decoder
    for i in range(120):
        assert stream.feed((2021 + i * 20) * MS, bytes([0, 17]) * 320) is None
    assert stream.decoder is active and stream.onset == 2021 * MS


def test_an_eligible_suffix_is_counted_even_after_a_refusal():
    from benchmarks.pauses import measure

    events = [
        (Words("first", 1, "tandem [unk]", MS, 4 * MS, True, uncertain=True), True),
        (Words("last", 1, "raise saturation", 5 * MS, 9 * MS, True), True),
    ]
    result = measure(events, "Tandem, never raise saturation.", "withhold")
    assert result["split"] == 1 and result["eligible_hands_free"] == 1
    assert result["eligible_addressed"] == 0
    events[1] = (Words("last", 1, "raise saturation", 5 * MS, 9 * MS, True, uncertain=True), True)
    assert (
        measure(events, "Tandem, never raise saturation.", "withhold")["eligible_hands_free"] == 0
    )


@pytest.mark.parametrize(
    "prefix", ["Tandem", "Tandem, do not", "don't", "no", "Tandem gold", "wait"]
)
@pytest.mark.parametrize(
    "suffix", ["resume now", "raise saturation", "keep going", "undo just that"]
)
def test_a_negative_prefix_cannot_be_finished_by_an_unaddressed_command(
    monkeypatch, prefix, suffix
):
    script = [
        (prefix, True),
        ("", False),
        (suffix, True),
        ("Tandem stop now", True),
        (suffix, True),
        ("Tandem raise saturation", False),
        ("Tandem raise saturation", True),
        (suffix, True),
    ]
    stream = paired_decoders(monkeypatch, [("", False)] * len(script), script)
    hands = Channel(True, True)

    def say(n):
        word = stream.feed(n * 500 * MS, bytes(32 * 480))
        return hands.address(word.text, True, uncertain=word.uncertain)[0] if word else None

    assert say(1) == Address.REPEAT
    assert say(2) is None
    assert say(3) == Address.REPEAT
    assert say(4) == Address.COMMAND
    assert say(5) == Address.REPEAT
    assert say(6) == Address.COMMAND
    assert say(7) == Address.COMMAND
    assert say(8) == Address.COMMAND


def test_a_negative_survives_a_recognizer_restart_after_a_brake(monkeypatch):
    stream = paired_decoders(
        monkeypatch, [("", False)] * 3, [("never", False), ("", False), ("resume now", True)]
    )
    first = stream.feed(MS, bytes([0, 17]) * 320)
    stream.feed(21 * MS, bytes(32 * 420))
    assert stream.finish_brake_interval(first.interval)
    suffix = stream.feed(441 * MS, bytes([0, 17]) * 320)
    assert suffix.uncertain
