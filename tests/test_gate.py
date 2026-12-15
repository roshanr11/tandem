import threading
from dataclasses import replace

import pytest
from PIL import Image

from aftertouch.gate import Gate, Kind, Stroke
from aftertouch.timing import Trace, VirtualClock
from aftertouch.types import Frame, Rect, Refused, Surface, Uncertain


class Sink:
    fence = 0

    def __init__(self):
        self.messages = []

    def check(self, *args):
        pass

    def post(self, frame, control, stroke, ticket):
        self.messages.append(stroke)

    def release(self, button):
        self.messages.append(("cleanup", button))


@pytest.fixture
def gate():
    host = Sink()
    clock = VirtualClock()
    gate = Gate(host, clock, Trace(clock))
    surface = Surface("0", 123, "w", "Editor", "a", Rect(0, 0, 30, 30))
    frame = Frame(1, 0, surface, (), Image.new("RGB", (30, 30)))
    gate.configure(surface, True, False)
    return gate, frame, gate.begin(surface, 1000)


def test_brake_while_host_revalidates(gate):
    g, f, t = gate
    inspecting = threading.Event()
    resume = threading.Event()

    def slow(*args):
        inspecting.set()
        assert resume.wait(2)

    g.host.check = slow
    refused = []

    def worker():
        try:
            g.post(t, f, None, Stroke(Kind.KEY, keys=("a",)))
        except Refused as err:
            refused.append(err)

    th = threading.Thread(target=worker)
    th.start()
    assert inspecting.wait(2)
    g.brake("physical")
    resume.set()
    th.join(1)
    assert refused and not th.is_alive() and not g.host.messages


def test_brake_release_once(gate):
    g, f, t = gate
    down = Stroke(Kind.DOWN, (3, 3))
    g.post(t, f, None, down)
    g.brake("voice")
    g.brake("physical")
    with pytest.raises(Refused):
        g.post(t, f, None, Stroke(Kind.MOVE, (12, 20)))
    assert g.host.messages == [down, ("cleanup", 1)]
    assert not g.held


def test_no_forged_button_or_release(gate):
    g, f, t = gate
    for s in [Stroke(Kind.DOWN, (1, 1), button=3), Stroke(Kind.UP), Stroke(Kind.MOVE, (31, 2))]:
        with pytest.raises(Refused):
            g.post(t, f, None, s)
    assert not g.host.messages


def test_change_expiry_and_fence(gate):
    g, f, t = gate
    key = Stroke(Kind.KEY, keys=("a",))
    for change in [{"scale": 2.0}, {"generation": 1}, {"pid": 789}, {"document": "b"}]:
        with pytest.raises(Refused):
            g.post(t, replace(f, surface=replace(f.surface, **change)), None, key)
    g.clock.advance(0.21)
    with pytest.raises(Refused):
        g.post(t, f, None, key)
    g.host.fence += 1
    with pytest.raises(Refused):
        g.post(t, replace(f, ns=g.clock.now()), None, key)
    new = g.begin(f.surface, 1000)
    g.clock.advance(1.001)
    with pytest.raises(Refused):
        g.post(new, replace(f, ns=g.clock.now()), None, key)
    assert not g.host.messages


def test_lost_post_cannot_retry(gate):
    g, f, t = gate

    def broken(*args):
        raise OSError()

    g.host.post = broken
    with pytest.raises(Uncertain):
        g.post(t, f, None, Stroke(Kind.DOWN, (4, 4)))
    assert g.paused and g.host.messages == [("cleanup", 1)]
    with pytest.raises(Refused):
        g.begin(f.surface, 100)


def test_noise_hold_needs_explicit_renewal(gate):
    from aftertouch.gate import SpeechHold

    g, f, t = gate
    assert g.hold(t.epoch, 0)
    assert not g.hold(t.epoch, 0)
    g.clock.advance(0.10)
    with pytest.raises(SpeechHold):
        g.post(t, f, None, Stroke(Kind.MOVE, (2, 2)))
    assert not g.host.messages and g.continue_gesture(t.epoch)
    g.post(t, f, None, Stroke(Kind.MOVE, (2, 2)))
    g.brake("takeover")
    assert not g.continue_gesture(t.epoch)
    assert len(g.host.messages) == 1


def test_closed_transport_cannot_strand_down_or_reenable(gate):
    g, f, t = gate
    g.post(t, f, None, Stroke(Kind.DOWN, (3, 4)))

    def disconnected(_):
        raise BrokenPipeError

    g.trace.notify = disconnected
    g.brake("takeover")
    assert g.trace.unavailable.is_set()
    assert g.host.messages[-1] == ("cleanup", 1)
    assert not g.held
    g.configure(f.surface, True, False)
    with pytest.raises(Refused):
        g.begin(f.surface, 1000)


def test_stopped_scope_switch_cannot_rearm(gate):
    g, f, t = gate
    other = replace(f.surface, pid=789)
    g.brake("escape")
    with pytest.raises(Refused):
        g.configure(other, True, False, previous=t)
    assert g.paused and g.active == f.surface


def test_final_host_receives_metadata_age_as_its_own_deadline(gate):
    from aftertouch.timing import MS

    g, f, ticket = gate
    deadlines = []
    g.host.post = lambda frame, control, stroke, t: deadlines.append(t.expires_ns)
    g.clock.advance(0.12)
    f = replace(f, ns=g.clock.now(), controls_ns=15 * MS)
    g.post(ticket, f, None, Stroke(Kind.MOVE, (5, 10)), age_ms=135)
    assert deadlines == [150 * MS] and ticket.expires_ns == 1000 * MS


def test_reserve_pixel_time_before_posting_a_numeric_value(gate):
    from aftertouch.gate import ExpiredObservation
    from aftertouch.types import Control, Role

    g, f, t = gate
    c = Control("Lightness", Role.SLIDER, Rect(1, 1, 6, 12), 0, 0, 100, stepper=True)
    f = replace(f, controls=(c,))
    g.clock.advance(0.191)
    with pytest.raises(ExpiredObservation):
        g.post(t, f, c, Stroke(Kind.SET, value=1))
    assert not g.host.messages and g.current(t)
    delivered = []
    g.host.post = lambda _f, _c, _u, ticket: delivered.append(ticket.expires_ns)
    fresh = replace(f, seq=2, ns=g.clock.now())
    g.post(t, fresh, c, Stroke(Kind.SET, value=1))
    assert delivered == [fresh.ns + 200_000_000]


def test_hold_outranks_expired_observation_without_extending_it(gate):
    from aftertouch.gate import ExpiredObservation, SpeechHold

    g, f, t = gate
    g.clock.advance(0.210)
    assert g.hold(t.epoch, g.clock.now())
    with pytest.raises(SpeechHold):
        g.post(t, f, None, Stroke(Kind.MOVE, (5, 8)))
    assert g.continue_gesture(t.epoch)
    with pytest.raises(ExpiredObservation):
        g.post(t, f, None, Stroke(Kind.MOVE, (5, 8)))
    assert not g.host.messages


@pytest.mark.parametrize("typed", [True, False])
def test_rejection_diagnostics_never_include_host_error_text(gate, typed):
    from aftertouch.gate import Block, Blocked

    g, f, t = gate

    def refusal(*_):
        g.clock.advance(0.017)
        if typed:
            raise Blocked(Block.PIXELS, "private test marker")
        raise Refused("private test marker")

    g.host.post = refusal
    with pytest.raises(Refused):
        g.post(t, f, None, Stroke(Kind.TEXT, text="private"))
    seen = g.trace.snapshot()[-1]
    assert seen.kind == "blocked" and "private" not in repr(seen)
    assert seen.data == dict(
        frame=f.seq, op="text", reason="pixels" if typed else "refused", age_ms=17.0, cost_ms=17.0
    )


@pytest.mark.parametrize("held", [False, True])
def test_stop_preempts_reserved_target_and_never_waits_in_the_opposite_lock_order(gate, held):
    from contextlib import contextmanager

    g, f, t = gate
    reserved = threading.Event()
    allow_finish = threading.Event()
    releasing = threading.Event()
    writer = threading.Lock()
    down = Stroke(Kind.DOWN, (2, 2))
    if held:
        g.post(t, f, None, down)

    @contextmanager
    def check(*_):
        with writer:
            reserved.set()
            assert allow_finish.wait(2)
            yield

    def release(button):
        releasing.set()
        with writer:
            g.host.messages.append(("cleanup", button))

    g.host.reserve_input = check
    g.host.release = release
    result = []

    def worker():
        try:
            g.post(t, f, None, Stroke(Kind.MOVE, (6, 6)) if held else down)
        except Refused:
            result.append("held")

    posting = threading.Thread(target=worker, daemon=True)
    posting.start()
    assert reserved.wait(2)
    stopping = threading.Thread(target=g.brake, args=("stop",), daemon=True)
    stopping.start()
    try:
        if held:
            assert releasing.wait(1)
        else:
            stopping.join(1)
            assert not stopping.is_alive()
        assert g.paused and not g.current(t)
    finally:
        allow_finish.set()
    posting.join(1)
    stopping.join(1)
    assert not posting.is_alive() and not stopping.is_alive()
    assert result == ["held"] and not g.held
    assert g.host.messages == ([down, ("cleanup", 1)] if held else [])
    assert not any(e.kind == "dispatch" and e.epoch != t.epoch for e in g.trace.snapshot())


def test_final_deadline_and_hold_survive_a_slow_reservation(gate):
    from contextlib import contextmanager

    from aftertouch.gate import ExpiredObservation, SpeechHold

    g, f, t = gate

    @contextmanager
    def reserve(*_):
        if g.clock.now() == 0:
            g.clock.advance(0.210)
        else:
            assert g.hold(t.epoch, g.clock.now())
        yield

    g.host.reserve_input = reserve
    with pytest.raises(ExpiredObservation):
        g.post(t, f, None, Stroke(Kind.DOWN, (5, 5)))
    with pytest.raises(SpeechHold):
        g.post(t, replace(f, ns=g.clock.now()), None, Stroke(Kind.DOWN, (5, 5)))
    assert not g.host.messages and not g.held


def test_scope_ticket_preserves_timing_and_revocation(gate):
    g, frame, ticket = gate
    other = replace(frame.surface, window="two")
    g.clock.advance(0.94)
    switched = g.retarget(ticket, other, True)
    assert switched.expires_ns == ticket.expires_ns and switched.revision == ticket.revision
    assert g.current(switched) and not g.current(ticket)
    g.clock.advance(0.07)
    assert not g.current(switched)
    with pytest.raises(Refused):
        g.retarget(switched, frame.surface, True)
    assert g.active == other and not g.host.messages


def test_long_scope_ticket_still_has_two_second_focus_bound(gate):
    g, frame, _ = gate
    ticket = g.begin(frame.surface, 15_000)
    other = replace(frame.surface, window="two")
    switched = g.retarget(ticket, other, True)
    assert switched.expires_ns - g.clock.now() == 2_000_000_000
    assert switched.fence == ticket.fence and g.current(switched)
    g.host.fence += 1
    assert not g.current(switched)
