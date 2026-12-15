"""Ordered, local observations. A match can create a note, never an action."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Protocol

from PIL import Image

from .adapters.base import Capabilities
from .gate import Gate, Ticket
from .perception import Observer
from .timing import MS
from .types import Frame, Rect, Refused


@dataclass(frozen=True, slots=True)
class Label:
    index: int  # User-visible sequence number, independent of the capture sequence.
    value: str  # One of the host's fixed alternatives.


class Labeler(Protocol):
    capabilities: Capabilities

    def read(self, image: Image.Image) -> Label | None: ...


@dataclass(frozen=True, slots=True)
class Follow:
    """A trusted embedding binds a view, a bounded series and a local classifier."""

    area: Rect
    reader: Labeler
    values: frozenset[str]
    requests: tuple[tuple[str, str], ...]
    count: int
    fps: int = 12

    def __post_init__(self):
        caps = self.reader.capabilities
        names = dict(self.requests)
        if not (
            caps.local
            and caps.transport == "in process"
            and "image/rgb" in caps.modalities
            and type(self.fps) is int
            and 1 <= self.fps <= min(30, caps.fps)
            and type(self.count) is int
            and 1 <= self.count <= 256
            and 1 <= len(self.values) <= 32
            and 1 <= len(names) == len(self.requests) <= 64
            and all(re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", v) for v in self.values)
            and all(
                0 < len(k) <= 180 and k.strip().casefold() == k and v in self.values
                for k, v in self.requests
            )
            and self.area.w * self.area.h <= 1_000_000
        ):
            raise ValueError("Use a bounded, on-device reader with fixed labels")

    def sample(self, frame: Frame):
        if (
            frame.surface.scale != 1
            or not frame.focused
            or not (frame.capture_region or frame.surface.bounds).encloses(self.area)
            or not frame.surface.bounds.encloses(self.area)
        ):
            raise Refused("Keep the selected view in focus")
        x, y = frame.surface.local((self.area.x, self.area.y))
        if x + self.area.w > frame.image.width or y + self.area.h > frame.image.height:
            raise Refused("Incomplete view")
        return frame.image.crop((x, y, x + self.area.w, y + self.area.h))


class Series:
    """Confirmation is per request. Accepted IDs survive an interruption or a correction."""

    def __init__(self, plan: Follow):
        self.plan = plan
        self.accepted: list[Label] = []
        self.reset_pending()

    def reset_pending(self):
        self.pending: tuple[Label, int, int] | None = None

    def consider(self, item: Label | None, frame: Frame) -> bool:
        if item is None:
            self.reset_pending()
            return False
        if (
            type(item) is not Label
            or type(item.index) is not int
            or type(item.value) is not str
            or item.value not in self.plan.values
            or not 1 <= item.index <= self.plan.count
        ):
            raise Refused("Invalid label")
        if item.index <= len(self.accepted):
            self.reset_pending()
            if self.accepted[item.index - 1] != item:
                raise Refused("Two readings disagree about an earlier result")
            return False
        # Distinct captures with the same visible ID and outcome.
        # A reused picture, delayed inference or skipped ID cannot fill a gap.
        prior = self.pending
        if (
            not prior
            or prior[0] != item
            or frame.ns - prior[2] > max(500 * MS, 2_000 * MS / self.plan.fps)
        ):
            self.pending = item, frame.seq, frame.ns
            return False
        if frame.seq <= prior[1] or frame.ns - prior[2] < 30 * MS:
            return False
        if item.index != len(self.accepted) + 1:
            raise Refused("I missed an item. Check the sequence before continuing.")
        return True

    async def follow(self, observer: Observer, gate: Gate, ticket: Ticket, match: str, emit):
        plan = self.plan
        if gate.enabled or match not in plan.values:
            raise Refused("Use a read-only session to follow a sequence")
        self.reset_pending()
        last = gate.clock.now()
        period = round(1000 * MS / plan.fps)
        while len(self.accepted) < plan.count:
            if not gate.current(ticket) or gate.suspended:
                raise Refused("Observation stopped")
            view = await observer.fresh(after_ns=last)
            if not gate.current(ticket) or gate.suspended:
                raise Refused("Observation stopped")
            start = gate.clock.now()
            sample = plan.sample(view)
            gate.trace.add("label_read", ticket.epoch, frame=view.seq)
            async with asyncio.timeout(0.48):
                item = await asyncio.to_thread(plan.reader.read, sample)
            now = gate.clock.now()
            if not gate.current(ticket) or gate.suspended:
                raise Refused("Observation stopped")
            if now - view.oldest_ns > 300 * MS:
                self.reset_pending()
                gate.trace.add("label_late", ticket.epoch, frame=view.seq)
            elif self.consider(item, view) and item is not None:
                # note() serializes acceptance with a physical stop.
                # The UI is updated only after the gate lock has been released.
                hit = item.value == match
                gate.note(ticket, view, item.index, hit)
                self.accepted.append(item)
                self.reset_pending()
                if gate.current(ticket):
                    emit("label", index=item.index, value=item.value, marked=hit, frame=view.seq)
                if len(self.accepted) == plan.count:
                    return view.seq
            last = view.ns
            await gate.clock.sleep(max(0.001, (start + period - gate.clock.now()) / 1e9))
        return None
