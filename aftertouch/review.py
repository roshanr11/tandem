"""Optional local second opinion. A positive match still needs human consent."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

from .policy import Consequence


def _legible(value: str) -> bool:
    # Refuse hidden display overrides and control bytes. This deliberately
    # narrower reviewer is not suitable for every script or for binary data.
    return all(
        c in "\n\t"
        or (
            unicodedata.category(c) not in {"Cs", "Cc"}
            and unicodedata.bidirectional(c)
            not in {"RLE", "RLO", "LRE", "LRO", "PDF", "LRI", "RLI", "FSI", "PDI"}
        )
        for c in value
    )


@dataclass(frozen=True, slots=True)
class DestinationReview:
    """Local, preselected operation/destination pairs, independent of the planner.

    Supply exact strings from a separate trusted source. Never create this
    list from the current screen or the candidate proposal. Nothing here can
    authorize input or return a confirmation token.
    """

    allowed: frozenset[tuple[str, str]] = field(repr=False)
    max_characters: int = 4096

    def __post_init__(self):
        if (
            not isinstance(self.allowed, frozenset)
            or not self.allowed
            or not 1 <= self.max_characters <= 8192
            or any(
                not isinstance(key, tuple)
                or len(key) != 2
                or any(
                    not isinstance(part, str)
                    or not part.strip()
                    or not _legible(part)
                    or not part.isprintable()
                    for part in key
                )
                for key in self.allowed
            )
        ):
            raise ValueError("Choose a non-empty, legible set of exact destinations")

    async def veto(self, consequence: Consequence) -> bool:
        return (
            (consequence.verb, consequence.destination) not in self.allowed
            or len(consequence.payload) > self.max_characters
            or not consequence.payload.strip()
            or not _legible(consequence.payload)
        )
