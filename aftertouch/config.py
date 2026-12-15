"""Operator-owned profiles. A packet may select an alias, never load a file or plugin."""

from __future__ import annotations

import importlib.metadata
import json
import os
import tomllib
from pathlib import Path
from typing import Any

from pydantic import Field, TypeAdapter

from .adapters.base import Planner
from .adapters.rules import Rules, Simulator
from .session import Settings
from .types import FrozenModel, Refused


class Provider(FrozenModel):
    adapter: str = Field(default="rules", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    model: str = Field(default="", max_length=180)
    socket: str = Field(default="", max_length=1024)
    options: dict[str, Any] = Field(default_factory=dict)

    def create(self) -> Planner:
        if self.adapter == "rules":
            return Rules()
        if self.adapter == "simulation":
            return Simulator(default=float(self.options.get("delay", 0.08)))
        if self.adapter in ("llama-guide", "ollama-guide"):
            from .adapters.guide import build

            return build(self)
        if self.adapter in ("llama", "ollama", "responses"):
            from .adapters.vision import build

            return build(self)
        if self.adapter == "gemini":
            from .adapters.live import Gemini

            return Gemini(self.model, **self.options)
        if self.adapter.startswith("plugin-"):
            # Plugins are installed, locally trusted code. Never import a name
            # from a model tool call or control packet.
            available = list(
                importlib.metadata.entry_points(
                    group="aftertouch.planners", name=self.adapter.removeprefix("plugin-")
                )
            )
            if len(available) == 1:
                return available[0].load()(self)
        raise Refused("Unknown planner in the local profile")


class Profile(FrozenModel):
    planner: Provider = Provider()
    session: dict[str, Any] = Field(default_factory=dict)
    pointer: dict[str, Any] = Field(default_factory=dict)

    def mouse(self):
        from .types import Route

        if self.settings().route == Route.DEXTER:
            from .adapters.dexter import configured

            return configured(self.pointer)
        return None

    def settings(self) -> Settings:
        if self.session.keys() - Settings.__dataclass_fields__.keys():
            raise ValueError("Unknown session setting")
        return TypeAdapter(Settings).validate_json(json.dumps(self.session), strict=True)


def load(path: Path | None) -> Profile:
    if path is None:
        return Profile()
    with path.open("rb") as f:
        config = tomllib.load(f)
    if socket := config.get("planner", {}).get("socket"):
        config["planner"]["socket"] = os.path.expanduser(socket)
    result = Profile.model_validate(config)
    result.settings()
    return result
