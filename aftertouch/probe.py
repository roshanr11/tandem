"""Try one provider on a public, synthetic task before connecting a window.

The probe owns no desktop, session, input controller, microphone or tools. It
never reads a document and never renders an untrusted reply or exception.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from enum import StrEnum

import httpx
from PIL import Image, ImageDraw

from .adapters.base import ModelError, Request
from .adapters.vision import ResponseStatus
from .config import Profile
from .guidance import Guide
from .types import Control, Frame, Op, Rect, Refused, Role, Surface


class Status(StrEnum):
    MATCH = "match"
    OTHER = "other"
    UNREACHABLE = "unreachable"
    SETUP = "setup"
    KEY = "key"
    MISSING = "missing"
    RATE = "rate"
    DEADLINE = "deadline"
    FORMAT = "format"
    REFUSED = "refused"


HINTS = {
    Status.MATCH: "Found Saturation in the sample. No window connected.",
    Status.OTHER: "The provider replied but missed the sample. Check the model or try labels.",
    Status.UNREACHABLE: "Could not reach the provider. Check the server and its address.",
    Status.SETUP: "Check the local model, its permissions and the selected profile.",
    Status.KEY: "Check the provider key and access to this model.",
    Status.MISSING: "Check the full endpoint and model ID.",
    Status.RATE: "The provider reported a limit. Check usage before trying again.",
    Status.DEADLINE: "The sample timed out. Try labels or a smaller model.",
    Status.FORMAT: "The reply was unusable. Check the model and response format.",
    Status.REFUSED: "The server refused the request. Check model and format support.",
}

# Interactive media needs its own connection, opt-ins and interruption checks.
# Never call an arbitrary installed plugin as a side effect of a setup check.
SUPPORTED = frozenset(
    {
        "rules",
        "llama-guide",
        "ollama-guide",
        "llama",
        "ollama",
        "chat",
        "openrouter",
        "anthropic",
        "responses",
    }
)


@dataclass(frozen=True, slots=True)
class Report:
    status: Status
    elapsed_ms: int
    images: bool

    def public(self) -> dict:
        return {
            "status": self.status.value,
            "message": HINTS[self.status],
            "elapsed_ms": self.elapsed_ms,
            "sample_image": self.images,
            "connected": False,
        }


def sample(*, selector=False) -> Request:
    surface = Surface("sample", 1, "sample", "Example", "Picture", Rect(0, 0, 420, 224))
    image = Image.new("RGB", (420, 224), "#182536")
    draw = ImageDraw.Draw(image)
    controls = []
    for i, name in enumerate(("Warmth", "Saturation", "Exposure")):
        y = 40 + i * 72
        draw.text((18, y - 10), name, fill="#FFFFFF", font_size=17)
        draw.line([(152, y), (398, y)], fill="#BBC7CC", width=4)
        draw.ellipse((265, y - 10, 285, y + 10), fill="#8AE3CF")
        controls.append(Control(name, Role.SLIDER, Rect(152, y - 12, 246, 24), 0, -10, 10))
    frame = Frame(1, time.monotonic_ns(), surface, tuple(controls), image)
    question = "How do I make the colors pop?"
    # The optional slider selector handles a teaching question. All full
    # planners receive the same stripped clause used by a guided session.
    if selector:
        return Request(question, frame)
    return Request(Guide.start(question).current, frame, guided=True)


def _failure(error: ModelError) -> Status:
    if isinstance(error, ResponseStatus):
        return {
            401: Status.KEY,
            403: Status.KEY,
            404: Status.MISSING,
            429: Status.RATE,
        }.get(error.status, Status.REFUSED)
    if isinstance(error.__cause__, httpx.TimeoutException):
        return Status.DEADLINE
    if isinstance(error.__cause__, (httpx.HTTPError, OSError)):
        return Status.UNREACHABLE
    if str(error) in {
        "Set the selected provider's key before connecting",
        "No hosted API authorization",
    }:
        return Status.KEY
    return Status.FORMAT


async def check(
    profile: Profile, *, consent: str | None = None, expected_images: bool | None = None
) -> Report:
    if profile.planner.adapter not in SUPPORTED:
        raise Refused("This check needs a built-in request and response planner.")
    settings = profile.settings()
    planner = profile.planner.create()
    info = planner.capabilities
    try:
        if not info.local and (settings.local_only or not consent or consent != info.destination):
            raise Refused("No sample sent. Use --consent with the exact destination from doctor.")
        images = "image/jpeg" in info.modalities
        if expected_images is not None and expected_images != images:
            raise Refused("No sample sent. The selected image setting changed.")
        request = sample(selector=profile.planner.adapter.endswith("-guide"))
        start = time.monotonic()
        try:
            async with asyncio.timeout(min(settings.planner_seconds, 45.0)):
                result = await planner.propose(request)
            target = request.frame.find(result.target, Role.SLIDER)
            matched = (
                target is not None
                and target.name == "Saturation"
                and result.point is None
                and not result.continuous
                and (result.op == Op.ANNOTATE or (result.op == Op.ADJUST and result.amount == 1))
            )
            status = Status.MATCH if matched else Status.OTHER
        except TimeoutError:
            status = Status.DEADLINE
        except ModelError as error:
            status = _failure(error)
        except (Refused, OSError):
            status = Status.SETUP
        return Report(status, round((time.monotonic() - start) * 1000), images)
    finally:
        await planner.close()
