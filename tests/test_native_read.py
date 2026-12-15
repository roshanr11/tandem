"""A direct Mac slider change needs a recent observation before any input."""

import asyncio
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from aftertouch.adapters.rules import Rules
from aftertouch.session import Session, Settings
from aftertouch.timing import MS

from .rig import Rig


class Window(Rig):
    native = True

    def __init__(self):
        super().__init__()
        self.delay_until = 0
        self.obsolete = set()
        self.posted = []
        self.receipts = {}

    def capture(self, surface):
        if time.monotonic_ns() < self.delay_until:
            time.sleep(0.045)
            image = super().capture(surface)
            self.obsolete.add(image.seq)
            return replace(image, mode="mac", ns=image.ns - 220 * MS, capture_fence=0)
        return replace(super().capture(surface), mode="mac", capture_fence=0)

    def post(self, frame, field, stroke, ticket):
        self.posted.append((frame.seq, time.monotonic_ns() - frame.oldest_ns))
        super().post(frame, field, stroke, ticket)
        self.receipts[ticket.epoch] = SimpleNamespace(
            frame=frame.seq, status="posted", started_ns=self.events[-1][2]
        )

    def delivery(self, epoch):
        return self.receipts.get(epoch)


@pytest.mark.parametrize(
    "interruption", ["none", "takeover", "different_control", "reverted", "always_old"]
)
async def test_brief_run_of_old_images_after_a_fast_decision(interruption):
    window = Window()
    decided = asyncio.Event()

    class Decide(Rules):
        async def propose(self, request):
            proposal = await super().propose(request)
            lag = 4000 if interruption == "always_old" else 1320
            window.delay_until = time.monotonic_ns() + lag * MS
            decided.set()
            return proposal

    async with Session(window, Decide(), Settings(serial=True)) as s:
        await s.connect([window.grant()])
        task = asyncio.create_task(s.command("Raise saturation by one"))
        await asyncio.wait_for(decided.wait(), 1)
        await asyncio.sleep(0.17)
        assert window.obsolete and not window.events
        if interruption == "takeover":
            await s.stop("takeover")
        elif interruption in {"different_control", "reverted"}:
            window.replace(window.items[1], value=3)
            if interruption == "reverted":
                await asyncio.sleep(0.42)
                window.replace(window.items[1], value=0)
        outcome = await asyncio.wait_for(task, 3)
        assert s.usage["requests"] == 1
        if interruption == "none":
            assert outcome.verified and len(window.posted) == 1
            assert sum(e.kind == "shared_read" for e in s.trace.snapshot()) == 1
            seq, age = window.posted[0]
            assert seq not in window.obsolete and age < 200 * MS
        else:
            assert not outcome.verified and not window.posted
            if interruption == "takeover":
                assert s.gate.paused
            if interruption == "always_old":
                assert "Check the window" in outcome.message


async def test_old_mac_images_after_one_character_can_confirm_it_without_typing_twice():
    window = Window()

    def lag(stroke):
        if len(window.events) == 1:
            window.delay_until = time.monotonic_ns() + 1090 * MS

    window.after = lag
    async with Session(window, Rules(), Settings(serial=True)) as session:
        await session.connect([window.grant()])
        result = await session.command('type "AB"')
        assert result.verified and result.steps == 2
        assert [stroke.text for _, stroke, _ in window.events] == ["A", "B"]
        assert sum(e.kind == "await_render" for e in session.trace.snapshot()) == 1
        assert window.items[-1].content == "AB"


@pytest.mark.parametrize(
    "fault",
    [
        "caret",
        "selection",
        "focus",
        "document",
        "other_field",
        "target",
        "other_writer",
        "changed_back",
        "stale_again",
        "wrong_receipt",
        "missing_receipt",
        "denied",
        "receipt_changed",
        "takeover",
        "conflict",
    ],
)
async def test_delayed_character_read_must_be_unambiguous(fault):
    from aftertouch.perception import NoRecentFrame

    window = Window()
    async with Session(window, Rules(), Settings(serial=True)) as session:
        await session.connect([window.grant()])
        initial = session.obs.fresh
        calls = 0

        async def timeout(predicate, after, seconds):
            assert len(window.events) == 1
            if fault == "missing_receipt":
                window.receipts.clear()
            elif fault == "denied":
                window.receipts[session.gate.epoch].status = "refused"
            elif fault == "wrong_receipt":
                window.receipts[session.gate.epoch].frame += 1
            elif fault == "conflict":
                # A fresh, contradictory reading rules out a late check.
                current = window.capture(None)
                fields = (*current.controls[:-1], replace(current.controls[-1], content="other"))
                assert not predicate(replace(current, controls=fields))
            raise NoRecentFrame("Injected screen capture delay")

        async def delayed(**kwargs):
            nonlocal calls
            if window.events:
                calls += 1
                assert kwargs["after_ns"] >= window.events[0][2]
                assert kwargs["timeout"] == 0.68
                field = window.items[-1]
                if fault == "caret":
                    window.replace(field, caret=0)
                if fault == "selection":
                    window.replace(field, selection=(0, 1))
                if fault == "focus":
                    window.focused = False
                if fault == "document":
                    window.state = "other"
                if fault == "other_field":
                    window.replace(window.items[1], value=4)
                if fault == "target":
                    window.replace(field, ref="different")
                if fault == "other_writer":
                    window.replace(field, content="B")
                if fault == "changed_back":
                    window.replace(field, content="B")
                    session.timeline.see(window.capture(None))
                    window.replace(window.items[-1], content="A")
                if fault == "receipt_changed":
                    window.receipts.clear()
                if fault == "takeover":
                    session.gate.brake("takeover")
                if fault == "stale_again":
                    raise NoRecentFrame("Still waiting")
            return await initial(**kwargs)

        session.obs.until = timeout
        session.obs.fresh = delayed
        result = await session.command('type "AB"')
        held = [event.data for event in session.trace.snapshot() if event.kind == "text_held"]
        assert held == [{"stage": "verify"}]
        assert calls == int(fault not in {"missing_receipt", "denied", "wrong_receipt", "conflict"})
        assert not result.verified and not result.steps
        assert [stroke.text for _, stroke, _ in window.events] == ["A"]
        assert not any(e.kind == "effect" for e in session.trace.snapshot())


@pytest.mark.parametrize("fault", ["none", "takeover", "reverted", "focus", "pixels", "always_old"])
async def test_approved_mac_slider_waits_only_for_the_same_picture(fault):
    """A returned frame can be too old to issue a write but young enough to plan."""
    window = Window()
    async with Session(window, Rules(), Settings(serial=True)) as s:
        await s.connect([window.grant()])
        assert (await s.command("Help me make the colors richer")).status == "guided"
        token = s.step.edit.token
        read = window.capture
        calls = 0

        def delayed(surface):
            nonlocal calls
            calls += 1
            image = read(surface)
            if calls <= 5 or fault == "always_old":
                time.sleep(0.104)
            if calls == 5:
                if fault == "takeover":
                    s.gate.brake("takeover")
                if fault == "reverted":
                    return replace(image, state="other state")
                if fault == "focus":
                    return replace(image, focused=False)
                if fault == "pixels":
                    return replace(image, digest="different picture")
            return image

        window.capture = delayed
        result = await asyncio.wait_for(s.apply_step(token), 2.6)
        assert calls >= 5
        if fault == "none":
            assert result.verified and window.items[0].value == 1
            assert len(window.posted) == 1 and window.posted[0][1] < 200 * MS
        else:
            assert not result.verified and not window.posted
        assert not (await s.apply_step(token)).verified
        assert len(window.posted) == int(fault == "none")


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "takeover",
        "reverted",
        "focus",
        "caret",
        "selection",
        "other",
        "pixels",
        "always_old",
    ],
)
async def test_four_aging_images_after_six_confirmed_characters(fault):
    """Screen updates may miss the 88 ms budget without invalidating the task."""
    window = Window()
    async with Session(window, Rules(), Settings(serial=True)) as s:
        await s.connect([window.grant()])
        read = window.capture
        calls = 0

        def delayed(surface):
            nonlocal calls
            image = read(surface)
            if len(window.events) != 6:
                return image
            calls += 1
            # The first read confirms F. The next three are valid for
            # planning but leave insufficient time for a native write.
            if calls <= 4 or fault == "always_old":
                time.sleep(0.104)
            if calls == 4:
                if fault == "takeover":
                    s.gate.brake("takeover")
                if fault == "reverted":
                    return replace(image, state="different")
                if fault == "focus":
                    return replace(image, focused=False)
                if fault == "pixels":
                    return replace(image, digest="different")
                if fault in {"other", "caret", "selection"}:
                    fields = {
                        "other": dict(content="XBCDEF"),
                        "caret": dict(caret=1),
                        "selection": dict(selection=(2, 3)),
                    }
                    changed = replace(image.controls[-1], **fields[fault])
                    return replace(image, controls=(*image.controls[:-1], changed))
            return image

        window.capture = delayed
        outcome = await asyncio.wait_for(s.command('type "ABCDEFG"'), 3)
        assert calls >= 4
        assert s.usage["requests"] == 1
        submitted = "".join(event[1].text for event in window.events)
        if fault == "none":
            assert outcome.verified and outcome.steps == 7
            assert submitted == "ABCDEFG" and calls >= 5
            assert window.posted[-1][1] <= 88 * MS
        else:
            assert not outcome.verified
            assert submitted == "ABCDEF"
        assert submitted == window.items[-1].content
        held = [event.data for event in s.trace.snapshot() if event.kind == "text_held"]
        assert held == ([] if fault == "none" else [{"stage": "preflight"}])
