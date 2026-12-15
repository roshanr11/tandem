"""Explicit, disconnected local model lookup. No scan, credentials or inference."""

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass
from pathlib import Path

import httpx

from .adapters.base import ModelError, ModelIssue, strict_json
from .adapters.local import check_socket

DEFAULT_SOCKET = "~/.local/share/aftertouch/local.sock"
MAX_DATA = 256 * 1024
MAX_NAMES = 16


@dataclass(frozen=True)
class Catalog:
    status: str
    names: tuple[str, ...] = ()
    more: bool = False


def _names(payload: dict, ollama: bool) -> Catalog:
    rows = payload.get("models" if ollama else "data")
    if not isinstance(rows, list) or len(rows) > 2048:
        return Catalog("format")
    names: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or any(
            row.get(key) for key in ("cloud", "remote_host", "remote_model")
        ):
            continue
        value = row.get("name" if ollama else "id")
        # Server-supplied IDs are suggestions, never defaults, rich text or
        # paths. Other formats remain available via manual entry.
        if (
            isinstance(value, str)
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,95}", value)
            and not value.lower().startswith(("sk-", "ghp-", "github_pat_", "bearer"))
            and not any(s in value.lower() for s in ("..", "//", "cloud", ":/"))
            and not value.endswith("/")
        ):
            names.add(value)
    if not names:
        return Catalog("empty")
    return Catalog("ready", tuple(sorted(names)[:MAX_NAMES]), len(names) > MAX_NAMES)


async def _read(client: httpx.AsyncClient, path: str) -> dict:
    # In particular a Set-Cookie from /api/status is not sent to /api/tags.
    client.cookies.clear()
    async with client.stream(
        "GET", path, headers={"Accept": "application/json", "Accept-Encoding": "identity"}
    ) as response:
        if (
            response.status_code != 200
            or response.headers.get("content-encoding", "identity").lower() != "identity"
        ):
            raise ValueError("Unsupported model list")
        data = bytearray()
        async for chunk in response.aiter_bytes(16384):
            if len(data) + len(chunk) > MAX_DATA:
                raise ValueError("List too long")
            data.extend(chunk)
    obj = strict_json(bytes(data))
    if not isinstance(obj, dict) or "error" in obj:
        raise ValueError("Unexpected model list")
    return obj


def _private_socket() -> Path | None:
    path = Path(os.environ.get("AFTERTOUCH_LLAMA_SOCKET", DEFAULT_SOCKET)).expanduser()
    if not path.is_absolute():
        return None
    check_socket(path)
    return path


async def list_models(
    source: str, endpoint: str = "", *, transport: httpx.AsyncBaseTransport | None = None
) -> Catalog:
    """Read only the chosen server's fixed paths. Never load a planner or retry."""
    try:
        if source == "private" and not endpoint:
            path = await asyncio.to_thread(_private_socket)
            if not path:
                return Catalog("blocked")
            transport = transport or httpx.AsyncHTTPTransport(uds=str(path), retries=0)
            base = "http://localhost"
        elif source == "ollama" and not endpoint:
            base = "http://127.0.0.1:11434"
        elif source == "compatible":
            match = re.fullmatch(
                r"(http://127\.0\.0\.1:([1-9][0-9]{0,4}))/v1/chat/completions", endpoint
            )
            if not match or not 1024 <= int(match[2]) <= 65535:
                return Catalog("blocked")
            base = match[1]
        else:
            return Catalog("blocked")
        async with (
            asyncio.timeout(4),
            httpx.AsyncClient(
                base_url=base,
                trust_env=False,
                follow_redirects=False,
                timeout=2,
                transport=transport,
            ) as client,
        ):
            if source == "ollama":
                status = await _read(client, "/api/status")
                cloud = status.get("cloud")
                if not isinstance(cloud, dict) or cloud.get("disabled") is not True:
                    return Catalog("privacy")
                return _names(await _read(client, "/api/tags"), True)
            return _names(await _read(client, "/v1/models"), False)
    except ModelError as exc:
        return Catalog("blocked" if exc.issue == ModelIssue.SETUP else "unavailable")
    except (httpx.TimeoutException, TimeoutError):
        return Catalog("deadline")
    except (OSError, httpx.HTTPError):
        return Catalog("unavailable")
    except (TypeError, ValueError, OverflowError, RecursionError, RuntimeError):
        return Catalog("format")
