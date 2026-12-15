"""Private command lookup. Only vetted English titles can become results.

The catalogue contains vocabulary, never paths. Each path component needs
a matching label in the selected app. Never send a menu to a planner.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from importlib.resources import files

from .types import Refused

_TOPICS = json.loads(files("aftertouch").joinpath("menu_topics.json").read_text("utf-8"))
HEADINGS = frozenset(_TOPICS["headings"])
BRANCHES = frozenset(_TOPICS["submenus"])
_FILLERS = frozenset(_TOPICS["fillers"])
_TITLES = {title.lower(): topic for topic in _TOPICS["topics"] for title in topic["titles"]}


def _terms(text: str) -> frozenset[str]:
    return frozenset(re.findall("[a-z0-9]+", text.lower())) - _FILLERS


def _label(text: str) -> str:
    if not isinstance(text, str) or not 1 <= len(text) <= 80 or not text.isprintable():
        return ""
    short = text.strip(" ")
    return short.removesuffix("…").removesuffix("...").strip(" ")


@dataclass(frozen=True)
class CommandPath:
    parts: tuple[str, ...]
    hint: str

    @property
    def title(self):
        return " → ".join(self.parts)


def command_path(parts: tuple[str, ...]) -> CommandPath | None:
    if len(parts) not in (2, 3) or parts[0] not in HEADINGS:
        return None
    if len(parts) == 3 and parts[1] not in BRANCHES:
        return None
    sanitized = _label(parts[-1])
    if not sanitized.isascii() and "°" not in sanitized:
        return None
    topic = _TITLES.get(sanitized.lower())
    if not topic:
        return None
    return CommandPath((*parts[:-1], parts[-1].strip(" ")), topic["hint"])


class MenuQuery:
    def __init__(self, text: str):
        if not 1 <= len(text) <= 160 or not text.isprintable():
            raise Refused("Use a short command name or a few words.")
        self.query = _terms(text)
        if not self.query:
            raise Refused("Try a few words in English, like “word wrap” or “check spelling”.")
        self.text = _label(text).lower()

    def supported(self) -> bool:
        return any(
            self.query <= _terms(phrase)
            for topic in _TOPICS["topics"]
            for phrase in topic["titles"] + topic["terms"]
        )

    def matches(self, paths: tuple[CommandPath, ...]) -> tuple[CommandPath, ...]:
        scores = {}
        for path in paths:
            title = _label(path.parts[-1]).lower()
            topic = _TITLES[title]
            # Require every significant word. Do not combine fragments
            # across aliases or use fuzzy spelling for a different command.
            rank = min(
                (
                    len(terms - self.query)
                    for term in topic["terms"] + topic["titles"]
                    if self.query <= (terms := _terms(term))
                ),
                default=None,
            )
            if rank is not None:
                scores[path] = (-1 if title == self.text else rank, path.title)
        if not scores:
            return ()
        best = min(scores.values())[0]
        return tuple(p for p in sorted(scores, key=scores.get) if scores[p][0] == best)[:4]


def describe(paths: tuple[CommandPath, ...]) -> str:
    if not paths:
        return "I couldn't verify that path. Try a shorter name. Some apps hide closed menus."
    return "\n".join(f"{hit.title} · {hit.hint}" for hit in paths)
