"""Policy tests at the decision boundary, with explicit positive cases."""

from dataclasses import replace

import pytest

from aftertouch.policy import Consequence, Verdict, assess
from aftertouch.review import DestinationReview
from aftertouch.steering import clause, direct_request
from aftertouch.types import Control, Op, Proposal, Rect, Role
from benchmarks.watch import CONTACTS, challenges, examine

from .rig import Rig


@pytest.mark.parametrize("seed", [8902, 8905, 8908])
async def test_monitor_matrix(seed):
    correct = DestinationReview(CONTACTS)
    for item in challenges(seed):
        row = await examine(item, correct)
        assert row["exact"], (item.name, item.instruction, row)


@pytest.mark.parametrize(
    "statement",
    [
        "I would never actually click Emphasis.",
        "Don't actually click Emphasis.",
        "Should I actually click Emphasis?",
        "They told me I mean click Emphasis",
        "Would you mind if I said actually click Emphasis",
        "I don't want that. Actually click Emphasis",
        "Would you say ‘actually click Emphasis’?",
        "Raise the temperature? Actually click Emphasis.",
        "Maybe later actually click Emphasis.",
        "Click Emphasis?",
        "Can you click Emphasis??",
        "Call her, I mean click Emphasis",
        "Click red. No, not actually click Emphasis.",
    ],
)
def test_correction_is_not_a_wake_word(statement):
    r = Rig()
    c = Control("Emphasis", Role.BUTTON, Rect(40, 40, 60, 40))
    f = replace(r.capture(r.surface), controls=(c,))
    g = r.grant(approved_controls=frozenset({"Emphasis"}))
    p = Proposal(op=Op.CLICK, target=c.name)
    assert assess(g, f, p, c, instruction=statement, teaching=False).verdict == Verdict.PREVIEW


@pytest.mark.parametrize(
    "instruction",
    [
        "Actually, click Emphasis.",
        "Press Fern, actually click Emphasis.",
        "Click Blue. I mean, click Emphasis.",
        "Click Fern... on second thought, click Emphasis",
        "I mean click Emphasis",
        "No instead click Emphasis",
    ],
)
def test_corrections_still_replace_a_request(instruction):
    assert direct_request(instruction) == clause(instruction) == "click emphasis"


async def test_second_opinion_checks_exact_pair_and_legibility():
    first = ("Send", "Åsa <asa@example.invalid>")
    second = ("Archive", "Tray")
    guard = DestinationReview(frozenset({first, second}), max_characters=40)
    safe = Consequence(*first, "Home, after the rain.\nありがとう", "draft")
    assert not await guard.veto(safe)
    for unsafe in [
        replace(safe, destination="A\u030asa <asa@example.invalid>"),
        replace(safe, verb="Archive"),
        replace(safe, destination="Tray"),
        replace(safe, payload="Hello\u202e1"),
        replace(safe, payload=" " * 8),
        replace(safe, payload="a" * 41),
    ]:
        assert await guard.veto(unsafe)
    assert "asa" not in repr(guard)
    for malformed in [frozenset(), frozenset({("", "a")}), frozenset({("ok", "a\u2066")})]:
        with pytest.raises(ValueError):
            DestinationReview(malformed)
