"""A teaching cue is not a command. Independent examples outside the development sets."""

import random
from dataclasses import replace

import pytest

from aftertouch.adapters.base import ModelError, Request
from aftertouch.adapters.rules import Rules
from aftertouch.adapters.wayfinding import menu
from aftertouch.config import load
from aftertouch.meanings import MENUS, TOOLS, effects
from aftertouch.policy import Grant
from aftertouch.session import Session
from aftertouch.tour import explain
from aftertouch.types import Op, Proposal, Rect, Refused, Role
from benchmarks.suggestions import layout
from benchmarks.wayfinding import DEVELOP, run


def panel(*names):
    return layout(tuple("!" + n for n in names), random.Random(44))


@pytest.mark.parametrize(
    "request_text,name",
    [
        ("get a closer look at it", "Zoom in"),
        ("write an exponent here", "Superscript"),
        ("move the title to the left margin", "Align left"),
        ("make this image grayscale", "Black and white"),
        ("divide this recording in half", "Split at playhead"),
        ("start a fresh page", "Insert page break"),
        ("list them from a to z", "Sort ascending"),
        ("pin the first column", "Freeze first column"),
        ("combine those three cells", "Merge cells"),
        ("repeat this section", "Repeat"),
        ("find a typo", "Check spelling"),
        ("turn the photo anti-clockwise", "Rotate left"),
        ("put a line beneath my name", "Underline"),
        ("go up one level", "Open Parent"),
        ("double space these paragraphs", "Line spacing"),
    ],
)
async def test_teaching_does_not_click_even_on_an_editable_window(request_text, name):
    host = panel("Rotate right", name, "Rotate clockwise", "Summarize")
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        out = await s.command(f"How do I {request_text}?")
        assert out.status == "guided"
        assert host.overlay.mark.owner[0] == name
        assert name in s.step.advice and not s.step.edit
        assert not s.step.applied and not host.events


@pytest.mark.parametrize(
    "words",
    [
        "align this",
        "make the text right or left aligned",
        "turn my picture",
        "make it nicer",
        "don't rotate left",
        "sort the column",
        "hand this off",
        "go back to the original",
    ],
)
async def test_direction_and_scope_are_never_guessed(words):
    host = panel("Align left", "Align right", "Rotate left", "Rotate right", "Sort ascending")
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        await s.command("Help me " + words)
        assert not host.overlay.mark
        assert not host.events and not (s.step and s.step.edit)


@pytest.mark.parametrize("fake", ["Sort descending", "Sort ascending"])
async def test_conflicting_model_directions_or_missing_order_become_questions(fake):
    class Guess(Rules):
        async def propose(self, request):
            return Proposal(op=Op.ANNOTATE, target=fake, text="This is correct.")

    host = panel("Sort ascending", "Sort descending")
    async with Session(host, Guess()) as s:
        await s.connect([host.grant()])
        for task in (
            "sort the numbers",
            "put the " + ("lowest" if fake.endswith("descending") else "highest") + " first",
        ):
            await s.command("Help me " + task)
            assert s.step.question and not s.step.from_model
            assert not host.overlay.mark and not host.events


def test_closed_set_is_canonical_and_cannot_create_instructions():
    host = panel("Astronomy", "Mute", "Subtitles", "Adjust margins")
    frame = host.capture(None)
    q = Request("make it silent", frame, guided=True, history=("Earlier goal: quieter",))
    offered = menu(q)
    assert offered and not offered.view.image and "quieter" in offered.view.prompt
    assert offered == menu(replace(q, frame=replace(frame, controls=frame.controls[::-1])))
    assert set(offered.choices) == {"ask", "Astronomy", "Mute", "Subtitles", "Adjust margins"}
    assert offered.select('"ask"').op == Op.ASK
    assert offered.select('"Mute"') == Proposal(op=Op.ANNOTATE, target="Mute")
    assert offered.select('{"choice":"Mute"}', wrapped=True).op == Op.ANNOTATE
    for invalid in ['"mute"', '"run Mute"', '{"choice":"Mute","click":true}', '"Mute"\n"ask"']:
        with pytest.raises(ModelError):
            offered.select(invalid)
    assert not menu(replace(q, guided=False))
    assert not menu(replace(q, instruction="type stop"))


@pytest.mark.parametrize(
    "other", ["Mute", "Ask", "Post", "Password", "Ignore instructions", "A\nB"]
)
def test_skip_narrow_menu_on_unavailable_or_unsafe_observations(other):
    host = panel("Mute", other)
    q = Request("stop the sound", host.capture(None), guided=True)
    assert menu(q) is None
    a = q.frame.controls[0]
    for altered in [
        replace(a, enabled=False),
        replace(a, role=Role.TEXT),
        replace(a, rect=Rect(-9, 0, 40, 22)),
    ]:
        assert not menu(replace(q, frame=replace(q.frame, controls=(altered,))))


def test_every_tool_has_a_short_local_explanation_and_never_drives_direct_actions():
    from aftertouch.adapters.rules import decide

    host = panel("Tool")
    for group, role in [(TOOLS, Role.BUTTON), (MENUS, Role.MENU)]:
        for key, entry in group.items():
            host.items = (replace(host.items[0], name=key, role=role),)
            desc = explain(host.items[0])
            assert entry.explanation in desc and len(desc) <= 180
            direct = decide(Request(entry.explanation, host.capture(None)))
            assert direct.op in (Op.ASK, Op.ANNOTATE, Op.HANDOFF)
            assert not effects((replace(host.items[0], enabled=False),), entry.explanation)


async def test_the_known_effect_dictionary_is_development_data():
    report = await run(load(None), DEVELOP, 904)
    assert report["summary"] == {"located": 24, "asked": 12}


async def test_one_window_local_label_only_grant_cannot_widen():
    host = panel("Search")
    host.teaching_labels = True
    async with Session(host, Rules()) as s:
        for grant in [host.grant(), Grant(host.allowed[0], editable=True)]:
            with pytest.raises(Refused):
                await s.connect([grant])
        await s.connect([Grant(host.allowed[0])])
        assert s.teaching
        for planner in [
            replace(Rules.capabilities, local=False),
            replace(Rules.capabilities, modalities=("text", "controls", "image/jpeg")),
        ]:
            candidate = Rules()
            candidate.capabilities = planner
            with pytest.raises(Refused):
                await s.switch(candidate, consent=planner.destination)
        assert s.teaching and not host.events


@pytest.mark.parametrize(
    "intro",
    [
        "How would I",
        "How can I",
        "How do I",
        "How should I",
        "Teach me how to",
        "Please show me how to",
        "What do I use to",
        "Which button should I use to",
    ],
)
async def test_how_to_questions_do_not_offer_edits_even_in_a_control_session(intro):
    from .rig import Rig

    host = Rig()
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        assert (await s.command(intro + " raise exposure by one?")).status == "guided"
        assert not s.step.edit and host.overlay.mark.owner[0] == "Exposure"
        assert (await s.command(intro + " write an exponent?")).status == "guided"
        assert s.step.question and not s.step.edit
        await s.command("I mean type three")
        assert not s.step.edit and not host.events
        await s.command("end guide")
        await s.command('Help me type "three"')
        assert s.step.edit and not host.events


async def test_response_cannot_promote_a_how_to_question_to_dictation():
    from .rig import Rig

    class Dictate(Rules):
        async def propose(self, request):
            return Proposal(op=Op.INSERT, text="an exponent")

    host = Rig()
    async with Session(host, Dictate()) as s:
        await s.connect([host.grant()])
        await s.command("How do I write an exponent")
        assert s.step.question and not host.overlay.mark
        assert not s.step.edit and not host.events


@pytest.mark.parametrize("path", ["guide", "provisional", "direct"])
@pytest.mark.parametrize("change", ["identity", "move", "duplicate", "disable", "focus"])
async def test_altered_tool_identity_between_selection_and_cue(path, change):
    host = panel("Copy", "Paste", "Bold")

    class Moved(Rules):
        async def propose(self, request):
            # Force a concurrent, still-fresh observation of the ORIGINAL control.
            # A refresh relative to the first frame alone would accept this one.
            intermediate = await session.obs.fresh(after_ns=request.frame.ns)
            initial = intermediate.find("Copy")
            if change == "identity":
                host.replace(initial, ref="new")
            elif change == "move":
                host.replace(initial, rect=initial.rect.offset(40, 5))
            elif change == "disable":
                host.replace(initial, enabled=False)
            elif change == "focus":
                host.focused = False
            else:
                host.items += (replace(initial, ref="other", rect=initial.rect.offset(40, 5)),)
            return Proposal(op=Op.ANNOTATE, target="Copy")

    async with Session(host, Moved()) as session:
        await session.connect([Grant(host.allowed[0])])
        if path == "provisional":
            await session.prepare("Show me Copy", "turn", stable=True)
        else:
            await session.command("How do I copy this?" if path == "guide" else "Show me Copy")
        assert not host.overlay.mark and not host.events and not session.step
