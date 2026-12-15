"""Compare the time available to see a change with what the editor actually painted.

Use a fresh private desktop. The scripted participant asks for the nearest
estimate when a correction is offered. Only the external scorer sees paint
timestamps. Only timing aggregates and each miss's numeric evidence leave here.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from collections import Counter

from aftertouch.timing import MS

from .trials import inspect, quantiles


def distribution(samples):
    result = quantiles(samples)
    if samples:
        result["minimum"] = round(min(samples), 3)
    return result


def summary(rows):
    gaps, between, completion, paint_margin = [], [], [], []
    failures = []
    exact = disagreements = obsolete = completed = 0
    for number, row in enumerate(rows, start=1):
        audit = inspect(dict(row))
        obsolete += audit["obsolete"]
        completed += bool(row.get("completed"))
        exact += audit["exact"]
        # The first continuous gesture ends at the local brake. Subsequent
        # posts may include a requested correction, a new edit and undo.
        last_post = verified = None
        for event in row.get("trace", ()):
            if event["kind"] == "brake":
                break
            if event["kind"] == "step":
                verified = event["ns"]
            if event["kind"] == "dispatch":
                if last_post is not None:
                    between.append((event["ns"] - last_post) / MS)
                if verified is not None:
                    gaps.append((event["ns"] - verified) / MS)
                last_post, verified = event["ns"], None
        if row.get("completed"):
            completion.append(row["completion_ms"])
        brake = row.get("brake", {})
        before, after = brake.get("cue"), brake.get("after_cue")
        disagreements += before is not None and after is not None and before != after
        document = row.get("document", {})
        paints = [
            p["paint_ns"]
            for p in document.get("previews", ())
            if p["property"] == "Saturation" and row.get("cue_ns") is not None
        ]
        relative = None
        if paints:
            relative = min(((n - row["cue_ns"]) / MS for n in paints), key=abs)
            paint_margin.append(abs(relative))
        if not audit["exact"]:
            failures.append(
                {
                    "trial": number,
                    "offset_ms": row["target_offset_ms"],
                    "completed": bool(row.get("completed")),
                    "paint_minus_cue_ms": round(relative, 3) if relative is not None else None,
                    "shown": document.get("painted_at_cue"),
                    "before": before,
                    "after": after,
                    "suggestion": brake.get("estimate"),
                    "saved": document.get("settings", {}).get("Saturation"),
                    "auto_corrected": brake.get("corrected"),
                    "obsolete": audit["obsolete"],
                }
            )
    return {
        "seed": 5,
        "pause_ms": 180,
        "recognition_delay_ms": 220,
        "offsets_ms": dict(sorted(Counter(row["target_offset_ms"] for row in rows).items())),
        "attempts": len(rows),
        "exact": exact,
        "completed": completed,
        "obsolete_dispatches": obsolete,
        "disagreeing_samples": disagreements,
        "step_to_dispatch_ms": distribution(gaps),
        "dispatch_to_dispatch_ms": distribution(between),
        "closest_paint_ms": distribution(paint_margin),
        "end_to_end_ms": distribution(completion),
        "failures": failures,
    }


async def run_trials(first, repeats):
    from lab.environment import require_isolated
    from lab.run import run

    require_isolated()
    if os.environ.get("AFTERTOUCH_IP_BLOCKED") != "1":
        raise RuntimeError("Use scripts/offline with scripts/isolated")
    rows = []
    for offset in list(range(first, first + 60, 5)) * repeats:
        try:
            row = await run(seed=5, offset_ms=offset, delay_ms=220)
        except Exception:
            # No exception text or content in this public report.
            row = {"passed": False, "completed": False}
        rows.append(dict(row, target_offset_ms=offset))
    return summary(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=int, default=110, choices=(110, 165))
    parser.add_argument("--repeats", type=int, default=4, choices=range(1, 21))
    args = parser.parse_args()
    result = asyncio.run(run_trials(args.first, args.repeats))
    print(json.dumps(result, indent=2))
    if result["completed"] != result["attempts"] or result["obsolete_dispatches"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
