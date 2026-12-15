"""Trusted playback of short mouse predictions. A model gets no input handle.

Rows use the 30 Hz, offset-2 convention of the public Dexter-1 0.8B checkpoint.
One goal permits one primary gesture. Missing a row invalidates the sequence.
"""

from __future__ import annotations

import asyncio
import math
import secrets
from dataclasses import dataclass, replace
from typing import Literal, Protocol

from pydantic import Field

from .adapters.base import Capabilities
from .gate import Gate, Kind, Stroke, Ticket
from .perception import Observer
from .timing import MS, SECOND
from .types import Control, Frame, FrozenModel, Op, Point, Proposal, Refused, Role, Uncertain

HZ = 30
OFFSET = 2
ROWS = 4
TICK = round(SECOND / HZ)
State = tuple[float, float, float, float, float]


@dataclass(frozen=True, slots=True)
class Observation:
    tick: int
    ns: int
    seq: int
    state: State
    jpeg: bytes


class Predictions(FrozenModel):
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    rows: tuple[State, ...] = Field(min_length=1, max_length=ROWS)
    first_frame_id: int = Field(ge=0)
    read_frame_id: int = Field(ge=0)
    inference_ms: float = Field(ge=0, le=60_000)
    step_status: Literal["none", "complete", "impossible"] | None = None


class PointerModel(Protocol):
    capabilities: Capabilities

    async def warm(self, size: tuple[int, int]) -> None: ...
    async def predict(
        self, session_id: str, goal: str, samples: tuple[Observation, ...]
    ) -> Predictions: ...
    async def reset(self, session_id: str, state: State | None) -> None: ...
    async def close(self) -> None: ...


async def _deadline(awaitable, timeout):
    # A provider that ignores cancellation must not delay release.
    task = asyncio.create_task(awaitable)
    task.add_done_callback(lambda t: None if t.cancelled() else t.exception())
    try:
        finished, _ = await asyncio.wait((task,), timeout=max(0, timeout))
        if not finished:
            raise Rejected("late")
        return task.result()
    finally:
        if not task.done():
            task.cancel()


class Rejected(Refused):
    def __init__(self, reason: str):
        super().__init__(
            "Pointer stopped. "
            + {
                "late": "A prediction missed its time window.",
                "wrong_button": "Only a primary button was allowed.",
                "input": "Pointer state changed.",
                "target": "The requested gesture no longer fits its target.",
                "status": "The pointer model could not find the target.",
                "budget": "The pointer did not finish within its budget.",
            }.get(reason, "I could not safely use that prediction.")
        )
        self.reason = reason


def capture_size(size: tuple[int, int]) -> tuple[int, int]:
    """Choose the closest supported grid. Only the selected window is resized."""
    width, height = size
    choices = [(1024, 768), (1280, 800), (1366, 768), (1512, 982)]
    return min(choices, key=lambda s: abs(math.log((s[0] / s[1]) / (width / height))))


def encode_frame(frame: Frame, size: tuple[int, int], cursor: State | None = None) -> bytes:
    import io

    from PIL import Image

    img = frame.image
    if img.size != size:
        img = img.resize(size, Image.Resampling.BILINEAR)
    if cursor is not None:
        # X Composite omits the pointer. Use only accepted coordinates, never a
        # predicted row, OS cursor bitmap, annotation or other window. Preserve
        # the independent observation used for verification.
        from PIL import ImageDraw

        img = img.copy()
        draw = ImageDraw.Draw(img)
        x, y = round(cursor[0] * size[0]), round(cursor[1] * size[1])
        arrow = ((0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (13, 12))
        shape = [(x + dx, y + dy) for dx, dy in arrow]
        draw.polygon(shape, fill="black", outline="white", width=1)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()


def accepted(gate: Gate, observer: Observer, frame: Frame) -> State:
    x, y = observer.desktop.pointer()
    bounds = frame.surface.bounds
    if not bounds.contains((x, y)):
        raise Rejected("input")
    held = 1 in gate.held
    if hasattr(observer.desktop, "buttons"):
        primary, secondary = observer.desktop.buttons()
        if primary != held or secondary:
            raise Rejected("input")
    return (x - bounds.x) / bounds.w, (y - bounds.y) / bounds.h, float(held), 0.0, 0.0


def to_screen(frame: Frame, row: State) -> Point:
    x, y = row[:2]
    if not (0 <= x <= 1 and 0 <= y <= 1):
        raise Rejected("bounds")
    b = frame.surface.bounds
    return b.x + min(b.w - 1, round(x * b.w)), b.y + min(b.h - 1, round(y * b.h))


def check_packet(data: Predictions, session: str, tick: int, pressed: bool, op: Op):
    # Validate all rows before the first movement. Secondary and scroll
    # dimensions never become commands, even transiently during a drag.
    if (
        data.session_id != session
        or data.read_frame_id != tick
        or data.first_frame_id != tick + OFFSET
    ):
        raise Rejected("origin")
    if data.step_status == "impossible":
        raise Rejected("status")
    ended = False
    for x, y, left, right, scroll in data.rows:
        if not (0 <= x <= 1 and 0 <= y <= 1):
            raise Rejected("bounds")
        if right >= 0.5 or abs(scroll) >= 0.5:
            raise Rejected("wrong_button")
        down = left > 0.5
        if down and (op == Op.POINT or ended):
            raise Rejected("wrong_button")
        ended |= pressed and not down
        pressed = down


@dataclass(frozen=True)
class Goal:
    control: Control
    op: Op
    origin: Point
    start: Point
    end: Point

    @classmethod
    def from_request(cls, frame: Frame, c: Control, p: Proposal, origin: Point):
        if p.op not in (Op.POINT, Op.CLICK, Op.DRAG) or c.role not in (
            Role.BUTTON,
            Role.MENU,
            Role.CANVAS,
            Role.SLIDER,
            Role.LINK,
        ):
            raise Rejected("target")
        start = frame.surface.to_screen(p.point) if p.point else c.rect.center
        end = frame.surface.to_screen(p.end) if p.end else start
        if not c.rect.contains(start) or not c.rect.contains(end):
            raise Rejected("target")
        return cls(c, p.op, origin, start, end)

    def check(self, point: Point, down: bool, held: bool):
        box = self.control.rect
        if down or held:
            if not box.contains(point):
                raise Rejected("target")
            if self.op == Op.DRAG:
                if not held and math.dist(point, self.start) > 14:
                    raise Rejected("target")
                if not down and math.dist(point, self.end) > 14:
                    raise Rejected("target")
            elif (
                self.control.role in (Role.SLIDER, Role.CANVAS) and math.dist(point, self.start) > 5
            ):
                raise Rejected("target")
        else:
            # Before a press, a cursor can travel only within a bounded
            # corridor between its actual starting point and the target.
            x, y = point
            a, b = self.origin
            if (
                not min(a, box.x) - 18 <= x <= max(a, box.x + box.w - 1) + 18
                or not min(b, box.y) - 18 <= y <= max(b, box.y + box.h - 1) + 18
            ):
                raise Rejected("target")


async def guide(
    model: PointerModel,
    gate: Gate,
    observer: Observer,
    ticket: Ticket,
    initial: Frame,
    control: Control,
    proposal: Proposal,
    goal: str,
) -> None:
    """The planner has already passed policy. No late catch-up, even on release."""
    if not model.capabilities.local:
        raise Refused("Only an on-device pointer is supported")
    clock = gate.clock
    token = secrets.token_hex(12)
    start_ns = clock.now()
    end_ns = min(start_ns + 2 * SECOND, ticket.expires_ns)
    frame = initial
    scope = Goal.from_request(frame, control, proposal, observer.desktop.pointer())
    size = capture_size(initial.image.size)
    started = False
    sent = False
    tick = 0
    cache: list[Observation] = []
    last_position = scope.origin
    final = None
    status = "interrupted"

    def valid():
        if not gate.current(ticket) or not gate.enabled:
            raise Rejected("epoch")
        if clock.now() >= end_ns:
            raise Rejected("budget")
        if observer.desktop.pointer() != last_position:
            raise Rejected("input")

    async def sample(frame: Frame, tick: int, ns: int) -> Observation:
        state = accepted(gate, observer, frame)
        cursor = state if getattr(model, "cursor_hint", False) else None
        jpeg = await asyncio.to_thread(encode_frame, frame, size, cursor)
        return Observation(tick, ns, frame.seq, state, jpeg)

    try:
        valid()
        if gate.held:
            raise Rejected("input")
        cache.append(await sample(frame, tick, start_ns))
        for _ in range(8):
            valid()
            current = cache[-1]
            tick = current.tick
            gate.trace.add(
                "pointer_observation",
                ticket.epoch,
                frame=current.seq,
                tick=tick,
                samples=len(cache),
                source_age_ms=(clock.now() - frame.ns) / MS,
            )
            started = True
            # CPU inference may finish after the playback interval. While the
            # button is down the host must not leave it held across a slow reply.
            measuring = getattr(model, "measure", False) and not gate.held and not sent
            timeout = min(55 if measuring else 0.100, (ticket.expires_ns - clock.now()) / SECOND)
            answer = await _deadline(model.predict(token, goal[:256], tuple(cache)), timeout)
            cache.clear()
            if not isinstance(answer, Predictions):
                raise Rejected("format")
            data = Predictions.model_validate_json(answer.model_dump_json())
            gate.trace.add(
                "pointer_proposal",
                ticket.epoch,
                frame=current.seq,
                tick=tick,
                first=data.first_frame_id,
                status=data.step_status or "absent",
                inference_ms=data.inference_ms,
                age_ms=(clock.now() - current.ns) / MS,
                rows=len(data.rows),
            )
            check_packet(data, token, tick, bool(gate.held), scope.op)
            for i, row in enumerate(data.rows):
                row_id = data.first_frame_id + i
                due = current.ns + round((row_id - tick) * SECOND / HZ)
                if clock.now() < due:
                    await clock.sleep((due - clock.now()) / SECOND)
                gate.trace.add(
                    "pointer_row",
                    ticket.epoch,
                    frame=current.seq,
                    read=tick,
                    row=row_id,
                    due_ns=due,
                    late_ms=(clock.now() - due) / MS,
                    left=row[2] > 0.5,
                    right=row[3] >= 0.5,
                    status=data.step_status or "absent",
                )
                if clock.now() >= due + TICK:
                    raise Rejected("late")
                valid()
                frame = await observer.fresh(max_age_ms=110, timeout=0.15)
                live = [c for c in frame.controls if c.anchor == control.anchor]
                if (
                    len(live) != 1
                    or not frame.focused
                    or frame.state != initial.state
                    or frame.surface != initial.surface
                    or (not gate.held and live[0].value != control.value)
                ):
                    raise Rejected("target")
                c = live[0]
                valid()
                if clock.now() >= due + TICK:
                    raise Rejected("late")
                row_ticket = replace(ticket, expires_ns=min(end_ns, due + TICK))
                point = to_screen(frame, row)
                down, held = row[2] > 0.5, 1 in gate.held
                scope.check(point, down, held)
                if point != last_position:
                    gate.post(row_ticket, frame, c, Stroke(Kind.MOVE, point))
                    last_position = point
                valid()
                if down != held:
                    kind = Kind.DOWN if down else Kind.UP
                    gate.post(row_ticket, frame, c, Stroke(kind, point))
                    sent = True
                final = accepted(gate, observer, frame)
                if held and not down:
                    status = "released"
                    return
                if scope.op == Op.POINT and c.rect.contains(point):
                    status = "hover"
                    return
                cache.append(await sample(frame, row_id, clock.now()))
            if data.step_status == "complete":
                # The caller must inspect the actual effect. A prediction is
                # never a substitute for the readback.
                status = "verify"
                return
        raise Rejected("budget")
    except (Refused, TimeoutError, OSError, ValueError, EOFError) as error:
        status = error.reason if isinstance(error, Rejected) else "refused"
        gate.trace.add("pointer_abort", ticket.epoch, reason=status)
        if sent or gate.held:
            raise Uncertain(
                "The gesture ended early. Inspect the drop before continuing."
            ) from error
        if isinstance(error, Refused):
            raise
        raise Rejected(status) from error
    finally:
        if sent:
            gate.release_owned(ticket)
        if started:
            try:
                final = accepted(gate, observer, frame)
            except Exception:
                final = None
            # A failed or cancelled request starts no further rows. Reset the
            # model history to prevent imaginary state leaking into a new goal.
            try:
                await _deadline(model.reset(token, final), 0.35)
            except Exception as err:
                gate.brake("pointer_reset")
                raise Refused("The pointer needs a new session") from err
        gate.trace.add(
            "pointer_end", ticket.epoch, status=status, posted=sent, known=final is not None
        )
