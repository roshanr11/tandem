"""The capability contract. Providers receive a bounded view and cannot issue input."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from ..pointing import Reference
from ..timing import Words
from ..types import Frame, Proposal


@dataclass(frozen=True, slots=True)
class Capabilities:
    name: str
    modalities: tuple[str, ...]
    tools: str
    coordinates: str
    cancellation: str
    transport: str
    context_limit: int
    fps: float
    local: bool
    destination: str


@dataclass(frozen=True, slots=True)
class Cue:
    name: str
    provisional: bool
    style: str
    # Window-local capture pixels, omitted from labels-only requests.
    rect: tuple[int, int, int, int] | None
    tint: str = "mint"
    large: bool = False


@dataclass(frozen=True, slots=True)
class Request:
    instruction: str
    frame: Frame
    last_target: str = ""
    last_change: str = ""
    feedback: str = ""
    history: tuple[str, ...] = ()
    partial: bool = False
    reference: Reference | None = None
    cue: Cue | None = None
    guided: bool = False


class Planner(Protocol):
    capabilities: Capabilities

    async def propose(self, request: Request) -> Proposal: ...
    async def close(self) -> None: ...


class Recognizer(Protocol):
    capabilities: Capabilities

    def stream(self, chunks: AsyncIterator[tuple[int, bytes]]) -> AsyncIterator[Words]: ...


class Grounder(Protocol):
    capabilities: Capabilities

    async def locate(self, frame: Frame, description: str) -> tuple[int, int] | None: ...


class ModelError(Exception):
    """Clients display a safe local summary and never a remote exception string."""


def strict_json(raw: str | bytes):
    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise ValueError("Duplicate JSON key")
            obj[key] = value
        return obj

    def invalid(value):
        raise ValueError("Non-finite JSON number")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)


def decode(raw: str | bytes) -> Proposal:
    if len(raw) > 16384:
        raise ModelError("Proposal exceeds limit")
    try:
        data = strict_json(raw)
        if not isinstance(data, dict):
            raise ValueError("An object is required")
        # Pydantic's strict JSON mode accepts strings for enum values and arrays
        # for tuples. Re-encode after the duplicate-key and finite-number checks.
        return Proposal.model_validate_json(json.dumps(data, allow_nan=False))
    except (ValueError, TypeError, RecursionError, OverflowError) as err:
        raise ModelError("Invalid proposal") from err


async def bounded(task: asyncio.Task, timeout: float):
    """Do not wait for a stalled provider to accept cancellation."""
    try:
        done, _ = await asyncio.wait((task,), timeout=timeout)
        if not done:
            raise ModelError("Provider deadline")
        return task.result()
    finally:
        if not task.done():
            task.cancel()


@runtime_checkable
class LivePlanner(Protocol):
    """An optional, revocable media channel. No authority is transmitted."""

    def bind(self, fail, observed) -> None: ...
    def video(self, frame: Frame) -> None: ...
    async def start_audio(self, frame: Frame) -> None: ...
    def audio(self, ns: int, pcm: bytes) -> None: ...
    def mute(self) -> None: ...
    def end_turn(self, status: str) -> None: ...
