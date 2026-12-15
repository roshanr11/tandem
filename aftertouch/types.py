"""Public value types. A Proposal has no field for authority, provenance or consent."""

from __future__ import annotations

import hashlib
import io
import math
import re
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal, Protocol, Self

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

Point = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    def __post_init__(self):
        if self.w <= 0 or self.h <= 0:
            raise ValueError("Empty bounds")

    @property
    def center(self) -> Point:
        return self.x + self.w // 2, self.y + self.h // 2

    def contains(self, point: Point) -> bool:
        x, y = point
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h

    def encloses(self, other: Rect) -> bool:
        return self.contains((other.x, other.y)) and self.contains(
            (other.x + other.w - 1, other.y + other.h - 1)
        )

    def offset(self, dx: int, dy: int) -> Rect:
        return Rect(self.x + dx, self.y + dy, self.w, self.h)

    @property
    def xywh(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.w, self.h


@dataclass(frozen=True, slots=True)
class Surface:
    display: str
    pid: int
    window: str
    app: str
    document: str
    bounds: Rect
    scale: float = 1.0
    generation: int = 0

    def __post_init__(self):
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise ValueError("Bad display scale")

    @property
    def identity(self):
        return self.display, self.pid, self.window, self.app, self.document

    def to_screen(self, pixel: Point) -> Point:
        """Window image pixels to logical top-left-origin desktop coordinates."""
        x = self.bounds.x + math.floor(pixel[0] / self.scale)
        y = self.bounds.y + math.floor(pixel[1] / self.scale)
        if not self.bounds.contains((x, y)):
            raise ValueError("Out of scope")
        return x, y

    def local(self, point: Point) -> Point:
        if not self.bounds.contains(point):
            raise ValueError("Out of scope")
        return int((point[0] - self.bounds.x) * self.scale), int(
            (point[1] - self.bounds.y) * self.scale
        )


class Role(StrEnum):
    SLIDER = "slider"
    SCRUBBER = "scrubber"
    BUTTON = "button"
    TEXT = "text"
    LABEL = "label"
    CANVAS = "canvas"
    MENU = "menu"
    LINK = "link"
    UNKNOWN = "unknown"


class LinkedValue(Protocol):
    """Verified local semantics for numeric fields coupled by the application."""

    def check_step(self, name: str, value: float, origin: Self) -> float:
        """Return a native input for exactly the requested displayed step, or refuse."""
        ...

    def restore(self, name: str, original: Self) -> float | None:
        """Return a native step, or None for an opt-in atomic group restore."""
        ...

    def agrees(self, name: str, sent: float, result: Self) -> bool: ...


@dataclass(frozen=True, slots=True)
class NumberBox:
    """Local visual evidence for a slider with an adjacent numeric field.

    The application paints the committed value on the rail. Only a visible
    caret, full selection or uncommitted single digit permits a typing step.
    """

    rect: Rect
    wheel: bool
    caret_visible: bool = False
    selected: bool = False
    draft: int | None = None
    # Some optical readers need a margin to see each side of a thumb.
    # Keep this separate from the physical scale shown in the application.
    readable: tuple[float, float] | None = None

    @property
    def binding(self):
        return self.rect, self.wheel, self.readable


@dataclass(frozen=True, slots=True)
class Control:
    name: str
    role: Role
    rect: Rect  # logical desktop coordinates
    value: float | None = None
    low: float | None = None
    high: float | None = None
    step: float = 1
    ref: str = ""  # opaque OS handle, never passed to a model
    focused: bool = False
    enabled: bool = True
    # Observed rail endpoint centers in screen points, if known.
    rail: tuple[int, int] | None = None
    # Only the local verifier can inspect an opted-in plain-text area.
    content: str | None = field(default=None, repr=False)
    caret: int | None = None
    selection: tuple[int, int] | None = None
    checked: bool | None = None
    # Local AT-SPI action index. An arbitrary first action may merely toggle state.
    press_index: int | None = None
    stepper: bool = False
    # A spin field can display 52 for a native value of 52.252. Only the
    # displayed value is shown to a planner. Keep the precise value local.
    native_value: float | None = field(default=None, repr=False)
    display_unit: float | None = None
    linked: LinkedValue | None = field(default=None, repr=False)

    # Optional host-only visual dependencies of this control. For example
    # a time ruler, its displayed source name and the adjoining preview.
    guard_regions: tuple[Rect, ...] = field(default=(), repr=False)

    number: NumberBox | None = None

    @property
    def precision(self):
        return self.native_value, self.linked

    @property
    def identity(self):
        return (
            self.name,
            self.role,
            self.ref,
            self.low,
            self.high,
            self.enabled,
            self.press_index,
            self.stepper,
            self.display_unit,
            self.step,
            self.guard_regions,
            self.number.binding if self.number else None,
        )

    @property
    def anchor(self):
        return self.identity, self.rect

    def point_for(self, value: float) -> Point:
        if self.rail is None or self.low is None or self.high is None or self.low >= self.high:
            raise ValueError("No calibrated rail")
        a, b = self.rail
        x = round(a + (b - a) * (value - self.low) / (self.high - self.low))
        point = x, self.rect.center[1]
        if not self.rect.contains(point):
            raise ValueError("Outside control")
        return point


@dataclass(frozen=True, slots=True)
class Frame:
    seq: int
    ns: int
    surface: Surface
    controls: tuple[Control, ...]
    image: Image.Image = field(repr=False, compare=False)
    digest: str = ""
    wall: float = field(default_factory=time.time)
    mode: str = "ax"
    # Opaque local value binding the selection, title, draft etc. to this frame.
    state: str = ""
    focused: bool = True
    modified: bool | None = None
    capture_fence: int | None = None
    controls_ns: int | None = None
    # Keep an anchor visible while the person types into the control bar.
    # This never counts as focus for dispatch or for a fresh target.
    bar_focused: bool = False
    # A narrower screen-space sample, padded with black in window coordinates.
    capture_region: Rect | None = None
    # A host whose state covers *all* approval payloads can also bind the
    # context that stays stable across the intended slider edit. This never
    # substitutes for state in policy, consent, reviews or preflight.
    slider_scope: str | None = field(default=None, repr=False)

    @property
    def slider_state(self) -> str:
        return self.state if self.slider_scope is None else self.slider_scope

    @property
    def oldest_ns(self):
        return min(self.ns, self.controls_ns) if self.controls_ns is not None else self.ns

    def matches(self, name: str, role: Role | None = None) -> list[Control]:
        key = name.strip().casefold()
        return [
            c
            for c in self.controls
            if c.name.strip().casefold() == key and (role is None or c.role == role)
        ]

    def find(self, name: str, role: Role | None = None) -> Control | None:
        items = self.matches(name, role)
        if len(items) == 1:
            return items[0]
        return None

    def jpeg(self, limit: int = 1280) -> bytes:
        img = self.image
        if max(img.size) > limit:
            img = img.copy()
            img.thumbnail((limit, limit))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=88)
        return buf.getvalue()

    @staticmethod
    def fingerprint(raw: bytes) -> str:
        return hashlib.sha256(raw).hexdigest()[:24]


class Op(StrEnum):
    OBSERVE = "observe"
    FOCUS = "focus"
    POINT = "point"
    ANNOTATE = "annotate"
    CLEAR = "clear"
    CLICK = "click"
    DRAG = "drag"
    SCROLL = "scroll"
    INSERT = "insert"
    CHORD = "chord"
    WAIT = "wait"
    STOP = "stop"
    ASK = "ask"
    ADJUST = "adjust"
    RESTORE = "restore"
    HANDOFF = "handoff"


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


class Proposal(FrozenModel):
    """One complete operation. Coordinates are local capture pixels."""

    op: Op
    target: str = Field(default="", max_length=128)
    amount: float = Field(default=0, ge=-100, le=100)
    continuous: bool = False
    point: tuple[int, int] | None = None
    end: tuple[int, int] | None = None
    text: str = Field(default="", max_length=2048)
    keys: tuple[str, ...] = Field(default=(), max_length=4)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        for pt in (self.point, self.end):
            if pt and not all(0 <= v < 65536 for v in pt):
                raise ValueError("Coordinates out of range")
        if self.op in (Op.ADJUST, Op.RESTORE, Op.FOCUS, Op.WAIT) and not self.target.strip():
            raise ValueError("Target required")
        if self.op in (Op.CLICK, Op.POINT, Op.ANNOTATE, Op.DRAG) and not (
            self.target or self.point
        ):
            raise ValueError("Grounding required")
        if self.continuous and self.op != Op.ADJUST:
            raise ValueError("Only a bounded adjustment can continue")
        if (self.amount != 0) != (self.op in (Op.ADJUST, Op.SCROLL)):
            raise ValueError("A nonzero delta is only for adjustments and scrolling")
        if (self.end is not None) != (self.op == Op.DRAG):
            raise ValueError("A drag needs an end")
        if self.point and self.op not in (Op.ANNOTATE, Op.CLICK, Op.POINT, Op.DRAG, Op.SCROLL):
            raise ValueError("Unexpected coordinates")
        if (
            (self.op == Op.CHORD) != bool(self.keys)
            or any(not re.fullmatch("[a-z0-9_-]{1,16}", k) for k in self.keys)
            or len(set(self.keys)) != len(self.keys)
        ):
            raise ValueError("Bad key chord")
        if self.op in (Op.INSERT, Op.ASK) and not self.text:
            raise ValueError("Missing text")
        if self.text and self.op not in (Op.INSERT, Op.ANNOTATE, Op.ASK, Op.HANDOFF):
            raise ValueError("Unexpected text")
        if any(ord(c) < 32 and c not in "\n\t" for c in self.text):
            raise ValueError("Control characters")
        return self


class Phase(StrEnum):
    DISCONNECTED = "disconnected"
    READY = "ready"
    TEACHING = "teaching"
    LISTENING = "listening"
    WORKING = "working"
    PAUSED = "paused"
    REVIEW = "review"


class Route(StrEnum):
    AX = "ax"
    PIXEL = "pixel"
    DEXTER = "dexter"


@dataclass(frozen=True, slots=True)
class Mark:
    surface: Surface
    rect: Rect
    caption: str
    provisional: bool = False
    style: Literal["cue", "summary", "question"] = "cue"
    # Local-only owner of the cue. A label alone never keeps a cue alive.
    owner: tuple | None = field(default=None, repr=False)
    digest: str = field(default="", repr=False)
    tint: Literal["mint", "gold", "rose"] = "mint"
    large: bool = False
    # Local layout hint only. Never a hit target or an observation.
    column: Rect | None = field(default=None, repr=False)
    # Retire a summary if the value or linked selection has changed.
    reading: tuple | None = field(default=None, repr=False)


class Refused(Exception):
    """Safe local reason for a refused operation. Never include observed content."""


class UnavailableStep(Refused):
    """Preflight only. The next numeric level cannot be reliably represented."""


class CaptureDeadline(Refused):
    """The observation did not arrive before its hard transport deadline."""


class SupersededFrame(Refused):
    """A valid capture belongs to an earlier host generation. Drop it entirely."""


class Uncertain(Refused):
    """A post may have taken effect. Automatic retry is forbidden."""
