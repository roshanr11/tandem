"""Protocol conformance. All provider traffic terminates inside the test."""

import asyncio
import base64
import json
import time
from dataclasses import replace

import httpx
import pytest
from websockets.asyncio.client import unix_connect
from websockets.asyncio.server import unix_serve

from aftertouch.adapters.base import ModelError, Request, decode
from aftertouch.adapters.format import STRICT
from aftertouch.adapters.live import Gemini
from aftertouch.adapters.rules import Rules, Simulator
from aftertouch.adapters.vision import Vision
from aftertouch.session import Session, Settings
from aftertouch.timing import Words
from aftertouch.types import Op, Phase, Proposal, Refused

from .rig import Rig


def show():
    return {"op": "annotate", "target": "Saturation", "amount": 0}


class HTTPStub:
    def __init__(self, mode, result=None, *, vision=True, cloud=False, redirect=False, alias=False):
        self.mode = mode
        self.calls = []
        self.result = result
        self.vision = vision
        self.cloud = cloud
        self.alias = alias
        self.redirect = redirect
        self.block = False

    async def __call__(self, r):
        path = r.url.path
        data = json.loads(r.content) if r.content else {}
        self.calls.append((path, data))
        if self.redirect:
            return httpx.Response(307, headers={"location": "https://example.invalid/other"})
        if path == "/v1/models":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "test", "capabilities": ["multimodal"] if self.vision else []}
                    ]
                },
            )
        if path == "/api/status":
            return httpx.Response(200, json={"cloud": {"disabled": not self.cloud}})
        if path == "/api/show":
            assert data == {"model": "test"}
            return httpx.Response(
                200,
                json={
                    "capabilities": ["vision"] if self.vision else [],
                    "remote_host": "other" if self.alias else "",
                },
            )
        if self.block:
            await asyncio.Event().wait()
        if self.mode == "llama":
            assert (
                path == "/v1/chat/completions" and data["response_format"]["type"] == "json_schema"
            )
            assert data["messages"][1]["content"][0]["image_url"]["url"].startswith(
                "data:image/jpeg;base64,"
            )
            result = {
                "choices": [{"message": {"content": json.dumps(show())}, "finish_reason": "stop"}]
            }
        elif self.mode == "ollama":
            assert path == "/api/chat" and data["format"]["required"] == [
                "op",
                "target",
                "amount",
            ]
            assert base64.b64decode(data["messages"][1]["images"][0]).startswith(b"\xff\xd8")
            result = {"message": {"role": "assistant", "content": json.dumps(show())}, "done": True}
        else:
            assert path == "/v1/responses" and not data["store"] and not data["parallel_tool_calls"]
            assert (
                data["tools"][0]["strict"]
                and data["input"][0]["content"][0]["type"] == "input_image"
            )
            assert r.headers["authorization"] == "Bearer stub"
            args = dict.fromkeys(STRICT["required"])
            args.update(show())
            result = {
                "status": "completed",
                "output": [
                    {"type": "reasoning"},
                    {"type": "function_call", "name": "propose", "arguments": json.dumps(args)},
                ],
            }
        return httpx.Response(200, json=self.result or result)

    def planner(self):
        return Vision(
            self.mode,
            "test",
            socket="/tmp/never.sock" if self.mode == "llama" else "",
            transport=httpx.MockTransport(self),
        )


class LiveStub:
    def __init__(self, path, variant="normal"):
        self.path = path
        self.variant = variant
        self.seen = []
        self.finished = asyncio.Event()
        self.proposed = asyncio.Event()
        self.peer = None
        self.issues = []

    async def __aenter__(self):
        self.server = await unix_serve(self._handler, self.path)
        return self

    async def __aexit__(self, *args):
        self.server.close()
        await self.server.wait_closed()
        assert not self.issues, self.issues

    async def open(self):
        return await unix_connect(self.path)

    async def _handler(self, ws):
        self.peer = ws
        prompt = None
        try:
            async for raw in ws:
                message = json.loads(raw)
                self.seen.append((time.monotonic(), message))
                if len(self.seen) == 1:
                    setup = message["setup"]
                    assert setup["generationConfig"]["responseModalities"] == ["AUDIO"]
                    assert setup["realtimeInputConfig"]["automaticActivityDetection"]["disabled"]
                    assert setup["tools"][0]["functionDeclarations"][0]["name"] == "propose"
                    await ws.send(json.dumps({"setupComplete": {}}))
                    continue
                if "toolResponse" in message:
                    self.finished.set()
                    continue
                block = message.get("realtimeInput", {})
                if "video" in block:
                    assert block["video"]["mimeType"] == "image/jpeg"
                    continue
                if "text" in block:
                    prompt = block["text"]
                    continue
                if "clientContent" in message:
                    assert message["clientContent"]["turnComplete"]
                    prompt = message["clientContent"]["turns"][0]["parts"][0]["text"]
                elif "activityEnd" not in block:
                    continue
                assert prompt and prompt.startswith("Request ID ")
                turn = prompt.splitlines()[0].split()[-1]
                args = show()
                if self.variant in ("move", "drop"):
                    args = {"op": "adjust", "target": "Saturation", "amount": 1, "continuous": True}
                if self.variant == "transcription":
                    # Remote text pieces cannot replace the local request.
                    for fragment in ("Ra", "ise", " saturation by one."):
                        content = {"inputTranscription": {"text": fragment}}
                        await ws.send(json.dumps({"serverContent": content}))
                    args = {"op": "adjust", "target": "Saturation", "amount": 1}
                args["request_id"] = "wrong" if self.variant == "wrong" else turn
                call = {"name": "propose", "args": args, "id": "call-42"}
                if self.variant == "partial":
                    call["willContinue"] = True
                reply = {
                    "toolCall": {
                        "functionCalls": [call, call] if self.variant == "multiple" else [call]
                    }
                }
                if self.variant == "fragment":
                    await ws.send('{"toolCall":')
                elif self.variant == "done":
                    await ws.send(
                        json.dumps(
                            {"serverContent": {"turnComplete": True, "interactionStatus": "IDLE"}}
                        )
                    )
                elif self.variant == "wait":
                    continue
                else:
                    await ws.send(json.dumps(reply))
                self.proposed.set()
        except Exception as error:
            self.issues.append(type(error).__name__)

    async def cancel(self):
        await self.peer.send(json.dumps({"toolCallCancellation": {"ids": ["call-42"]}}))


@pytest.mark.parametrize("name", ["rules", "simulation", "llama", "ollama", "responses", "gemini"])
async def test_conformance(name, tmp_path):
    async with LiveStub(str(tmp_path / "live.sock")) as stub:
        planner = (
            Gemini(connector=stub.open)
            if name == "gemini"
            else Rules()
            if name == "rules"
            else Simulator(default=0.01)
            if name == "simulation"
            else HTTPStub(name).planner()
        )
        cap = planner.capabilities
        assert cap.destination and cap.context_limit > 0 and cap.tools and cap.coordinates
        assert cap.cancellation and cap.transport and cap.modalities and cap.fps >= 0
        rig = Rig()
        request = Request("Show me saturation", rig.capture(rig.surface))
        try:
            async with asyncio.timeout(3):
                result = await planner.propose(request)
                assert type(result) is Proposal
                assert result.op == Op.ANNOTATE and result.target == "Saturation"
                assert decode(result.model_dump_json()) == result
                if name == "gemini":
                    planner.end_turn("shown")
                    await asyncio.wait_for(stub.finished.wait(), 1)
        finally:
            await planner.close()
        assert not rig.events


@pytest.mark.parametrize(
    "raw",
    [
        '{"op":"click","point":[0,1],"approved":true}',
        '{"op":"stop","op":"adjust"}',
        '{"op":"adjust","target":"X","amount":NaN}',
        '{"op":"insert","text":"s","keys":["cmd","s"]}',
        '{"op":"adjust","target":"X","amount":true}',
        '{"op":"adjust","target":"X","amount":1,"point":[10,20]}',
        '{"op":"click","target":"ok"',
        '[{"op":"ask","text":"x"}]',
        "x" * 16385,
    ],
)
def test_bad_proposals(raw):
    with pytest.raises(ModelError):
        decode(raw)


@pytest.mark.parametrize(
    "mode,bad",
    [
        ("llama", {"choices": [{"finish_reason": "length", "message": {"content": "{}"}}]}),
        (
            "llama",
            {
                "choices": [
                    {"finish_reason": "stop", "message": {"content": '{"op":"stop","op":"stop"}'}}
                ]
            },
        ),
        ("ollama", {"done": False, "message": {"content": '{"op":"stop"}'}}),
        ("responses", {"status": "completed", "output": [{"type": "message"}]}),
        ("responses", {"status": "incomplete", "output": []}),
        (
            "responses",
            {
                "status": "completed",
                "output": [
                    {"type": "function_call", "name": "propose", "arguments": '{"op":"stop"}'}
                ],
            },
        ),
    ],
)
async def test_wire_truncation(mode, bad):
    p = HTTPStub(mode, result=bad).planner()
    rig = Rig()
    with pytest.raises(ModelError):
        await p.propose(Request("hello", rig.capture(rig.surface)))
    await p.close()


@pytest.mark.parametrize(
    "mode,options",
    [
        ("llama", {"vision": False}),
        ("ollama", {"vision": False}),
        ("ollama", {"alias": True}),
        ("ollama", {"cloud": True}),
        ("ollama", {"redirect": True}),
        ("llama", {"redirect": True}),
    ],
)
async def test_no_disclosure_before_preflight(mode, options):
    s = HTTPStub(mode, **options)
    p = s.planner()
    r = Rig()
    with pytest.raises(ModelError):
        await p.propose(Request("PRIVATE", r.capture(r.surface)))
    assert "PRIVATE" not in str(s.calls) and all(
        isinstance(k, dict) and len(k) <= 1 for _, k in s.calls
    )
    await p.close()


async def test_hosted_needs_consent_and_no_sensitive_metadata():
    rig = Rig()
    rig.items = (*rig.items[:2], replace(rig.items[2], content="PRIVATE_TEXT", ref="INTERNAL_ID"))
    stub = HTTPStub("responses")
    p = stub.planner()
    async with Session(rig, p, Settings(local_only=False)) as s:
        with pytest.raises(Refused):
            await s.connect([rig.grant()], consent="other")
        assert not stub.calls
        await s.connect([rig.grant()], consent=p.capabilities.destination)
        await s.command("Show me saturation")
        assert len(stub.calls) == 1
        assert all(x not in str(stub.calls) for x in ("INTERNAL_ID", "PRIVATE_TEXT", "Test image"))
        assert all("Show me" not in str(e) for e in s.trace.events)


@pytest.mark.parametrize("variant", ["multiple", "wrong", "done", "partial", "fragment"])
async def test_reject_unbound_live_call(tmp_path, variant):
    async with LiveStub(str(tmp_path / "live.sock"), variant) as stub:
        p = Gemini(connector=stub.open)
        rig = Rig()
        with pytest.raises(ModelError):
            async with asyncio.timeout(3):
                await p.propose(Request("Test", rig.capture(rig.surface)))
        await p.close()
        assert not rig.events and not stub.finished.is_set()


async def test_live_while_moving_then_server_revokes(tmp_path):
    async with LiveStub(str(tmp_path / "live.sock"), "move") as stub:
        p = Gemini(connector=stub.open)
        rig = Rig()
        async with Session(rig, p, Settings(local_only=False, early=False, pace=0.18)) as s:
            dest = p.capabilities.destination
            await s.connect([rig.grant()], consent=dest)
            s.mic(True)
            with pytest.raises(Refused):
                await s.start_live_audio("another")
            await s.start_live_audio(dest)
            start = time.monotonic_ns()
            s.live_chunk(start, b"\0" * 640)
            task = asyncio.create_task(
                s.hear(Words("one", 1, "Raise saturation slowly", start, time.monotonic_ns(), True))
            )
            await asyncio.wait_for(stub.proposed.wait(), 2)
            await asyncio.sleep(0.3)
            assert s.actions.moving
            s.live_chunk(time.monotonic_ns(), b"\0" * 640)
            await asyncio.sleep(0.9)
            assert s.actions.moving and len(rig.events) > 2
            await stub.cancel()
            await asyncio.wait_for(task, 1)
            await asyncio.sleep(0.04)
            assert s.gate.paused and s.phase == Phase.PAUSED
            n = len(rig.events)
            await asyncio.sleep(0.2)
            assert len(rig.events) == n
            assert p.stats["audio_ms"] == 40
            assert p.stats["frames"] == 2
            assert p.stats["cancelled"] == 1 and not p.stats["responses"]
            frames = [t for t, m in stub.seen if "video" in m.get("realtimeInput", {})]
            assert frames[1] - frames[0] >= 0.99
            sent = [e.data for e in s.trace.snapshot() if e.kind == "observation"]
            assert len(sent) == 2 and sent[1]["age_ms"] < 300
            assert not s._audio_shared


@pytest.mark.parametrize(
    "words,allowed",
    [
        ("Show me saturation", False),
        ("Lower saturation by one", False),
        ("Raise exposure by one", False),
        ("Raise saturation by two", False),
        ("Raise saturation by one", True),
    ],
)
async def test_remote_transcript_pieces_cannot_supply_local_intent(tmp_path, words, allowed):
    async with LiveStub(str(tmp_path / "live.sock"), "transcription") as stub:
        p = Gemini(connector=stub.open)
        rig = Rig()
        async with Session(rig, p, Settings(local_only=False, early=False)) as s:
            await s.connect([rig.grant()], consent=p.capabilities.destination)
            s.mic(True)
            await s.start_live_audio(p.capabilities.destination)
            now = time.monotonic_ns()
            s.live_chunk(now, bytes(640))
            result = await s.hear(Words("local", 1, words, now, time.monotonic_ns(), True))
            assert p.stats["calls"] == 1
            assert bool(rig.events) is allowed
            assert rig.items[0].value == int(allowed) and rig.items[1].value == 0
            if not allowed:
                assert result.status == "held"


async def test_live_typed_effect_then_tool_response(tmp_path):
    async with LiveStub(str(tmp_path / "live.sock")) as stub:
        p = Gemini(connector=stub.open)
        rig = Rig()
        async with Session(rig, p, Settings(local_only=False)) as s:
            await s.connect([rig.grant()], consent=p.capabilities.destination)
            assert (await s.command("Show me saturation")).status == "shown"
            await asyncio.wait_for(stub.finished.wait(), 1)
            response = next(m["toolResponse"] for t, m in stub.seen if "toolResponse" in m)
            entry = response["functionResponses"][0]
            assert entry["id"] == "call-42" and entry["response"]["output"] == {"status": "shown"}
            assert not rig.events and not s._audio_shared


@pytest.mark.parametrize("name", ["llama", "ollama", "responses", "gemini"])
async def test_provider_cancellation(tmp_path, name):
    async with LiveStub(str(tmp_path / "live.sock"), "wait") as stub:
        wire = HTTPStub(name)
        wire.block = True
        planner = Gemini(connector=stub.open) if name == "gemini" else wire.planner()
        rig = Rig()
        async with Session(rig, planner, Settings(local_only=False)) as s:
            await s.connect([rig.grant()], consent=planner.capabilities.destination)
            command = asyncio.create_task(s.command("Show me saturation"))
            await asyncio.sleep(0.08)
            await s.stop()
            assert (await asyncio.wait_for(command, 0.5)).status == "stopped"
            assert s.gate.paused and not rig.events and rig.overlay.mark is None


@pytest.mark.parametrize("mode", ["llama", "ollama", "responses"])
async def test_no_image_in_labels_only_profile(mode):
    async def stub(request):
        if request.url.path == "/api/status":
            return httpx.Response(200, json={"cloud": {"disabled": True}})
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion"]})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "test"}]})
        raw = request.content
        for token in [
            b"image_url",
            b"data:image",
            b"input_image",
            b'"images"',
            b"center",
            b"image_size",
        ]:
            assert token not in raw
        assert b"Saturation" in raw
        result = show()
        if mode == "ollama":
            return httpx.Response(
                200, json={"done": True, "message": {"content": json.dumps(result)}}
            )
        if mode == "llama":
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"finish_reason": "stop", "message": {"content": json.dumps(result)}}
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "name": "propose",
                        "arguments": json.dumps(dict.fromkeys(STRICT["required"]) | result),
                    }
                ],
            },
        )

    planner = Vision(
        mode,
        "test",
        socket="never.sock" if mode == "llama" else "",
        transport=httpx.MockTransport(stub),
        labels_only=True,
    )
    r = Rig()
    try:
        assert "image/jpeg" not in planner.capabilities.modalities
        assert (
            await planner.propose(Request("Show me saturation", r.capture(r.surface)))
        ).op == Op.ANNOTATE
    finally:
        await planner.close()


async def test_local_ceiling_stands_even_if_destination_named():
    r = Rig()
    p = HTTPStub("responses").planner()
    async with Session(r, p) as s:
        with pytest.raises(Refused):
            await s.connect([r.grant()], consent=p.capabilities.destination)
        assert not s.grants and not s.timeline.latest


async def test_active_provider_disconnect_brakes_and_drops_the_rest(tmp_path):
    async with LiveStub(str(tmp_path / "live.sock"), "drop") as stub:
        p = Gemini(connector=stub.open)
        r = Rig()
        async with Session(r, p, Settings(local_only=False)) as s:
            await s.connect([r.grant()], consent=p.capabilities.destination)
            pending = asyncio.create_task(s.command("Increase Saturation slowly"))
            await asyncio.wait_for(stub.proposed.wait(), 2)
            await asyncio.sleep(0.3)
            assert r.events
            await stub.peer.close()
            await asyncio.wait_for(pending, 1)
            await asyncio.sleep(0.03)
            n = len(r.events)
            assert s.gate.paused
            await asyncio.sleep(0.23)
            assert len(r.events) == n and not s.gate.held
            assert not p.active and p.stats["cancelled"] == 1


@pytest.mark.parametrize("mode", ["llama", "ollama"])
async def test_local_continuous_is_distinct_operation(mode):
    def response(**updates):
        obj = {"op": "adjust_continuously", "target": "Saturation", "amount": 1} | updates
        message = {"content": json.dumps(obj)}
        return (
            {"message": message, "done": True}
            if mode == "ollama"
            else {"choices": [{"finish_reason": "stop", "message": message}]}
        )

    model = HTTPStub(mode).planner()
    try:
        p, *_ = model._parse(response())
        assert p.op == Op.ADJUST and p.continuous and p.amount == 1
        p, *_ = model._parse(response(op="adjust"))
        assert not p.continuous
        with pytest.raises(ModelError):
            model._parse(response(continuous=False))
        with pytest.raises(ModelError):
            model._parse(response(amount=0))
    finally:
        await model.close()


class ColdMedia(Rules):
    """A deliberately slow adapter for revocation at each session boundary."""

    capabilities = replace(Rules.capabilities, local=False, destination="wss://lab.invalid", fps=1)

    def __init__(self):
        self.entered = asyncio.Event()
        self.ready = asyncio.Event()
        self.pcm = []
        self.frames = []
        self.opened = 0
        self.closed = []

    def bind(self, fail, observed):
        self.fail = fail

    def video(self, frame):
        self.frames.append(frame.seq)

    async def start_audio(self, frame):
        self.opened += 1
        self.entered.set()
        await self.ready.wait()

    def audio(self, ns, pcm):
        self.pcm.append(ns)

    def mute(self):
        pass

    def end_turn(self, status):
        self.closed.append(status)


async def test_live_budget_and_frames_belong_to_one_accepted_turn():
    r = Rig()
    p = ColdMedia()
    p.ready.set()
    dest = p.capabilities.destination
    async with Session(r, p, Settings(local_only=False, request_budget=1)) as s:
        await s.connect([r.grant()], consent=dest)
        s.mic(True)
        assert not p.frames
        prior = time.monotonic_ns()
        await s.start_live_audio(dest)
        assert s.usage["requests"] == 1
        now = time.monotonic_ns()
        s.live_chunk(prior, bytes(640))
        s.live_chunk(now, bytes(640))
        assert p.pcm == [now]
        result = await s.hear(
            Words("fresh", 1, "show me saturation", now, time.monotonic_ns(), True)
        )
        assert result.status == "shown" and s.usage["requests"] == 1
        assert not s._audio_shared
        with pytest.raises(Refused):
            await s.start_live_audio(dest)
        seen = len(p.frames)
        await s.obs.fresh(after_ns=time.monotonic_ns())
        assert len(p.frames) == seen


async def test_mute_before_any_proposal_still_consumes_live_budget():
    r = Rig()
    p = ColdMedia()
    p.ready.set()
    dest = p.capabilities.destination
    async with Session(r, p, Settings(local_only=False, request_budget=1)) as s:
        await s.connect([r.grant()], consent=dest)
        s.mic(True)
        await s.start_live_audio(dest)
        s.mic(False)
        s.mic(True)
        with pytest.raises(Refused):
            await s.start_live_audio(dest)


@pytest.mark.parametrize("operation", ["mute", "switch", "pause", "command", "close"])
async def test_no_audio_during_open_or_after_supersession(operation):
    p = ColdMedia()
    dest = p.capabilities.destination
    r = Rig()
    async with Session(r, p, Settings(local_only=False)) as s:
        await s.connect([r.grant()], consent=dest)
        s.mic(True)
        opening = asyncio.create_task(s.start_live_audio(dest))
        await asyncio.wait_for(p.entered.wait(), 1)
        s.live_chunk(time.monotonic_ns(), bytes(640))
        if operation == "mute":
            s.mic(False)
        elif operation == "switch":
            await s.switch(Rules())
        elif operation == "pause":
            await s.stop()
        elif operation == "command":
            await s.command("show me saturation")
        else:
            await s.disconnect()
        p.ready.set()
        verdict = await asyncio.gather(opening, return_exceptions=True)
        assert not p.pcm
        assert isinstance(verdict[0], Refused)
        assert not s._audio_shared


async def test_simultaneous_audio_start_has_one_owner():
    p = ColdMedia()
    dest = p.capabilities.destination
    r = Rig()
    async with Session(r, p, Settings(local_only=False)) as s:
        await s.connect([r.grant()], consent=dest)
        s.mic(True)
        pair = [asyncio.create_task(s.start_live_audio(dest)) for _ in range(2)]
        await asyncio.wait_for(p.entered.wait(), 1)
        p.ready.set()
        done = await asyncio.gather(*pair, return_exceptions=True)
        assert p.opened == 1 and len([v for v in done if isinstance(v, Refused)]) == 1
        assert s.usage["requests"] == 1


async def test_live_turn_does_not_inherit_a_prior_microphone_buffer():
    from aftertouch.steering import Address

    p = ColdMedia()
    p.ready.set()
    dest = p.capabilities.destination
    r = Rig()
    async with Session(r, p, Settings(local_only=False)) as s:
        await s.connect([r.grant()], consent=dest)
        s.mic(True)
        await s.start_live_audio(dest)
        before = time.monotonic_ns()
        await s.hear(
            Words("a", 1, "ambient", before, time.monotonic_ns(), True), address=Address.AMBIENT
        )
        assert not s._audio_shared and not s.obs.busy
        await s.start_live_audio(dest)
        s.live_chunk(before, bytes(640))
        assert not p.pcm
        await s.command("clear")
        assert not s._audio_shared


async def test_late_live_connection_cannot_close_its_replacement(tmp_path):
    async with LiveStub(str(tmp_path / "live.sock")) as stub:
        blocked = asyncio.Event()
        release = asyncio.Event()

        async def connector():
            if not blocked.is_set():
                blocked.set()
                await release.wait()
            return await stub.open()

        p = Gemini(connector=connector)
        r = Rig()
        try:
            first = asyncio.create_task(p.start_audio(r.capture(r.surface)))
            await asyncio.wait_for(blocked.wait(), 1)
            p.end_turn("cancelled")
            await p.start_audio(r.capture(r.surface))
            second = p.active
            release.set()
            with pytest.raises(ModelError):
                await first
            assert second is not None and p.active is second
        finally:
            await p.close()


async def test_reentrant_mute_from_opening_indicator_never_starts_media():
    p = ColdMedia()
    p.ready.set()
    r = Rig()
    async with Session(r, p, Settings(local_only=False)) as s:
        dest = p.capabilities.destination
        await s.connect([r.grant()], consent=dest)
        s.mic(True)

        def notice(kind, data):
            if kind == "live" and data.get("opening"):
                s.mic(False)

        s.on_update = notice
        with pytest.raises(Refused):
            await s.start_live_audio(dest)
        assert s.muted and p.opened == 0 and not s._audio_shared


async def test_muting_a_primed_websocket_does_not_simulate_provider_failure(tmp_path):
    async with LiveStub(str(tmp_path / "live.sock")) as stub:
        p = Gemini(connector=stub.open)
        r = Rig()
        async with Session(r, p, Settings(local_only=False)) as s:
            dest = p.capabilities.destination
            await s.connect([r.grant()], consent=dest)
            s.mic(True)
            await s.start_live_audio(dest)
            s.mic(False)
            await asyncio.sleep(0.06)
            assert s.muted and not s.gate.paused
            assert p.active is None and not s._audio_shared


async def test_explicit_partial_planning_does_not_start_a_live_session():
    r = Rig()
    p = ColdMedia()
    async with Session(r, p, Settings(local_only=False)) as s:
        await s.connect([r.grant()], consent=p.capabilities.destination)
        await s.prepare("show me saturation", "one", stable=True)
        assert s.usage["requests"] == 0 and not p.frames


@pytest.mark.parametrize(
    "mode", ["llama", "ollama", "responses", "chat", "openrouter", "anthropic"]
)
@pytest.mark.parametrize("problem", ["error", "incomplete", "refusal", "inner_failure"])
async def test_complete_json_with_a_contradictory_reply_is_not_a_proposal(mode, problem):
    """The inner object is valid in each case. Only its envelope changes."""
    channel = {"role": "assistant", "content": json.dumps(show())}
    if mode == "responses":
        args = dict.fromkeys(STRICT["required"])
        args.update(show())
        inner = {"type": "function_call", "name": "propose", "arguments": json.dumps(args)}
        packet = {"status": "completed", "output": [inner]}
    elif mode == "anthropic":
        inner = {"type": "tool_use", "name": "propose", "input": show()}
        packet = {
            "type": "message",
            "role": "assistant",
            "stop_reason": "tool_use",
            "content": [inner],
        }
    elif mode == "ollama":
        inner = channel
        packet = {"done": True, "done_reason": "stop", "message": inner}
    else:
        inner = {"finish_reason": "stop", "message": channel}
        packet = {"choices": [inner]}
    if problem == "error":
        packet["error"] = {}
    elif problem == "incomplete":
        packet["incomplete_details"] = {"reason": "max_output_tokens"}
    elif problem == "refusal":
        packet["refusal"] = "declined"
    else:
        inner["error"] = {"code": "failed"}

    if mode in {"chat", "openrouter", "anthropic"}:
        options = (
            {"endpoint": "https://model.invalid/v1/chat/completions"} if mode == "chat" else {}
        )
        p = Vision(
            mode,
            "test",
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=packet)),
            **options,
        )
    else:
        p = HTTPStub(mode, result=packet).planner()
    r = Rig()
    try:
        with pytest.raises(ModelError):
            await p.propose(Request("Show me saturation", r.capture(r.surface)))
        assert not p.history
    finally:
        await p.close()


@pytest.mark.parametrize("mode", ["llama", "ollama", "chat"])
@pytest.mark.parametrize(
    "field",
    [
        {"role": "user"},
        {"function_call": {"name": "other"}},
        {"refusal": "declined"},
        {"error": {"code": "failed"}},
    ],
)
async def test_only_the_assistant_content_channel_can_propose(mode, field):
    channel = {"content": json.dumps(show()), **field}
    packet = (
        {"done": True, "message": channel}
        if mode == "ollama"
        else {"choices": [{"finish_reason": "stop", "message": channel}]}
    )
    if mode == "chat":
        p = Vision(
            mode,
            "test",
            endpoint="https://model.invalid/v1/chat/completions",
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=packet)),
        )
    else:
        p = HTTPStub(mode, result=packet).planner()
    r = Rig()
    try:
        with pytest.raises(ModelError):
            await p.propose(Request("Show me saturation", r.capture(r.surface)))
    finally:
        await p.close()


@pytest.mark.parametrize("replace_turn", [False, True])
async def test_interrupted_typed_turn_discloses_nothing_after_late_connect(tmp_path, replace_turn):
    async with LiveStub(str(tmp_path / "live.sock")) as stub:
        connecting = asyncio.Event()
        release = asyncio.Event()

        async def delayed():
            if not connecting.is_set():
                connecting.set()
                await release.wait()
            return await stub.open()

        p = Gemini(connector=delayed)
        r = Rig()
        frame = r.capture(r.surface)
        try:
            first = asyncio.create_task(p.propose(Request("OLD_TASK", frame)))
            await asyncio.wait_for(connecting.wait(), 1)
            p.video(frame)
            p.end_turn("cancelled")
            if replace_turn:
                latest = await asyncio.wait_for(p.propose(Request("NEW_TASK", frame)), 3)
                assert latest.op == Op.ANNOTATE
            release.set()
            with pytest.raises(ModelError):
                await asyncio.wait_for(first, 2)
        finally:
            release.set()
            await p.close()
    packets = [data for _, data in stub.seen]
    assert "OLD_TASK" not in str(packets)
    if replace_turn:
        assert "NEW_TASK" in str(packets)
        assert sum("setup" in packet for packet in packets) == 1
        assert sum("video" in packet.get("realtimeInput", {}) for packet in packets) == 1
    else:
        assert not packets


@pytest.mark.parametrize("mode", ["llama", "ollama"])
@pytest.mark.parametrize("finish", ["stop", "length", "cancelled", "error", "missing", "partial"])
async def test_local_completion_cannot_expose_an_unfinished_edit(mode, finish):
    # Identical valid slider proposal in every packet. Only the provider's
    # completion signal differs. Exercise the entire session and local gate.
    message = {
        "role": "assistant",
        "content": json.dumps({"op": "adjust", "target": "Saturation", "amount": 1}),
    }
    if mode == "llama":
        choice = {"message": message}
        if finish != "missing":
            choice["finish_reason"] = None if finish == "partial" else finish
        packet = {"choices": [choice]}
    else:
        packet = {"message": message, "done_reason": "stop" if finish == "partial" else finish}
        if finish != "missing":
            packet["done"] = finish != "partial"
    stub = HTTPStub(mode, result=packet)
    host = Rig()
    planner = stub.planner()
    async with Session(host, planner, Settings(local_only=False)) as s:
        await s.connect([host.grant()], consent=planner.capabilities.destination)
        outcome = await s.command("Raise saturation by one")
        assert s.usage["requests"] == 1 and stub.calls
        if finish == "stop":
            assert outcome.verified and host.items[0].value == 1 and len(host.events) == 1
        else:
            assert outcome.status == "paused" and s.gate.paused
            assert not host.events and host.items[0].value == 0 and host.overlay.mark is None
            assert not any(e.kind == "dispatch" for e in s.trace.snapshot())
