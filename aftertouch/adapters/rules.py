"""Limited, deterministic planner for development and precise offline commands."""

from __future__ import annotations

import asyncio
import json
import re
from collections import deque
from dataclasses import dataclass, replace

from .. import steering as s
from ..guidance import slider_hints
from ..meanings import effects, normalize, vague
from ..timing import Clock, RealClock
from ..tour import safe_label
from ..types import Op, Proposal, Role
from .base import Capabilities, ModelError, Request, decode


def guided(request: Request) -> Proposal:
    source = request.instruction
    direct = decide(replace(request, guided=False, last_target="", last_change=""))
    if direct.op == Op.INSERT and request.learn:
        # "How do I write an exponent?" is a question about a tool.
        # Never turn the apparent payload into guided slider or text input.
        matches = effects(request.frame.controls, s.normal(source))
        if len(matches) == 1 and safe_label(request.frame, matches[0]):
            return Proposal(op=Op.ANNOTATE, target=matches[0].name)
        return Proposal(op=Op.ASK, text="Which writing tool or text area should I show?")
    if direct.op in (Op.ANNOTATE, Op.ADJUST, Op.INSERT, Op.CLICK, Op.POINT):
        return direct
    words = s.normal(source)
    if s.NEGATE.search(words):
        return Proposal(op=Op.ASK, text="What should change? I'll leave the controls alone.")
    matches = slider_hints(words, request.frame)
    if len(matches) == 1:
        c, direction = matches[0]
        amount = s.amount_in(words) or c.step
        if 0 < amount <= 5:
            return Proposal(op=Op.ADJUST, target=c.name, amount=direction * amount)
    if matches:
        return Proposal(op=Op.ASK, text="Which visible slider should we start with?")
    named = [
        c
        for c in request.frame.controls
        if c.enabled
        and c.role not in (Role.LABEL, Role.UNKNOWN)
        and len(c.name.strip()) >= 2
        and normalize(c.name)
        and re.search(r"(?<!\w)" + re.escape(normalize(c.name)) + r"(?!\w)", words)
        and (
            c.role != Role.MENU
            or normalize(c.name) == words
            or s.SHOW.search(words)
            or "menu" in words.split()
        )
    ]
    tools = effects(request.frame.controls, words)
    if tools:
        if len(tools) == 1 and safe_label(request.frame, tools[0]):
            return Proposal(op=Op.ANNOTATE, target=tools[0].name)
        return Proposal(op=Op.ASK, text="I can see several possibilities. Which one fits?")
    if len(named) == 1 and (not vague(words) or words == named[0].name.casefold()):
        return Proposal(op=Op.ANNOTATE, target=named[0].name)
    labels = [c.name for c in request.frame.controls if safe_label(request.frame, c)]
    hint = " I can see " + ", ".join(labels[:3])[:80] + "." if labels else ""
    return Proposal(op=Op.ASK, text="Which control should I show you?" + hint)


def decide(request: Request) -> Proposal:
    if request.guided:
        return guided(request)
    source = request.instruction
    body = s.content(source)
    if body is not None:
        return Proposal(op=Op.INSERT, text=body)
    text = s.clause(source)
    direct = s.direct_request(source)
    names = s.slider_names(text, request.frame)
    if len(names) > 1:
        return Proposal(op=Op.ASK, text="Which control should I start with?")
    ref = request.reference
    if ref and ref.end:
        return Proposal(op=Op.DRAG, target=ref.name, point=ref.point, end=ref.end)
    name = ref.name if ref else (names[0] if names else request.last_target)
    if s.HANDOFF.search(text) or "what changed" in text or "what you changed" in text:
        return Proposal(op=Op.HANDOFF, target=name)
    if s.NEGATE.search(text):
        return Proposal(op=Op.ASK, text="I held that change. What should I keep?")
    if s.SHOW.search(text):
        if name and (names or ref or s.repeats_hint(text)):
            return Proposal(op=Op.ANNOTATE, target=name)
        tools = effects(request.frame.controls, text)
        if tools:
            if len(tools) == 1 and safe_label(request.frame, tools[0]):
                return Proposal(op=Op.ANNOTATE, target=tools[0].name)
            return Proposal(op=Op.ASK, text="Which visible control should I point out?")
        named = [
            c
            for c in request.frame.controls
            if c.enabled
            and len(c.name) > 2
            and normalize(c.name)
            and re.search(r"(?<!\w)" + re.escape(normalize(c.name)) + r"(?!\w)", text)
        ]
        if len(named) == 1:
            return Proposal(op=Op.ANNOTATE, target=named[0].name)
        return Proposal(op=Op.ASK, text="Which visible control should I point out?")
    if s.UNDO.search(text):
        target = names[0] if names else request.last_change
        if target:
            return Proposal(op=Op.RESTORE, target=target)
        return Proposal(op=Op.ASK, text="Which property should I restore? Please name it.")
    if name and (s.UP.search(text) or s.DOWN.search(text) or s.SLOW.search(text)):
        if s.UP.search(text) and s.DOWN.search(text):
            return Proposal(op=Op.ASK, text="Higher or lower?")
        sign = -1 if s.DOWN.search(text) else 1
        slider = request.frame.find(name, Role.SLIDER)
        step = min(slider.step, 1) if slider else 1
        return Proposal(
            op=Op.ADJUST,
            target=name,
            amount=sign * (s.amount_in(text) or step),
            continuous=bool(s.SLOW.search(text)),
        )
    if s.focus_request(direct):
        return Proposal(op=Op.FOCUS, target=text)
    chord = re.fullmatch(r"press ([a-z0-9_-]+(?:\+[a-z0-9_-]+){1,3})(?: to [a-z ]+)?", text)
    if chord:
        return Proposal(op=Op.CHORD, keys=tuple(chord[1].split("+")))
    if label := s.button_request(direct):
        matches = [
            c
            for c in request.frame.controls
            if c.name.casefold() == label and c.role in (Role.BUTTON, Role.MENU, Role.LINK)
        ]
        if len(matches) == 1:
            return Proposal(op=Op.CLICK, target=matches[0].name)
    if direct in ("save", "save file", "save changes"):
        return Proposal(op=Op.CHORD, keys=("ctrl", "s"))
    if direct in ("reopen", "reload"):
        return Proposal(op=Op.CHORD, keys=("f5",))
    if direct in ("go to end", "end of document"):
        keys = ("cmd", "down") if request.frame.mode == "mac" else ("ctrl", "end")
        return Proposal(op=Op.CHORD, keys=keys)
    if amount := s.scroll_amount(direct):
        return Proposal(op=Op.SCROLL, amount=amount)
    if text in ("what do you see", "look", "observe"):
        return Proposal(op=Op.OBSERVE)
    return Proposal(op=Op.ASK, text="Which visible control, and what would you like me to do?")


class Rules:
    capabilities = Capabilities(
        "rules",
        ("text", "controls"),
        "typed proposal",
        "window pixels",
        "cooperative",
        "in process",
        4096,
        0,
        True,
        "on device",
    )

    async def propose(self, request: Request) -> Proposal:
        return decide(request)

    async def close(self):
        pass


@dataclass(frozen=True)
class Fault:
    seconds: float = 0
    kind: str = "normal"
    ignore_cancel: bool = False
    raw: str = ""


class Simulator(Rules):
    """Explicit test double. Delay and corruption are independent of the UI."""

    capabilities = Capabilities(
        "simulation",
        ("text", "controls"),
        "JSON",
        "window pixels",
        "injectable",
        "in process",
        4096,
        0,
        True,
        "on device",
    )

    def __init__(self, delays=(), clock: Clock | None = None, default: float = 0.08):
        self.faults = deque(delays)
        self.clock = clock or RealClock()
        self.default = default
        self.late = 0

    async def propose(self, request: Request) -> Proposal:
        fault = self.faults.popleft() if self.faults else Fault(self.default)
        deadline = self.clock.now() + int(fault.seconds * 1e9)
        while True:
            try:
                await self.clock.sleep(max(0, (deadline - self.clock.now()) / 1e9))
                break
            except asyncio.CancelledError:
                if not fault.ignore_cancel:
                    raise
                self.late += 1
        if fault.kind == "disconnect":
            raise ModelError("Disconnected")
        if fault.kind == "malformed":
            return decode('{"op":"click"')
        if fault.kind == "duplicate":
            return decode('{"op":"ask","op":"adjust","target":"x","amount":1}')
        if fault.kind == "contradictory":
            return decode(json.dumps([{"op": "stop"}, {"op": "click"}]))
        if fault.raw:
            return decode(fault.raw)
        return decode(decide(request).model_dump_json())
