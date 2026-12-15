"""A teaching-only planner. No models, network calls or desktop input."""

from aftertouch.adapters.base import Capabilities, Request
from aftertouch.tour import safe_label
from aftertouch.types import Op, Proposal, Role


class Marker:
    capabilities = Capabilities(
        "marker",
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

    def __init__(self, profile):
        self.profile = profile

    async def propose(self, request: Request) -> Proposal:
        words = request.instruction.strip().rstrip(".?").casefold()
        name = words.removeprefix("show me ")
        c = request.frame.find(name, Role.SLIDER)
        if c and words.startswith("show me ") and safe_label(request.frame, c):
            return Proposal(op=Op.ANNOTATE, target=c.name)
        return Proposal(op=Op.ASK, text="Which visible slider should I show?")

    async def close(self) -> None:
        pass
