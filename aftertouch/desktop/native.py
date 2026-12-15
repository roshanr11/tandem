"""Native parent bridge. The parent rechecks scope and cancellation at the OS call.

Control messages are small. Images arrive through a dedicated, private FIFO, never
on stdin. Only one request is outstanding. The parent is a trusted execution host.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import select
import stat
import struct
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from PIL import Image
from pydantic import Field

from ..adapters.base import strict_json
from ..gate import Kind, Stroke, Ticket
from ..policy import PRIVATE
from ..timing import MS
from ..types import (
    CaptureDeadline,
    Control,
    Frame,
    FrozenModel,
    Mark,
    Rect,
    Refused,
    Role,
    SupersededFrame,
    Surface,
)

MAX_META = 256 * 1024
MAX_JPEG = 12 * 1024 * 1024


class Element(FrozenModel):
    name: str = Field(min_length=1, max_length=128)
    role: Role
    rect: tuple[int, int, int, int]
    ref: str = Field(min_length=1, max_length=128)
    value: float | None = None
    low: float | None = None
    high: float | None = None
    step: float = Field(default=1, gt=0)
    focused: bool = False
    enabled: bool = True
    checked: bool | None = None
    content: str | None = Field(default=None, max_length=8192)
    caret: int | None = Field(default=None, ge=0, le=8192)
    selection: tuple[int, int] | None = None

    def control(self):
        if self.checked is not None and self.role != Role.BUTTON:
            raise Refused("Only a switch can have a checked state")
        return Control(**{**self.model_dump(), "rect": Rect(*self.rect)})


class InputReceipt(FrozenModel):
    serial: int = Field(ge=1)
    frame: int = Field(ge=1)
    window: str
    epoch: int = Field(ge=0)
    fence: int = Field(ge=0)
    started_ns: int = Field(ge=1)
    finished_ns: int = Field(ge=1)
    status: Literal["posted", "refused", "expired"]


class Snapshot(FrozenModel):
    v: int
    seq: int
    window: str
    ns: int
    fence: int
    focused: bool
    controls: tuple[Element, ...] = Field(max_length=320)
    pointer: tuple[int, int]
    state: str = Field(min_length=1, max_length=256)
    modified: bool | None = None
    receipt: InputReceipt | None = None
    coherent: bool = True
    teaching_labels: bool = False
    local_sliders: bool = False
    render_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class Marks:
    def __init__(self, emit):
        self.emit = emit
        self.mark = None

    def clear(self):
        self.mark = None
        self.emit("overlay", {"clear": True})

    def draw(self, mark: Mark):
        self.mark = mark
        self.emit(
            "overlay",
            {
                "window": mark.surface.window,
                "rect": mark.rect.xywh,
                "caption": mark.caption[:240],
                "provisional": mark.provisional,
                "style": mark.style,
                "tint": mark.tint,
                "large": mark.large,
            },
        )


def _private_pipe(path: Path) -> int:
    parent = path.parent.stat()
    if parent.st_uid != os.getuid() or parent.st_mode & 0o077:
        raise Refused("Media requires a private directory")
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    status = os.fstat(fd)
    if not stat.S_ISFIFO(status.st_mode) or status.st_uid != os.getuid() or status.st_mode & 0o077:
        os.close(fd)
        raise Refused("Media requires a private FIFO")
    return fd


class NativeDesktop:
    unicode = True
    native = True

    def __init__(
        self,
        surfaces: list[Surface],
        path: Path,
        emit,
        *,
        text=False,
        fence=0,
        teaching_labels=False,
        local_sliders=False,
    ):
        if local_sliders and (teaching_labels or text or len(surfaces) != 1):
            raise Refused("Use a single built-in slider panel")
        self.local_sliders = local_sliders
        self._no_pixels = teaching_labels or local_sliders
        if teaching_labels and (text or len(surfaces) != 1):
            raise Refused("Choose one window for read-only teaching")
        self.teaching_labels = teaching_labels
        self.allowed = tuple(surfaces)
        if not surfaces or any(
            PRIVATE.search(s.document)
            or PRIVATE.search(s.app)
            or s.bounds.w * s.bounds.h * s.scale**2 > 24_000_000
            for s in surfaces
        ):
            raise Refused("Private window or unsupported resolution")
        self.emit = emit
        self.overlay = Marks(emit)
        self._fd = _private_pipe(path)
        self.fence = fence
        self._seq = 0
        self._drain_used = False
        self._pointer = (-1, -1)
        self._text = text
        self._closed = threading.Event()
        self._failed = False
        self._latest_fence = fence
        self._delivered = 0
        self._outbox = threading.Lock()
        self._pending: tuple[dict, int, int] | None = None
        self.receipt: InputReceipt | None = None
        self._receipt_seq = 0
        # Bind consecutive characters to one authorization and opaque field.
        # Never retain typed content or a frame in the receipt book.
        self._text_step: tuple[int, str] | None = None
        self.record = None

    def advance(self, value: int):
        if value < self.fence:
            raise Refused("Obsolete native command")
        self.fence = value

    def pointer(self):
        return self._pointer

    def _exactly(self, n: int, deadline: float) -> bytes:
        data = bytearray()
        while len(data) < n:
            if self._closed.is_set():
                raise Refused("Media interrupted")
            if time.monotonic() > deadline:
                raise CaptureDeadline("Media response timed out")
            if select.select([self._fd], [], [], 0.1)[0]:
                part = os.read(self._fd, n - len(data))
                if not part:
                    raise Refused("Parent exited")
                data.extend(part)
        return bytes(data)

    def capture(self, surface):
        if self._failed or self._closed.is_set() or surface not in self.allowed:
            raise Refused("Reconnect to this window")
        self._seq += 1
        requested = time.monotonic_ns()
        # Serialize only the queue insertion. A capture never holds this
        # lock while reading the media FIFO or validating the image.
        with self._outbox:
            serial = self._delivered
            self.emit(
                "host.capture",
                {
                    "seq": self._seq,
                    "window": surface.window,
                    "fence": self.fence,
                    "after": serial,
                },
            )
        try:
            # During initial connection we may wait for ScreenCaptureKit
            # startup. Before *any* task input we can drain one slow image
            # response (including startup) to preserve framing. A drained
            # frame is never published, regardless of the timestamp on it.
            opening = self._seq == 1 and serial == 0
            drain = not (self._no_pixels or serial or self._drain_used)
            normal = time.monotonic() + 1.1
            deadline = normal + (1.9 if opening else 1.15 if drain else 0)
            sizes = self._exactly(8, deadline)
            if opening or drain:
                deadline = min(deadline, time.monotonic() + 1.1)
            meta, length = struct.unpack(">II", sizes)
            if not (
                0 < meta <= MAX_META
                and (length == 0 if self._no_pixels else 0 < length <= MAX_JPEG)
            ):
                raise Refused("Invalid frame size")
            raw = self._exactly(meta, deadline)
            jpeg = self._exactly(length, deadline)
            received = time.monotonic()
            if received > deadline:
                raise CaptureDeadline("Media response timed out")
            late = drain and received > normal
            header = Snapshot.model_validate_json(json.dumps(strict_json(raw)))
            age = time.monotonic_ns() - header.ns
            if (
                header.v != 1
                or header.teaching_labels != self.teaching_labels
                or header.local_sliders != self.local_sliders
                or (header.render_hash is not None) != self.local_sliders
                or header.seq != self._seq
                or header.window != surface.window
                or header.fence > self.fence
                or age < 0
                or (age >= 1100 * MS and not (late and header.ns >= requested))
            ):
                raise Refused("Mismatched capture")
            self._report(serial, header)
            if late:
                self._drain_used = True
            if not header.coherent or serial != self._delivered:
                raise SupersededFrame("The view changed during capture")
            if header.fence < self.fence:
                raise SupersededFrame("Frame predates a control change")
            controls = tuple(e.control() for e in header.controls)
            if any(
                not surface.bounds.encloses(c.rect)
                or PRIVATE.search(c.name)
                or (
                    c.content is not None
                    and (c.role != Role.TEXT or not self._text or not c.focused)
                )
                for c in controls
            ) or len({c.ref for c in controls}) != len(controls):
                raise Refused("Unverified control")
            if self.local_sliders and (
                not 1 <= len(controls) <= 24
                or len({c.name.casefold() for c in controls}) != len(controls)
                or any(
                    c.role != Role.SLIDER
                    or c.value is None
                    or c.low is None
                    or c.high is None
                    or not c.low <= c.value <= c.high
                    for c in controls
                )
            ):
                raise Refused("Expected only the built-in sliders")
            if self._no_pixels:
                if header.pointer != (-1, -1) or any(
                    c.content is not None or c.selection is not None or c.caret is not None
                    for c in controls
                ):
                    raise Refused("Unexpected data for control-only observation")
                image = Image.new("RGB", (1, 1))
            else:
                with Image.open(io.BytesIO(jpeg), formats=("JPEG",)) as im:
                    b = surface.bounds
                    if im.size != (round(b.w * surface.scale), round(b.h * surface.scale)):
                        raise Refused("Display scale changed")
                    image = im.convert("RGB")
            if late:
                raise SupersededFrame("Discarded a slow image before the first input")
            self._pointer = header.pointer
            self._latest_fence = header.fence
            return Frame(
                header.seq,
                header.ns,
                surface,
                controls,
                image,
                (header.render_hash or "") if self._no_pixels else Frame.fingerprint(jpeg),
                mode="panel" if self.local_sliders else "labels" if self.teaching_labels else "mac",
                state=header.state,
                focused=header.focused,
                modified=header.modified,
                capture_fence=header.fence,
            )
        except SupersededFrame:
            raise
        except Refused:
            self._failed = True
            raise
        except Exception:
            self._failed = True
            # Validation errors may quote private window content.
            raise Refused("Invalid native capture") from None

    def _report(self, serial: int, header: Snapshot):
        """Bind an actual OS post or a definite refusal to this capture."""
        item = header.receipt
        if serial == 0 and item is None:
            return
        if item is None or item.serial != serial:
            raise Refused("Missing native input receipt")
        if self.receipt and self.receipt.serial == serial:
            if self.receipt != item:
                raise Refused("Changed native input receipt")
            return
        pending = self._pending
        if not pending:
            raise Refused("Unsolicited native input receipt")
        expected, queued, seen = pending
        # These windows apply only to reporting a *declined* call. They
        # never extend the 200 ms deadline for submitting input.
        lateness = -1
        if expected["op"] == Kind.TEXT.value and self._text:
            lateness = (150 if expected.get("report_expiry") else 50) * MS
        elif expected["op"] == Kind.KEY.value and self._text and expected.get("report_expiry"):
            lateness = 50 * MS
        elif expected["op"] == Kind.SET.value and expected.get("report_expiry"):
            lateness = 150 * MS
        if (
            any(
                getattr(item, k) != expected[k]
                for k in ("serial", "window", "fence", "epoch", "frame")
            )
            or not queued <= item.started_ns <= item.finished_ns <= header.ns
            or (item.status == "posted" and item.started_ns >= expected["expires_ns"])
            or (
                item.status == "expired"
                and (
                    item.started_ns != item.finished_ns
                    or not 0 <= item.started_ns - expected["expires_ns"] <= lateness
                )
            )
        ):
            raise Refused("Mismatched native input receipt")
        self.receipt = item
        self._receipt_seq = header.seq
        self._pending = None
        if self.record:
            self.record(
                {"posted": "host_dispatch", "refused": "host_refused", "expired": "host_expired"}[
                    item.status
                ],
                item.epoch,
                serial=item.serial,
                frame=item.frame,
                op=expected["op"],
                started_ns=item.started_ns,
                finished_ns=item.finished_ns,
                age_ms=(item.started_ns - seen) / MS,
                queue_ms=(item.started_ns - queued) / MS,
                post_ms=(item.finished_ns - item.started_ns) / MS,
            )

    def delivery(self, epoch: int) -> InputReceipt | None:
        item = self.receipt
        return item if item and item.serial == self._delivered and item.epoch == epoch else None

    def missed_preflight(self, ticket: Ticket, frame: Frame, observed: Frame) -> bool:
        """Accept only a fresh, unrevoked, strictly pre-call expiry verified in _report."""
        receipt = self.delivery(ticket.epoch)
        return bool(
            not self._failed
            and observed.surface == frame.surface == ticket.surface
            and observed.capture_fence == frame.capture_fence
            and not self._closed.is_set()
            and receipt
            and receipt.status == "expired"
            and observed.seq == self._receipt_seq
            and receipt.window == frame.surface.window
            and receipt.frame == frame.seq
            and receipt.fence == frame.capture_fence == ticket.fence == self.fence
            and frame.oldest_ns + 200 * MS <= receipt.started_ns < ticket.expires_ns
        )

    def check(self, frame: Frame, c: Control | None, stroke: Stroke):
        if self.local_sliders and stroke.kind != Kind.SET:
            raise Refused("Only the built-in sliders are available")
        if self.teaching_labels:
            raise Refused("This view is read-only")
        if self._closed.is_set() or self._failed or frame.surface not in self.allowed:
            raise Refused("Native host unavailable")
        if self._pending:
            raise Refused("Waiting for the previous native input")
        if not frame.focused and stroke.kind != Kind.FOCUS:
            raise Refused("Focus the window first")
        if stroke.kind not in (Kind.FOCUS, Kind.SET, Kind.TEXT, Kind.KEY):
            raise Refused("Unsupported operation on this native host")
        if stroke.kind != Kind.FOCUS and not c:
            raise Refused("Native target unavailable")
        if self._latest_fence != self.fence or frame.capture_fence != self.fence:
            raise Refused("Wait for a fresh window image")

    def _request_expiry_report(
        self, frame: Frame, control: Control | None, stroke: Stroke, ticket: Ticket
    ) -> bool:
        """Called in serial order under the outbox lock. Never grant input time."""
        previous, self._text_step = self._text_step, None
        if control is None or not control.ref:
            return False
        if stroke.kind == Kind.SET:
            return control.role == Role.SLIDER and not (
                control.number or control.stepper or control.linked
            )
        if not (
            self._text
            and control.role == Role.TEXT
            and control.enabled
            and control.focused
            and control.content is not None
            and control.caret is not None
            and control.selection is None
        ):
            return False
        # This exact native operation sets an absolute, empty text range.
        if stroke == Stroke(Kind.KEY, keys=("cmd", "down")):
            return True
        if not (
            len(stroke.text) == 1
            and stroke == Stroke(Kind.TEXT, text=stroke.text)
            and frame.mode == "mac"
            and frame.digest
            and frame.focused
            and frame.surface == ticket.surface
            and frame.capture_fence == ticket.fence == self.fence
        ):
            return False

        # Only the first image confirming the preceding call can
        # request an extended *refusal*. Never chain refusals.
        self._text_step = (ticket.revision, control.ref)
        last = self.receipt
        return (
            previous == self._text_step
            and last is not None
            and last.status == "posted"
            and last.serial + 1 == self._delivered
            and last.epoch == ticket.epoch
            and last.fence == ticket.fence
            and last.window == frame.surface.window
            and last.frame < frame.seq == self._receipt_seq
            and last.finished_ns <= frame.oldest_ns
        )

    def post(self, frame, control, stroke: Stroke, ticket: Ticket):
        if self.local_sliders and stroke.kind != Kind.SET:
            raise Refused("Only the built-in sliders are available")
        if self.teaching_labels:
            raise Refused("This view is read-only")
        with self._outbox:
            if self._pending:
                raise Refused("Previous post unconfirmed")
            self._delivered += 1
            metadata = dict(
                window=frame.surface.window,
                frame=frame.seq,
                serial=self._delivered,
                epoch=ticket.epoch,
                fence=ticket.fence,
                expires_ns=min(frame.ns + 200 * MS, ticket.expires_ns),
            )
            if self._request_expiry_report(frame, control, stroke, ticket):
                metadata["report_expiry"] = True
            # No character content, labels or pixels in the receipt book.
            self._pending = (
                {**metadata, "op": stroke.kind.value},
                time.monotonic_ns(),
                frame.oldest_ns,
            )
            self.emit(
                "host.input",
                {
                    **metadata,
                    "ref": control.ref if control else "",
                    "stroke": asdict(stroke),
                },
            )

    def release(self, button):
        self.emit("host.release", {"button": button})

    def close(self):
        if not self._closed.is_set():
            self._closed.set()
            with contextlib.suppress(OSError):
                os.close(self._fd)
