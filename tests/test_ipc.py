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
from aftertouch.types import Rect, Refused, Surface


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
