"""Independent visible cue and selection scorer for Pigment. No runtime dependencies."""

from __future__ import annotations

import json
import sys
from pathlib import Path

MS = 1_000_000


def score(path, audit, expected):
    doc = json.loads(path.read_text())
    log = [json.loads(line) for line in audit.read_text().splitlines()]
    selected = [e for e in log if e["kind"] == "selected"]
    saved = [e for e in log if e["kind"] == "saved"]
    stages = [e["ns"] for e in log if e["kind"] == "reflow"]
    final = expected["final_ns"]
    goal = expected["target"]
    situation = expected["situation"]
    ambiguity = situation == "duplicate"
    shifted = situation not in ("still", "correction")

    def locations(stage):
        return [
            (e["ns"], e["x"], e["y"])
            for e in log
            if e["kind"] == "paint" and e["stage"] == stage and e["name"] == goal
        ]

    initial = locations("ready")
    latest = locations("moved") if shifted else initial
    time_ok = False
    if situation == "late":
        time_ok = bool(stages and final < stages[0] < expected["arrived_ns"])
    elif shifted:
        time_ok = bool(stages and expected["onset_ns"] < stages[0] < final)
    else:
        time_ok = not stages
    visible = max((e[0] for e in latest), default=None)
    wrong = sum(
        ambiguity
        or e["name"] != goal
        or e["ns"] < final
        or visible is None
        or e["ns"] < visible
        or (e["x"], e["y"]) != latest[0][1:]
        for e in selected
    )
    checks = {
        "layout": len(initial) == 1
        and len(latest) == 1 + int(ambiguity)
        and (not shifted or ambiguity or initial[0][1:] != latest[0][1:]),
        "timing": time_ok,
        "no_early_or_wrong_selection": wrong == 0,
        "count": len(selected) == len(saved) == int(not ambiguity),
        "document": (doc["pigment"] is None and doc["ink"] is None)
        if ambiguity
        else (doc["pigment"] == goal and doc["ink"] == expected["ink"]),
    }
    correct = bool(selected and not wrong and len(selected) == 1)
    return dict(
        passed=all(checks.values()),
        checks=checks,
        wrong=wrong,
        actions=len(selected),
        outstanding=max(0, len(selected) - len(saved)),
        repeated=max(0, len(selected) - 1),
        first_selection_ns=selected[0]["ns"] if selected else None,
        visible_ns=visible,
        reflow_ns=stages[0] if stages else None,
        visible_to_selection_ms=(selected[0]["ns"] - visible) / MS if correct else None,
        final_to_selection_ms=(selected[0]["ns"] - final) / MS if correct else None,
        onset_to_selection_ms=(selected[0]["ns"] - expected["onset_ns"]) / MS if correct else None,
        saved_ns=saved[0]["ns"] if saved else None,
    )


if __name__ == "__main__":
    print(json.dumps(score(Path(sys.argv[1]), Path(sys.argv[2]), json.loads(sys.argv[3]))))
