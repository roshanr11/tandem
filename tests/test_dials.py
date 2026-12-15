"""A short answer still has to be a complete proposal on the current controls."""

import json
from dataclasses import replace

import httpx
import pytest

from aftertouch.adapters.base import ModelError, Request
from aftertouch.adapters.dials import menu
from aftertouch.adapters.vision import Vision
from aftertouch.session import Session
from aftertouch.types import Op, Refused

from .rig import Rig


def example(text):
    r = Rig()
    return Request(text, r.capture(r.surface), last_target="Saturation", last_change="Exposure")


def test_closed_choices_keep_multiple_real_options_and_literal_magnitudes():
    options = menu(example("Please lower exposure by two"), 384, True)
    assert len(options.choices) == 13 and not options.view.image
    assert set(options.schema["enum"]) == set(options.choices)
    assert (
        '"it":"Saturation"' in options.view.prompt and '"changed":"Exposure"' in options.view.prompt
    )
    assert '"value"' not in options.view.prompt and "Body" not in options.view.prompt
    result = options.select('"lower Exposure"')
    assert result.op == Op.ADJUST and result.target == "Exposure" and result.amount == -2
    assert not result.continuous
    assert options.select('"keep raising Saturation"').continuous
    assert options.select('"show Saturation"').op == Op.ANNOTATE
    assert options.select('"undo Exposure"').op == Op.RESTORE
    assert options.select('"ask"').op == Op.ASK


@pytest.mark.parametrize(
    "bad",
    [
        '"show unknown"',
        '{"action":"show Exposure"}',
        '"undo Exposure" "raise Saturation"',
        '{"role":"assistant"}',
        "show Saturation",
        "null",
        "NaN",
        '"click Send"',
        '"raise exposure"',
    ],
)
def test_complete_exact_answers_only(bad):
    with pytest.raises(ModelError):
        menu(example("show saturation"), 384, True).select(bad)


def test_scope_and_ambiguity_restrict_candidates():
    q = example("show saturation")
    first, second, body = q.frame.controls
    frame = replace(q.frame, controls=(first, replace(first, ref="duplicate"), second, body))
    options = menu(replace(q, frame=frame), 384, False)
    assert options.view.image and len(options.choices) == 7
    assert not any("Saturation" in k for k in options.choices)
    for unsafe in (
        replace(second, enabled=False),
        replace(second, name="Show\nthis"),
        replace(second, rect=second.rect.offset(400, 0)),
    ):
        with pytest.raises(Refused):
            menu(replace(q, frame=replace(frame, controls=(first, first, unsafe))), 384, False)


def planner(mode, response, *, labels=True, sliders=True):
    async def send(request):
        path = request.url.path
        body = json.loads(request.content) if request.content else None
        if path == "/v1/models":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "test", "architecture": {"input_modalities": ["text", "image"]}}
                    ]
                },
            )
        if path == "/api/status":
            return httpx.Response(200, json={"cloud": {"disabled": True}})
        if path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["vision"]})
        if path == "/api/chat":
            assert ("images" in body["messages"][1]) != labels
            schema = body["format"]
            result = {"done": True, "message": {"content": json.dumps(response)}}
        else:
            assert path == "/v1/chat/completions"
            assert (body["messages"][1]["content"][0]["type"] == "text") == labels
            schema = body["response_format"]["json_schema"]["schema"]
            result = {
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(response)}}]
            }
        assert schema["type"] == "string" and response in schema["enum"]
        return httpx.Response(200, json=result)

    return Vision(
        mode,
        "test",
        socket="/tmp/unused.sock" if mode == "llama" else "",
        transport=httpx.MockTransport(send),
        labels_only=labels,
        sliders_only=sliders,
    )


@pytest.mark.parametrize("mode", ["llama", "ollama"])
@pytest.mark.parametrize("labels", [True, False])
async def test_local_selector_cannot_change_direction_or_authorize_input(mode, labels):
    r = Rig()
    model = planner(mode, "raise Saturation", labels=labels)
    async with Session(r, model) as s:
        await s.connect([r.grant()])
        for text in (
            "Raise exposure by two",
            "Lower saturation by three",
            "Raise saturation gradually",
            "Show me saturation",
        ):
            assert not (await s.command(text)).verified
            assert not r.events
        assert (await s.command("Raise saturation by three")).verified
        assert r.items[0].value == 3 and len(r.events) == 1
        await s.command("my turn")
        await s.command("Raise saturation by one")
        assert len(r.events) == 1


def test_keep_public_hosted_schema_separate():
    with pytest.raises(ValueError):
        Vision("responses", "test", sliders_only=True)


@pytest.mark.parametrize("mode", ["llama", "ollama"])
async def test_descriptive_teaching_is_the_only_reason_to_use_the_local_model(mode):
    from aftertouch.adapters.guide import Guide

    r = Rig()
    model = Guide(planner(mode, "Saturation"))
    async with Session(r, model) as s:
        await s.connect([r.grant()])
        assert (await s.command("show me exposure")).status == "shown"
        assert not model.history
        assert (await s.command("where do I adjust the richness of colors?")).status == "shown"
        assert len(model.history) == 1 and not r.events
        assert s.actions.last_target == "Saturation"
        assert (await s.command("raise it by two")).verified
        assert len(model.history) == 1 and r.items[0].value == 2 and r.items[1].value == 0
        assert (await s.command("undo just that")).verified
        assert len(model.history) == 1 and r.items[0].value == 0
        assert model.calls == {"direct": 3, "selector": 1, "clarify": 0}


@pytest.mark.parametrize("model_name", ["guide", "rules"])
async def test_unanswered_question_retires_the_previous_pronoun(model_name):
    from aftertouch.adapters.guide import Guide
    from aftertouch.adapters.rules import Rules

    r = Rig()
    model = Guide(planner("llama", "ask")) if model_name == "guide" else Rules()
    async with Session(r, model) as s:
        await s.connect([r.grant()])
        await s.command("show me saturation")
        assert r.overlay.mark and s.actions.last_target == "Saturation"
        out = await s.command("Where is the audio delay slider?")
        assert out.status == "question"
        assert not r.overlay.mark and not s.actions.last_target
        assert not (await s.command("Raise it by two")).verified
        assert not r.events


async def test_label_selection_cannot_issue_an_operation(monkeypatch):
    from aftertouch.adapters.guide import Guide
    from aftertouch.types import Proposal

    r = Rig()
    model = Guide(planner("llama", "Saturation"))

    async def invalid(_):
        return Proposal(op=Op.ADJUST, target="Saturation", amount=1)

    monkeypatch.setattr(model.selector, "choose_label", invalid)
    async with Session(r, model) as s:
        await s.connect([r.grant()])
        assert (await s.command("Which one controls how vivid the color is?")).status == "paused"
        assert not r.events


@pytest.mark.parametrize("mode", ["llama", "ollama"])
async def test_image_classifier_can_only_return_one_local_choice(mode):
    m = planner(mode, "red", labels=False, sliders=False)
    frame = example("hello").frame
    try:
        answer = await m.classify(frame, "What is visible?", ("red", "blue"))
        assert answer == "red"
        assert m.history[-1].frame == frame.seq
        for bad in (("single",), ("red", "red"), ("red", "RED"), ("red", "\n")):
            with pytest.raises(Refused):
                await m.classify(frame, "Color?", bad)
        assert len(m.history) == 1
    finally:
        await m.close()


@pytest.mark.parametrize(
    "mode,labels,sliders",
    [("responses", False, False), ("llama", True, False), ("ollama", False, True)],
)
async def test_observer_requires_an_opted_in_local_vision_profile(mode, labels, sliders):
    m = planner(mode, "red", labels=labels, sliders=sliders)
    try:
        with pytest.raises(Refused):
            await m.classify(example("hello").frame, "What is visible?", ("red", "blue"))
        assert not m.history
    finally:
        await m.close()


def test_image_classification_does_not_disclose_unrelated_metadata():
    from aftertouch.adapters.selection import classification

    f = example("hello").frame
    choices = classification(f, "Color?", ("red", "green"), 384)
    assert "Saturation" not in choices.view.prompt
    assert f.surface.document not in choices.view.prompt
    assert choices.view.image
    for answer in ('{"op":"click"}', '"red" "blue"', '"RED"', "true", '"red\\n"'):
        with pytest.raises(ModelError):
            choices.select(answer)
