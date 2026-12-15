"""Real FIFO and executor, scripted Mac receipt times. This fixture posts no OS input."""

import io
import json
import os
import struct
import time

import pytest
from PIL import Image

from aftertouch.adapters.rules import Rules
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.timing import MS

from .test_caret import EDITOR, NativeEditor

NOTE = " — Jo, Inez, and Jules."


class DelayedEditor(NativeEditor):
    """The Intel failure was the character after a verified nine-character prefix."""

    def __init__(self, parent, fault):
        super().__init__(parent, fault)
        self.field.update(content="Field notes", caret=11)
        self.errors = 0

    def respond(self, request):
        self.receipt = {k: request[k] for k in ("serial", "frame", "window", "epoch", "fence")}
        original = len(self.posts) == (0 if self.fault == "first" else 9)
        pause = original and (self.errors == 0 or self.fault == "twice")
        if not pause:
            now = time.monotonic_ns()
            assert now < request["expires_ns"]
            self.receipt.update(status="posted", started_ns=now, finished_ns=now)
            self.posts.append(request["stroke"]["text"])
            self.field.update(
                content="Field notes" + "".join(self.posts), caret=11 + len(self.posts)
            )
            return

        self.errors += 1
        extra = {"boundary": 150 * MS, "late": 150 * MS + 1}.get(self.fault, 66 * MS)
        stamp = request["expires_ns"] + extra
        time.sleep(max(0, (stamp - time.monotonic_ns()) / 1e9))
        self.receipt.update(status="expired", started_ns=stamp, finished_ns=stamp)
        if self.fault == "wrong":
            self.receipt["frame"] += 1
        elif self.fault == "elapsed":
            self.receipt["finished_ns"] += 1
        elif self.fault == "reported_post":
            self.receipt["status"] = "posted"
        elif self.fault == "disabled":
            self.field["enabled"] = False
        elif self.fault == "different_text":
            self.field["content"] = "Other notes" + "".join(self.posts)
        elif self.fault == "selection":
            self.field["selection"] = [1, 2]
        elif self.fault == "caret":
            self.field["caret"] -= 1
        elif self.fault == "focus":
            self.field["focused"] = False
        elif self.fault == "target":
            self.field["ref"] = "different"
        elif self.fault == "pixels":
            changed = io.BytesIO()
            Image.new("RGB", (80, 80), "orange").save(changed, "JPEG")
            self.jpeg = changed.getvalue()
        elif self.fault == "takeover":
            self.stop()
        elif self.fault == "refused":
            self.receipt["status"] = "refused"
        elif self.fault == "lost":
            self.receipt = None

    def emit(self, name, item):
        if name != "host.capture":
            return super().emit(name, item)
        if self.pending:
            request, self.pending = self.pending, None
            assert item["after"] == request["serial"]
            self.respond(request)
        meta = json.dumps(
            dict(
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
                coherent=not (self.errors and self.fault == "incoherent"),
            )
        ).encode()
        os.write(self.writer, struct.pack(">II", len(meta), len(self.jpeg)) + meta + self.jpeg)


@pytest.mark.parametrize(
    "fault",
    [
        "as_recorded",
        "boundary",
        "first",
        "twice",
        "late",
        "wrong",
        "elapsed",
        "reported_post",
        "disabled",
        "different_text",
        "selection",
        "caret",
        "focus",
        "target",
        "pixels",
        "takeover",
        "refused",
        "lost",
        "incoherent",
    ],
)
async def test_nine_character_prefix(tmp_path, fault):
    editor = DelayedEditor(tmp_path, fault)
    try:
        async with Session(editor.desktop, Rules(), Settings(serial=True)) as session:
            editor.stop = lambda: session.brake_now("takeover")
            await session.connect([Grant(EDITOR, control=True, editable=True)])
            result = await session.command(f'type "{NOTE}"')
            entered = "".join(editor.posts)
            again = sum(e.kind == "text_recheck" for e in session.trace.snapshot())
            assert editor.errors > 0
            assert "report_expiry" not in editor.requests[0]
            if fault in ("as_recorded", "boundary"):
                assert result.verified and result.steps == len(NOTE), (result, len(entered))
                assert entered == NOTE
                assert again == editor.errors == 1
                assert len(editor.requests) == len(NOTE) + 1
            else:
                assert not result.verified
                assert entered == ("" if fault == "first" else NOTE[:9])
                assert len(editor.requests) == len(entered) + 1 + int(fault == "twice")
                assert again == int(fault == "twice")
            if again:
                first, second = editor.requests[9:11]
                assert first["report_expiry"] is True and "report_expiry" not in second
                assert first["serial"] + 1 == second["serial"] and first["frame"] < second["frame"]
                assert all(
                    first[k] == second[k] for k in ("stroke", "window", "fence", "ref", "epoch")
                )
            assert editor.errors == 1 + int(fault == "twice")
    finally:
        editor.close()


@pytest.mark.parametrize(
    "fault",
    [
        "same_grant",
        "different_revision",
        "different_epoch",
        "previous_refused",
        "previous_key",
        "field",
        "later_image",
        "other_mode",
        "no_pixels",
        "different_fence",
        "blur",
        "selection",
        "no_caret",
        "no_read",
        "disabled",
        "invalid_stroke",
        "multi",
        "other_field",
    ],
)
def test_only_a_consecutive_character_can_request_a_longer_refusal_report(tmp_path, fault):
    from dataclasses import replace

    from aftertouch.desktop.native import InputReceipt, Snapshot
    from aftertouch.gate import Kind, Stroke, Ticket
    from aftertouch.types import Control, Frame, Rect, Role

    editor = NativeEditor(tmp_path, fault)
    try:
        host = editor.desktop
        now = time.monotonic_ns()
        grant = Ticket(2, 4, EDITOR, now + 200 * MS, 0)
        target = Control(
            "Body", Role.TEXT, Rect(1, 1, 65, 64), ref="a", focused=True, caret=0, content="Notes"
        )
        frame = Frame(
            3,
            now,
            EDITOR,
            (target,),
            Image.new("RGB", (80, 80)),
            digest="first",
            mode="mac",
            capture_fence=0,
        )
        initial = (
            Stroke(Kind.KEY, keys=("cmd", "down"))
            if fault == "previous_key"
            else Stroke(Kind.TEXT, text="A")
        )
        host.post(frame, target, initial, grant)
        proposal = editor.requests[0]
        stamp = time.monotonic_ns()
        receipt = InputReceipt(
            **{k: proposal[k] for k in ("frame", "serial", "epoch", "fence", "window")},
            status="refused" if fault == "previous_refused" else "posted",
            started_ns=stamp,
            finished_ns=stamp,
        )
        host._report(
            1,
            Snapshot(
                v=1,
                seq=4,
                ns=stamp,
                window=EDITOR.window,
                fence=0,
                focused=True,
                controls=(),
                pointer=(-1, -1),
                state="file",
                receipt=receipt,
            ),
        )
        following = replace(target, caret=1, content="ANotes")
        overrides = dict(
            field=dict(ref=""),
            other_field=dict(ref="b"),
            selection=dict(selection=(0, 1)),
            disabled=dict(enabled=False),
            no_caret=dict(caret=None),
            no_read=dict(content=None),
        )
        following = replace(following, **overrides.get(fault, {}))
        fresh = replace(
            frame,
            seq=5 if fault == "later_image" else 4,
            ns=stamp,
            controls=(following,),
            digest="" if fault == "no_pixels" else "second",
            focused=fault != "blur",
            mode="panel" if fault == "other_mode" else "mac",
            capture_fence=int(fault == "different_fence"),
        )
        # Gate copies the ticket with a new per-frame cutoff at each call.
        next_grant = replace(
            grant,
            expires_ns=stamp + 200 * MS,
            revision=grant.revision + int(fault == "different_revision"),
            epoch=grant.epoch + int(fault == "different_epoch"),
        )
        host.post(
            fresh,
            following,
            Stroke(
                Kind.TEXT,
                text="BC" if fault == "multi" else "B",
                reviewed=fault == "invalid_stroke",
            ),
            next_grant,
        )
        assert ("report_expiry" in editor.requests[1]) == (fault == "same_grant")
        assert editor.requests[1]["expires_ns"] == stamp + 200 * MS
        assert "Notes" not in repr(host._pending)
    finally:
        editor.close()
