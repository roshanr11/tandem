"""Picking a model must not become automatic consent to use it."""

import asyncio
import json
import os
import subprocess
import sys
from dataclasses import asdict

import httpx
import pytest

from aftertouch.catalog import MAX_DATA, Catalog, list_models


async def test_ollama_only_gets_status_and_names_without_user_data(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "private-example")
    monkeypatch.setenv("OLLAMA_HOST", "https://other.invalid")
    monkeypatch.setenv("HTTP_PROXY", "https://other.invalid")
    requests = []

    def handle(req):
        assert req.method == "GET" and not req.content
        assert "authorization" not in req.headers and "cookie" not in req.headers
        assert req.headers["accept-encoding"] == "identity"
        assert "private-example" not in str(req.headers)
        requests.append(str(req.url))
        if req.url.path == "/api/status":
            return httpx.Response(
                200, json={"cloud": {"disabled": True}}, headers={"Set-Cookie": "old=example"}
            )
        return httpx.Response(
            200,
            json={
                "models": [
                    {"name": "z-llm:small", "size": 5},
                    {"name": "user/vision:Q4_K_M"},
                    {"name": "z-llm:small"},
                    {"name": "remote", "remote_host": "elsewhere.invalid"},
                    {"name": "indirect", "remote_model": "other"},
                    {"name": "remote-id", "cloud": True},
                    {"name": "other:Cloud"},
                    {"name": "sk-example"},
                    {"name": "ghp-example"},
                    {"name": "bad\u202ename"},
                    {"name": "/private/weights"},
                    {"name": "folder/../bad"},
                    {"name": "folder//bad"},
                    {"name": "https://other.invalid"},
                    {"name": "b" * 97},
                    {"name": "A\nB"},
                    {"name": "Do this."},
                    {"name": "--help"},
                    None,
                    {},
                ]
            },
        )

    result = await list_models("ollama", transport=httpx.MockTransport(handle))
    assert result == Catalog("ready", ("user/vision:Q4_K_M", "z-llm:small"))
    assert requests == ["http://127.0.0.1:11434/api/status", "http://127.0.0.1:11434/api/tags"]


@pytest.mark.parametrize("cloud", [None, 1, "off", {}, {"disabled": 1}, {"disabled": False}])
async def test_ollama_requires_a_positive_cloud_off_signal(cloud):
    def handle(req):
        assert req.url.path == "/api/status"
        return httpx.Response(200, json={"cloud": cloud})

    assert await list_models("ollama", transport=httpx.MockTransport(handle)) == Catalog("privacy")


@pytest.mark.parametrize(
    "source,endpoint",
    [
        ("unknown", ""),
        ("ollama", "http://127.0.0.1:11434"),
        ("private", "http://127.0.0.1:1234/v1/chat/completions"),
        *(
            ("compatible", s)
            for s in [
                "https://127.0.0.1:1234/v1/chat/completions",
                "http://127.0.0.1:1234/v1/chat/completions?secret",
                "http://127.0.0.1:1234/v1/chat/completions#text",
                "http://127.0.0.1:1234/v1/chat/completions\n",
                "http://localhost:1234/v1/chat/completions",
                "http://127.0.0.1:80/v1/chat/completions",
                "http://127.0.0.1:65536/v1/chat/completions",
                "http://127.0.0.1:01234/v1/chat/completions",
                "http://127.0.0.1:1234/custom/v1/chat/completions",
                "https://provider.invalid/v1/chat/completions",
                "",
            ]
        ),
    ],
)
async def test_no_unexpected_requests_even_if_config_changes(source, endpoint):
    def reject(req):
        pytest.fail("No HTTP request expected")

    result = await list_models(source, endpoint, transport=httpx.MockTransport(reject))
    assert result == Catalog("blocked")


@pytest.mark.parametrize(
    "fault",
    [
        "redirect",
        "unauthorized",
        "timeout",
        "compressed",
        "large",
        "duplicate",
        "secret",
        "offline",
        "missing",
        "empty",
        "ready",
    ],
)
async def test_chat_list_is_a_single_bounded_read_with_closed_statuses(fault):
    seen = []

    def reply(req):
        seen.append((req.method, str(req.url)))
        assert req.content == b""
        assert "authorization" not in req.headers
        if fault == "redirect":
            return httpx.Response(302, headers={"Location": "https://other.invalid"})
        if fault == "unauthorized":
            return httpx.Response(401, json={"error": "example-secret"})
        if fault == "timeout":
            raise httpx.ReadTimeout("example-secret")
        if fault == "compressed":
            return httpx.Response(200, headers={"Content-Encoding": "other"}, json={"data": []})
        if fault == "large":
            return httpx.Response(200, json={"data": [], "other": " " * MAX_DATA})
        if fault == "duplicate":
            return httpx.Response(200, content=b'{"data":[{"id":"x","id":"y"}]}')
        if fault == "secret":
            return httpx.Response(200, json={"data": [{"id": "x"}], "error": "example-secret"})
        if fault == "offline":
            raise httpx.ConnectError("example-secret")
        if fault == "missing":
            return httpx.Response(200, json={"message": "example-secret"})
        if fault == "empty":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(
            200, json={"data": [{"id": f"test-{i:02}"} for i in range(28, -1, -1)]}
        )

    result = await list_models(
        "compatible",
        "http://127.0.0.1:1234/v1/chat/completions",
        transport=httpx.MockTransport(reply),
    )
    assert seen == [("GET", "http://127.0.0.1:1234/v1/models")]
    assert "example-secret" not in json.dumps(asdict(result))
    assert result.status == {
        "empty": "empty",
        "ready": "ready",
        "timeout": "deadline",
        "offline": "unavailable",
    }.get(fault, "format")
    if fault == "ready":
        assert result.names == tuple(f"test-{i:02}" for i in range(16)) and result.more


async def test_real_cli_uses_only_a_private_socket_and_prints_bounded_json(monkeypatch, tmp_path):
    # Keep the path within macOS sockaddr_un bounds too.
    import tempfile

    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        addr = os.path.join(folder, "model.sock")
        requests = []

        async def reply(reader, writer):
            requests.append(await reader.readuntil(b"\r\n\r\n"))
            data = b'{"data":[{"id":"tiny:model","description":"example-secret"}]}'
            writer.write(
                b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: "
                + str(len(data)).encode()
                + b"\r\n\r\n"
                + data
            )
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        monkeypatch.setenv("AFTERTOUCH_LLAMA_SOCKET", addr)
        async with await asyncio.start_unix_server(reply, addr):
            child = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-m",
                "aftertouch",
                "list-models",
                "private",
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            out, err = await asyncio.wait_for(child.communicate(), 10)
            assert child.returncode == 0 and not err
            assert json.loads(out) == dict(status="ready", names=["tiny:model"], more=False)
            assert len(requests) == 1 and requests[0].startswith(b"GET /v1/models HTTP/1.1")
            assert b"authorization" not in requests[0].lower()
            os.chmod(folder, 0o755)
            assert await list_models("private") == Catalog("blocked")
            os.chmod(folder, 0o700)
            monkeypatch.setenv("AFTERTOUCH_LLAMA_SOCKET", "relative.sock")
            assert await list_models("private") == Catalog("blocked")
            assert len(requests) == 1
