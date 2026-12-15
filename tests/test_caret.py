"""A macOS caret assignment must never be repeated after entering the AX writer."""

import io
import json
import os
import struct
import time
from dataclasses import replace

import pytest
from PIL import Image

from aftertouch.adapters.rules import Rules
from aftertouch.desktop.native import NativeDesktop
from aftertouch.gate import Kind, Stroke, Ticket
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.timing import MS
from aftertouch.types import Control, Frame, Rect, Role, Surface

EDITOR = Surface("9", 45, "15", "Editor", "Notes", Rect(0, 0, 80, 80))
END = ("cmd", "down")


class NativeEditor:
    """Real native FIFO framing and acknowledgements. No operating system input."""

    def __init__(self, folder, fault):
        pipe = folder / "capture"
        os.mkfifo(pipe, 0o600)
        self.writer = os.open(pipe, os.O_RDWR)
        self.desktop = NativeDesktop([EDITOR], pipe, self.emit, text=True)
        self.stop = None
        self.fault = fault
        self.requests = []
        self.posts = []
        self.receipt = None
        self.pending = None
        self.field = dict(
            name="Body",
            role="text",
            ref="a",
            rect=[1, 1, 65, 64],
            focused=True,
            content="Notes",
            caret=5 if fault == "already" else 0,
        )
        pic = io.BytesIO()
        Image.new("RGB", (80, 80)).save(pic, "JPEG")
        self.jpeg = pic.getvalue()

    def emit(self, name, item):
        if name == "host.input":
            self.requests.append(item)
            self.pending = item
            return
        if name != "host.capture":
            return
        if self.pending:
            request, self.pending = self.pending, None
            assert item["after"] == request["serial"]
            self.receipt = {k: request[k] for k in ("serial", "frame", "window", "epoch", "fence")}
            if self.fault == "posted" or (len(self.requests) == 2 and self.fault != "twice"):
                now = time.monotonic_ns()
                self.receipt.update(status="posted", started_ns=now, finished_ns=now)
                self.posts.append(request)
                if self.fault != "posted":
                    self.field["caret"] = len(self.field["content"])
            else:
                # The actual request deadline passes in the capture worker,
                # outside the stop gate, just as it can in the app's preflight.
                stamp = request["expires_ns"] + (51 if self.fault == "late" else 36) * MS
                time.sleep(max(0, (stamp - time.monotonic_ns()) / 1e9))
                self.receipt.update(status="expired", started_ns=stamp, finished_ns=stamp)
                if self.fault == "elapsed":
                    self.receipt["finished_ns"] += 1
                elif self.fault == "wrong":
                    self.receipt["frame"] += 1
                elif self.fault == "content":
                    self.field["content"] = "Other"
                elif self.fault == "selection":
                    self.field["selection"] = [0, 3]
                elif self.fault == "caret":
                    self.field["caret"] = 2
                elif self.fault == "target":
                    self.field["ref"] = "b"
                elif self.fault == "stop":
                    self.stop()
        header = dict(
            v=1,
            seq=item["seq"],
            window=EDITOR.window,
            ns=time.monotonic_ns(),
            fence=item["fence"],
            pointer=[0, 0],
            focused=True,
            controls=[self.field],
            state="fixture",
            receipt=self.receipt,
        )
        meta = json.dumps(header).encode()
        os.write(self.writer, struct.pack(">II", len(meta), len(self.jpeg)) + meta + self.jpeg)

    def close(self):
        self.desktop.close()
        os.close(self.writer)


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "already",
        "late",
        "twice",
        "posted",
        "elapsed",
        "wrong",
        "content",
        "caret",
        "selection",
        "target",
        "stop",
    ],
)
async def test_caret_position_only_rechecks_a_proven_non_delivery(tmp_path, fault):
    editor = NativeEditor(tmp_path, fault)
    try:
        async with Session(editor.desktop, Rules(), Settings(serial=True)) as session:
            editor.stop = lambda: session.brake_now("stop")
            grant = Grant(EDITOR, control=True, editable=True, shortcuts=frozenset({END}))
            await session.connect([grant])
            result = await session.command("go to end")
            if fault == "already":
                assert result.verified and not editor.requests
                return
            assert editor.requests and editor.requests[0]["report_expiry"] is True
            assert len(editor.requests) == (2 if fault in ("none", "twice") else 1)
            if fault == "none":
                assert result.verified and editor.field["caret"] == 5
                assert len(editor.posts) == 1
                a, b = editor.requests
                assert a["serial"] + 1 == b["serial"] and a["frame"] < b["frame"]
                assert all(a[k] == b[k] for k in ("stroke", "ref", "window", "epoch", "fence"))
                assert sum(e.kind == "caret_recheck" for e in session.trace.snapshot()) == 1
            else:
                assert not result.verified
                assert len(editor.posts) == int(fault == "posted")
    finally:
        editor.close()


@pytest.mark.parametrize(
    "fault", ["other", "shortcut", "review", "selection", "focus", "ref", "role"]
)
def test_no_general_key_or_partial_target_can_request_expiry_proof(tmp_path, fault):
    editor = NativeEditor(tmp_path, fault)
    try:
        now = time.monotonic_ns()
        ticket = Ticket(3, 8, EDITOR, now + 500 * MS, 0)
        frame = Frame(4, now, EDITOR, (), Image.new("RGB", (80, 80)), capture_fence=0)
        element = Control(
            "Body", Role.TEXT, Rect(1, 1, 65, 64), ref="a", focused=True, caret=0, content="Notes"
        )
        changes = dict(
            selection=dict(selection=(0, 1)),
            focus=dict(focused=False),
            ref=dict(ref=""),
            role=dict(role=Role.BUTTON),
        )
        keys = {"other": ("ctrl", "end"), "shortcut": ("cmd", "s")}.get(fault, END)
        editor.desktop.post(
            frame,
            replace(element, **changes.get(fault, {})),
            Stroke(Kind.KEY, keys=keys, reviewed=fault == "review"),
            ticket,
        )
        assert "report_expiry" not in editor.requests[0]
    finally:
        editor.close()


@pytest.mark.parametrize(
    ("delays", "grant_ms", "outcome"),
    [
        ((0.84,), 2_000, True),
        ((0.65, 0.35, 0.27), 2_000, True),
        ((0.86, 0.55), 2_000, False),
        ((0.49,), 450, False),
        ((0.46, 0.46, 0.46), 2_000, False),
    ],
)
async def test_one_preflight_wait_budget_changes_neither_ticket_nor_freshness(
    delays, grant_ms, outcome
):
    from aftertouch.timing import VirtualClock
    from aftertouch.types import Refused

    from .rig import Rig

    clock = VirtualClock(at=5000 * MS)
    rig = Rig(clock=clock)
    rig.native = True
    async with Session(rig, Rules(), Settings(serial=True), clock=clock) as session:
        await session.connect([rig.grant()])
        ticket = session.gate.begin(rig.surface, grant_ms)
        cutoff = min(ticket.expires_ns, clock.now() + 1380 * MS)
        first = replace(rig.capture(None), ns=clock.now() - 125 * MS)
        seen = 0

        async def sample(*, after_ns, timeout):
            nonlocal seen
            assert timeout == pytest.approx((cutoff - clock.now()) / 1e9)
            assert timeout > 0 and after_ns <= clock.now()
            clock.advance(delays[seen])
            seen += 1
            # A fresh final observation cannot authorize a late event.
            age = 12 if seen == len(delays) else 100
            return replace(rig.capture(None), ns=clock.now() - age * MS)

        session.obs.fresh = sample
        if outcome:
            frame = await session.actions._before_input(ticket, first)
            assert clock.now() - frame.oldest_ns == 12 * MS
        else:
            with pytest.raises(Refused):
                await session.actions._before_input(ticket, first)
        assert not rig.events and seen == len(delays)
