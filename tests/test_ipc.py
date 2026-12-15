"""The same packets cross stdio on the lab desktop and in the native client."""

import io
import json
import os
import struct
import threading
import time
from dataclasses import replace

import pytest
from PIL import Image

from aftertouch import protocol as p
from aftertouch.config import Profile
from aftertouch.desktop.native import Element, NativeDesktop
from aftertouch.gate import Kind, Stroke, Ticket
from aftertouch.service import Service
from aftertouch.types import CaptureDeadline, Rect, Refused, Surface


@pytest.mark.parametrize(
    "line",
    [
        b'{"id":1,"action":{"type":"disconnect"}}\n',
        b'{"v":true,"id":1,"action":{"type":"disconnect"}}\n',
        b'{"v":2,"id":1,"action":{"type":"disconnect"}}\n',
        b'{"v":1,"id":1,"action":{"type":"disconnect"}}',
        b'{"v":1,"id":1,"action":{"type":"halt","type":"status"}}\n',
        b'{"v":1,"id":1,"action":{"type":"command","text":"x","approved":true}}\n',
        b'{"v":1,"id":1,"action":{"type":"command","text":""}}\n',
        b'{"v":1,"id":1,"action":{"type":"pace","seconds":NaN}}\n',
        b'{"v":1,"id":1,"action":{"type":"switch","provider":"../../a"}}\n',
        b'{"v":1,"id":1,"action":{"type":"answer","accept":"true","nonce":"a"}}\n',
        b"x" * (p.MAX_PACKET + 1),
    ],
)
def test_malformed_packets(line):
    with pytest.raises(ValueError):
        p.packet(line)


def test_checkboxes_are_observations_only():
    data = dict(name="Show original", role="button", rect=[2, 4, 14, 24], ref="e2")
    for value in (False, True, None):
        element = Element.model_validate_json(json.dumps(data | {"checked": value}))
        control = element.control()
        assert control.checked is value and control.press_index is None
    for invalid in (0, 1, 2, "yes"):
        with pytest.raises(ValueError):
            Element.model_validate_json(json.dumps(data | {"checked": invalid}))
    with pytest.raises(Refused):
        Element.model_validate_json(
            json.dumps(data | {"checked": True, "role": "slider"})
        ).control()


def test_codec():
    for a in (
        p.Connect(),
        p.Command(text="Show me 文字"),
        p.Composing(ns=1234),
        p.Halt(reason="there"),
        p.Microphone(enabled=True),
        p.Simple(type="disconnect"),
        p.Speech(interval="i", revision=1, start_ns=1, end_ns=5, text="hello", final=True),
        p.Answer(nonce="hello", accept=False),
    ):
        msg = p.Packet(id=5, action=a)
        assert p.packet(p.encode(msg)) == msg
    for m in (
        p.Notice(event="observation", data={"seq": 2}),
        p.Reply(reply=1, ok=True, data={"status": "stopped"}),
    ):
        assert p.response(p.encode(m)) == m


def test_no_control_before_connect():
    output = []
    service = Service(output.append, Profile())
    service.welcome()
    assert len(output) == 1 and output[0].data["phase"] == "disconnected"
    assert service.session is None


def test_offline_profile_limit():
    with pytest.raises(ValueError):
        Profile(session={"fps": 0}).settings()
    with pytest.raises(ValueError):
        Profile(session={"mystery": "option"}).settings()


@pytest.mark.skipif(os.name != "posix", reason="POSIX IPC")
def test_media_fifo_integrity(tmp_path, monkeypatch):
    s = Surface("9", 45, "15", "Editor", "View", Rect(-100, 30, 50, 80), scale=2)
    path = tmp_path / "private"
    path.write_bytes(b"")
    with pytest.raises(Refused):
        NativeDesktop([s], path, print)
    path = tmp_path / "media"
    os.mkfifo(path, 0o600)
    events = []
    parent = os.open(path, os.O_RDWR)
    desktop = NativeDesktop([s], path, lambda *x: events.append(x))
    try:
        pic = io.BytesIO()
        Image.new("RGB", (100, 160)).save(pic, "JPEG")
        jpeg = pic.getvalue()

        receipt = None

        def write(seq, fence=0):
            meta = json.dumps(
                {
                    "v": 1,
                    "seq": seq,
                    "window": "15",
                    "ns": time.monotonic_ns(),
                    "fence": fence,
                    "receipt": receipt,
                    "focused": True,
                    "pointer": [-80, 74],
                    "state": "ok",
                    "controls": [
                        {
                            "name": "Exposure",
                            "role": "slider",
                            "rect": [-100, 40, 27, 22],
                            "ref": "z",
                            "low": 0,
                            "high": 20,
                            "value": 4,
                        }
                    ],
                }
            ).encode()
            os.write(parent, struct.pack(">II", len(meta), len(jpeg)) + meta + jpeg)

        with pytest.raises(CaptureDeadline):
            desktop._exactly(8, time.monotonic() - 1)
        deadlines = []
        exact = desktop._exactly

        def measure(length, end):
            deadlines.append((length, end - time.monotonic()))
            return exact(length, end)

        monkeypatch.setattr(desktop, "_exactly", measure)
        thread = threading.Thread(target=write, args=(1,))
        thread.start()
        f = desktop.capture(s)
        thread.join()
        assert f.find("Exposure").value == 4
        assert deadlines[0][0] == 8 and 1.1 < deadlines[0][1] <= 3.0
        assert len(deadlines) == 3 and all(t <= 1.1 for _, t in deadlines[1:])
        assert f.surface.to_screen((6, 6)) == (-97, 33)
        stroke = Stroke(Kind.SET, value=5)
        ticket = Ticket(4, 5, s, time.monotonic_ns() + 5_000_000_000, 0)
        desktop.check(f, f.controls[0], stroke)
        desktop.post(f, f.controls[0], stroke, ticket)
        assert events[-1][0] == "host.input"
        assert events[-1][1]["expires_ns"] == f.ns + 200_000_000
        sent = events[-1][1]
        receipt = {k: sent[k] for k in ("frame", "epoch", "serial", "fence", "window")}
        now = time.monotonic_ns()
        receipt.update(started_ns=now, finished_ns=now, status="refused")
        desktop.advance(1)
        with pytest.raises(Refused):
            desktop.check(f, f.controls[0], stroke)
        write(2)
        with pytest.raises(Refused):
            desktop.capture(s)
        write(3, fence=1)
        current = desktop.capture(s)
        assert desktop.delivery(ticket.epoch).status == "refused"
        assert all(t <= 1.1 for _, t in deadlines[1:])
        assert desktop.delivery(ticket.epoch + 1) is None
        desktop.check(current, current.controls[0], stroke)
        # A new image arriving must not make the old frame eligible again.
        with pytest.raises(Refused):
            desktop.check(f, f.controls[0], stroke)
        write(1)
        with pytest.raises(Refused):
            desktop.capture(s)
        with pytest.raises(Refused):
            desktop.capture(replace(s, pid=99))
    finally:
        desktop.close()
        os.close(parent)


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "serial",
        "frame",
        "window",
        "epoch",
        "fence",
        "future",
        "expired",
        "before_enqueue",
        "finish_before_start",
        "unknown",
        "substitution",
    ],
)
def test_native_receipts_must_match_the_exact_queued_input(change, tmp_path):
    from aftertouch.timing import MS

    s = Surface("9", 45, "15", "Editor", "View", Rect(0, 0, 50, 80))
    path = tmp_path / "media"
    os.mkfifo(path, 0o600)
    events = []
    traced = []
    parent = os.open(path, os.O_RDWR)
    host = NativeDesktop([s], path, lambda *x: events.append(x))
    host.record = lambda *args, **kwargs: traced.append((args, kwargs))
    try:
        pic = io.BytesIO()
        Image.new("RGB", (50, 80)).save(pic, "JPEG")

        def write(seq, receipt):
            meta = json.dumps(
                dict(
                    v=1,
                    seq=seq,
                    window="15",
                    ns=time.monotonic_ns(),
                    fence=0,
                    focused=True,
                    controls=[],
                    pointer=[0, 0],
                    state="ok",
                    receipt=receipt,
                )
            ).encode()
            os.write(
                parent, struct.pack(">II", len(meta), len(pic.getvalue())) + meta + pic.getvalue()
            )

        write(1, None)
        frame = host.capture(s)
        ticket = Ticket(4, 5, s, time.monotonic_ns() + 100 * MS, 0)
        host.post(frame, None, Stroke(Kind.FOCUS), ticket)
        sent = events[-1][1]
        assert host.delivery(ticket.epoch) is None
        with pytest.raises(Refused):
            host.post(frame, None, Stroke(Kind.FOCUS), ticket)
        receipt = {k: sent[k] for k in ("frame", "epoch", "serial", "fence", "window")}
        now = time.monotonic_ns()
        receipt.update(started_ns=now, finished_ns=now, status="posted")
        seq = 2
        if change == "missing":
            receipt = None
        elif change == "window":
            receipt["window"] = "99"
        elif change in ("serial", "frame", "epoch", "fence"):
            receipt[change] += 1
        elif change == "future":
            receipt["finished_ns"] += 10**9
        elif change == "expired":
            receipt["started_ns"] = receipt["finished_ns"] = sent["expires_ns"]
            time.sleep(0.11)
        elif change == "before_enqueue":
            receipt["started_ns"] = frame.ns
        elif change == "finish_before_start":
            receipt["finished_ns"] -= 1
        elif change == "unknown":
            receipt["status"] = "ok"
        elif change == "substitution":
            write(2, receipt)
            host.capture(s)
            assert len(traced) == 1 and traced[0][0] == ("host_dispatch", 4)
            assert host.delivery(ticket.epoch).status == "posted"
            receipt["status"] = "refused"
            seq = 3
        write(seq, receipt)
        with pytest.raises(Refused):
            host.capture(s)
        assert len(traced) == int(change == "substitution")
    finally:
        host.close()
        os.close(parent)


async def test_lookalike_effect_does_not_turn_a_native_refusal_into_a_success():
    from types import SimpleNamespace

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session

    from .rig import Rig

    r = Rig()
    r.native = True
    r.delivery = lambda epoch: SimpleNamespace(status="refused")
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        result = await s.command("raise saturation")
        assert r.items[0].value == 1 and result.status == "held" and not result.verified
        assert not any(e.kind == "effect" for e in s.trace.snapshot())


async def test_typing_without_a_microphone_vetoes_single_step_before_main_loop():
    import asyncio

    from aftertouch.adapters.rules import Fault, Simulator
    from aftertouch.session import Session

    from .rig import Rig

    r = Rig()
    service = Service(lambda item: None, Profile())
    async with Session(r, Simulator([Fault(0.15), Fault()])) as s:
        service.session = s
        await s.connect([r.grant()])
        assert s.muted
        task = asyncio.create_task(s.command("raise exposure by one"))
        await asyncio.sleep(0.04)
        ns = time.monotonic_ns()
        editing = p.Packet(id=3, action=p.Composing(ns=ns))
        assert service.preempt(editing, ns) is None
        assert s.gate.suspended
        assert await service.handle(editing) == {"held": True}
        await task
        assert not r.events
        following = await service.handle(
            p.Packet(id=4, action=p.Command(text="raise saturation by one"))
        )
        assert following["status"] == "verified"
        assert r.items[0].value == 1 and r.items[1].value == 0
        assert len(r.events) == 1


@pytest.mark.parametrize(
    "violation",
    [
        "",
        "jpeg",
        "missing_flag",
        "wrong_flag",
        "pointer",
        "caret",
        "text",
        "selection",
        "wrong_scope",
    ],
)
def test_teaching_frame_is_a_distinct_image_free_contract(tmp_path, monkeypatch, violation):
    surface = Surface("9", 45, "15", "Editor", "View", Rect(-100, 30, 50, 80), scale=2)
    pipe = tmp_path / "media"
    os.mkfifo(pipe, 0o600)
    events = []
    parent = os.open(pipe, os.O_RDWR)
    labels = violation != "wrong_scope"
    host = NativeDesktop([surface], pipe, lambda *x: events.append(x), teaching_labels=labels)
    try:
        field = dict(name="Body", role="text", rect=[-100, 40, 27, 22], ref="z", focused=True)
        meta = dict(
            v=1,
            seq=1,
            window=surface.window,
            ns=time.monotonic_ns(),
            fence=0,
            focused=True,
            controls=[field],
            pointer=[-1, -1],
            state="untitled",
            teaching_labels=True,
        )
        jpeg = b""
        if violation == "jpeg":
            pic = io.BytesIO()
            Image.new("RGB", (100, 160)).save(pic, "JPEG")
            jpeg = pic.getvalue()
        if violation == "missing_flag":
            meta.pop("teaching_labels")
        if violation == "wrong_flag":
            meta["teaching_labels"] = False
        if violation == "pointer":
            meta["pointer"] = [-80, 40]
        if violation == "text":
            field["content"] = "Synthetic selection"
        if violation == "caret":
            field["caret"] = 0
        if violation == "selection":
            field["selection"] = [1, 2]
        wire = json.dumps(meta).encode()
        os.write(parent, struct.pack(">II", len(wire), len(jpeg)) + wire + jpeg)
        monkeypatch.setattr(Image, "open", lambda *a, **kwargs: pytest.fail("No image decoder"))
        if violation:
            with pytest.raises(Refused):
                host.capture(surface)
            with pytest.raises(Refused):
                host.capture(surface)
        else:
            f = host.capture(surface)
            assert f.mode == "labels" and not f.digest and f.image.size == (1, 1)
            assert host.pointer() == (-1, -1) and f.find("Body").content is None
            for stroke in (Stroke(Kind.TEXT, text="x"), Stroke(Kind.SET, value=3)):
                with pytest.raises(Refused):
                    host.check(f, f.controls[0], stroke)
                with pytest.raises(Refused):
                    host.post(
                        f,
                        f.controls[0],
                        stroke,
                        Ticket(1, 1, surface, time.monotonic_ns() + 10**9, 0),
                    )
        assert [k for k, _ in events] == ["host.capture"]
    finally:
        host.close()
        os.close(parent)


@pytest.mark.parametrize(
    "option", ["control", "text", "sliders", "navigation", "focus", "consent", "multiple"]
)
def test_labels_connection_must_be_explicit_and_read_only(option):
    view = p.Window(
        display="9", pid=99, window="31", app="Cove", document="Photo", bounds=(0, 0, 400, 360)
    )
    kwargs = {option: True}
    if option == "multiple":
        kwargs = {"windows": (view, view.model_copy(update={"window": "32"}))}
    elif option == "consent":
        kwargs = {"consent": "example"}
    with pytest.raises(ValueError):
        p.Connect(**{"windows": (view,), "teaching_labels": True, **kwargs})
    assert p.Connect(windows=(view,), teaching_labels=True).teaching_labels
    assert not p.Connect().teaching_labels
    with pytest.raises(ValueError):
        p.Connect(teaching_labels=True)


@pytest.mark.parametrize(
    "during",
    [
        "equal",
        "stop",
        "slow",
        "replaced",
        "different",
        "focus",
        "selection",
        "state",
        "fence",
        "target",
    ],
)
async def test_native_deadline_reserve_is_before_post_and_only_for_the_same_controls(during):
    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session, Settings
    from aftertouch.timing import MS

    from .rig import Rig

    r = Rig()
    r.native = True
    async with Session(r, Rules(), Settings(serial=True)) as s:
        await s.connect([r.grant()])
        ticket = s.gate.begin(r.surface, 2000)
        # Simulate a round trip with 70 ms left of the 200 ms deadline.
        first = replace(r.capture(None), ns=s.clock.now() - 130 * MS, capture_fence=0)
        samples = 0

        async def sample(**options):
            nonlocal samples
            samples += 1
            assert not r.events
            if during == "stop":
                s.gate.brake("stop")
            if during == "replaced":
                r.replace(r.items[0], ref="replacement")
            if during == "different":
                r.replace(r.items[1], value=8)
            if during == "focus":
                r.focused = False
            if during == "selection":
                r.replace(r.items[2], selection=(0, 1))
            if during == "state":
                r.state = "document-2"
            if during == "target":
                r.replace(r.items[0], value=2)
            frame = r.capture(None)
            return replace(
                frame,
                ns=frame.ns - (118 * MS if during == "slow" else 0),
                capture_fence=1 if during == "fence" else 0,
            )

        s.obs.fresh = sample
        if during == "equal":
            fresh = await s.actions._before_input(ticket, first)
            assert fresh.seq > first.seq and fresh.oldest_ns > first.oldest_ns
            s.gate.post(ticket, fresh, fresh.controls[0], Stroke(Kind.SET, value=1))
            assert len(r.events) == 1
        else:
            with pytest.raises(Refused):
                await s.actions._before_input(ticket, first)
            assert not r.events
        assert samples == (3 if during == "slow" else 1)


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "different_frame",
        "earlier",
        "late",
        "elapsed",
        "disabled",
        "different_op",
        "not_first",
        "expired_grant",
        "fence",
        "wrong_window",
        "unrelated",
        "refused",
    ],
)
def test_expired_text_requires_a_bound_pre_call_receipt(tmp_path, monkeypatch, fault):
    from types import SimpleNamespace

    from aftertouch.desktop import native
    from aftertouch.timing import MS
    from aftertouch.types import Frame

    # A private clock for the native transport module only.
    now = 700 * MS
    monkeypatch.setattr(native, "time", SimpleNamespace(monotonic_ns=lambda: now))
    panel = Surface("9", 45, "15", "Editor", "View", Rect(0, 0, 50, 80))
    path = tmp_path / "media"
    os.mkfifo(path, 0o600)
    events = []
    host = NativeDesktop([panel], path, lambda *args: events.append(args), text=fault != "disabled")
    try:
        task = Ticket(5, 9, panel, now + (200 if fault == "expired_grant" else 500) * MS, 0)
        frame = Frame(13, now, panel, (), Image.new("RGB", (50, 80)), capture_fence=0)
        stroke = Stroke(Kind.TEXT, text="Q") if fault != "different_op" else Stroke(Kind.FOCUS)
        host.post(frame, None, stroke, task)
        sent = events[-1][1]
        receipt = {k: sent[k] for k in ("frame", "epoch", "serial", "fence", "window")}
        expiry = sent["expires_ns"]
        stamp = expiry + {"earlier": -1, "late": 50 * MS + 1}.get(fault, 1)
        receipt.update(
            started_ns=stamp,
            finished_ns=stamp + int(fault == "elapsed"),
            status="refused" if fault == "refused" else "expired",
        )
        if fault == "unrelated":
            receipt["serial"] += 1
        if fault == "wrong_window":
            receipt["window"] = "other"
        report = native.Snapshot(
            v=1,
            seq=14,
            window="15",
            ns=expiry + 60 * MS,
            fence=0,
            focused=True,
            controls=(),
            pointer=(-1, -1),
            state="doc",
            receipt=native.InputReceipt(**receipt),
        )
        if fault in (
            "earlier",
            "late",
            "elapsed",
            "disabled",
            "different_op",
            "wrong_window",
            "unrelated",
        ):
            with pytest.raises(Refused):
                host._report(1, report)
            assert host.delivery(task.epoch) is None
            return
        host._report(1, report)
        if fault == "fence":
            host.advance(1)
        if fault == "different_frame":
            frame = replace(frame, seq=11)
        seen = replace(frame, seq=14, ns=report.ns)
        if fault == "not_first":
            host._report(1, report.model_copy(update={"seq": 15}))
            seen = replace(seen, seq=15)
        assert host.missed_preflight(task, frame, seen) == (fault == "none")
    finally:
        host.close()


@pytest.mark.skipif(os.name != "posix", reason="POSIX IPC")
@pytest.mark.parametrize("variant", ["recent", "old", "wrong-window"])
@pytest.mark.parametrize("opening", [True, False])
def test_before_first_input_one_slow_native_image_is_discarded(
    tmp_path, monkeypatch, variant, opening
):
    from aftertouch.types import SupersededFrame

    surface = Surface("9", 45, "15", "Editor", "View", Rect(0, 0, 50, 80))
    path = tmp_path / "media"
    os.mkfifo(path, 0o600)
    events = []
    parent = os.open(path, os.O_RDWR)
    desktop = NativeDesktop([surface], path, lambda *event: events.append(event))
    data = io.BytesIO()
    Image.new("RGB", (50, 80)).save(data, "JPEG")
    jpeg = data.getvalue()
    exact = desktop._exactly
    headers = []
    requested = threading.Event()

    def measured(length, deadline):
        if length == 8:
            headers.append(deadline - time.monotonic())
            if len(headers) == (1 if opening else 2):
                requested.set()
        return exact(length, deadline)

    monkeypatch.setattr(desktop, "_exactly", measured)

    def write(seq, delayed=False):
        if delayed:
            assert requested.wait(2)
        started = time.monotonic_ns()
        if delayed:
            # A stall before or after capture misses the transport budget.
            # Both the recent and the old image must stay out of the timeline.
            time.sleep(1.26)
        meta = json.dumps(
            dict(
                v=1,
                seq=seq,
                window="99" if delayed and variant == "wrong-window" else "15",
                ns=started if delayed and variant == "old" else time.monotonic_ns(),
                fence=0,
                focused=True,
                pointer=[-1, -1],
                state="ok",
                controls=[],
            )
        ).encode()
        os.write(parent, struct.pack(">II", len(meta), len(jpeg)) + meta + jpeg)

    try:
        seq = 1 if opening else 2
        if not opening:
            write(1)
            assert desktop.capture(surface).seq == 1
        wait = threading.Thread(target=write, args=(seq, True))
        wait.start()
        try:
            if variant == "wrong-window":
                with pytest.raises(Refused, match="Mismatched capture"):
                    desktop.capture(surface)
                with pytest.raises(Refused, match="Reconnect"):
                    desktop.capture(surface)
                return
            with pytest.raises(SupersededFrame):
                desktop.capture(surface)
        finally:
            wait.join()
        write(seq + 1)
        assert desktop.capture(surface).seq == seq + 1
        assert headers[0] > 1.1 >= headers[-1]
        if not opening:
            assert headers[0] > headers[1] > 1.1
        assert [kind for kind, _ in events] == ["host.capture"] * (seq + 1)
        assert desktop.receipt is None
    finally:
        desktop.close()
        os.close(parent)


@pytest.mark.parametrize("prefix", ["Tandem, don't", "Tandem, never", "Tandem gold", "no"])
async def test_hands_free_ignores_a_suffix_across_decoder_intervals(prefix):
    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session

    from .rig import Rig

    rig = Rig()
    service = Service(lambda x: None, Profile())
    async with Session(rig, Rules()) as s:
        service.session = s
        await s.connect([rig.grant()])
        await service.handle(
            p.Packet(id=1, action=p.Microphone(enabled=True, address="hands_free"))
        )

        async def say(n, text, *, stale=False):
            now = time.monotonic_ns()
            item = p.Speech(
                interval=f"m{n}",
                revision=1,
                text=text,
                start_ns=1 if stale else now,
                end_ns=now,
                final=True,
            )
            packet = p.Packet(id=n, action=item)
            return await service.handle(packet, service.preempt(packet, now))

        assert (await say(2, prefix))["status"] == "question"
        assert (await say(3, "Tandem, raise exposure by one", stale=True))["status"] == "ignored"
        held = await say(4, "raise exposure by one")
        assert held["status"] == "question" and "Tandem" in held["message"]
        assert not rig.events
        assert (await say(5, "stop"))["status"] == "paused"
        await say(6, "resume now")
        assert s.gate.paused and not rig.events
        assert (await say(7, "Tandem, resume now"))["status"] in ("ready", "listening")
        assert (await say(8, "raise exposure by one"))["status"] == "verified"
        assert len(rig.events) == 1 and rig.items[1].value == 1


@pytest.mark.parametrize(
    "scenario",
    [
        "delay",
        "held",
        "changed",
        "denied",
        "other",
        "late",
        "missing",
        "contradiction",
        "document",
        "fence",
        "stop",
        "slow",
    ],
)
async def test_native_verified_post_waits_only_for_missing_evidence(scenario):
    from types import SimpleNamespace

    from aftertouch.adapters.rules import Rules
    from aftertouch.perception import NoRecentFrame
    from aftertouch.session import Session, Settings

    from .rig import Rig

    rig = Rig()
    rig.native = True
    actual_post = rig.post
    receipt = None

    def os_post(frame, field, stroke, ticket):
        nonlocal receipt
        actual_post(frame, field, stroke, ticket)
        if scenario != "missing":
            receipt = SimpleNamespace(
                frame=frame.seq + int(scenario == "other"),
                status="refused" if scenario == "denied" else "posted",
                started_ns=rig.events[0][2],
            )

    rig.post = os_post
    rig.delivery = lambda epoch: receipt
    async with Session(rig, Rules(), Settings(serial=True)) as s:
        await s.connect([rig.grant()])
        fresh = s.obs.fresh
        checks = 0

        async def first(predicate, after, timeout):
            assert len(rig.events) == 1
            if scenario == "contradiction":
                original = rig.capture(None)
                observed = replace(original, digest="0")
                assert not predicate(observed)
            if scenario == "held":
                s.gate.hold(s.gate.epoch, time.monotonic_ns(), typing=True)
            raise NoRecentFrame("No recent frame")

        async def final(**kwargs):
            nonlocal checks
            if rig.events:
                checks += 1
                assert kwargs["timeout"] == 0.68
                assert kwargs["after_ns"] >= rig.events[0][2]
                if scenario == "stop":
                    s.gate.brake("stop")
                elif scenario == "changed":
                    rig.replace(rig.items[1], value=9)
                elif scenario == "document":
                    rig.state = "document-2"
                elif scenario == "fence":
                    rig.fence += 1
                elif scenario == "late":
                    raise NoRecentFrame("No recent frame")
            return await fresh(**kwargs)

        s.obs.until = first
        s.obs.fresh = final
        result = await s.command(
            "raise saturation slowly" if scenario == "slow" else "raise saturation by one"
        )
        assert len(rig.events) == 1 and rig.items[0].value == 1
        assert result.verified == (scenario == "delay")
        assert checks == int(scenario in {"delay", "changed", "stop", "late", "document", "fence"})
        assert not s.actions.history or scenario == "delay"
        assert sum(e.kind == "effect" for e in s.trace.snapshot()) == int(scenario == "delay")


async def test_native_host_with_only_old_samples_never_runs_twice():
    from types import SimpleNamespace

    from aftertouch.adapters.rules import Rules
    from aftertouch.session import Session

    from .rig import Rig

    rig = Rig()
    rig.native = True
    actual_capture, actual_post = rig.capture, rig.post
    receipt = None

    def old_images(surface):
        if rig.events and time.monotonic_ns() - rig.events[0][2] < 1_060_000_000:
            time.sleep(0.045)
            return replace(actual_capture(surface), ns=time.monotonic_ns() - 220_000_000)
        return actual_capture(surface)

    def post(frame, field, stroke, ticket):
        nonlocal receipt
        actual_post(frame, field, stroke, ticket)
        receipt = SimpleNamespace(frame=frame.seq, status="posted", started_ns=rig.events[0][2])

    rig.post, rig.capture = post, old_images
    rig.delivery = lambda epoch: receipt
    async with Session(rig, Rules()) as session:
        await session.connect([rig.grant()])
        outcome = await session.command("raise exposure by one")
        assert outcome.verified and len(rig.events) == 1
        assert sum(e.kind == "await_render" for e in session.trace.snapshot()) == 1
