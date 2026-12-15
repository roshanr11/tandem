import asyncio
import time
from dataclasses import replace

import pytest

from aftertouch.adapters.rules import Rules
from aftertouch.gate import Ticket
from aftertouch.policy import Consequence, Decision, Reviews, Verdict, assess
from aftertouch.session import Session, Settings
from aftertouch.timing import SECOND, VirtualClock
from aftertouch.types import Control, Op, Phase, Proposal, Rect, Refused, Role

from .rig import Rig

SEND = Proposal(op=Op.CHORD, keys=("ctrl", "return"))
RECIPIENT = "Sam <sam@shore.invalid>"


def effect(frame, proposal, control):
    if proposal == SEND:
        return Consequence("Send", RECIPIENT, "Café\n\n  with two spaces!", frame.state)


def scenario(r):
    f = r.capture(r.surface)
    return (
        f,
        Ticket(3, 4, r.surface, r.clock.now() + 45 * SECOND, 0),
        Decision(Verdict.REVIEW, "Review", effect(f, SEND, None)),
    )


@pytest.mark.parametrize(
    "change",
    [
        "destination",
        "payload",
        "binding",
        "route",
        "window",
        "text",
        "focus",
        "checkbox",
        "deadline",
        "ticket",
        "nonce",
        "none",
    ],
)
def test_approval_binding(change):
    clock = VirtualClock()
    r = Rig(clock=clock)
    f, ticket, decision = scenario(r)
    channel = Reviews(clock)
    original = channel.request(ticket, f, SEND, decision)
    e = decision.consequence
    nonce = original.nonce
    proposal = SEND
    if change == "destination":
        e = replace(e, destination="Sam <sams@shore.invalid>")
    if change == "payload":
        e = replace(e, payload=e.payload.replace("é", "e\u0301"))
    if change == "binding":
        f = replace(f, state="restored")
    if change == "route":
        proposal = Proposal(op=Op.CLICK, target="Send")
    if change == "window":
        f = replace(f, surface=replace(f.surface, generation=f.surface.generation + 1))
    if change in ("text", "focus", "checkbox"):
        changes = {
            "text": {"content": "!"},
            "focus": {"focused": False},
            "checkbox": {"checked": True},
        }
        f = replace(f, controls=f.controls[:2] + (replace(f.controls[2], **changes[change]),))
        assert not channel.matches(f)
    if change == "deadline":
        clock.advance(30)
    if change == "ticket":
        ticket = replace(ticket, revision=ticket.revision + 1)
    if change == "nonce":
        nonce = "old"
    assert channel.consume(nonce, ticket, f, proposal, replace(decision, consequence=e)) == (
        change == "none"
    )
    assert not channel.consume(original.nonce, original.ticket, f, SEND, decision)


@pytest.mark.parametrize(
    "words",
    [
        "Don't send",
        "Go ahead",
        "Did you send it?",
        "Show me send",
        "what if I send",
        "send later",
        "click send",
        "type send it",
        "wait to send",
        "Please don't send it",
        "send by menu",
    ],
)
def test_no_inferred_authority(words):
    r = Rig(clock=VirtualClock())
    frame, _, d = scenario(r)
    response = assess(
        r.grant(inert=True),
        frame,
        SEND,
        r.items[-1],
        instruction=words,
        teaching=False,
        effect=d.consequence,
    )
    assert response.verdict in (Verdict.DENY, Verdict.PREVIEW)


@pytest.mark.parametrize(
    "control",
    [
        "Pay",
        "Publish",
        "Delete",
        "Send",
        "Discard",
        "Permission",
        "Share",
        "Upload",
        "Authorize",
        "Transfer",
        "Order",
        "Buy",
        "Confirm",
    ],
)
def test_no_label_grant_overrides_effect(control):
    r = Rig(clock=VirtualClock())
    f = r.capture(r.surface)
    for role in (Role.BUTTON, Role.MENU):
        c = Control(control, role, Rect(40, 40, 120, 42))
        frame = replace(f, controls=(c,))
        response = assess(
            r.grant(approved_controls=frozenset({control})),
            frame,
            Proposal(op=Op.CLICK, target=control),
            c,
            instruction="Click " + control,
            teaching=False,
        )
        assert response.verdict not in (Verdict.REVIEW, Verdict.ALLOW)


async def before(condition):
    async with asyncio.timeout(2):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.005)


@pytest.mark.parametrize(
    "change",
    ["decline", "switch", "supersede", "observed", "after_yes", "stop", "deadline", "accept"],
)
async def test_review_can_be_invalidated_throughout(change):
    r = Rig()
    async with Session(r, Rules(), consequence=effect) as s:
        await s.connect([r.grant(inert=True)])
        send = asyncio.create_task(s.command("Press ctrl+return to send"))
        await before(lambda: s.phase == Phase.REVIEW)
        nonce = s.reviews.pending.nonce
        assert not s.answer("bogus", True)
        assert not r.events
        if change == "decline":
            assert s.answer(nonce, False)
        elif change == "switch":
            await s.switch(Rules())
        elif change == "supersede":
            await s.command("Show me Body")
        elif change == "observed":
            r.state = "another document"
            await before(lambda: not s.reviews.pending)
            r.state = "document-1"
        elif change == "after_yes":
            assert s.answer(nonce, True)
            r.replace(r.items[2], content="changed before commit")
        elif change == "stop":
            await s.stop()
        elif change == "deadline":
            s.reviews.pending = replace(s.reviews.pending, deadline_ns=time.monotonic_ns() - 1)
            assert not s.answer(nonce, True)
            await before(lambda: s.reviews.pending is None)
        else:
            assert s.answer(nonce, True)
        assert not s.answer(nonce, True)
        result = await send
        assert not s.reviews.pending
        if change == "accept":
            # A generic visual difference cannot verify delivery.
            assert result.status == "observed" and len(r.events) == 1
            assert r.events[0][1].reviewed
        else:
            assert result.status in ("stopped", "held") and not r.events
        assert all(
            "shore.invalid" not in str(e) and "Café" not in str(e) and nonce not in str(e)
            for e in s.trace.events
        )


@pytest.mark.parametrize("answer", [True, None, "yes", "failure", False])
async def test_reviewer_can_only_veto(answer):
    class Review:
        async def veto(self, consequence):
            if answer == "failure":
                raise ValueError("Do not log")
            return answer

    r = Rig()
    async with Session(r, Rules(), consequence=effect, reviewer=Review()) as s:
        await s.connect([r.grant(inert=True)])
        send = asyncio.create_task(s.command("Press ctrl+return to send"))
        await before(lambda: s.phase == Phase.REVIEW or send.done())
        if answer is False:
            assert s.phase == Phase.REVIEW
            assert s.answer(s.reviews.pending.nonce, False)
        else:
            assert s.phase != Phase.REVIEW
        assert (await send).status == "held" and not r.events


async def test_veto_timeout_cannot_hold_an_approval_open():
    finished = asyncio.Event()

    class Reviewer:
        async def veto(self, consequence):
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                await asyncio.sleep(0.04)
            finished.set()
            return False

    r = Rig()
    async with Session(
        r,
        Rules(),
        Settings(planner_seconds=1, lease_seconds=1),
        consequence=effect,
        reviewer=Reviewer(),
    ) as s:
        await s.connect([r.grant(inert=True)])
        async with asyncio.timeout(2):
            assert (await s.command("Press ctrl+return to send")).status == "held"
            await finished.wait()
        assert s.phase != Phase.REVIEW and not r.events


@pytest.mark.parametrize("config", [Settings(serial=True), Settings(local_only=False)])
async def test_review_requires_local_and_continuous(config):
    r = Rig()
    async with Session(r, Rules(), config, consequence=effect) as s:
        with pytest.raises(Refused):
            await s.connect([r.grant(inert=True)])


async def test_approval_must_survive_the_last_native_check(monkeypatch):
    """An affirmative answer must not extend a shorter confirmation window."""
    r = Rig()
    async with Session(r, Rules(), consequence=effect, settings=Settings(lease_seconds=60)) as s:
        await s.connect([r.grant(inert=True)])
        original = s.reviews.request

        def expiring(*args):
            review = original(*args)
            cutoff = time.monotonic_ns() + 135_000_000
            s.reviews.pending = replace(review, deadline_ns=cutoff)
            return s.reviews.pending

        monkeypatch.setattr(s.reviews, "request", expiring)
        invoked = []

        def last_check(stroke):
            assert stroke.reviewed
            invoked.append(True)
            # Still within the 200 ms input budget, past the earlier approval.
            time.sleep(0.15)

        r.before = last_check
        send = asyncio.create_task(s.command("Press ctrl+return to send"))
        await before(lambda: s.phase == Phase.REVIEW)
        assert s.answer(s.reviews.pending.nonce, True)
        result = await send
        assert result.status == "held" and not r.events and invoked == [True]
        assert s.reviews.pending is None


@pytest.mark.parametrize("accept", [True, False])
async def test_replacing_a_review_while_an_answer_is_queued(accept):
    # Neither the old answer nor a late copy can leak into a fresh request.
    r = Rig()
    async with Session(r, Rules(), consequence=effect) as s:
        await s.connect([r.grant(inert=True)])
        first = asyncio.create_task(s.command("Press ctrl+return to send"))
        await before(lambda: s.phase == Phase.REVIEW)
        old = s.reviews.pending.nonce
        assert s.answer(old, accept)
        # Submit in this task, before the first coroutine gets its next turn.
        assert (await s.command("Show me Body")).status == "shown"
        assert (await first).status == "stopped"
        assert not r.events
        second = asyncio.create_task(s.command("Press ctrl+return to send"))
        await before(lambda: s.phase == Phase.REVIEW)
        fresh = s.reviews.pending.nonce
        assert fresh != old and not s.answer(old, True)
        assert not r.events
        assert s.answer(fresh, True)
        assert not s.answer(fresh, True)
        assert (await second).status == "observed"
        assert len(r.events) == 1 and r.events[0][1].reviewed


async def test_restarting_with_duplicate_ids_cannot_accept_a_prior_review():
    old = None
    for _ in range(2):
        r = Rig()
        async with Session(r, Rules(), consequence=effect) as s:
            await s.connect([r.grant(inert=True)])
            task = asyncio.create_task(s.command("Press ctrl+return to send"))
            await before(lambda: s.phase == Phase.REVIEW)
            card = s.reviews.pending
            if old:
                assert old.ticket == replace(card.ticket, expires_ns=old.ticket.expires_ns)
                assert old.nonce != card.nonce
                assert not s.answer(old.nonce, True)
            old = card
            await s.disconnect()
            assert (await task).status == "stopped"
            assert not s.answer(card.nonce, True) and not r.events


@pytest.mark.parametrize(
    "label",
    [
        "Sending invitation",
        "Deleting file",
        "Purchasing item",
        "Removing access",
        "Paying invoice",
        "Approving order",
        "Uploading picture",
        "Signing form",
        "Sending payment",
        "Submissions",
        "File deletion",
        "Authorise",
        "Approvals",
        "Purchased items",
        "Sent messages",
        "Sharing link",
        "Shared folder",
        "Transferred funds",
        "Posting comment",
        "Deleted items",
        "Emptying bin",
        "Paid subscription",
        "Withdrawing",
        "Syncs",
        "Checked out",
        "Replied",
        "Overwrote",
        "Buy_now",
        "delete_selection",
        "granting privileges",
        "wiring funds",
        "Uninstalling",
    ],
)
def test_grant_does_not_override_a_consequential_control_name(label):
    r = Rig()
    for role in (Role.BUTTON, Role.MENU, Role.TEXT):
        c = Control(label, role, Rect(40, 40, 120, 42), focused=True)
        frame = replace(r.capture(r.surface), controls=(c,))
        if role == Role.TEXT:
            p = Proposal(op=Op.INSERT, text="sample")
            instruction = "Type sample"
        else:
            p = Proposal(op=Op.CLICK, target=label)
            instruction = "Click " + label
        decision = assess(
            r.grant(approved_controls=frozenset({label})),
            frame,
            p,
            c,
            instruction=instruction,
            teaching=False,
        )
        assert decision.verdict == Verdict.PREVIEW
        assert not r.events


@pytest.mark.parametrize(
    "label",
    [
        "Passwords",
        "Credentials",
        "Pins",
        "Private keys",
        "One-time codes",
        "API key",
        "Access token",
        "Passcodes",
        "Security codes",
        "Recovery code",
        "API keys",
        "Security token",
        "Password",
        "api_key",
        "Refresh-token",
        "login_credentials",
    ],
)
def test_private_control_and_window_deny_before_edit(label):
    r = Rig()
    c = replace(r.items[-1], name=label)
    f = replace(r.capture(r.surface), controls=(c,))
    p = Proposal(op=Op.INSERT, text="sample")
    result = assess(r.grant(), f, p, c, instruction="Type sample", teaching=False)
    assert result.verdict == Verdict.DENY
    surface = replace(f.surface, document=label)
    assert (
        assess(
            replace(r.grant(), surface=surface),
            replace(f, surface=surface, controls=r.items),
            p,
            r.items[-1],
            instruction="Type sample",
            teaching=False,
        ).verdict
        == Verdict.DENY
    )


@pytest.mark.parametrize(
    "label",
    [
        "Brush",
        "Sendai",
        "Sender color",
        "Poster",
        "Removable Cover",
        "Border",
        "Pinch",
        "Full Screen",
        "Transferable",
        "Shareholder",
        "Orderly",
        "Reproduction",
        "Open Palette",
        "Settings",
        "Saturation",
        "Exportable",
        "Paymentless",
        "Check spacing",
        "Lightness",
        "Signpost",
        "Signature color",
        "Rotate",
        "Corner",
        "Sharpen",
        "Unposted",
    ],
)
def test_word_fragments_do_not_veto_a_granted_local_control(label):
    r = Rig()
    c = Control(label, Role.BUTTON, Rect(40, 40, 120, 42))
    f = replace(r.capture(r.surface), controls=(c,))
    grant = r.grant(approved_controls=frozenset({label}))
    result = assess(
        grant,
        f,
        Proposal(op=Op.CLICK, target=label),
        c,
        instruction="Click " + label,
        teaching=False,
    )
    assert result.verdict == Verdict.ALLOW


def test_a_known_effect_vetoes_otherwise_literal_text_or_focus():
    r = Rig()
    f = r.capture(r.surface)
    grant = r.grant(inert=True, focus=True)
    effect = Consequence("Send", "Inert test", "Example", f.state)
    for proposal, control, instruction in (
        (Proposal(op=Op.INSERT, text="Deleting a file"), r.items[-1], "Type Deleting a file"),
        (Proposal(op=Op.FOCUS, target="other window"), None, "other window"),
    ):
        without = assess(grant, f, proposal, control, instruction=instruction, teaching=False)
        assert without.verdict == Verdict.ALLOW
        decision = assess(
            grant, f, proposal, control, instruction=instruction, teaching=False, effect=effect
        )
        assert decision.verdict == Verdict.PREVIEW
    assert not r.events
