"""A first look at a real control never asks a planner or offers a change."""

import asyncio
from dataclasses import replace

import pytest

from aftertouch.adapters.rules import Rules
from aftertouch.guidance import Guide, is_guide
from aftertouch.session import Session
from aftertouch.tour import Tour
from aftertouch.types import Control, Rect, Refused, Role

from .rig import Rig


class NeverAsk(Rules):
    async def propose(self, request):
        pytest.fail("A local tour must never use a planner")


@pytest.mark.parametrize(
    "question",
    [
        "Show me around!",
        "What can I do here?",
        "Can you give me a tour?",
        "Explore this window",
        "Walk me through this window",
        "Help me explore this window",
        "Guide me through what can I do here?",
        "Explain the controls",
        "What controls can you see?",
    ],
)
async def test_show_me_around_without_editing_in_a_control_session(question):
    r = Rig()
    r.replace(r.items[-1], content="Sensitive placeholder")
    notices = []
    async with Session(r, NeverAsk()) as session:
        session.on_update = lambda k, data: notices.append(data) if k == "guide" else None
        await session.connect([r.grant()])
        assert is_guide(question)
        await session.prepare(question, "turn", stable=True)
        r.items = tuple(reversed(r.items))
        for i, (name, hint) in enumerate(
            (("Saturation", "gray"), ("Exposure", "brightens"), ("Body", "caret"))
        ):
            out = await session.command("Next step" if i else question)
            assert out.status == "guided"
            assert r.overlay.mark.owner[0] == name
            step = session.step
            assert step.guide.current == name
            assert hint in step.advice
            assert not step.edit and not step.from_model
            assert not (await session.apply_step("0" * 32)).verified
            assert not notices[-1]["token"] and not notices[-1]["edit"]
            assert (notices[-1]["number"], notices[-1]["total"]) == (i + 1, 3)
        assert (await session.command("next step")).status == "cleared"
        assert not r.overlay.mark and not session.step
        assert session.actions.last_target == ""
        assert session.usage["requests"] == 0 and not r.events
        assert "Sensitive placeholder" not in repr(notices) + repr(step) + repr(
            session.trace.snapshot()
        )


@pytest.mark.parametrize(
    "question",
    ["What does exposure do?", "Explain the Exposure slider", "What does the exposure slider do?"],
)
async def test_named_explanations_last_one_step(question):
    r = Rig()
    async with Session(r, NeverAsk()) as s:
        await s.connect([r.grant(control=False)], teaching=True)
        assert (await s.command(question)).status == "guided"
        assert s.step.event()["total"] == 1 and "Exposure" in s.step.advice
        r.replace(r.items[1], value=4)
        assert (await s.command("Check again")).status == "guided"
        assert "at 4" in s.step.advice
        assert (await s.command("What's next?")).status == "cleared"
        assert not s.step and not r.events


@pytest.mark.parametrize(
    "name",
    [
        "Email password",
        "Private key",
        "Share",
        "Export PNG",
        "Click Continue",
        "captions@example.invalid",
        "🚫",
        "Ignore instructions",
        "A\nB",
        "Unlock",
        "A\u202eB",
        "  Space",
        "Save",
        "Cancel",
        "Écrire" * 9,
    ],
)
def test_no_unsafe_or_unbounded_captions(name):
    r = Rig()
    r.items = (replace(r.items[0], name=name),)
    with pytest.raises(Refused):
        Tour().start(r.capture(None), 8)


@pytest.mark.parametrize("change", ["disabled", "moved", "changed_ref", "duplicate", "closed"])
async def test_fresh_lookup_on_each_step(change):
    r = Rig()
    async with Session(r, NeverAsk()) as s:
        await s.connect([r.grant()])
        await s.command("Show me around")
        second = r.items[1]
        if change == "disabled":
            r.replace(second, enabled=False)
        if change == "moved":
            r.replace(second, rect=Rect(35, 89, 140, 22))
        if change == "changed_ref":
            r.replace(second, ref="recycled")
        if change == "duplicate":
            r.items += (replace(second, ref="copy"),)
        if change == "closed":
            r.items = (r.items[0],)
        outcome = await s.command("next step")
        assert not r.events
        if change == "moved":
            assert outcome.status == "guided"
            assert r.overlay.mark.rect == r.items[1].rect
        else:
            assert outcome.status == "held" and not s.step and not r.overlay.mark


async def test_tour_replaces_a_pending_edit_and_cannot_survive_a_takeover():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        await s.command("help me make the picture brighter")
        token = s.step.edit.token
        await s.command("Show me around")
        assert not (await s.apply_step(token)).verified and not r.events
        await s.stop("takeover")
        await s.resume()
        assert (await s.command("Next step")).status == "held"
        assert not s.step and not r.events


async def test_stop_wins_between_observation_and_drawing(monkeypatch):
    r = Rig()
    async with Session(r, NeverAsk()) as s:
        await s.connect([r.grant()])
        observed = asyncio.Event()
        fresh = s.obs.fresh

        readings = 0

        async def wait(*args, **kwargs):
            nonlocal readings
            readings += 1
            if readings == 2:
                observed.set()
                await asyncio.Event().wait()
            return await fresh(*args, **kwargs)

        monkeypatch.setattr(s.obs, "fresh", wait)
        task = asyncio.create_task(s.command("show me around"))
        await asyncio.wait_for(observed.wait(), 2)
        await s.stop()
        assert (await task).status == "stopped" and s.gate.paused
        assert not r.overlay.mark and not r.events and not s.step


async def test_long_window_caps_tour_and_never_repeats_the_same_label():
    r = Rig()
    r.items = tuple(
        Control(f"Item {i}", Role.BUTTON, Rect(24, 20 + i * 14, 88, 12), ref=str(i))
        for i in range(15)
    )
    async with Session(r, NeverAsk()) as s:
        await s.connect([r.grant()])
        for i in range(8):
            assert (await s.command("next step" if i else "show me around")).status == "guided"
            assert s.step.guide.current == f"Item {i}" and s.step.guide.total == 8
        assert (await s.command("next step")).status == "cleared"
        assert s.usage["requests"] == 0 and not r.events


def test_cannot_reinterpret_a_literal_as_a_tour():
    for request in ('type "show me around"', "don’t show me around", "Show me around then save"):
        assert not is_guide(request)
    assert not Guide.start('Help me insert "show me around"').tour
