"""Score Sun & Moon from independently recorded presentation and input events."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def expected(segment):
    hands = ("rock", "paper", "scissors")
    offset = (hands.index(segment["left"]) - hands.index(segment["right"])) % len(hands)
    return ("tie", "sun", "moon")[offset]


def audit(log, segments, labels, requests, inputs, space):
    live = [s for s in segments if not s["replay"]]
    shown = [row for row in log if row["event"] == "paint"]
    end = log[-1]
    results = [expected(s) for s in live]
    wanted = [requests[s["number"] - 1] == result for s, result in zip(live, results, strict=True)]
    checks = dict(
        finished=end["event"] == "finished" and end["frame"] == segments[-1]["end"] - 1,
        labels=[label["value"] for label in labels] == results,
        rounds=[label["index"] for label in labels] == list(range(1, len(live) + 1)),
        marks=[label["marked"] for label in labels] == wanted,
        visible=[label["gold"] for label in labels] == wanted
        and [label["mint"] for label in labels] == [not hit for hit in wanted],
        manual=[(e["kind"], e["detail"]) for e in inputs] == [("key", space), ("release", space)],
    )
    delays = []
    for segment, label in zip(live, labels, strict=False):
        reveal = next(
            (e["ns"] for e in shown if segment["reveal"] <= e["frame"] < segment["end"]),
            None,
        )
        boundary = next((e["ns"] for e in shown if e["frame"] >= segment["end"]), end["ns"])
        if reveal is not None and reveal <= label["ns"] <= label["visible_ns"] < boundary:
            delays.append(round((label["visible_ns"] - reveal) / 1e6, 3))
    checks["timely"] = len(delays) == len(labels) == len(live)
    return dict(
        checks=checks,
        exact=all(checks.values()),
        displayed=len(shown),
        replays=sum(s["replay"] for s in segments),
        wanted=sum(wanted),
        marks=sum(label["gold"] for label in labels),
        reveal_to_visible_ms=delays,
        results=results,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("journal", type=Path)
    args = ap.parse_args()
    log = [json.loads(line) for line in args.journal.read_text().splitlines()]
    print(json.dumps(audit(log, **json.load(sys.stdin))))
