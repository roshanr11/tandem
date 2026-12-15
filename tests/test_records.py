from pathlib import Path

from benchmarks.replay import events, print_replay, records

MISSING = {
    ("inkscape-cold", 4702, "TimeoutError"),
    ("inkscape-cold", 4708, "TimeoutError"),
    ("inkscape-pronoun", 4722, "TimeoutError"),
}


def test_historical_failures_can_be_replayed_without_gui(capsys):
    paths = list(Path("results/failures").glob("*.json*"))
    assert paths
    for path in paths:
        for trial in records(path):
            print_replay(trial, within=45)
            output = capsys.readouterr().out
            if not trial.get("trace"):
                # Three early print setup timeouts predate runner instrumentation.
                # Report the missing evidence, never invent a relative timestamp.
                assert (path.stem, trial["seed"], trial["failure"]) in MISSING
                assert "No timing trace" in output
                continue
            replay = events(trial)
            times = [e[0] for e in replay]
            assert times and times == sorted(times), path
            if trial.get("cue_ns"):
                assert any(t == 0 and k == "cue_onset" for t, _, k, _ in replay)


def test_boundary_timing_requires_both_sides_within_the_local_window():
    import pytest

    pytest.importorskip("Xlib")
    from aftertouch.timing import MS
    from benchmarks.boundary import transitions

    events = [{"t": 100 * MS, "values": {"Saturation": n}} for n in (2, 3)]
    result = transitions(events, [(4 * MS, 1), (93 * MS, 1), (101 * MS, 2), (156 * MS, 3)])
    assert result[0]["matched"] and result[0]["midpoint_ms"] == -3.0
    assert not result[1]["matched"] and result[1]["next_ms"] is None


def test_peer_record_shows_each_transition_once_with_verbose_audit_available(capsys):
    for path in ["results/failures/peer-initial.jsonl", "results/slider/3182-final.json"]:
        row = next(records(Path(path)))
        view = events(row)
        detail = events(row, verbose=True)
        assert [kind for dt, _, kind, _ in view if abs(dt) <= 80] == [
            "change",
            "cue_onset",
            "paint",
        ]
        assert any(kind == "application" for dt, _, kind, _ in detail if abs(dt) <= 80)
        change = next(
            e
            for e in row["trace"]
            if e["kind"] == "application" and abs(e["ns"] - row["cue_ns"]) < 80_000_000
        )
        change["data"]["value"] = -5
        assert any("value=-5" in desc for _, _, kind, desc in events(row) if kind == "application")
    print_replay(next(records(Path("results/slider/3182-final.json"))), within=80)
    report = capsys.readouterr().out
    assert "Sampled 2" in report and "saved 2" in report and "14 recorded checks passed" in report
