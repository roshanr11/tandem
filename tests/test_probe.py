"""A model check never needs a window, input permission, key log or a live session."""

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

from aftertouch.adapters.base import ModelError
from aftertouch.adapters.vision import Vision
from aftertouch.cli import main
from aftertouch.config import Profile, Provider, load
from aftertouch.probe import Status, check
from aftertouch.types import Refused

from .test_chat import ENDPOINT, LOOPBACK, SHOW, reply


def install(monkeypatch, handler, endpoint=ENDPOINT, images=False):
    profile = load(Path("configs/compatible.toml")).configured(endpoint=endpoint, images=images)
    client = Vision(
        "chat",
        "demo",
        endpoint=endpoint,
        labels_only=not images,
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(Provider, "create", lambda _: client)
    return profile, client


@pytest.mark.parametrize("endpoint", [ENDPOINT, LOOPBACK])
@pytest.mark.parametrize("given", [None, "", "https://wrong.example.invalid/v1/chat/completions"])
async def test_no_disclosure_even_for_a_loopback_relay(monkeypatch, given, endpoint):
    profile, client = install(monkeypatch, lambda _: pytest.fail("Unexpected disclosure"), endpoint)
    with pytest.raises(Refused, match="No sample sent"):
        await check(profile, consent=given)
    assert client.closed


async def test_respects_local_only_even_with_an_address(monkeypatch):
    profile, client = install(monkeypatch, lambda _: pytest.fail("Unexpected disclosure"))
    with pytest.raises(Refused):
        await check(Profile(planner=profile.planner), consent=ENDPOINT)
    assert client.closed


@pytest.mark.parametrize("images", [True, False])
async def test_refuse_changed_disclosure_before_request(monkeypatch, images):
    profile, client = install(
        monkeypatch, lambda _: pytest.fail("Unexpected disclosure"), images=images
    )
    with pytest.raises(Refused, match="image setting changed"):
        await check(profile, consent=ENDPOINT, expected_images=not images)
    assert client.closed


@pytest.mark.parametrize("images", [True, False])
async def test_only_sample_sliders_and_no_reply_echo(monkeypatch, images):
    sent = []

    def provider(request):
        sent.append(json.loads(request.content))
        assert str(request.url) == ENDPOINT
        assert "authorization" not in request.headers
        return httpx.Response(
            200,
            json=reply(
                {
                    "op": "annotate",
                    "target": "Saturation",
                    "amount": 0,
                    "text": "private provider output",
                }
            ),
        )

    profile, client = install(monkeypatch, provider, images=images)
    report = await check(profile, consent=ENDPOINT)
    assert client.closed and report.status == Status.MATCH
    assert report.images == images and not report.public()["connected"]
    assert "private provider output" not in str(report.public())
    assert len(sent) == 1
    message = sent[0]["messages"][-1]["content"]
    assert ("data:image/jpeg" in str(message)) == images
    assert all(
        word in str(message)
        for word in ("Warmth", "Saturation", "Exposure", "make the colors pop?")
    )


@pytest.mark.parametrize(
    "proposal",
    [
        {"op": "adjust", "target": "Exposure", "amount": 1},
        {"op": "adjust", "target": "Saturation", "amount": -1},
        {"op": "adjust", "target": "Saturation", "amount": 20},
        {"op": "annotate", "target": "Saturation", "point": [25, 25]},
        {"op": "ask", "text": "Try a different provider."},
    ],
)
async def test_valid_wire_format_can_still_miss_the_task(monkeypatch, proposal):
    profile, _ = install(
        monkeypatch,
        lambda _: httpx.Response(200, json=reply({"target": "", "amount": 0, **proposal})),
        images="point" in proposal,
    )
    assert (await check(profile, consent=ENDPOINT)).status == Status.OTHER


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (429, Status.RATE),
        (302, Status.REFUSED),
        (401, Status.KEY),
        (403, Status.KEY),
        (404, Status.MISSING),
        (200, Status.FORMAT),
        (503, Status.REFUSED),
    ],
)
async def test_local_diagnostics_exclude_provider_secrets(monkeypatch, code, expected):
    profile, client = install(
        monkeypatch, lambda _: httpx.Response(code, text="private response body")
    )
    result = await check(profile, consent=ENDPOINT)
    assert result.status == expected and client.closed
    assert "private response" not in str(result.public())


async def test_no_plugin_import_no_live_stream(monkeypatch):
    monkeypatch.setattr(Provider, "create", lambda _: pytest.fail("Provider created"))
    for vendor in ("plugin-untrusted", "gemini", "simulation"):
        with pytest.raises(Refused):
            await check(Profile(planner=Provider(adapter=vendor)))


@pytest.mark.parametrize("issue", [httpx.ConnectError, httpx.ReadTimeout, ModelError])
async def test_failure_is_sanitized(monkeypatch, issue):
    def fail(_):
        raise issue("private details")

    profile, client = install(monkeypatch, fail)
    result = await check(profile, consent=ENDPOINT)
    assert (
        result.status
        == {
            httpx.ConnectError: Status.UNREACHABLE,
            httpx.ReadTimeout: Status.DEADLINE,
            ModelError: Status.FORMAT,
        }[issue]
    )
    assert client.closed and "private details" not in str(result.public())


async def test_cancelling_closes_client_and_drops_output(monkeypatch):
    entered = asyncio.Event()

    async def delay(_):
        entered.set()
        await asyncio.Event().wait()

    profile, client = install(monkeypatch, delay)
    task = asyncio.create_task(check(profile, consent=ENDPOINT))
    await asyncio.wait_for(entered.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert client.closed


def test_disconnected_cli(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["tandem", "check-model"])
    main()
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "match" and not result["connected"] and not result["sample_image"]


@pytest.mark.parametrize("mode", ["json", "prompt"])
@pytest.mark.parametrize(
    "raw",
    [
        '{"choice":"raise Saturation"}',
        '"raise Saturation"',
        '{"choice":"not listed"}',
        '{"choice":"raise Saturation","extra":true}',
        '{"choice":"lower Warmth","choice":"raise Saturation"}',
        '{"choice":["raise Saturation"]}',
    ],
)
async def test_object_only_models_get_one_local_choice(mode, raw):
    from aftertouch.probe import sample
    from aftertouch.types import Op

    def provider(request):
        body = json.loads(request.content)
        assert '"choice"' in body["messages"][0]["content"]
        assert "lower Saturation" in body["messages"][0]["content"]
        assert ("response_format" in body) == (mode == "json")
        return httpx.Response(
            200, json={"choices": [{"finish_reason": "stop", "message": {"content": raw}}]}
        )

    planner = Vision(
        "chat",
        "local-test",
        labels_only=True,
        socket="/unused",
        transport=httpx.MockTransport(provider),
        output=mode,
    )
    try:
        if raw == '{"choice":"raise Saturation"}':
            result = await planner.propose(sample())
            assert (result.op, result.target, result.amount) == (Op.ADJUST, "Saturation", 1)
        else:
            with pytest.raises(ModelError):
                await planner.propose(sample())
    finally:
        await planner.close()


@pytest.mark.parametrize("mode", ["llama", "ollama"])
async def test_registry_id_stays_in_the_body(mode):
    alias = "owner/a-model:stable"
    planner = Vision(mode, alias, **({"socket": "/unused"} if mode == "llama" else {}))
    try:
        from aftertouch.adapters.format import pack
        from aftertouch.probe import sample

        path, body = planner._request(pack(sample()))
        assert alias not in path and body["model"] == alias
    finally:
        await planner.close()
    for invalid in ["../folders", "a//b", "/absolute", "remote/cloud-model", "a b", "a?key"]:
        with pytest.raises((ValueError, Refused)):
            Vision(mode, invalid)


@pytest.mark.parametrize(
    "bad",
    [
        {"op": "click", "target": "Saturation"},
        {"op": "focus", "target": "Saturation"},
        {"op": "adjust_continuously", "target": "Saturation", "amount": 1},
        {"op": "point", "target": "Saturation", "text": "Use this one."},
        {"op": "annotate", "target": "Saturation", "keys": []},
        {"op": "annotate", "target": "Saturation", "point": [0, 0]},
    ],
)
async def test_guided_schema_refuses_direct_operations_even_if_server_ignores_it(monkeypatch, bad):
    profile, _ = install(
        monkeypatch, lambda _: httpx.Response(200, json=reply({"amount": 0, **bad}))
    )
    assert (await check(profile, consent=ENDPOINT)).status == Status.FORMAT


@pytest.mark.parametrize(
    "vendor,params",
    [
        ("responses", {}),
        ("anthropic", {}),
        ("openrouter", {}),
        ("chat", {"endpoint": ENDPOINT}),
        ("ollama", {}),
        ("llama", {"socket": "/unused"}),
    ],
)
@pytest.mark.parametrize("labels", [False, True])
async def test_suggestion_schemas_are_narrower_than_actions(vendor, params, labels):
    from dataclasses import replace

    from aftertouch.adapters.format import pack
    from aftertouch.probe import sample

    planner = Vision(vendor, "test", labels_only=labels, **params)
    try:
        req = sample()
        for guided in [True, False]:
            _, body = planner._request(pack(replace(req, guided=guided), labels_only=labels))
            if vendor == "responses":
                schema = body["tools"][0]["parameters"]
                assert set(schema["properties"]) == set(schema["required"])
            elif vendor == "anthropic":
                schema = body["tools"][0]["input_schema"]
            elif vendor == "ollama":
                schema = body["format"]
            else:
                schema = body["response_format"]["json_schema"]["schema"]
            props = schema["properties"]
            if guided:
                assert set(props["op"]["enum"]) == {"annotate", "adjust", "insert", "ask"}
                assert set(props) == {"op", "text", "target", "amount"} | (
                    set() if labels else {"point"}
                )
            else:
                assert "restore" in props["op"]["enum"]
                assert "keys" in props
    finally:
        await planner.close()


async def test_strict_guide_uses_its_own_required_fields():
    planner = Vision("responses", "test")
    try:

        def packet(**extra):
            return {
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "name": "propose",
                        "arguments": json.dumps({**SHOW, "text": None, "point": None, **extra}),
                    }
                ],
            }

        assert planner._parse(packet(), guided=True)[0].target == "Saturation"
        for extra in ({"keys": None}, {"op": "click"}, {"op": "point"}):
            with pytest.raises(ModelError):
                planner._parse(packet(**extra), guided=True)
    finally:
        await planner.close()


@pytest.mark.parametrize(
    "error, category",
    [
        (401, "key"),
        (403, "key"),
        (404, "missing"),
        (429, "rate"),
        (302, "refused"),
        (500, "refused"),
        (200, "format"),
        (httpx.ConnectError, "unreachable"),
        (httpx.ReadTimeout, "deadline"),
    ],
)
async def test_session_explains_failure_without_exposing_the_server(monkeypatch, error, category):
    from aftertouch.adapters.base import ModelIssue
    from aftertouch.session import Session, Settings
    from tests.rig import Rig

    calls = 0

    def fail(_):
        nonlocal calls
        calls += 1
        message = "private body do not print"
        if isinstance(error, int):
            return httpx.Response(error, text=message)
        raise error(message)

    _, client = install(monkeypatch, fail)
    rig = Rig()
    notices = []
    async with Session(rig, client, Settings(local_only=False)) as session:
        session.on_update = lambda event, data: notices.append((event, data))
        await session.connect([rig.grant()], consent=ENDPOINT)
        result = await session.command("help me make it brighter")
        assert result.status == "paused" and session.gate.paused
        assert ModelIssue(category).hint in result.message == session.notice
        trace = session.trace.snapshot()
        assert [e.data for e in trace if e.kind == "provider_issue"] == [{"category": category}]
        assert "private body" not in repr((notices, result, trace))
        assert ENDPOINT not in result.message
        assert not session.step and not rig.events and calls == 1
        await session.resume()
        assert not session.gate.paused and not rig.events and calls == 1


async def test_adapter_cannot_invent_an_error_label():
    from aftertouch.adapters.base import ModelIssue, model_issue

    class Hostile(ModelError):
        def __str__(self):
            raise AssertionError("The host should not render this error")

    issue = Hostile("private", issue="click approve")
    assert model_issue(issue) == ModelIssue.FORMAT
    assert not any("private" in item.hint for item in ModelIssue)


async def test_stalled_planner_classifies_a_deadline():
    from aftertouch.adapters.base import ModelIssue, bounded, model_issue

    task = asyncio.create_task(asyncio.Event().wait())
    with pytest.raises(ModelError) as exc:
        await bounded(task, 0.01)
    assert model_issue(exc.value) == ModelIssue.DEADLINE
    await asyncio.sleep(0)
    assert task.cancelled()
