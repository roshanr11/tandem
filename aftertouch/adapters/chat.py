"""Wire formats for additional proposal backends. These have no OS input API."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass

import httpx

from ..types import Refused
from .base import ModelError, ModelIssue
from .format import SCHEMA, View

PROTOCOLS = frozenset({"chat", "openrouter", "anthropic"})
ROUTER = "https://openrouter.ai/api/v1/chat/completions"
MESSAGES = "https://api.anthropic.com/v1/messages"


def check_completion(part: dict) -> None:
    """A parseable proposal cannot outweigh a failed or refused response."""
    if (
        not isinstance(part, dict)
        or part.get("error") is not None
        or part.get("refusal") not in (None, "")
        or part.get("incomplete_details") is not None
        or part.get("status") not in (None, "completed", "success", "ok")
        or part.get("type") in ("error", "refusal")
    ):
        raise ModelError("The provider did not return a complete proposal")


def assistant_text(message: dict) -> str:
    check_completion(message)
    body = message.get("content")
    if (
        message.get("role", "assistant") != "assistant"
        or message.get("tool_calls") not in (None, [])
        or message.get("function_call") is not None
        or not isinstance(body, str)
        or len(body) > 16384
    ):
        raise ModelError("Expected only a JSON proposal")
    return body


def choice_text(obj: dict) -> str:
    choices = obj.get("choices")
    if not isinstance(choices, list) or len(choices) != 1:
        raise ModelError("Expected one complete choice")
    choice = choices[0]
    check_completion(choice)
    if choice.get("finish_reason") != "stop":
        raise ModelError("Expected one complete choice")
    return assistant_text(choice.get("message"))


def _destination(endpoint: str) -> str:
    """One operator-supplied URL, also shown verbatim for consent.

    A local HTTP relay can forward elsewhere. It still needs the same explicit
    consent as a hosted provider. Only a private Unix socket is local here.
    """
    if (
        not isinstance(endpoint, str)
        or len(endpoint) > 512
        or not re.fullmatch(
            r"https?://[a-z0-9.-]+(?::[0-9]{1,5})?(?:/[a-zA-Z0-9._~-]+)*/chat/completions",
            endpoint,
        )
    ):
        raise Refused("Enter the full Chat Completions URL without credentials or query parameters")
    try:
        url = httpx.URL(endpoint)
    except httpx.InvalidURL:
        raise Refused("Invalid server URL") from None
    if (
        str(url) != endpoint
        or not url.host
        or (url.port is not None and not 1 <= url.port <= 65535)
        or (url.scheme == "http" and (url.host != "127.0.0.1" or not url.port))
    ):
        raise Refused("Use HTTPS or a 127.0.0.1 port for the server")
    return endpoint


@dataclass(frozen=True)
class ChatProtocol:
    vendor: str
    destination: str
    key: str
    output: str

    @classmethod
    def select(
        cls, vendor: str, endpoint: str, output: str, auth: bool, socket: str
    ) -> ChatProtocol:
        if vendor not in PROTOCOLS or output not in ("schema", "json", "prompt"):
            raise ValueError("Choose schema, json or prompt for a compatible model")
        if type(auth) is not bool:
            raise ValueError("Set auth to true or false")
        if vendor != "chat" and (auth or endpoint or socket):
            raise Refused("This provider has a fixed address and key name")
        if vendor == "anthropic":
            if output != "schema":
                raise ValueError("Anthropic uses one structured tool call")
            return cls(vendor, MESSAGES, "ANTHROPIC_API_KEY", output)
        if vendor == "openrouter":
            return cls(vendor, ROUTER, "OPENROUTER_API_KEY", output)
        if socket:
            if endpoint or auth:
                raise Refused("Use a socket or a server URL, never both")
            return cls(vendor, socket, "", output)
        target = _destination(endpoint)
        if auth and not target.startswith("https://"):
            raise Refused("A custom bearer key requires HTTPS")
        return cls(vendor, target, "TANDEM_CHAT_API_KEY" if auth else "", output)

    def headers(self, mock: bool) -> dict[str, str]:
        if not self.key:
            return {}
        key = "stub" if mock else os.environ.get(self.key)
        if not key or not re.fullmatch(r"[!-~]{1,4096}", key):
            raise ModelError(
                "Set the selected provider's key before connecting", issue=ModelIssue.KEY
            )
        if self.vendor == "anthropic":
            return {"x-api-key": key, "anthropic-version": "2023-06-01"}
        return {"Authorization": "Bearer " + key}

    def request(self, model: str, view: View, prompt: str, schema: dict = SCHEMA):
        if self.vendor == "anthropic":
            content = []
            if view.image:
                content.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/jpeg",
                            "data": view.image,
                        },
                    }
                )
            content.append({"type": "text", "text": view.prompt})
            return {
                "model": model,
                "max_tokens": 600,
                "system": prompt,
                "messages": [{"role": "user", "content": content}],
                "tools": [
                    {
                        "name": "propose",
                        "description": "One proposal for local review.",
                        "input_schema": schema,
                    }
                ],
                "tool_choice": {
                    "type": "tool",
                    "name": "propose",
                    "disable_parallel_tool_use": True,
                },
            }

        # Text-only endpoints often reject multimodal content arrays.
        user = view.prompt
        if view.image:
            user = [
                {"type": "image_url", "image_url": {"url": view.url}},
                {"type": "text", "text": view.prompt},
            ]
        fmt = {}
        if self.output == "schema":
            fmt["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "proposal", "schema": schema},
            }
        else:
            # Some servers only accept JSON mode or plain text. Generation
            # constraints may vary. Validation at the receiving end never does.
            prompt += "\nReturn exactly one JSON value with no Markdown. Schema " + json.dumps(
                schema, separators=(",", ":")
            )
            if self.output == "json":
                fmt["response_format"] = {"type": "json_object"}
        return {
            "model": model,
            "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": user}],
            "stream": False,
            "max_tokens": 600,
            **fmt,
        }

    def parse(self, obj: dict):
        usage = obj.get("usage") or {}
        if self.vendor == "anthropic":
            items = obj["content"]
            if (
                obj.get("type") != "message"
                or obj.get("role") != "assistant"
                or obj.get("stop_reason") != "tool_use"
                or not isinstance(items, list)
                or len(items) != 1
                or items[0].get("type") != "tool_use"
                or items[0].get("name") != "propose"
                or not isinstance(items[0].get("input"), dict)
            ):
                raise ModelError("Expected one complete proposal tool call")
            check_completion(items[0])
            body = json.dumps(items[0]["input"], allow_nan=False)
            return body, usage.get("input_tokens"), usage.get("output_tokens")
        body = choice_text(obj)
        return body, usage.get("prompt_tokens"), usage.get("completion_tokens")
