"""Provider contracts share the same consent, stop and validation boundary."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from aftertouch.adapters.base import ModelError, Request
from aftertouch.adapters.chat import MESSAGES, ROUTER, ChatProtocol
from aftertouch.adapters.vision import Vision
from aftertouch.config import load
from aftertouch.session import Session, Settings
from aftertouch.types import Op, Refused

from .rig import Rig

ENDPOINT = "https://inference.example.invalid/v1/chat/completions"
LOOPBACK = "http://127.0.0.1:1234/v1/chat/completions"
SHOW = {"op": "annotate", "target": "Saturation", "amount": 0}


def reply(proposal=SHOW):
    return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(proposal)}}]}


def tool():
    return {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "tool_use", "name": "propose", "input": SHOW}],
        "stop_reason": "tool_use",
    }


@pytest.mark.parametrize("name", ["openrouter", "anthropic", "compatible", "chat-private"])
async def test_shipped_profiles_are_labels_only_and_report_the_boundary(name):
    profile = load(Path(f"configs/{name}.toml"))
    p = profile.planner.create()
    assert p.labels_only and not profile.settings().early
    assert p.capabilities.local == profile.settings().local_only == (name == "chat-private")
    assert p.capabilities.modalities == ("text", "controls")
    await p.close()


@pytest.mark.parametrize(
    "vendor,options,target",
    [
        ("openrouter", {}, ROUTER),
        ("anthropic", {}, MESSAGES),
        ("chat", {"endpoint": ENDPOINT, "auth": True}, ENDPOINT),
        ("chat", {"endpoint": LOOPBACK, "output": "json"}, LOOPBACK),
        ("chat", {"endpoint": ENDPOINT, "output": "prompt"}, ENDPOINT),
    ],
)
@pytest.mark.parametrize("labels", [True, False])
async def test_disclosure_starts_only_with_exact_consent(vendor, options, target, labels):
    rig = Rig()
    rig.replace(rig.items[-1], content="NOT_FOR_PROVIDER", ref="INTERNAL_ID")
    seen = []

    def inspect(request):
        seen.append(request)
        assert str(request.url) == target
        assert all(
            x not in str(request.content) for x in ("NOT_FOR_PROVIDER", "INTERNAL_ID", "Test image")
        )
        packet = json.loads(request.content)
        assert packet["model"] == "vendor/model:version"
        if vendor == "anthropic":
            assert request.headers["x-api-key"] == "stub"
            assert "authorization" not in request.headers
            assert packet["tool_choice"]["disable_parallel_tool_use"]
            assert (packet["messages"][0]["content"][0]["type"] == "text") == labels
        else:
            assert "x-api-key" not in request.headers
            assert ("authorization" in request.headers) == (
                vendor == "openrouter" or options.get("auth", False)
            )
            content = packet["messages"][1]["content"]
            assert isinstance(content, str) == labels
            if not labels:
                assert content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
            expected = {"json": "json_object", "schema": "json_schema", "prompt": None}
            assert (
                packet.get("response_format", {}).get("type")
                == expected[options.get("output", "schema")]
            )
        return httpx.Response(200, json=tool() if vendor == "anthropic" else reply())

    p = Vision(
        vendor,
        "vendor/model:version",
        **options,
        labels_only=labels,
        transport=httpx.MockTransport(inspect),
    )
    assert not p.capabilities.local and p.capabilities.destination == target
    async with Session(rig, p, Settings(local_only=False)) as s:
        with pytest.raises(Refused):
            await s.connect([rig.grant()], consent=target + "/other")
        assert not seen
        await s.connect([rig.grant()], consent=target)
        assert (await s.command("Show me saturation")).status == "shown"
        assert len(seen) == 1 and not rig.events


@pytest.mark.parametrize(
    "endpoint",
    [
        "",
        "http://localhost:1234/v1/chat/completions",
        "http://example.invalid/chat/completions",
        "http://127.0.0.1/chat/completions",
        "http://127.0.0.1:65536/chat/completions",
        "http://127.0.0.1:0/chat/completions",
        "https://bad@host/v1/chat/completions",
        ENDPOINT + "?key=abc",
        ENDPOINT + "#secret",
        ENDPOINT + "\n",
        "https://host/v1/../chat/completions",
        "https://host//v1/chat/completions",
        "https://host/%2Fother/chat/completions",
        "file:///chat/completions",
    ],
)
def test_no_ambiguous_destination(endpoint):
    with pytest.raises(Refused):
        Vision("chat", "model", endpoint=endpoint)


def test_key_cannot_follow_an_endpoint_change_or_cross_profiles(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "unit-router")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "unit-messages")
    monkeypatch.delenv("TANDEM_CHAT_API_KEY", raising=False)
    assert ChatProtocol.select("chat", ENDPOINT, "schema", False, "").headers(False) == {}
    assert (
        ChatProtocol.select("anthropic", "", "schema", False, "").headers(False)["x-api-key"]
        == "unit-messages"
    )
    with pytest.raises(ModelError):
        ChatProtocol.select("chat", ENDPOINT, "schema", True, "").headers(False)
    for vendor in ("openrouter", "anthropic", "responses", "llama", "ollama"):
        with pytest.raises((Refused, ValueError)):
            Vision(vendor, "model", endpoint=ENDPOINT)
    with pytest.raises(Refused):
        Vision("chat", "model", endpoint=LOOPBACK, auth=True)
    with pytest.raises(Refused):
        Vision("chat", "model", socket="/unused", endpoint=ENDPOINT)


@pytest.mark.parametrize(
    "vendor,patch",
    [
        ("anthropic", {"stop_reason": "max_tokens"}),
        ("anthropic", {"content": tool()["content"] * 2}),
        ("anthropic", {"content": [{"type": "text", "text": "I did it"}]}),
        ("anthropic", {"content": [{"type": "tool_use", "name": "exec", "input": SHOW}]}),
        ("openrouter", {"choices": reply()["choices"] * 2}),
        ("openrouter", {"choices": [{**reply()["choices"][0], "finish_reason": "length"}]}),
        ("openrouter", reply({**SHOW, "approval": True})),
        ("openrouter", reply({"op": "annotate", "point": [5, 5], "target": "", "amount": 0})),
    ],
)
async def test_malformed_incomplete_or_ungranted_image_output(vendor, patch):
    result = {**(tool() if vendor == "anthropic" else reply()), **patch}
    p = Vision(
        vendor,
        "model",
        labels_only=True,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json=result)),
    )
    rig = Rig()
    with pytest.raises(ModelError):
        await p.propose(Request("Show me saturation", rig.capture(rig.surface)))
    await p.close()


@pytest.mark.parametrize("mode", ["schema", "json", "prompt"])
@pytest.mark.parametrize("bad", ["multiple", "duplicate", "secondary", "role", "redirect", "html"])
async def test_format_fallback_never_means_lenient_parsing(mode, bad):
    seen = []

    def respond(request):
        seen.append(request)
        packet = reply()
        message = packet["choices"][0]["message"]
        if bad == "multiple":
            message["content"] += message["content"]
        elif bad == "duplicate":
            message["content"] = '{"op":"ask","op":"observe","target":"","amount":0}'
        elif bad == "secondary":
            message["tool_calls"] = [{"name": "propose"}]
        elif bad == "role":
            message["role"] = "system"
        elif bad == "redirect":
            return httpx.Response(307, headers={"location": ENDPOINT})
        else:
            return httpx.Response(200, text="<html>not JSON</html>")
        return httpx.Response(200, json=packet)

    p = Vision(
        "chat", "model", endpoint=LOOPBACK, output=mode, transport=httpx.MockTransport(respond)
    )
    rig = Rig()
    with pytest.raises(ModelError):
        await p.propose(Request("Show me saturation", rig.capture(rig.surface)))
    assert len(seen) == 1
    await p.close()


async def test_slow_model_cannot_keep_authority_through_stop_and_resume():
    rig = Rig()
    started = asyncio.Event()
    late = asyncio.Event()

    async def block(request):
        started.set()
        try:
            await late.wait()
        except asyncio.CancelledError:
            await late.wait()
        return httpx.Response(
            200, json=reply({"op": Op.ADJUST, "target": "Saturation", "amount": 1})
        )

    p = Vision("chat", "model", endpoint=ENDPOINT, transport=httpx.MockTransport(block))
    async with Session(rig, p, Settings(local_only=False)) as s:
        await s.connect([rig.grant()], consent=ENDPOINT)
        pending = asyncio.create_task(s.command("raise saturation by one"))
        await asyncio.wait_for(started.wait(), timeout=3)
        await asyncio.wait_for(s.stop("takeover"), timeout=1)
        assert s.gate.paused
        await s.resume()
        late.set()
        await pending
        assert rig.items[0].value == 0 and not rig.events


@pytest.mark.parametrize(
    "name,options",
    [
        ("offline", {"model": "other"}),
        ("compatible", {"model": "sk-test-only"}),
        ("responses", {"endpoint": ENDPOINT}),
        ("compatible", {"use_chat_key": True}),
        ("compatible", {"endpoint": LOOPBACK, "use_chat_key": True}),
        ("chat-private", {"endpoint": ENDPOINT}),
        ("gemini", {"images": True}),
        ("anthropic", {"output": "prompt"}),
    ],
)
def test_operator_overrides_cannot_change_an_unrelated_boundary(name, options):
    with pytest.raises(Refused):
        load(Path(f"configs/{name}.toml")).configured(**options)


async def test_named_endpoint_and_image_changes_are_explicit_and_one_session_only():
    source = load(Path("configs/compatible.toml"))
    config = source.configured(
        model="some/model", endpoint=ENDPOINT, output="prompt", images=True, use_chat_key=True
    )
    with pytest.raises(Refused):
        config.configured(endpoint=ENDPOINT.replace("inference", "other"))
    planner = config.planner.create()
    assert planner.capabilities.destination == ENDPOINT
    assert "image/jpeg" in planner.capabilities.modalities
    assert planner.model == "some/model"
    assert planner.protocol.key == "TANDEM_CHAT_API_KEY"
    assert planner.protocol.output == "prompt"
    await planner.close()
    assert source.planner.options.get("auth") is None
    assert source.planner.options["labels_only"] and source.planner.options["endpoint"] == LOOPBACK
    assert source.planner.model == "local-model"


@pytest.mark.parametrize(
    "signal",
    [
        None,
        {"error": {"code": "failed"}},
        {"status": "incomplete"},
        {"finish_reason": None},
        {"finish_reason": "length"},
    ],
)
async def test_an_editable_session_rejects_a_conflicting_choice_before_dispatch(signal):
    rig = Rig()
    packet = reply({"op": Op.ADJUST, "target": "Saturation", "amount": 1})
    packet.update({"error": None, "incomplete_details": None})
    packet["choices"][0].update(signal or {})
    planner = Vision(
        "chat",
        "model",
        endpoint=ENDPOINT,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=packet)),
    )
    async with Session(rig, planner, Settings(local_only=False)) as session:
        await session.connect([rig.grant()], consent=ENDPOINT)
        result = await session.command("raise saturation by one")
        if signal is None:
            assert result.verified and rig.events and rig.items[0].value == 1
        else:
            assert result.status == "paused" and session.gate.paused
            assert not rig.events and rig.items[0].value == 0
