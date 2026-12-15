"""Plain language can point to a verified tool. It never authorizes it."""

import random

import pytest

from aftertouch.adapters.rules import Rules
from aftertouch.session import Session
from benchmarks.suggestions import layout


def sheet(*buttons):
    return layout(tuple("!" + name for name in buttons), random.Random(9))


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("How do I add these up?", "Sum"),
        ("How do I get a total?", "Sum"),
        ("How can I add this column up?", "Sum"),
        ("How do I add these numbers together?", "Sum"),
        ("How do I find the total for this column?", "Sum"),
        ("How do I turn these into a graph?", "Chart..."),
        ("How can I make a pie chart?", "Chart..."),
        ("How do I show these as percentages?", "Percentage"),
        ("How do I make this look like money?", "Accounting"),
        ("Help me show more decimal places", "Increase Precision"),
        ("Help me show fewer digits after the decimal", "Decrease Precision"),
        ("How can I put commas in large numbers?", "Thousands Separator"),
    ],
)
async def test_point_out_a_worksheet_tool(question, expected):
    sets = [
        ("Sum", "Chart...", "Sort Ascending", "Sort Descending", "Bold"),
        (
            "Accounting",
            "Percentage",
            "Thousands Separator",
            "Increase Precision",
            "Decrease Precision",
        ),
    ]
    host = sheet(*next(group for group in sets if expected in group))
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        assert (await s.command(question)).status == "guided"
        assert host.overlay.mark and host.overlay.mark.owner[0] == expected
        assert expected in s.step.advice and not s.step.edit and not host.events


@pytest.mark.parametrize(
    "question",
    [
        "How do I see a total eclipse?",
        "How do I find the average?",
        "How do I see the total number of people?",
        "How do I freeze the top row?",
        "How do I turn this into a graph or add these up?",
        "How do I stop it from showing the total on screen?",
        "How do I show exactly two decimal places?",
        "How do I delete all of the rows?",
    ],
)
async def test_no_invented_formula_range_or_location(question):
    host = sheet("Sum", "Chart...", "Increase Precision", "Decrease Precision")
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        await s.command(question)
        assert host.overlay.mark is None
        assert not (s.step and s.step.edit) and not host.events


@pytest.mark.parametrize(
    ("labels", "question", "expected"),
    [
        (
            ("Bold", "Sum", "Sort Ascending", "Sort Descending", "Chart..."),
            "Help me sort these numbers",
            {"High to low", "Low to high"},
        ),
        (
            ("Sum", "Percentage", "Accounting", "Thousands Separator", "Chart..."),
            "Help me format the numbers",
            {"Money", "Percent", "Group digits"},
        ),
        (
            ("Sum", "Chart...", "Increase Precision", "Decrease Precision", "Italic"),
            "How do I show two decimal places?",
            {"More decimals", "Fewer decimals"},
        ),
        (
            ("Sum", "Chart...", "Rotate left", "Rotate right", "Bold"),
            "Help me rotate this",
            {"Turn left", "Turn right"},
        ),
    ],
)
async def test_question_offers_relevant_effects_with_no_step_budget_for_selection(
    labels, question, expected
):
    host = sheet(*labels)
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        await s.command(question)
        menu = s.step.event()["explore"]
        assert set(menu["titles"]) == expected and not host.events
        assert not host.overlay.mark
        assert (await s.show_option(menu["id"], 1)).status == "guided"
        assert host.overlay.mark and not s.step.edit
        assert s.usage["requests"] == 1 and not host.events


async def test_one_visible_direction_is_not_enough():
    host = sheet("Bold", "Sum", "Sort Ascending", "Chart...")
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        await s.command("Help me sort these numbers")
        assert s.step.question and "explore" not in s.step.event()
        assert not host.overlay.mark and not host.events


def headings(count=54):
    from dataclasses import replace

    from PIL import Image

    from aftertouch.adapters.base import Request
    from aftertouch.types import Rect

    host = sheet("Sum", *(f"Shape {i}" for i in range(count - 1)))
    frame = host.capture(None)
    frame = replace(
        frame,
        surface=replace(frame.surface, bounds=Rect(0, 0, 480, 3200)),
        mode="labels",
        image=Image.new("RGB", (1, 1)),
        digest="",
    )
    return Request("add these up", frame, guided=True, learn=True)


def test_larger_menu_is_only_for_headings_with_no_image_and_no_digest():
    from dataclasses import replace

    from PIL import Image

    from aftertouch.adapters.wayfinding import menu
    from aftertouch.types import Op

    request = headings(64)
    offered = menu(request)
    assert offered and len(offered.choices) == 65
    assert all(c.op in (Op.ANNOTATE, Op.ASK) for c in offered.choices.values())
    assert not offered.view.image and not menu(headings(65))
    assert not menu(replace(request, guided=False))
    for changes in [
        dict(digest="not-empty"),
        dict(image=Image.new("RGB", (120, 65))),
        dict(mode="ax"),
    ]:
        assert not menu(replace(request, frame=replace(request.frame, **changes)))
    for name in ("Sum", "Password", "Post", "Save", "Apply"):
        controls = tuple(
            replace(c, name=name) if c.name == "Shape 1" else c for c in request.frame.controls
        )
        assert not menu(replace(request, frame=replace(request.frame, controls=controls)))


def test_known_answer_preserves_context_and_unknown_goals_for_the_planner():
    from dataclasses import replace

    from aftertouch.adapters.wayfinding import known_answer, menu
    from aftertouch.types import Op

    request = headings()
    options = menu(request)
    assert options
    assert known_answer(request, options) == options.choices["Sum"]
    for change in [
        dict(instruction="draw a rectangle"),
        dict(instruction="type add these up"),
        dict(guided=False),
        dict(partial=True),
        dict(history=("Earlier goal: make a chart",)),
    ]:
        assert not known_answer(replace(request, **change), options)
    for words in [
        "sort these numbers",
        "show two decimal places",
        "round to 3 decimals",
        "show one digit after the decimal point",
        "don't add these up",
    ]:
        assert known_answer(replace(request, instruction=words), options).op == Op.ASK


@pytest.mark.parametrize("target", ["Format", "Increase Precision", "Decrease Precision"])
async def test_a_set_precision_is_not_a_direction_even_if_a_planner_guesses(target):
    from aftertouch.types import Op, Proposal

    class Guess(Rules):
        async def propose(self, request):
            return Proposal(op=Op.ANNOTATE, target=target)

    host = sheet("Format", "Increase Precision", "Decrease Precision", "Sum")
    async with Session(host, Guess()) as s:
        await s.connect([host.grant()])
        result = await s.command("How do I display this to 2 decimal places?")
        assert result.status == "guided"
        assert not host.overlay.mark and not host.events
        assert s.step.question and not s.step.edit
        assert set(s.step.event()["explore"]["titles"]) == {"More decimals", "Fewer decimals"}


@pytest.mark.parametrize(
    "words, expected",
    [
        ("put the cheapest jacket at the top", "Sort ascending"),
        ("show the most expensive items first", "Sort descending"),
        ("sort these invoices by price", ""),
        ("sort the entries", ""),
        ("sort by account", ""),
        ("sort all the orders by date", ""),
        ("arrange the paragraphs by length", ""),
        ("reorder the names by score", ""),
    ],
)
async def test_a_sort_key_does_not_determine_direction(words, expected):
    host = sheet("Sort ascending", "Sort descending", "Sum", "Bold")
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        await s.command("How do I " + words)
        if expected:
            assert host.overlay.mark.owner[0] == expected
        else:
            assert not host.overlay.mark and s.step.question
            assert set(s.step.explore.titles) == {"Low to high", "High to low"}
        assert not host.events and not s.step.edit


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("make the number 2 sit below the line", "Subscript"),
        ("put a line below the label", "Underline"),
        ("draw a straight line", "Line"),
        ("find the button for making an oval", "Ellipse"),
    ],
)
async def test_generic_nouns_do_not_win_over_a_specific_effect(query, expected):
    host = sheet("Subscript", "Underline", "Button", "Ellipse", "Line")
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        await s.command("How do I " + query)
        assert host.overlay.mark.owner[0] == expected
        assert not host.events and not s.step.edit


def test_ambiguous_nouns_on_a_labels_only_toolbar_cannot_justify_a_highlight():
    from dataclasses import replace

    from aftertouch.guidance import mismatch
    from aftertouch.types import Op, Proposal, Role

    frame = headings().frame
    for label, role, goal, exact in [
        ("Button", Role.BUTTON, "find a button for equations", "show me the button tool"),
        ("List", Role.BUTTON, "make a list of receipts", "list"),
        ("Line", Role.BUTTON, "put a small letter below the line", "draw a line"),
        ("Statistics", Role.MENU, "average these ages", "show me the statistics menu"),
        ("Format", Role.MENU, "round to 2 decimals", "format"),
    ]:
        tool = replace(frame.controls[0], role=role, name=label)
        changed = replace(frame, controls=(tool, *frame.controls[1:]))
        p = Proposal(op=Op.ANNOTATE, target=label)
        assert mismatch(goal, p, tool, changed)
        assert not mismatch(exact, p, tool, changed)


async def test_an_unrelated_goal_keeps_the_answer_open_on_a_crowded_toolbar():
    from dataclasses import replace

    from PIL import Image

    host = sheet("Sum", "Percentage", "Accounting", "Chart...", "Bold")
    capture = host.capture
    host.capture = lambda surface: replace(
        capture(surface), mode="labels", image=Image.new("RGB", (1, 1)), digest=""
    )
    async with Session(host, Rules()) as s:
        await s.connect([host.grant()])
        await s.command("How do I freeze the first row?")
        assert s.step.question and not s.step.explore
        assert not host.events and not host.overlay.mark
        await s.command("Reply to guide show these as percentages")
        assert host.overlay.mark.owner[0] == "Percentage" and not host.events
