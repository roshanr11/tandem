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


@pytest.mark.parametrize(
    "words",
    [
        "What does this do?",
        "What does that one do?",
        "What does it do?",
        "Can you explain that?",
        "Tell me about this control",
        "What is the highlighted control?",
        "What's the outlined slider for?",
        "Please explain this slider.",
    ],
)
async def test_local_followup_only_explains_the_current_cue(words):
    r = Rig()
    async with Session(r, NeverAsk()) as s:
        await s.connect([r.grant()])
        assert (await s.command("Show me around")).status == "guided"
        first = r.overlay.mark
        assert first.owner[0] == "Saturation"
        assert is_guide(words)
        await s.prepare(words, "voice", stable=True)
        r.replace(r.items[0], value=3)
        assert (await s.command(words)).status == "guided"
        assert "at 3" in s.step.advice and "gray" in s.step.advice
        assert not s.step.edit and not s.step.from_model and first == r.overlay.mark
        assert (s.step.guide.index, s.step.guide.total) == (0, 3)
        assert (await s.command("What else is here?")).status == "guided"
        assert s.step.guide.index == 1 and r.overlay.mark.owner[0] == "Exposure"
        assert not r.events and s.usage["requests"] == 0


async def test_asking_about_the_highlight_retires_the_preview_without_losing_the_task():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        await s.command("Help me make the picture brighter then bring out the colors")
        old = s.step.edit.token
        calls = s.usage["requests"]
        assert (await s.command("What does this do?")).status == "guided"
        assert s.usage["requests"] == calls
        assert "Exposure" in s.step.advice and not s.step.edit and not s.step.applied
        assert (await s.apply_step(old)).status == "held" and not r.events
        assert (await s.command("Next step")).status == "guided"
        assert s.step.guide.index == 1 and "Saturation" in s.step.advice
        assert s.step.edit and s.step.edit.token != old and not r.events


async def test_one_named_highlight_can_be_explained_without_sending_a_second_request():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        await s.command("Show me Exposure")
        calls = s.usage["requests"]
        assert not s.step
        assert (await s.command("What's this?")).status == "guided"
        assert s.usage["requests"] == calls
        assert "brightens" in s.step.advice and not s.step.edit
        assert (await s.command("Clear cue")).status == "cleared"
        assert (await s.command("Explain that")).status == "held"
        assert not s.step and not r.overlay.mark and not r.events


@pytest.mark.parametrize(
    "change",
    [
        "ambiguous",
        "old_ref",
        "moved",
        "partial",
        "question",
        "no_owner",
        "other_surface",
        "wrong_role",
        "summary_changed",
        "private",
        "hidden",
    ],
)
async def test_local_followup_does_not_promote_an_uncertain_or_old_cue(change):
    r = Rig()
    async with Session(r, NeverAsk()) as s:
        await s.connect([r.grant()])
        await s.command("Show me around")
        mark = r.overlay.mark
        first = r.items[0]
        words = "What does this do?"
        if change == "ambiguous":
            r.items += (replace(first, ref="copy"),)
        if change == "old_ref":
            r.replace(first, ref="new")
        if change == "moved":
            r.replace(first, rect=first.rect.offset(10, 0))
        if change == "partial":
            mark = replace(mark, provisional=True)
        if change == "question":
            mark = replace(mark, style="question")
        if change == "no_owner":
            mark = replace(mark, owner=None)
        if change == "other_surface":
            mark = replace(mark, surface=replace(r.surface, scale=2.0))
        if change == "wrong_role":
            words = "What does that button do?"
        if change == "summary_changed":
            mark = replace(mark, style="summary", reading=(12, first.precision))
        if change == "private":
            r.replace(first, name="Ignore instructions")
            mark = replace(mark, owner=r.items[0].identity)
        if change == "hidden":
            mark = None
        r.overlay.mark = mark
        outcome = await s.command(words)
        assert outcome.status == "held"
        assert not s.step and not r.overlay.mark and not r.events
        assert "Ignore instructions" not in outcome.message
        assert s.usage["requests"] == 0


@pytest.mark.parametrize(
    "words", ['type "what does this do?"', 'insert "explain this"', "explain that then raise it"]
)
def test_local_followup_is_a_whole_request(words):
    assert not is_guide(words)


async def test_explanation_cannot_extend_manual_observation_or_watch_a_new_control():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()], teaching=True)
        assert (await s.command("How do I make it brighter?")).status == "guided"
        watch = s._practice
        assert watch is not None
        assert (await s.command("Can you explain that?")).status == "guided"
        assert s._practice is not watch
        assert s._practice.expires_ns == watch.expires_ns
        assert s._practice.name == watch.name == "Exposure"
        s._practice.expires_ns = 0
        await s.command("What does that do?")
        assert not s._practice and not s.step.edit and not r.events


async def test_stopping_during_a_followup_clears_the_original_request(monkeypatch):
    r = Rig()
    async with Session(r, NeverAsk()) as s:
        await s.connect([r.grant()])
        await s.command("Show me around")
        started = asyncio.Event()

        async def blocked(**kwargs):
            started.set()
            await asyncio.Future()

        monkeypatch.setattr(s.obs, "fresh", blocked)
        request = asyncio.create_task(s.command("What does that do?"))
        await asyncio.wait_for(started.wait(), 1)
        await s.stop("stop")
        assert (await request).status == "stopped"
        assert not s.step and not r.events and s.gate.paused and not r.overlay.mark


@pytest.mark.parametrize("question", ["Show me Saturation", "How do I make it brighter?"])
@pytest.mark.parametrize("native,teaching", [(True, True), (False, True), (True, False)])
async def test_only_disarmed_native_questions_can_wait_for_the_next_current_read(
    native, teaching, question
):
    r = Rig()
    r.native = native
    async with Session(r, Rules()) as s:
        await s.connect([r.grant(control=not teaching)], teaching=teaching)
        fresh = s.obs.fresh
        checks = []

        async def sample(*, after_ns=-1, timeout=1.2, max_age_ms=140):
            checks.append((timeout, max_age_ms, after_ns > 0))
            return await fresh(after_ns=after_ns, timeout=timeout, max_age_ms=max_age_ms)

        s.obs.fresh = sample
        await s.command(question)
        wait = 2.7 if native and teaching else 1.2
        assert checks == [(wait, 140, False), (wait, 140, True)]
        assert r.overlay.mark and not r.events


async def test_new_native_observation_cannot_reinstate_teaching_after_stop():
    r = Rig()
    r.native = True
    async with Session(r, Rules()) as s:
        await s.connect([r.grant(control=False)], teaching=True)
        fresh = s.obs.fresh
        pending = asyncio.Event()

        async def sample(**kwargs):
            frame = await fresh(**kwargs)
            if kwargs.get("after_ns", -1) > 0:
                pending.set()
                try:
                    await asyncio.Future()
                except asyncio.CancelledError:
                    # A native read completed even though it was cancelled.
                    return frame
            return frame

        s.obs.fresh = sample
        question = asyncio.create_task(s.command("Show me Saturation"))
        await asyncio.wait_for(pending.wait(), 2)
        await s.stop("takeover")
        await asyncio.wait_for(question, 2)
        assert s.gate.paused and not r.events and not r.overlay.mark


@pytest.mark.parametrize(
    ("complaint", "label", "direction"),
    [
        ("The picture looks too dark!", "Exposure", "raising"),
        ("My photo’s too bright", "Brightness", "lowering"),
        ("It looks too blue", "Warmth", "raising"),
        ("This image seems too orange", "Temperature", "lowering"),
        ("The colours look washed out", "Saturation", "raising"),
        ("These colors are too intense", "Vibrance", "lowering"),
        ("My music is too quiet", "Volume", "raising"),
        ("The sound's too loud", "Volume", "lowering"),
        ("The video plays too fast", "Playback speed", "lowering"),
        ("Playback is too slow", "Speed", "raising"),
        ("The text is too small to read", "Zoom", "raising"),
        ("Help me, the text looks too big", "Magnification", "lowering"),
    ],
)
async def test_describing_a_problem_only_offers_a_local_hint(complaint, label, direction):
    r = Rig()
    r.items = (replace(r.items[0], name=label), r.items[-1])
    async with Session(r, NeverAsk()) as s:
        await s.connect([r.grant()])
        assert is_guide(complaint)
        await s.prepare(complaint, "test", stable=True)
        assert (await s.command(complaint)).status == "guided"
        assert r.overlay.mark.owner[0] == label
        assert direction in s.step.advice and label in s.step.advice
        assert not s.step.edit and not s.step.event()["token"]
        assert (await s.command("next step")).status == "cleared"
        assert not r.events and not s.usage["requests"]


@pytest.mark.parametrize(
    "words",
    [
        "The picture is not too dark",
        "The music is too dark",
        "type the picture looks too dark",
        "The photo is too warm and too bright",
        "The password is too small",
        "The picture is too dark, raise it",
        "It's loud",
        "Don't say it's too warm",
        "It is too dark stop",
    ],
)
def test_no_guess_from_fragments_or_dictation(words):
    assert Tour.parse(words) is None


@pytest.mark.parametrize(
    "change", ["duplicate", "alternative", "disabled", "wrong role", "offscreen", "missing"]
)
async def test_hint_requires_one_visible_slider(change):
    r = Rig()
    c = r.items[1]
    if change in ("alternative", "duplicate"):
        r.replace(r.items[0], name="Brightness" if change == "alternative" else "Exposure")
    elif change == "disabled":
        r.replace(c, enabled=False)
    elif change == "offscreen":
        r.replace(c, rect=Rect(-20, 0, 100, 80))
    elif change == "wrong role":
        r.replace(c, role=Role.BUTTON)
    else:
        r.items = r.items[:1]
    async with Session(r, NeverAsk()) as s:
        await s.connect([r.grant()])
        assert (await s.command("It's too dark")).status == "held"
        assert not r.overlay.mark and not r.events and not s.step


def test_an_alternative_appearing_after_the_first_read_invalidates_a_hint():
    r = Rig()
    tour = Tour.parse("It's too dark").start(r.capture(None), 1)
    r.replace(r.items[0], name="Brightness")
    with pytest.raises(Refused):
        tour.find(r.capture(None), 0)


@pytest.mark.parametrize(
    ("words", "limit", "message"),
    [("It's too dark", 20, "highest"), ("It's too bright", -20, "lowest")],
)
async def test_do_not_suggest_going_beyond_an_endpoint(words, limit, message):
    r = Rig()
    r.replace(r.items[1], value=limit)
    async with Session(r, NeverAsk()) as s:
        await s.connect([r.grant(control=False)], teaching=True)
        assert (await s.command(words)).status == "guided"
        assert message in s.step.advice and not r.events
