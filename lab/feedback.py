"""Automatic announcements are a separate output channel from the visual strip.

An echoed suggestion could become the next instruction. Names, captions, error
details and actual reply text remain available through ordinary navigation.
"""

from __future__ import annotations

from aftertouch.types import Mark, Rect

LOCATIONS = (
    "top left",
    "top center",
    "upper right",
    "middle left",
    "center",
    "middle right",
    "lower left",
    "bottom middle",
    "lower right",
)
RECEIPTS = {
    "verified": "Result verified.",
    "stopped": "Movement ended.",
    "cleared": "Marker dismissed.",
    "held": "Request held. Check the status.",
    "question": "Clarification needed.",
    "uncertain": "Verification incomplete.",
    "observed": "Observation available.",
    "pace": "Pace changed.",
}
TRANSITIONS = {
    "paused": "Session paused.",
    "review": "Review required.",
    "teaching": "You have control.",
    "disconnected": "Session closed.",
}


def receipt(
    status: str, *, mark: Mark | None = None, window: Rect | None = None, listening: bool = False
) -> str | None:
    if status == "shown":
        if (
            not mark
            or mark.provisional
            or window != mark.surface.bounds
            or not window.encloses(mark.rect)
        ):
            return None
        x, y = mark.rect.center
        col = 3 * (x - window.x) // window.w
        row = 3 * (y - window.y) // window.h
        return f"Marker, {LOCATIONS[3 * row + col]}."
    # An unclear acoustic echo must never start an automatic dialogue.
    if listening and status in {"held", "question", "uncertain"}:
        return None
    return RECEIPTS.get(status)
