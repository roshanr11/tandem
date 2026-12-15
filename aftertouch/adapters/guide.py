"""Local commands with an optional model to point out unfamiliar slider names."""

from __future__ import annotations

from dataclasses import replace

from .. import steering as s
from ..types import Op, Proposal, Refused
from .base import ModelError, Request
from .rules import decide
from .vision import Vision
from .vision import build as model_from


class Guide:
    """The neural component can only choose a cue or ask for clarification."""

    def __init__(self, selector: Vision):
        if not selector.capabilities.local or not selector.labels_only:
            raise Refused("Use a local label model")
        self.selector = selector
        self.model = selector.model
        self.history = selector.history
        self.capabilities = replace(
            selector.capabilities,
            name=selector.mode + "-guide",
            tools="local commands · optional slider name selection",
            coordinates="names only for model",
        )
        self.calls = {"direct": 0, "selector": 0, "clarify": 0}

    async def propose(self, request: Request) -> Proposal:
        text = request.instruction
        words = s.clause(text)
        # Resolve exact names locally. A prior cue must never silently answer
        # a new question about an entirely different property.
        if (
            not s.SHOW.search(words)
            or s.content(text) is not None
            or s.NEGATE.search(words)
            or request.reference
            or s.repeats_hint(words)
            or s.HANDOFF.search(words)
            or s.slider_names(words, request.frame)
            or "what changed" in words
            or "what you changed" in words
        ):
            self.calls["direct"] += 1
            return decide(request)
        if request.partial:
            self.calls["clarify"] += 1
            return Proposal(op=Op.ASK, text="Listening for the rest of your question")
        self.calls["selector"] += 1
        result = await self.selector.choose_label(request)
        if result.op not in (Op.ANNOTATE, Op.ASK) or result.point or result.end:
            raise ModelError("Unexpected suggestion")
        if result.op == Op.ASK:
            return Proposal(op=Op.ASK, text="Which visible control should I point out?")
        # An inferred cue has its own copy. A subsequent edit is a separate
        # instruction and must pass the same grounding and direction checks.
        return Proposal(op=Op.ANNOTATE, target=result.target)

    async def close(self):
        await self.selector.close()


def build(config):
    if "labels_only" in config.options or "sliders_only" in config.options:
        raise Refused("The guide always uses local labels")
    return Guide(
        model_from(
            config.model_copy(
                update={
                    "adapter": config.adapter.removesuffix("-guide"),
                    "options": dict(config.options, labels_only=True),
                }
            )
        )
    )
