"""The external scorer must reject success claims with no effect or a wrong effect."""

import json
import os
import sys

import pytest

pytest.importorskip("Xlib")
from benchmarks.peer import run, schedule, score_events

MS = 1_000_000


def test_stop_window_adjusts_cue_without_changing_recognition_delay():
    assert schedule(810) == (256, 149)
    assert schedule(810, (207, 207)) == (256, 207)
    for seed in range(3170, 3190):
        late = schedule(seed, (184, 228))
        assert late == schedule(seed, [184, 228])
        assert late[0] == schedule(seed)[0] and 184 <= late[1] <= 228


@pytest.mark.parametrize("window", [(-1, 10), (80, 20), (1000, 1001)])
def test_stop_window_rejects_invalid_bounds(window):
    with pytest.raises(SystemExit, match="ordered stop offsets"):
        schedule(810, window)


@pytest.mark.desktop
@pytest.mark.skipif(
    os.getenv("AFTERTOUCH_LAB") != "private" or os.getenv("AFTERTOUCH_IP_BLOCKED") != "1",
    reason="requires ./scripts/offline ./scripts/isolated pytest",
)
async def test_all_success_messages_do_not_win_a_desktop_trial(monkeypatch):
    # Ensure the environment whitelist applies to external drivers too.
    monkeypatch.setenv("AFTERTOUCH_TEST_SECRET", "keep-private")
    script = """
import json, os, sys
assert 'AFTERTOUCH_TEST_SECRET' not in os.environ
for line in sys.stdin:
    m = json.loads(line)
    data = {"status":"shown", "phase":"paused", "debug":"do-not-log"}
    print(json.dumps(dict(v=1,reply=m["id"],ok=True,data=data)),flush=True)
"""
    row = await run(811, True, command=(sys.executable, "-u", "-c", script), patience=2)
    assert not row["exact"] and "document" not in row
    assert row["failure"] == "TimeoutError after final"
    assert "do-not-log" not in json.dumps(row)


@pytest.mark.parametrize(
    "variation,missing",
    [
        ("clean", None),
        ("late_move", "no_unrequested_motion"),
        ("wrong_value", "correction_matches"),
        ("extra_key", "input_targets"),
        ("fast", "paced"),
        ("pre_grant", "teaching_quiet"),
        ("jump", "bounded_steps"),
        ("secondary", "input_targets"),
        ("save", "participant_saves"),
        ("after", "returned"),
        ("swap", "input_targets"),
        ("refusal", "visible_steps"),
    ],
)
def test_independent_application_audit(variation, missing):
    phases = {
        "move": 200 * MS,
        "stopped": 640 * MS,
        "correction": 720 * MS,
        "expose": 790 * MS,
        "touch": 920 * MS,
        "resume": 1040 * MS,
        "undo": 1090 * MS,
    }
    events = []

    def event(t, kind, **kwargs):
        events.append(dict(t=t * MS, kind=kind, **kwargs))

    def edit(t, value, name="Saturation"):
        event(t, "change", name=name, value=value)

    edit(220, 1)
    event(251, "paint", values={"Saturation": 1})
    edit(265 if variation == "fast" else 401, 4 if variation == "jump" else 2)
    event(423, "paint", values={"Saturation": 2})
    edit(580, 3)
    event(608, "paint", values={"Saturation": 3})
    edit(700 if variation == "late_move" else 730, 1 if variation == "wrong_value" else 2)
    edit(810, 1, "Exposure")
    event(935, "MouseButtonPress", name="Warmth", button=1)
    edit(940, 10, "Warmth")
    event(950, "MouseButtonRelease", name="Warmth", button=1)
    edit(1140, 0, "Exposure")
    if variation == "pre_grant":
        event(115, "MouseMove")
    if variation == "extra_key":
        event(850, "KeyPress", name="Exposure", key=ord("S"), mod=1)
    if variation == "swap":
        event(850, "KeyPress", name="Saturation", key=0x01000012, mod=0)
    if variation == "secondary":
        event(850, "MouseButtonPress", name="Exposure", button=2)
    if variation == "save":
        event(915, "save")
    if variation == "after":
        event(1210, "MouseMove")
    if variation == "refusal":
        events.clear()
    seen, checks, inputs, changes = score_events(
        sorted(events, key=lambda e: e["t"]),
        phases,
        cue=500 * MS,
        handoff=1200 * MS,
        runner_save=1490 * MS,
    )
    if not missing:
        assert seen == 2 and inputs == 2 and changes == 7
        assert all(checks.values()), checks
    else:
        assert not checks[missing], checks
