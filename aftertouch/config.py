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
        if self.adapter in ("llama", "ollama", "responses", "chat", "openrouter", "anthropic"):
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

    def configured(
        self,
        *,
        model: str | None = None,
        endpoint: str | None = None,
        output: str | None = None,
        images: bool | None = None,
        use_chat_key: bool = False,
    ) -> Profile:
        """Startup choices supplied by a trusted operator, never through the session protocol."""
        provider = self.planner
        kind = provider.adapter
        options = dict(provider.options)
        if model is not None:
            if kind not in (
                "llama",
                "ollama",
                "chat",
                "openrouter",
                "anthropic",
                "responses",
                "gemini",
            ):
                raise Refused("Select a configurable model profile first")
            if not model or model.lower().startswith(("sk-", "ghp-", "bearer ")):
                raise Refused("Use the public model ID. Keep keys out of startup arguments.")
        if endpoint is not None:
            if kind != "chat" or provider.socket:
                raise Refused("Only the compatible server profile accepts a custom endpoint")
            if options.get("auth") and endpoint != options.get("endpoint"):
                raise Refused("Do not reuse a configured key at a different address")
            options["endpoint"] = endpoint
        if output is not None:
            if kind not in ("chat", "openrouter"):
                raise Refused("Output format is fixed for this profile")
            options["output"] = output
        if images is not None:
            if kind not in ("chat", "openrouter", "anthropic", "llama", "ollama", "responses"):
                raise Refused("This planner has fixed observation settings")
            options["labels_only"] = not images
        if use_chat_key:
            if kind != "chat" or not endpoint or not endpoint.startswith("https://"):
                raise Refused("Specify an exact HTTPS address to use a compatible server key")
            options["auth"] = True
        return Profile.model_validate(
            {
                **self.model_dump(),
                "planner": {
                    **provider.model_dump(),
                    "options": options,
                    "model": model if model is not None else provider.model,
                },
            }
        )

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
