"""Tandem v1. One complete UTF-8 JSON object per line, local child stdio only."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from .adapters.base import strict_json
from .types import FrozenModel, Rect, Surface

MAX_PACKET = 64 * 1024
MAX_ID = 2**53 - 1

ID = Annotated[int, Field(ge=1, le=MAX_ID)]
Time = Annotated[int, Field(ge=0, le=2**63 - 1)]
Alias = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")]


class Window(FrozenModel):
    display: str = Field(min_length=1, max_length=128)
    pid: int = Field(gt=0)
    window: str = Field(min_length=1, max_length=128)
    app: str = Field(min_length=1, max_length=256)
    document: str = Field(min_length=1, max_length=1024)
    bounds: tuple[int, int, int, int]
    scale: float = Field(default=1, gt=0, le=8)
    generation: int = Field(default=0, ge=0)

    def surface(self):
        if any(abs(n) > 131072 for n in self.bounds):
            raise ValueError("Invalid desktop geometry")
        return Surface(**{**self.model_dump(), "bounds": Rect(*self.bounds)})


class Connect(FrozenModel):
    type: Literal["connect"] = "connect"
    # Only the native parent supplies these. X windows are bound at launch.
    windows: tuple[Window, ...] = Field(default=(), max_length=6)
    consent: str | None = Field(default=None, max_length=1024)
    control: bool = False
    sliders: bool = False
    text: bool = False
    focus: bool = False
    navigation: bool = False
    request_budget: int | None = Field(default=None, ge=1, le=2000)
    session_seconds: int | None = Field(default=None, ge=1, le=86400)
    teaching_labels: bool = False
    local_sliders: bool = False

    @model_validator(mode="after")
    def read_only_view(self):
        if self.local_sliders and (
            self.teaching_labels
            or len(self.windows) != 1
            or self.consent is not None
            or not self.control
            or not self.sliders
            or self.text
            or self.focus
            or self.navigation
        ):
            raise ValueError("Use one built-in slider panel with local teaching first")
        if self.teaching_labels and (
            len(self.windows) != 1
            or self.consent is not None
            or self.control
            or self.sliders
            or self.text
            or self.focus
            or self.navigation
        ):
            raise ValueError("Use one native window with local, read-only teaching")
        return self


class Command(FrozenModel):
    type: Literal["command"] = "command"
    text: str = Field(min_length=1, max_length=4096)
    cue_ns: Time | None = None


class SpokenCue(FrozenModel):
    word: Literal["that", "this", "there"]
    ns: Time


class Speech(FrozenModel):
    type: Literal["speech"] = "speech"
    interval: Alias
    # The trusted audio router can exclude a channel. Classifying words
    # as microphone input never arms the session by itself.
    source: Literal["microphone", "ambient", "system"] = "microphone"
    revision: ID
    text: str = Field(max_length=4096)
    start_ns: Time
    end_ns: Time
    final: bool
    stable: bool = False
    cues: tuple[SpokenCue, ...] = Field(default=(), max_length=3)


class Microphone(FrozenModel):
    type: Literal["microphone"] = "microphone"
    enabled: bool
    address: Literal["name", "hands_free", "dictation", "narration"] = "name"


class Halt(FrozenModel):
    type: Literal["halt"] = "halt"
    reason: Literal["stop", "pause", "there", "cancel", "escape", "takeover", "host", "scope"] = (
        "stop"
    )
    cue_ns: Time | None = None


class Control(FrozenModel):
    type: Literal["control"] = "control"
    enabled: bool


class Pace(FrozenModel):
    type: Literal["pace"] = "pace"
    seconds: float = Field(ge=0.08, le=0.7)


class Answer(FrozenModel):
    type: Literal["answer"] = "answer"
    nonce: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    accept: bool


class ApplyStep(FrozenModel):
    """A separate trusted UI action. Never parsed from speech or planner output."""

    type: Literal["apply_step"] = "apply_step"
    token: str = Field(pattern=r"^[a-f0-9]{32}$")


class ShowOption(FrozenModel):
    """Ask for the explanation of one locally displayed option."""

    type: Literal["show_option"] = "show_option"
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    number: int = Field(ge=1, le=3)


class ChooseSample(FrozenModel):
    """Local UI only. Bind to the readings from the displayed gesture."""

    type: Literal["choose_sample"] = "choose_sample"
    token: str = Field(pattern=r"^[a-f0-9]{32}$")
    choice: Literal["earlier", "later", "keep"]


class Switch(FrozenModel):
    type: Literal["switch"] = "switch"
    provider: Alias
    consent: str | None = Field(default=None, max_length=1024)


class Physical(FrozenModel):
    type: Literal["physical"] = "physical"
    ns: Time
    event: Literal["key", "button", "motion", "selection", "escape", "failure"]
    point: tuple[int, int] | None = None
    selected: bool = False
    human: bool = True


class Onset(FrozenModel):
    type: Literal["onset"] = "onset"
    ns: Time


class Composing(FrozenModel):
    type: Literal["composing"] = "composing"
    ns: Time


class Simple(FrozenModel):
    type: Literal["resume", "status", "clear", "disconnect", "correct", "handoff"]


Action = Annotated[
    Connect
    | Command
    | Speech
    | Microphone
    | Halt
    | Control
    | Pace
    | Answer
    | ApplyStep
    | ChooseSample
    | ShowOption
    | Switch
    | Physical
    | Onset
    | Composing
    | Simple,
    Field(discriminator="type"),
]


class Packet(FrozenModel):
    v: Literal[1] = 1
    id: ID
    # Native host's own cancellation counter. It is independent of runtime epochs.
    fence: int = Field(default=0, ge=0, le=MAX_ID)
    action: Action


class Reply(FrozenModel):
    v: Literal[1] = 1
    reply: ID
    ok: bool
    data: dict[str, Any]


EventName = Literal[
    "welcome",
    "state",
    "transcript",
    "microphone",
    "review",
    "guide",
    "holding",
    "motion",
    "pace",
    "brake",
    "sample_offer",
    "trace",
    "observation",
    "label",
    "overlay",
    "host.input",
    "host.release",
    "host.epoch",
    "host.capture",
    "meter",
    "error",
    "provider",
    "live",
]


class Notice(FrozenModel):
    v: Literal[1] = 1
    event: EventName
    data: dict[str, Any]


def packet(raw: bytes) -> Packet:
    if len(raw) > MAX_PACKET or not raw.endswith(b"\n"):
        raise ValueError("Incomplete packet")
    data = strict_json(raw.decode("utf-8"))
    # The wire version must always be explicit, including on the first line.
    if not isinstance(data, dict) or type(data.get("v")) is not int or data["v"] != 1:
        raise ValueError("Unsupported protocol version")
    result = Packet.model_validate_json(json.dumps(data, allow_nan=False))
    if "type" not in data["action"]:
        raise ValueError("No action type")
    return result


def encode(item: Packet | Notice | Reply) -> bytes:
    raw = item.model_dump_json().encode("utf-8") + b"\n"
    if len(raw) > MAX_PACKET:
        raise ValueError("Control message exceeds limit")
    return raw


def response(raw: bytes) -> Reply | Notice:
    if len(raw) > MAX_PACKET or not raw.endswith(b"\n"):
        raise ValueError("Invalid response")
    data = strict_json(raw)
    if not isinstance(data, dict) or type(data.get("v")) is not int or data["v"] != 1:
        raise ValueError("Unsupported protocol version")
    return (Reply if "reply" in data else Notice).model_validate(data)
