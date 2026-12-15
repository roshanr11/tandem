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
_COMMON = frozenset(_TOPICS["submenus"])
BRANCHES = _COMMON.union(*(topic.get("submenus", ()) for topic in _TOPICS["topics"]))
_FILLERS = frozenset(_TOPICS["fillers"])
_SAME = _TOPICS["equivalents"]
_SUBJECTS = frozenset({"layer", "image", "only", "whole", "current"})
_TITLES = {title.lower(): topic for topic in _TOPICS["topics"] for title in topic["titles"]}


def _terms(text: str) -> frozenset[str]:
    # A hyphen in "counter-clockwise" must never expose "clockwise".
    words = re.findall("[a-z0-9]+", text.lower())
    if words[:2] == ["what", "if"]:
        words = words[2:]
    terms = []
    for word in words:
        if word == "clockwise" and terms and terms[-1] == "counter":
            terms[-1] = "counterclockwise"
        else:
            terms.append(_SAME.get(word, word))
    return frozenset(terms) - _FILLERS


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


def _key(parts: tuple[str, ...]) -> str:
    title = _label(parts[-1]).lower()
    # "All" alone says nothing outside a verified Select menu.
    return "select all" if title == "all" and parts[:-1] == ("Select",) else title


def command_path(parts: tuple[str, ...]) -> CommandPath | None:
    if len(parts) not in (2, 3) or parts[0] not in HEADINGS:
        return None
    if len(parts) == 3 and parts[1] not in BRANCHES:
        return None
    sanitized = _label(parts[-1])
    if not sanitized.isascii() and "°" not in sanitized:
        return None
    topic = _TITLES.get(_key(parts))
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

        self.topics = [
            topic
            for topic in _TOPICS["topics"]
            if not self.query <= _SUBJECTS
            and any(self.query <= _terms(phrase) for phrase in topic["titles"] + topic["terms"])
        ]
        # Restrict traversal before contacting the application. A long
        # unrelated menu must not consume the inspection budget.
        self.submenus = frozenset().union(*(t.get("submenus", _COMMON) for t in self.topics))

    def supported(self) -> bool:
        return bool(self.topics)

    def matches(self, paths: tuple[CommandPath, ...]) -> tuple[CommandPath, ...]:
        if self.query <= _SUBJECTS:
            return ()
        scores = {}
        for path in paths:
            title = _key(path.parts)
            # Identical command names appear under Image and Layer. Never
            # substitute the other path when the requested scope is absent.
            heading = path.parts[0]
            if "layer" in self.query and heading != "Layer" and "layer" not in _terms(title):
                continue
            if "image" in self.query and heading == "Layer":
                continue
            if "canvas" in self.query and heading != "Select":
                continue
            if {"whole", "image"} <= self.query and heading != "Image":
                continue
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
        hits = tuple(p for p in sorted(scores, key=scores.get) if scores[p][0] == best)
        return hits if len(hits) <= 4 else ()


def describe(paths: tuple[CommandPath, ...]) -> str:
    if not paths:
        return "I couldn't verify that path. Try a specific command or direction. Some apps hide closed menus."
    return "\n".join(f"{hit.title} · {hit.hint}" for hit in paths)
