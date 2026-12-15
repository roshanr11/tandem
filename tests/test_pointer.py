"""Fail-closed playback invariants exercised without a Dexter installation."""

import asyncio
from types import SimpleNamespace

import pytest

from aftertouch.adapters.dexter import Dexter
from aftertouch.gate import Gate, Kind
from aftertouch.pointer import Predictions, Rejected, guide
from aftertouch.timing import Trace, VirtualClock
from aftertouch.types import Control, Op, Proposal, Rect, Refused, Role, Uncertain

from .rig import Rig


class Clock(VirtualClock):
    async def sleep(self, seconds):
        self.advance(seconds)
        await asyncio.sleep(0)


class Stub:
    capabilities = Dexter.capabilities
    reset_with = None
    bad_origin = False
    late = False

    def __init__(self, clock, *chunks):
        self.clock = clock
        self.chunks = iter(chunks)
        self.seen = []

    async def predict(self, session_id, goal, samples):
        self.seen.append(samples)
        assert all(s.jpeg.startswith(b"\xff\xd8") for s in samples)
        self.clock.advance(0.175 if self.late else 0.016)
        idx = samples[-1].tick + int(self.bad_origin)
        rows = next(self.chunks)
        if rows == "stall":
            try:
                await asyncio.sleep(120)
            except asyncio.CancelledError:
                await asyncio.sleep(0.17)
                rows = (row(145, True),)
        return Predictions(
            session_id=session_id,
            rows=rows,
            read_frame_id=idx,
            first_frame_id=idx + 2,
            inference_ms=7.0,
            step_status="complete" if rows == (row(66),) else "none",
        )

    async def reset(self, session_id, state):
        self.reset_with = (session_id, state)


def row(x, down=False, right=False, scroll=0):
    return ((x - 20) / 440, (70 - 10) / 280, float(down), float(right), float(scroll))


def scene(*chunks):
    clock = Clock()
    r = Rig(clock=clock)
    c = Control("Board", Role.CANVAS, Rect(40, 30, 170, 86), ref="canvas")
    r.items = (c,)
    g = Gate(r, clock, Trace(clock))
    g.configure(r.surface, True, False)
    t = g.begin(r.surface, 3000)

    async def fresh(**kwargs):
        return r.capture(r.surface)

    observer = SimpleNamespace(fresh=fresh, desktop=r)
    model = Stub(clock, *chunks)
    p = Proposal(op=Op.DRAG, target="Board", point=(46, 60), end=(125, 60))

    async def perform():
        await guide(model, g, observer, t, r.capture(r.surface), c, p, "Drag the blue square.")

    return r, g, model, perform


@pytest.mark.parametrize(
    "rows,reason",
    [
        ((row(66), row(66, True, True)), "wrong_button"),
        ((row(66, False, True),), "wrong_button"),
        ((row(66, False, False, -1),), "wrong_button"),
        ((row(66, True), row(145), row(66, True)), "wrong_button"),
        ((row(655, True),), "bounds"),
        ((row(208, True),), "target"),
    ],
)
async def test_no_secondary_press_or_second_gesture(rows, reason):
    r, g, m, perform = scene(rows)
    with pytest.raises(Rejected) as err:
        await perform()
    assert err.value.reason == reason
    assert not r.events and not g.held and m.reset_with[1][2] == 0


async def test_never_catch_up():
    r, g, m, perform = scene((row(66, True), row(145)))
    m.late = True
    with pytest.raises(Rejected, match="missed"):
        await perform()
    assert not r.events and m.reset_with


async def test_mismatched_observation():
    r, g, m, perform = scene((row(66, True), row(145)))
    m.bad_origin = True
    with pytest.raises(Rejected) as err:
        await perform()
    assert err.value.reason == "origin" and m.reset_with and not r.events


async def test_drag_feedback_only_after_host_accepts():
    r, g, m, perform = scene((row(66), row(66, True), row(101, True)), (row(144, True), row(145)))
    await perform()
    assert not g.held and r.cursor == (145, 70)
    assert m.seen[1][-1].state == row(101, True)
    assert [s.tick for s in m.seen[1]] == [2, 3, 4]
    assert m.reset_with[1] == row(145)
    assert [e[1].kind for e in r.events].count(Kind.DOWN) == 1
    assert [e[1].kind for e in r.events].count(Kind.UP) == 1
    assert len([e for e in g.trace.events if e.kind == "pointer_row"]) == 5


async def test_abort_after_down_releases_and_resynchronizes():
    r, g, m, perform = scene((row(66, True),), (row(145, True, True),))
    with pytest.raises(Uncertain):
        await perform()
    assert r.events[-1][1] == "cleanup" and not g.held
    assert m.reset_with[1] == row(66)


async def test_slow_prediction_while_held_cannot_keep_dragging():
    r, g, m, perform = scene((row(66, True),), "stall")
    with pytest.raises(Uncertain):
        await asyncio.wait_for(perform(), 0.24)
    assert r.events[-1][1] == "cleanup" and not g.held and m.reset_with[1] == row(66)
    await asyncio.sleep(0.19)
    assert len(r.events) == 3


async def test_pointer_readback_drift():
    r, g, m, perform = scene((row(66, True), row(145)))

    def drift(stroke):
        r.cursor = (111, 111)

    r.after = drift
    with pytest.raises(Refused):
        await perform()
    assert len(r.events) == 1 and r.events[0][1].kind == Kind.MOVE
    assert m.reset_with[1] != row(66)


async def test_done_does_not_manufacture_a_press():
    r, g, m, perform = scene((row(66),))
    await perform()
    assert all(e[1].kind == Kind.MOVE for e in r.events)
    assert "effect" not in [e.kind for e in g.trace.events]


def test_strict_rows():
    fields = dict(
        session_id="s", read_frame_id=1, first_frame_id=3, inference_ms=50.0, step_status="none"
    )
    for value in (float("nan"), float("inf"), True, "0"):
        with pytest.raises(ValueError):
            Predictions(rows=((0.5, 0.5, value, 0, 0),), **fields)
    with pytest.raises(ValueError):
        Predictions(rows=(row(66),) * 5, **fields)


def test_cursor_uses_a_separate_model_view():
    import io

    from PIL import Image

    from aftertouch.pointer import encode_frame

    rig = Rig()
    original = rig.capture(rig.surface)
    pixels = original.image.tobytes()
    reference = encode_frame(original, original.image.size)
    with_cursor = encode_frame(original, original.image.size, (0.3, 0.4, 0.0, 0.0, 0.0))
    assert reference != with_cursor and pixels == original.image.tobytes()
    assert reference == encode_frame(original, original.image.size)
    with Image.open(io.BytesIO(with_cursor)) as img:
        assert img.crop((125, 103, 150, 135)).convert("L").getextrema()[1] > 160
        assert img.crop((5, 3, 40, 50)).convert("L").getextrema()[1] < 20


async def test_cancel_timeout_reaps_detached_worker(tmp_path):
    import sys
    from pathlib import Path

    from aftertouch.pointer import Observation, _deadline

    adapter = Dexter(Path(sys.executable), tmp_path)
    adapter.size = (1024, 768)
    # This fixture is an isolated child that ignores termination until the
    # parent's fallback kill. No model, device or network is required.
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "import signal,sys,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); print('ready',flush=True); time.sleep(6)",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    assert (await child.stdout.readline()).strip() == b"ready"
    adapter.process = child
    sample = Observation(0, 1, 1, (0.5, 0.5, 0, 0, 0), b"test")
    with pytest.raises(Rejected):
        await _deadline(adapter.predict("test", "Hover", (sample,)), 0.02)
    await asyncio.sleep(0.01)
    assert adapter.process is None and adapter._reapers
    await adapter.close()
    assert child.returncode is not None and not adapter._reapers
