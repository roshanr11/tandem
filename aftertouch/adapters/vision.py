"""Local vision protocols and hosted Responses function calls. No ambient proxy settings."""

from __future__ import annotations

import asyncio
import json
import os
import re
import stat
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import httpx

from ..types import Frame, Proposal, Refused
from . import dials, wayfinding
from .base import Capabilities, ModelError, ModelIssue, Request, decode, strict_json
from .chat import PROTOCOLS, ChatProtocol
from .format import (
    DIRECTIONS,
    GUIDE_DIRECTIONS,
    GUIDE_OPS,
    LOCAL_DIRECTIONS,
    SCHEMA,
    STRICT,
    View,
    guide_schema,
    pack,
)
from .selection import Menu, classification

MAX_RESPONSE = 1024 * 1024


@dataclass(frozen=True)
class Inference:
    frame: int
    elapsed_ms: float
    request_bytes: int
    response_bytes: int
    input_tokens: int | None
    output_tokens: int | None
    server_ms: float | None


def _int(value):
    return value if type(value) is int and 0 <= value < 10**15 else None


class ResponseStatus(ModelError):
    """Only a numeric status for local diagnostics. Never preserve a response body."""

    def __init__(self, status: int):
        issue = {
            401: ModelIssue.KEY,
            403: ModelIssue.KEY,
            404: ModelIssue.MISSING,
            429: ModelIssue.RATE,
        }.get(status, ModelIssue.REFUSED)
        super().__init__("HTTP request refused", issue=issue)
        self.status = status


class Vision:
    def __init__(
        self,
        mode: str,
        model: str,
        *,
        socket: str = "",
        port: int = 11434,
        side: int = 896,
        transport=None,
        timeout: float = 60,
        threads: int | None = None,
        labels_only: bool = False,
        sliders_only: bool = False,
        endpoint: str = "",
        output: str = "schema",
        auth: bool = False,
    ):
        if mode not in ("llama", "ollama", "responses") and mode not in PROTOCOLS:
            raise ValueError("Unknown provider protocol")
        if mode not in PROTOCOLS and (endpoint or auth or output != "schema"):
            raise ValueError("Custom server options require a compatible profile")
        pattern = r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}"
        if mode in PROTOCOLS or mode in ("llama", "ollama"):
            # Local model registries commonly use owner/model:tag. This ID
            # travels only as JSON and is never resolved as a path or URL.
            pattern = r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,179}"
        if not re.fullmatch(pattern, model) or ".." in model or "//" in model:
            raise ValueError("Provide a simple model name")
        local = mode in ("llama", "ollama") or (mode == "chat" and bool(socket))
        if local and "cloud" in model.lower():
            raise Refused("Cloud models require a hosted profile")
        if not 256 <= side <= 1600 or not 1 <= timeout <= 120 or not 1 <= port <= 65535:
            raise ValueError("Invalid vision settings")
        if threads is not None and not 1 <= threads <= 256:
            raise ValueError("Invalid thread count")
        if type(labels_only) is not bool:
            raise ValueError("labels_only must be boolean")
        if type(sliders_only) is not bool or (sliders_only and not local):
            raise ValueError("Slider selection is available only in local profiles")
        self.labels_only = labels_only
        self.sliders_only = sliders_only
        self.threads = threads
        self.mode, self.model, self.side = mode, model, side
        self.socket = Path(os.path.abspath(os.path.expanduser(socket))) if socket else None
        self.mock = transport is not None
        self.history: deque[Inference] = deque(maxlen=512)
        self.ready = False
        self.closed = False
        self.lock = asyncio.Lock()
        self.protocol = None
        if mode in PROTOCOLS:
            self.protocol = ChatProtocol.select(
                mode, endpoint, output, auth, str(self.socket) if self.socket else ""
            )
            destination = self.protocol.destination
            if self.socket:
                url = "http://localhost"
                transport = transport or httpx.AsyncHTTPTransport(uds=destination, retries=0)
            else:
                url = httpx.URL(destination).copy_with(path="/")
            tools = "Messages · tool" if mode == "anthropic" else "chat completions · " + output
        elif mode == "llama":
            if not socket:
                raise Refused("Configure a private llama.cpp Unix socket")
            destination = str(self.socket)
            transport = transport or httpx.AsyncHTTPTransport(uds=destination, retries=0)
            url = "http://localhost"
            tools = "chat completions · json_schema"
        elif mode == "ollama":
            url = destination = f"http://127.0.0.1:{port}"
            tools = "api/chat · format"
        else:
            url = "https://api.openai.com"
            destination = url + "/v1/responses"
            tools = "Responses · strict function"
        self.capabilities = Capabilities(
            mode + ("-labels" if labels_only else "") + ("-sliders" if sliders_only else ""),
            ("text", "controls") if labels_only else ("text", "image/jpeg", "controls"),
            tools + (" · slider selection" if sliders_only else ""),
            "names only" if labels_only or sliders_only else "local pixels, scaled back to source",
            "close request, drop late output",
            "HTTP over Unix socket"
            if mode == "llama" or (mode == "chat" and self.socket)
            else ("HTTP loopback" if str(url).startswith("http://") else "HTTPS"),
            4096,
            0,
            local,
            destination,
        )
        self.client = httpx.AsyncClient(
            base_url=url,
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout, connect=5),
            limits=httpx.Limits(max_connections=2, max_keepalive_connections=1),
        )

    def _check_socket(self):
        if self.mock or not self.socket or self.mode not in ("llama", "chat"):
            return
        p = self.socket
        try:
            meta = p.lstat()
            parent = p.parent.stat()
        except OSError as exc:
            raise ModelError(
                "Start the local model server first", issue=ModelIssue.UNREACHABLE
            ) from exc
        if (
            not stat.S_ISSOCK(meta.st_mode)
            or meta.st_uid != os.getuid()
            or parent.st_uid != os.getuid()
            or parent.st_mode & 0o077
        ):
            raise ModelError("Use a private directory for the local socket", issue=ModelIssue.SETUP)

    async def _json(self, path: str, body=None):
        if self.closed:
            raise ModelError("Adapter closed")
        self._check_socket()
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.protocol:
            headers.update(self.protocol.headers(self.mock))
        if self.mode == "responses":
            key = os.environ.get("OPENAI_API_KEY") if not self.mock else "stub"
            if not key:
                raise ModelError("No hosted API authorization", issue=ModelIssue.KEY)
            headers["Authorization"] = "Bearer " + key
        raw = (
            json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
            if body
            else b""
        )
        data = bytearray()
        async with self.client.stream(
            "POST" if body else "GET", path, headers=headers, content=raw
        ) as result:
            if result.status_code != 200:
                raise ResponseStatus(result.status_code)
            async for chunk in result.aiter_bytes(16384):
                if len(data) + len(chunk) > MAX_RESPONSE:
                    raise ModelError("Response exceeds limit")
                data.extend(chunk)
        obj = strict_json(bytes(data))
        if not isinstance(obj, dict) or obj.get("error"):
            raise ModelError("Unexpected response")
        return obj, len(raw), len(data)

    async def _preflight(self):
        if self.mode == "ollama":
            # Re-check dynamic aliases and server policy before every disclosure.
            status, _, _ = await self._json("/api/status")
            if status.get("cloud", {}).get("disabled") is not True:
                raise ModelError("Start Ollama with OLLAMA_NO_CLOUD=1", issue=ModelIssue.SETUP)
            info, _, _ = await self._json("/api/show", {"model": self.model})
            if any(info.get(k) for k in ("remote_model", "remote_host", "cloud")):
                raise ModelError("Remote model alias", issue=ModelIssue.SETUP)
            caps = info.get("capabilities", [])
            if type(caps) is not list or (not self.labels_only and "vision" not in caps):
                raise ModelError("This model cannot see images", issue=ModelIssue.SETUP)
        if self.mode == "llama" and not self.ready:
            models, _, _ = await self._json("/v1/models")
            vision = any(
                item.get("id") == self.model
                and "image" in item.get("architecture", {}).get("input_modalities", [])
                for item in models.get("data", [])
            ) or any(
                item.get("name") == self.model and "multimodal" in item.get("capabilities", [])
                for item in models.get("models", [])
            )
            if self.labels_only:
                vision = any(item.get("id") == self.model for item in models.get("data", []))
            if not vision:
                raise ModelError("Missing model or vision projector", issue=ModelIssue.SETUP)
        self.ready = True

    @property
    def _wrap_choice(self) -> bool:
        # JSON-object servers cannot return a bare quoted string. Preserve
        # the exact same finite answer set inside a one-field envelope.
        return self.protocol is not None and self.protocol.output in {"json", "prompt"}

    def _schema(self, guided: bool) -> dict:
        strict = self.mode == "responses"
        if guided:
            return guide_schema(images=not self.labels_only, strict=strict)
        return STRICT if strict else SCHEMA

    def _request(self, view: View, menu: Menu | None = None):
        directions = DIRECTIONS if self.mode == "responses" else LOCAL_DIRECTIONS
        if view.guided:
            directions = GUIDE_DIRECTIONS
            if not self.labels_only:
                directions += " For a clearly visible unlabeled control you can annotate a point in image pixels from top left."
        prompt = (
            directions
            if not self.labels_only
            else directions.replace("pictured window", "listed controls").replace(
                "Coordinates are image pixels from top left.",
                "Use names only. No coordinates or drags.",
            )
        )
        schema = menu.schema if menu else self._schema(view.guided)
        system = {"role": "system", "content": menu.instruction if menu else prompt}
        if self.protocol:
            path = "/v1/chat/completions" if self.socket else self.protocol.destination
            if menu and self._wrap_choice:
                schema = menu.object_schema
                system["content"] += (
                    '\nWrap the chosen string as {"choice":"..."} using exactly one listed option.'
                    " Return this JSON object only."
                )
            body = self.protocol.request(self.model, view, system["content"], schema)
            if self.socket:
                body.update(temperature=0, seed=1)
            return path, body
        if self.mode == "ollama":
            return "/api/chat", {
                "model": self.model,
                "messages": [
                    system,
                    {
                        "role": "user",
                        "content": view.prompt,
                        **({} if self.labels_only else {"images": [view.image]}),
                    },
                ],
                "options": {
                    "temperature": 0,
                    "seed": 1,
                    "num_predict": 220,
                    "num_ctx": 4096,
                    **({"num_thread": self.threads} if self.threads else {}),
                },
                "format": schema,
                "stream": False,
                "think": False,
                "keep_alive": "3m",
            }
        if self.mode == "llama":
            return "/v1/chat/completions", {
                "model": self.model,
                "messages": [
                    system,
                    {
                        "role": "user",
                        "content": [
                            *(
                                []
                                if self.labels_only
                                else [{"type": "image_url", "image_url": {"url": view.url}}]
                            ),
                            {"type": "text", "text": view.prompt},
                        ],
                    },
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "operation", "schema": schema, "strict": True},
                },
                "temperature": 0,
                "seed": 1,
                "max_tokens": 220,
                "stream": False,
            }
        return "/v1/responses", {
            "model": self.model,
            "store": False,
            "max_output_tokens": 900,
            "instructions": prompt + " Call propose once. Use null for inapplicable fields.",
            "input": [
                {
                    "role": "user",
                    "content": [
                        *(
                            []
                            if self.labels_only
                            else [{"type": "input_image", "image_url": view.url, "detail": "auto"}]
                        ),
                        {"type": "input_text", "text": view.prompt},
                    ],
                }
            ],
            "tools": [
                {
                    "type": "function",
                    "name": "propose",
                    "description": "Propose one desktop action for local policy.",
                    "parameters": schema,
                    "strict": True,
                }
            ],
            "tool_choice": {"type": "function", "name": "propose"},
            "parallel_tool_calls": False,
        }

    def _parse(self, obj, menu: Menu | None = None, *, guided: bool = False):
        schema = self._schema(guided)
        usage = obj.get("usage", {})
        if self.protocol:
            body, inp, out = self.protocol.parse(obj)
            wall = None
        elif self.mode == "llama":
            choices = obj["choices"]
            if len(choices) != 1 or choices[0]["finish_reason"] != "stop":
                raise ModelError("Incomplete or multiple results")
            message = choices[0]["message"]
            if message.get("tool_calls") or message.get("refusal"):
                raise ModelError("Unexpected secondary channel")
            body = message["content"]
            inp, out = usage.get("prompt_tokens"), usage.get("completion_tokens")
            perf = obj.get("timings", {})
            wall = perf.get("prompt_ms", 0) + perf.get("predicted_ms", 0) if perf else None
        elif self.mode == "ollama":
            if obj["done"] is not True or obj.get("done_reason", "stop") != "stop":
                raise ModelError("No complete response")
            message = obj["message"]
            if message.get("tool_calls"):
                raise ModelError("Unexpected tool calls")
            body = message["content"]
            inp, out = obj.get("prompt_eval_count"), obj.get("eval_count")
            duration = _int(obj.get("total_duration"))
            wall = duration / 1e6 if duration else None
        else:
            items = [x for x in obj["output"] if x.get("type") != "reasoning"]
            if (
                obj["status"] != "completed"
                or len(items) != 1
                or items[0].get("type") != "function_call"
            ):
                raise ModelError("One complete function call is required")
            call = items[0]
            if call["name"] != "propose" or call.get("status", "completed") != "completed":
                raise ModelError("Unknown or unfinished call")
            arguments = strict_json(call["arguments"])
            if not isinstance(arguments, dict) or set(arguments) != set(schema["required"]):
                raise ModelError("Incomplete function arguments")
            body = json.dumps(
                {k: v for k, v in arguments.items() if v is not None}, allow_nan=False
            )
            inp, out = usage.get("input_tokens"), usage.get("output_tokens")
            wall = None
        if not isinstance(body, str):
            raise ModelError("Expected a single JSON proposal")
        if menu:
            return menu.select(body, wrapped=self._wrap_choice), _int(inp), _int(out), wall
        if self.protocol or self.mode in ("llama", "ollama"):
            draft = strict_json(body)
            if (
                not isinstance(draft, dict)
                or not set(schema["required"]) <= draft.keys()
                or draft.keys() - schema["properties"].keys()
            ):
                raise ModelError("Invalid local proposal")
            if draft["op"] == "adjust_continuously":
                draft.update(op="adjust", continuous=True)
            body = json.dumps(draft, allow_nan=False)
        result = decode(body)
        if guided and (result.op.value not in GUIDE_OPS or result.continuous):
            raise ModelError("Expected one guided suggestion")
        return result, _int(inp), _int(out), wall

    async def _exchange(self, seq: int, start: int, view: View, menu: Menu | None):
        path, body = self._request(view, menu)
        obj, n, m = await self._json(path, body)
        result, inp, out, wall = self._parse(obj, menu, guided=view.guided)
        self.history.append(
            Inference(seq, (time.monotonic_ns() - start) / 1e6, n, m, inp, out, wall)
        )
        return result

    async def classify(self, frame: Frame, question: str, labels: tuple[str, ...]) -> str:
        """Specialized local perception. Only the JPEG, question and choices leave Python.

        The answer is an observation. It cannot be executed as a proposal.
        """
        if not self.capabilities.local or self.labels_only or self.sliders_only:
            raise Refused("Select an on-device vision model for image classification")
        try:
            async with self.lock:
                start = time.monotonic_ns()
                menu = await asyncio.to_thread(classification, frame, question, labels, self.side)
                await self._preflight()
                return await self._exchange(frame.seq, start, menu.view, menu)
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OverflowError,
            IndexError,
            RecursionError,
            httpx.HTTPError,
            OSError,
        ) as err:
            raise ModelError("Image classification failed") from err

    async def propose(self, request: Request) -> Proposal:
        return await self._infer(request, guidance=False)

    async def choose_label(self, request: Request) -> Proposal:
        if not self.capabilities.local or not self.labels_only:
            raise Refused("Guidance requires an on-device label selector")
        return await self._infer(request, guidance=True)

    async def _infer(self, request: Request, *, guidance: bool) -> Proposal:
        try:
            async with self.lock:
                start = time.monotonic_ns()
                await self._preflight()
                if self.labels_only and not request.frame.controls:
                    raise Refused("This profile needs identifiable controls")
                menu = None
                if self.sliders_only or guidance:
                    menu = await asyncio.to_thread(
                        dials.menu, request, self.side, self.labels_only, guidance=guidance
                    )
                    view = menu.view
                elif (
                    self.capabilities.local
                    and self.labels_only
                    and (menu := dials.guided_change(request)) is not None
                ):
                    view = menu.view
                elif (
                    self.capabilities.local
                    and self.labels_only
                    and (menu := wayfinding.menu(request)) is not None
                ):
                    if answer := wayfinding.known_answer(request, menu):
                        return answer
                    view = menu.view
                else:
                    view = await asyncio.to_thread(pack, request, self.side, self.labels_only)
                proposal = await self._exchange(request.frame.seq, start, view, menu)
                for key in ("point", "end"):
                    point = getattr(proposal, key)
                    if point is None:
                        continue
                    x, y = point
                    if not (0 <= x < view.width and 0 <= y < view.height):
                        raise ModelError("Outside the observed image")
                    w, h = request.frame.image.size
                    proposal = proposal.model_copy(
                        update={key: (x * w // view.width, y * h // view.height)}
                    )
                return decode(proposal.model_dump_json())
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OverflowError,
            IndexError,
            RecursionError,
        ) as err:
            raise ModelError("Vision request failed") from err
        except (httpx.TimeoutException, TimeoutError) as err:
            raise ModelError("Vision request failed", issue=ModelIssue.DEADLINE) from err
        except (httpx.HTTPError, OSError) as err:
            raise ModelError("Vision request failed", issue=ModelIssue.UNREACHABLE) from err

    async def close(self):
        self.closed = True
        await self.client.aclose()


def build(config):
    socket = config.socket
    if config.adapter == "llama" or (config.adapter == "chat" and socket):
        socket = os.environ.get("AFTERTOUCH_LLAMA_SOCKET", socket)
    return Vision(config.adapter, config.model, socket=socket, **config.options)
