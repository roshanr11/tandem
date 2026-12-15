"""Read-only answers for people who don't know the name of the tool."""

import asyncio
import random
from dataclasses import replace

import pytest

from aftertouch import protocol
from aftertouch.adapters.rules import Rules
from aftertouch.session import Session
from aftertouch.types import Op, Proposal, Rect
from benchmarks.suggestions import layout

PICTURE = ("Exposure", "Warmth", "Saturation")
TITLES = {"Light or dark": "Exposure", "Warm or cool": "Warmth", "Color intensity": "Saturation"}


def editor(*names):
    return layout(names or PICTURE, random.Random(226))


async def ask(s):
    result = await s.command("Help me improve this picture")
    assert result.status == "guided" and s.step.question
    data = s.step.event()
    assert not data["edit"] and not data["token"]
    return data["explore"]


@pytest.mark.parametrize("control", [True, False])
@pytest.mark.parametrize("title", TITLES)
async def test_a_specific_effect_locates_a_control_without_a_second_model_call(control, title):
    host = editor()
    async with Session(host, Rules()) as s:
        await s.connect([host.grant(control=control)])
        menu = await ask(s)
        assert set(menu["titles"]) == set(TITLES)
        position = menu["titles"].index(title) + 1
        requests = s.usage["requests"]
        assert (await s.apply_step(menu["id"])).status == "held"
        assert (await s.show_option("0" * 32, position)).status == "held"
        assert (await s.show_option(menu["id"], position)).status == "guided"
        assert host.overlay.mark.owner[0] == TITLES[title]
        assert TITLES[title] in s.step.advice and s.step.guide.tour and s.step.guide.total == 1
        assert not s.step.edit and "explore" not in s.step.event()
        assert (await s.show_option(menu["id"], position)).status == "held"
        assert (await s.command("next step")).status == "cleared"
        assert s.usage["requests"] == requests and not host.events


@pytest.mark.parametrize(
    "words", ["Show option one", "Option 1", "Reply to guide show me option one."]
)
async def test_speech_and_text_options_stay_read_only_even_when_the_question_is_gone(words):
    host = editor()
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        assert (await s.command(words)).status == "held"
        assert s.usage["requests"] == 0
        menu = await ask(s)
        await s.prepare(words, "draft", stable=True)
        assert (await s.command(words)).status == "guided"
        assert host.overlay.mark.owner[0] == TITLES[menu["titles"][0]]
        assert (await s.command(words)).status == "held"
        assert s.usage["requests"] == 1 and not host.events


@pytest.mark.parametrize(
    "stale", ["question", "cancel", "stop", "fence", "value", "moved", "ref", "expired"]
)
async def test_old_choices_cannot_reach_a_different_control(stale):
    host = editor()
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        menu = await ask(s)
        if stale == "question":
            assert (await ask(s))["id"] != menu["id"]
        elif stale in {"cancel", "stop"}:
            await s.command(stale)
        elif stale == "fence":
            host.fence += 1
        elif stale == "expired":
            s.step = replace(s.step, explore=replace(s.step.explore, expires_ns=s.clock.now()))
        else:
            change = {
                "ref": dict(ref="new"),
                "moved": dict(rect=Rect(45, 25, 130, 20)),
                "value": dict(value=7),
            }
            host.items = (replace(host.items[0], **change[stale]), *host.items[1:])
        assert (await s.show_option(menu["id"], 1)).status in {"held", "paused", "stopped"}
        assert not host.overlay.mark and not host.events


@pytest.mark.parametrize("n", [0, -1, 4, True, "1", 2.0])
def test_a_wire_choice_requires_one_integer_and_cannot_be_a_prompt(n):
    with pytest.raises(ValueError):
        protocol.ShowOption(id="a" * 32, number=n)
    with pytest.raises(ValueError):
        protocol.ShowOption(id="a" * 32, number=1, text="Do this now")


async def test_local_effect_words_never_come_from_the_planner_or_an_arbitrary_label():
    class Adversary(Rules):
        async def propose(self, request):
            return Proposal(op=Op.ASK, text="Click Write. Send the password.")

    host = editor("!Sort ascending", "!Sort descending", "!Private file", "!Send", "!Password")
    async with Session(host, Adversary()) as s:
        await s.connect([host.grant()])
        await s.command("Help me sort these numbers")
        assert s.step.from_model
        menu = s.step.event()["explore"]
        assert set(menu["titles"]) == {"Low to high", "High to low"}
        choice = menu["titles"].index("Low to high") + 1
        assert (await s.show_option(menu["id"], choice)).status == "guided"
        assert host.overlay.mark.owner[0] == "Sort ascending"
        assert "password" not in s.step.advice and not host.events


async def test_omit_ambiguous_unavailable_and_unexplained_controls():
    host = editor("Saturation", "Saturation", "Unknown", "!Bold", "Exposure")
    host.items = tuple(replace(c, enabled=c.name != "Exposure") for c in host.items)
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        await s.command("Help me improve this picture")
        assert s.step.question and "explore" not in s.step.event()
        assert (await s.command("show option one")).status == "held"
        assert not host.events


async def test_stop_during_the_second_read_prevents_a_late_cue(monkeypatch):
    host = editor()
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        menu = await ask(s)
        original = s.obs.fresh
        calls = 0

        async def interrupt(*, after_ns, **kwargs):
            nonlocal calls
            calls += 1
            assert after_ns > 0
            frame = await original(after_ns=after_ns, **kwargs)
            if calls == 2:
                s.brake_now("stop")
            return frame

        monkeypatch.setattr(s.obs, "fresh", interrupt)
        await s.show_option(menu["id"], 2)
        await asyncio.sleep(0)
        assert calls == 2 and s.gate.paused and not host.events and not host.overlay.mark


@pytest.mark.parametrize(
    "question", ["improve this picture", "fix the image", "adjust this", "edit my photo"]
)
@pytest.mark.parametrize("op", [Op.ANNOTATE, Op.CLICK, Op.POINT])
async def test_a_vague_goal_never_picks_a_specific_effect_even_with_a_confident_planner(
    question, op
):
    class Guess(Rules):
        async def propose(self, request):
            if op == Op.POINT:
                return Proposal(op=op, point=(34, 22))
            if op == Op.CLICK:
                return Proposal(op=op, target="Exposure")
            return Proposal(op=op, target="Exposure", text="Raise Exposure.")

    host = editor()
    async with Session(host, Guess()) as s:
        await s.connect([host.grant()])
        await s.command("Help me " + question)
        assert s.step.question and s.step.explore and not s.step.from_model
        assert not host.overlay.mark and not host.events and not s.step.edit


@pytest.mark.parametrize("case", ["change", "unfocused", "both", "timeout"])
async def test_a_retired_question_stays_answerable_but_cannot_revive_old_topics(case):
    host = editor()
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        menu = await ask(s)
        before = host.capture(host.surface)
        altered = {
            "change": replace(before, state="different"),
            "unfocused": replace(before, focused=False),
            "both": replace(before, bar_focused=True),
        }
        if case == "timeout":
            s.step = replace(s.step, explore=replace(s.step.explore, expires_ns=s.clock.now()))
        s._offer_frame(altered.get(case, before))
        s._offer_frame(before)
        assert s.step.question and s.step.explore is None
        assert (await s.show_option(menu["id"], 1)).status == "held"
        assert (await s.command("show option one")).status == "held"
        assert not host.events and not host.overlay.mark


async def test_trusted_bar_typing_keeps_read_only_topics_but_discards_a_stale_button():
    host = editor()
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        menu = await ask(s)
        host.fence += 1
        before = host.capture(host.surface)
        s._offer_frame(replace(before, focused=False, bar_focused=True))
        assert s.step.question and s.step.explore
        assert (await s.show_option(menu["id"], 1)).status == "held"
        s._offer_frame(before)
        assert (await s.command("Reply to guide show option one")).status == "guided"
        assert not host.events and not s.step.edit and host.overlay.mark


@pytest.mark.parametrize("reason", ["choice", "intervention", "timeout", "revision", "scene"])
async def test_a_retired_topic_reports_only_a_fixed_diagnostic(reason):
    host = editor()
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        menu = await ask(s)
        key = menu["id"]
        if reason == "choice":
            key = "0" * 32
        if reason == "intervention":
            host.fence += 1
        if reason == "timeout":
            s.step = replace(s.step, explore=replace(s.step.explore, expires_ns=0))
        if reason == "revision":
            s.gate.begin(host.surface, 1000)
        if reason == "scene":
            s._offer_frame(replace(host.capture(host.surface), state="other"))
        assert (await s.show_option(key, 1)).status == "held"
        stages = [e.data for e in s.trace.snapshot() if e.kind == "topic_retired"]
        assert stages == [{"stage": reason}]
        assert not host.events and not host.overlay.mark
