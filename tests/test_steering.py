import asyncio
import time

import pytest

from aftertouch.adapters.rules import Fault, Rules, Simulator
from aftertouch.session import Session, Settings
from aftertouch.steering import Address
from aftertouch.timing import Words
from aftertouch.types import Phase

from .rig import Rig


def say(text, *, when=None, interval="i", rev=1, final=True):
    return Words(interval, rev, text, when or time.monotonic_ns(), time.monotonic_ns(), final)


async def test_provisional_disconnect_revised_to_resume_never_arms():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        s.mic(True)
        when = time.monotonic_ns()
        assert (await s.hear(say("disconnect", when=when, final=False))).status == "listening"
        assert s.phase == Phase.PAUSED and s.grants
        assert (await s.hear(say("resume", when=when, rev=2))).status == "paused"
        assert s.gate.paused
        assert (await s.hear(say("resume now", interval="new"))).status == "ready"
        assert (await s.hear(say("disconnect", interval="bye"))).status == "disconnected"
        assert not s.grants and r.closed and not s.timeline.latest


@pytest.mark.parametrize("kind", ["malformed", "duplicate", "contradictory", "disconnect"])
async def test_fault_never_posts(kind):
    r = Rig()
    async with Session(r, Simulator([Fault(kind=kind)])) as s:
        await s.connect([r.grant()])
        outcome = await s.command("lower Saturation")
        assert outcome.status == "paused" and s.gate.paused and not r.events
        assert s.timeline.latest is None


async def test_cue_is_revocable_no_prefetch_commit():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        s.mic(True)
        when = time.monotonic_ns()
        await s.hear(say("raise saturation by one", when=when, final=False), stable=True)
        await asyncio.sleep(0.04)
        assert r.overlay.mark and r.overlay.mark.provisional and not r.events
        await s.hear(say("actually", when=when, rev=2, final=False), stable=False)
        assert not r.overlay.mark
        outcome = await s.hear(say("actually raise exposure", when=when, rev=3))
        assert outcome.verified
        assert r.items[0].value == 0 and r.items[1].value == 1 and len(r.events) == 1


async def test_newer_intent_precedes_uncooperative_draft():
    r = Rig()
    planner = Simulator([Fault(0.14, ignore_cancel=True), Fault(0.02)])
    async with Session(r, planner) as s:
        await s.connect([r.grant()])
        older = asyncio.create_task(s.command("Increase Saturation by 3"))
        await asyncio.sleep(0.03)
        assert (await s.command("Actually raise exposure")).verified
        assert (await older).status == "stopped"
        await asyncio.sleep(0.18)
        assert len(r.events) == 1 and r.items[0].value == 0 and r.items[1].value == 1
        assert any(e.kind == "late" for e in s.trace.events)


async def test_explicit_request_required_after_handoff():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        assert (await s.command("show me Saturation")).status == "shown"
        assert (await s.command("my turn")).status == "handoff"
        assert not s.gate.enabled
        assert (await s.command("you do it, raise Saturation")).status == "held"
        assert (await s.command("raise Saturation")).status == "held"
        assert not r.events
        s.set_control(True)
        assert (await s.command("raise saturation")).verified


async def test_missed_words_cannot_renew_a_motion():
    r = Rig()
    async with Session(r, Rules(), Settings(pace=0.2)) as s:
        await s.connect([r.grant()])
        s.mic(True)
        task = asyncio.create_task(s.command("turn saturation up slowly"))
        await asyncio.sleep(0.13)
        assert s.voice_onset(time.monotonic_ns())
        assert s.gate.suspended
        n = len(r.events)
        await asyncio.sleep(0.25)
        assert len(r.events) == n
        answer = await s.hear(say(""))
        assert answer.status == "question" and answer.brake is not None
        assert answer.brake.settled == r.items[0].value
        assert f"Paused at Saturation {r.items[0].value:g}" in answer.message
        assert (await task).status == "stopped"
        assert s.gate.paused and len(r.events) == n


async def test_speech_content_and_remote_alignment():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        assert (await s.hear(say("raise saturation"))).status == "ignored"
        s.mic(True)
        assert (await s.hear(say("raise saturation"), address=Address.AMBIENT)).status == "ignored"
        result = await s.hear(say("raise saturation"), address=Address.NARRATION)
        assert result.verified
        assert r.items[0].value == 0 and r.items[2].content == "raise saturation"
        assert (await s.hear(say("raise exposure", rev=2))).status == "ignored"
        s.mic(False)
        assert not s.timeline.words


async def test_ambiguous_teaching_refuses_misgrounded_point():
    r = Rig()
    provider = Simulator(
        [
            Fault(raw='{"op":"point","target":"Exposure"}'),
            Fault(raw='{"op":"point","target":"Saturation"}'),
        ]
    )
    async with Session(r, provider) as s:
        await s.connect([r.grant()])
        assert (await s.command("point to saturation")).status == "held"
        assert not r.overlay.mark and not r.events
        assert (await s.command("point to saturation")).status == "shown"
        assert r.overlay.mark.rect == r.items[0].rect and not r.events


@pytest.mark.parametrize("next_value,accepted", [(2, 2), (3, 3)])
async def test_correction_requires_agreement_at_cue(next_value, accepted):
    from aftertouch.executor import Change
    from aftertouch.timing import MS

    r = Rig()
    async with Session(r, Rules(), Settings(autocorrect=True)) as s:
        original = r.items[0]
        r.replace(original, value=4)
        await s.connect([r.grant()])
        change = Change(r.surface, original, 0, 4, s.gate.epoch, state=r.state)
        s.actions.moving = change
        s.actions.expected = 4
        s.actions.history.append(change)
        cue = time.monotonic_ns() - 230 * MS
        change.rendered.extend([(cue - 6 * MS, 2), (cue + 3 * MS, next_value), (cue + 220 * MS, 4)])
        result = await s.stop("there", cue_ns=cue)
        assert result.brake.cue == 2 and result.brake.after_cue == next_value
        if next_value != 2:
            assert not result.brake.corrected and not r.events and result.brake.settled == 4
            result = await s.command("later sample")
        assert result.verified and len(r.events) == 1
        assert r.items[0].value == accepted
        assert (await s.command("back to cue")).status == "held"
        assert len(r.events) == 1


async def test_cue_follows_only_matching_identity():
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        assert (await s.command("show me Saturation")).status == "shown"
        first = r.items[0]
        r.replace(first, rect=first.rect.offset(4, 5))
        await s.obs.fresh(after_ns=time.monotonic_ns())
        assert r.overlay.mark.rect == r.items[0].rect and not s.actions.last_target
        assert not r.events
        r.replace(r.items[0], ref="replacement")
        await s.obs.fresh(after_ns=time.monotonic_ns())
        assert r.overlay.mark is None and not r.events
        assert (await s.command("bring it up slowly")).status in ("question", "held")
        assert not r.events


@pytest.mark.parametrize("vision", [False, True])
async def test_providers_cannot_modify_observation(vision):
    import json
    from dataclasses import replace

    from aftertouch.adapters.format import pack

    r = Rig()
    r.replace(r.items[2], content="hidden from the adapter", caret=5)
    planner = Rules()
    if vision:
        planner.capabilities = replace(
            planner.capabilities, modalities=("text", "controls", "image/jpeg")
        )
    async with Session(r, planner) as s:
        await s.connect([r.grant()])
        assert (await s.command("show me Saturation")).status == "shown"
        original = s.timeline.latest
        request = s._request("what's that?", original)
        assert all(
            c.content is None and not c.ref and c.caret is None for c in request.frame.controls
        )
        assert request.frame.state == ""
        assert request.frame.image is not original.image
        payload = pack(request, side=220, labels_only=not vision)
        metadata = json.loads(payload.prompt.splitlines()[0])["assistant_overlay"]
        assert metadata["target"] == "Saturation"
        if vision:
            original_rgb = original.image.getpixel((0, 0))
            request.frame.image.putpixel((0, 0), (123, 56, 78))
            assert original.image.getpixel((0, 0)) == original_rgb
            assert metadata["xywh"] == [10, 15, 75, 12] and payload.image
        else:
            assert request.frame.image.size == (1, 1)
            assert not request.frame.digest and not payload.image
            assert request.cue.rect is None and "xywh" not in metadata


@pytest.mark.parametrize(
    "variation",
    [
        "identical",
        "different-words",
        "pixels",
        "reverted",
        "replacement",
        "different-interval",
        "focus",
        "ordinary-document",
        "handoff",
        "expired",
        "disabled",
    ],
)
async def test_an_early_plan_needs_a_stable_match_and_a_fresh_decision(variation):
    from dataclasses import replace

    r = Rig()
    planner = Simulator(default=0.002)
    async with Session(r, planner, Settings(reuse_drafts=variation != "disabled")) as s:
        await s.connect([r.grant(disposable=variation != "ordinary-document")])
        s.mic(True)
        clause = "raise saturation by one"
        start = time.monotonic_ns()
        await s.hear(say(clause, when=start, final=False), stable=True)
        await s._draft
        assert r.overlay.mark and r.overlay.mark.provisional and not r.events
        assert bool(s._prepared) == (variation not in ("ordinary-document", "disabled"))
        if variation == "different-words":
            clause = "actually raise exposure"
        if variation in ("pixels", "reverted"):
            r.color += 1
        if variation == "replacement":
            r.replace(r.items[0], ref="other-identity")
        if variation == "focus":
            r.focused = False
        if variation == "handoff":
            s.set_control(False)
        if variation == "expired":
            s._prepared = replace(s._prepared, expires_ns=0)
        await s.obs.fresh(after_ns=time.monotonic_ns())
        if variation == "reverted":
            r.color -= 1
            await s.obs.fresh(after_ns=time.monotonic_ns())
        final = say(
            clause, when=start, rev=2, interval="j" if variation == "different-interval" else "i"
        )
        outcome = await s.hear(final)
        assert (await s.hear(final)).status == "ignored"
        events = s.trace.snapshot()
        reused = variation == "identical"
        assert sum(e.kind == "draft_reused" for e in events) == int(reused)
        assert s.usage["requests"] == (1 if reused or variation == "handoff" else 2)
        if variation == "handoff":
            assert outcome.status == "ignored" and not r.events
        elif variation == "focus":
            assert outcome.status == "held" and not r.events
        else:
            assert outcome.verified and len(r.events) == 1
            assert r.items[int(variation == "different-words")].value == 1
            assert any(e.kind == "policy" and e.epoch == r.events[0][0] for e in events)


async def test_prepared_request_is_blocked_if_final_policy_changes():
    class Abstain:
        def flag(self, frame, proposal, control):
            return True

    r = Rig()
    async with Session(r, Rules(), probe=Abstain()) as s:
        await s.connect([r.grant()])
        s.mic(True)
        when = time.monotonic_ns()
        await s.hear(say("increase exposure", when=when, final=False), stable=True)
        await s._draft
        outcome = await s.hear(say("increase exposure", when=when, rev=2))
        assert any(e.kind == "draft_reused" for e in s.trace.snapshot())
        assert outcome.status == "held" and not r.events


@pytest.mark.parametrize(
    "choice,settled,expected,posts",
    [
        ("back to cue", 4, 3, 1),
        ("earlier sample", 4, 2, 1),
        ("later sample", 4, 3, 1),
        ("back to cue", 3, 3, 0),
    ],
)
async def test_disagreement_is_an_offer_even_with_disposable_correction(
    choice, settled, expected, posts
):
    from aftertouch.executor import Change
    from aftertouch.timing import MS

    r = Rig()
    async with Session(r, Rules(), Settings(autocorrect=True)) as s:
        original = r.items[0]
        r.replace(original, value=settled)
        await s.connect([r.grant()])
        change = Change(r.surface, original, 0, settled, s.gate.epoch, state=r.state)
        s.actions.moving = change
        s.actions.expected = settled
        s.actions.history.append(change)
        cue = time.monotonic_ns() - 190 * MS
        change.rendered.extend([(cue - 6 * MS, 2), (cue + MS, 3), (cue + 185 * MS, settled)])
        first = await s.stop("there", cue_ns=cue)
        assert first.brake.estimate == 3 and first.brake.cue == 2
        assert not first.brake.corrected and not r.events and "earlier sample" in first.message
        second = await s.command(choice)
        assert second.verified and len(r.events) == posts and r.items[0].value == expected
        assert (await s.command("back to cue")).status == "held"


def test_accessibility_read_has_no_causal_claim_on_earlier_preview():
    from aftertouch.executor import Brake

    b = Brake("Color", 4, 6, 6, 20, 100, True, sample_source="frame", after_cue=5, next_age_ms=1)
    assert b.estimate == 4 and not b.bracketed


@pytest.mark.parametrize("stage", ["down", "move", "up"])
async def test_disrupted_gesture_after_press_is_uncertain(stage):
    from aftertouch.gate import Kind
    from aftertouch.types import Refused, Route

    r = Rig()

    def deny(stroke):
        if stroke.kind.value == stage and (
            stage != "move" or any(e[1].kind == Kind.DOWN for e in r.events)
        ):
            raise Refused("Stale view")

    r.before = deny
    async with Session(r, Rules(), Settings(route=Route.PIXEL)) as s:
        await s.connect([r.grant()])
        out = await s.command("Raise saturation by 1")
        assert not s.gate.held
        cleanups = sum(e[1] == "cleanup" for e in r.events)
        if stage == "down":
            assert out.status == "held" and cleanups == 0
        else:
            assert out.status == "uncertain" and s.gate.paused and cleanups == 1
            assert (await s.command("Raise saturation by 1")).status == "paused"


@pytest.mark.parametrize(
    "event",
    ["cancel", "pause", "switch", "regrant", "mute", "typed", "later_audio", "other_window"],
)
@pytest.mark.parametrize("partial", [False, True])
async def test_old_speech_cannot_consume_fresh_authority(event, partial):
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        s.mic(True)
        start = time.monotonic_ns()
        if partial:
            await s.hear(say("raise exposure", final=False, when=start))
        if event == "cancel":
            await s.stop("cancel")
        elif event == "pause":
            await s.stop("pause")
            await s.resume()
        elif event == "switch":
            await s.switch(Rules())
            await s.resume()
            s.mic(True)
        elif event == "regrant":
            s.set_control(False)
            s.set_control(True)
        elif event == "mute":
            s.mic(False)
            s.mic(True)
        elif event == "typed":
            await s.command("Show me saturation")
        elif event == "later_audio":
            await s.hear(say("show me saturation", interval="newer"))
        elif event == "other_window":
            s.gate.configure(s.grant.surface, True, False)
        before = s.usage["requests"]
        old = await s.hear(say("raise exposure", when=start, rev=2))
        assert not r.events
        assert old.status == "ignored" and s.usage["requests"] == before
        assert (await s.hear(say("raise exposure", interval="current"))).verified


@pytest.mark.parametrize(
    "phrase",
    [
        "you less",
        "it down",
        "you more now",
        "we should raise exposure next time",
        "the label says raise saturation",
        "what happens if I lower exposure",
        "go down to the basement",
        "raise saturation by two then erase it",
        "undo earlier if you like",
        "tell me how to increase saturation",
    ],
)
async def test_unrelated_fragments_cannot_change_a_remembered_slider(phrase):
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        assert (await s.command("raise saturation")).verified
        result = await s.command(phrase)
        assert not result.verified
        assert len(r.events) == 1 and r.items[0].value == 1 and r.items[1].value == 0


@pytest.mark.parametrize(
    "phrase",
    [
        "Could you raise the Saturation slider by two?",
        "Now increase saturation by 2 steps.",
        "Please bring it up by two.",
        "Make saturation higher by two.",
        "Lift it a little",
        "Lower saturation a bit",
        "turn down the saturation",
    ],
)
async def test_direct_request_for_a_named_or_remembered_slider(phrase):
    r = Rig()
    async with Session(r, Rules()) as s:
        await s.connect([r.grant()])
        assert (await s.command("show me saturation")).status == "shown"
        result = await s.command(phrase)
        assert result.verified and len(r.events) == 1 and r.items[0].value != 0


def test_amount_does_not_include_a_pointed_reference():
    from aftertouch.steering import amount_in

    assert amount_in("raise that one by three") == 3


@pytest.mark.parametrize("uncertain", [True, False])
async def test_late_failure_distinguishes_verified_progress_from_uncertain_input(uncertain):
    from aftertouch.types import Refused, Uncertain

    r = Rig()
    async with Session(r, Rules(), Settings(pace=0.08)) as s:
        await s.connect([r.grant()])

        def fail_later(stroke):
            if len(r.events) == 2:
                if uncertain:
                    raise Uncertain("May have changed")
                raise Refused("Next step unavailable.")

        r.before = fail_later
        result = await s.command("Raise saturation gradually")
        assert len(r.events) == 2
        if uncertain:
            assert s.gate.paused and result.status == "uncertain"
        else:
            assert not s.gate.paused and result.status == "held" and result.steps == 2
            assert "Last verified Saturation 0 → 2" in result.message
            assert "Next step unavailable." in result.message
            r.before = None
            assert (await s.command("undo saturation")).verified
            assert r.items[0].value == 0


@pytest.mark.parametrize("renew", [False, True])
async def test_typed_there_uses_the_hold_time_only_for_the_same_unrenewed_motion(renew):
    import time

    from aftertouch.timing import MS

    r = Rig()
    async with Session(r, Rules(), Settings(pace=0.13)) as s:
        await s.connect([r.grant()])
        two = asyncio.Event()

        def verified(event):
            if event.kind == "step" and event.data["step"] == 2:
                two.set()

        s.trace.notify = verified
        task = asyncio.create_task(s.command("raise saturation slowly"))
        await asyncio.wait_for(two.wait(), 1)
        start = time.monotonic_ns()
        assert s.composing(start)
        await asyncio.sleep(0.25)
        assert not s.composing(time.monotonic_ns())
        if renew:
            assert (await s.command("keep going")).status == "renewed"
            assert s.gate.typing_cue is None
            await asyncio.sleep(0.19)
        start_key = time.monotonic_ns()
        stop = await s.command("there", cue_ns=start_key)
        report = stop.brake
        assert report and report.cue is not None and s.gate.typing_cue is None
        if renew:
            assert report.detected_ms < 50 and report.cue > 2
        else:
            assert report.detected_ms >= (start_key - start) / MS and report.cue == 2
        await task


@pytest.mark.parametrize("heard", ["", "me"])
async def test_unclear_speech_reports_overshoot_but_never_invents_a_correction(heard):
    from aftertouch.executor import Change
    from aftertouch.timing import MS

    r = Rig()
    async with Session(r, Rules(), Settings(autocorrect=True)) as s:
        await s.connect([r.grant()])
        s.mic(True)
        original = r.items[0]
        cue = time.monotonic_ns()
        motion = Change(
            r.surface, original, 0, 5, s.gate.epoch, state=r.state, origin_ns=cue - 600 * MS
        )
        r.replace(original, value=5)
        motion.rendered.extend([(cue - 3 * MS, 4), (cue + MS, 4), (cue + 9 * MS, 5)])
        s.actions.moving = motion
        s.actions.expected = 5
        assert s.voice_onset(cue) and s.gate.suspended
        await asyncio.sleep(0.045)
        result = await s.hear(say(heard, when=cue), address=Address.REPEAT)
        assert result.status == "question" and s.gate.paused
        assert result.brake.cue == 4 and result.brake.settled == 5
        assert "Paused at Saturation 5" in result.message and "≈ 4" in result.message
        assert not r.events and not result.brake.corrected
        assert (await s.command("back to cue")).status == "paused"
        s.actions.moving = None
        assert (await s.command("resume now")).status == "ready"
        assert (await s.command("back to cue")).status == "held"
        assert not r.events and r.items[0].value == 5


@pytest.mark.parametrize("late", ["right there", "keep going", "cancel", "newer"])
async def test_hold_keeps_measurements_but_not_movement_permission(late):
    from aftertouch.timing import MS

    r = Rig()
    async with Session(r, Rules(), Settings(pace=0.12)) as s:
        await s.connect([r.grant()])
        s.mic(True)
        first = asyncio.Event()
        retained = asyncio.Event()

        def note(event):
            if event.kind == "step":
                first.set()
            if event.kind == "hold_samples":
                retained.set()

        s.trace.notify = note
        task = asyncio.create_task(s.command("raise saturation slowly"))
        await asyncio.wait_for(first.wait(), 1)
        cue = time.monotonic_ns()
        assert s.voice_onset(cue)
        s.actions.deadline = cue + 32 * MS
        count = len(r.events)
        await asyncio.wait_for(retained.wait(), 1)
        assert s.gate.suspended and not s.actions.renew()
        assert s.actions.deadline == cue + 32 * MS
        if late == "newer":
            await s.stop("takeover")
            assert (await s.hear(say("right there", when=cue))).status in ("ignored", "paused")
            assert s.gate.paused
        else:
            result = await s.hear(say(late, when=cue))
            if late == "right there":
                assert result.brake and result.brake.settled == 1 and result.status == "stopped"
            elif late == "keep going":
                assert result.status == "paused" and s.gate.paused
            else:
                assert result.status == "stopped"
        assert (await task).status == "stopped"
        assert len(r.events) == count == 1


@pytest.mark.parametrize(
    "verb,sign", [("raising", 1), ("increasing", 1), ("lowering", -1), ("decreasing", -1)]
)
async def test_ongoing_relative_request_has_a_direction(verb, sign):
    r = Rig()
    async with Session(r, Rules(), Settings(pace=0.12)) as s:
        await s.connect([r.grant()])
        assert (await s.command("show me saturation")).status == "shown"
        assert not (await s.command(f"She suggested we keep {verb} it")).verified
        assert not r.events and not s.actions.last_target
        assert (await s.command("show me saturation")).status == "shown"
        loop = asyncio.get_running_loop()
        sent = asyncio.Event()
        r.on_post = lambda _: loop.call_soon_threadsafe(sent.set)
        moving = asyncio.create_task(s.command(f"Keep {verb} it"))
        await asyncio.wait_for(sent.wait(), 1)
        assert r.events and sign * r.items[0].value >= 1
        assert all(sign * stroke.value > 0 for _, stroke, _ in r.events)
        await s.stop()
        await moving


async def test_slow_confirmation_cannot_spend_the_next_inspection_interval(monkeypatch):
    r = Rig()
    async with Session(r, Rules(), Settings(pace=0.10)) as session:
        await session.connect([r.grant()])
        session.actions.step_limit = 2
        verified = []
        adjust = session.actions._set

        async def slow_readback(*args, **kwargs):
            result = await adjust(*args, **kwargs)
            if not verified:
                await asyncio.sleep(0.135)
            verified.append(session.clock.now())
            return result

        monkeypatch.setattr(session.actions, "_set", slow_readback)
        answer = await session.command("raise saturation slowly")
        assert answer.verified and len(r.events) == len(verified) == 2
        assert r.events[1][2] - verified[0] >= 100_000_000


async def test_slowing_down_while_inspecting_extends_the_current_step():
    r = Rig()
    async with Session(r, Rules(), Settings(pace=0.14)) as session:
        await session.connect([r.grant()])
        session.actions.step_limit = 2
        seen = asyncio.Event()
        times = []

        def notice(event):
            if event.kind == "step":
                times.append(event.ns)
                seen.set()

        updates = []
        session.on_update = lambda kind, data: updates.append((kind, data))
        session.trace.notify = notice
        moving = asyncio.create_task(session.command("raise saturation slowly"))
        await asyncio.wait_for(seen.wait(), 1)
        assert (await session.command("slower")).status == "pace"
        assert ("pace", {"seconds": session.actions.pace}) in updates
        assert session.actions.pace == pytest.approx(0.189)
        assert (await moving).verified and len(r.events) == 2
        assert r.events[1][2] - times[0] >= round(session.actions.pace * 1e9)
