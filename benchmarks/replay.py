"""Read a recorded synthetic timeline offline. No operating system input, GUI imports or model."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

FIELDS = (
    "reason",
    "phase",
    "op",
    "early",
    "status",
    "verdict",
    "frame",
    "step",
    "epoch",
    "matched",
    "partial",
    "revision",
    "automatic",
    "bracketed",
    "allowed",
    "clean",
    "changed",
    "superseded",
    "cost_ms",
    "age_ms",
    "check_ms",
    "post_ms",
    "observed_ms",
    "delay_ms",
    "latency_ms",
    "sample_age_ms",
    "name",
    "value",
    "failure",
    "source",
    "event",
    "final",
    "may_commit",
    "code",
    "row",
    "button",
    "steps",
    "ticks",
    "onset_to_hold_ms",
    "onset_to_detection_ms",
    "actual",
    "expected",
)
QUIET = {"frame", "mic", "pointer_sample", "phase", "local_input", "pointer_motion"}


def records(path):
    with Path(path).open(encoding="utf-8") as stream:
        if path.suffix == ".jsonl":
            for line in stream:
                if line.strip():
                    yield json.loads(line)
        else:
            obj = json.load(stream)
            yield from (obj if isinstance(obj, list) else [obj])


def compact(value):
    if type(value) is float:
        return f"{value:.2f}"
    return json.dumps(value, ensure_ascii=True)[:80]


def events(row, verbose=False):
    trace = row.get("trace", [])
    if not trace:
        raise ValueError("No timing events in this record")
    cue = row.get("cue_ns") or row.get("onset_ns")
    doc = row.get("document")
    previews = doc.get("previews", []) if isinstance(doc, dict) else []
    changes = {p["change_ns"]: p for p in previews}
    items = []
    for event in trace:
        data = event["data"]
        kind = event["kind"]
        if not verbose:
            # A peer audit and the paint scorer can describe the same edit.
            # Show it once with the paint, retaining unmatched changes and the full verbose view.
            if kind in QUIET or (
                kind == "runner" and event["ns"] == cue and data == {"event": "cue"}
            ):
                continue
            if kind == "application" and event["ns"] in changes:
                p = changes[event["ns"]]
                fields = {"name": p["property"], "value": p["value"]}
                if data in (fields, {**fields, "event": "change"}):
                    continue
        annotation = " ".join(f"{k}={compact(data[k])}" for k in FIELDS if k in data)
        epoch = event["epoch"]
        items.append((event["ns"], f"e{epoch}" if epoch else "·", kind, annotation))
    for p in previews:
        name = compact(p["property"])
        result = f"{name} → {p['value']}"
        items.extend(
            [(p["change_ns"], "app", "change", result), (p["paint_ns"], "app", "paint", result)]
        )
    if cue:
        items.append((cue, "usr", "cue_onset", "zero on this timeline"))
    report = row.get("brake")
    if report and cue and isinstance(report, dict):
        for field, dt, direction in (("cue", "cue_age_ms", -1), ("after_cue", "next_age_ms", 1)):
            if report.get(dt) is not None and report.get(field) is not None:
                items.append(
                    (
                        cue + round(direction * report[dt] * 1e6),
                        "eye",
                        "sample",
                        f"{report.get('sample_source', 'frame')} → {report[field]:g}",
                    )
                )
    if cue and row.get("spoken") and row.get("optical_age_ms") is not None:
        items.append(
            (cue - round(row["optical_age_ms"] * 1e6), "app", "canvas", compact(row["spoken"]))
        )
    reference = cue or trace[0]["ns"]
    return [
        ((ns - reference) / 1e6, source, kind, desc)
        for ns, source, kind, desc in sorted(items, key=lambda r: r[0])
    ]


def display(line):
    """An arrow a terminal can't print should not make the trial look unreadable."""
    encoding = sys.stdout.encoding or "utf-8"
    try:
        line.encode(encoding)
    except UnicodeEncodeError:
        line = line.replace("→", "->").replace("·", "/")
        line = line.encode(encoding, "backslashreplace").decode(encoding)
    print(line, flush=True)


def print_replay(row, *, verbose=False, speed=0, within=None):
    label = " · ".join(compact(row[k]) for k in ("variant", "seed", "task", "failure") if k in row)
    display(f"Recorded events   {label}")
    if not row.get("trace") and row.get("failure"):
        display("No timing trace was captured for this failure.")
        return
    entries = events(row, verbose)
    display(" Relative ms    From   Event                 Details")
    if speed:
        start = time.monotonic()
        reference = next((t for t, *_ in entries if within is None or abs(t) <= within), 0)
    for dt, source, kind, desc in entries:
        if within is not None and abs(dt) > within:
            continue
        if speed:
            time.sleep(max(0, start + (dt - reference) / (1000 * speed) - time.monotonic()))
        display(f"{dt:12.2f}    {source:4}   {kind:21} {desc}")
    doc = row.get("document")
    if isinstance(doc, dict) and "cue_exact" in doc:
        color = row.get("spoken")
        observed = color or doc.get("painted_at_cue")
        saved = doc.get("saved") if color else doc.get("settings", {}).get("Saturation")
        display(f"Sampled {observed}  ·  saved {saved}  ·  match {doc['cue_exact']}")
    if "obsolete" in row:
        display(f"Stale dispatches {row['obsolete']}")
    if "checks" in row:
        failed = [k for k, ok in row["checks"].items() if not ok]
        if failed:
            display(f"Unmet checks {compact(failed)}")
        else:
            display(f"{len(row['checks'])} recorded checks passed.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path", nargs="?", type=Path, default=Path("results/failures/0114.json"))
    ap.add_argument("--seed", type=int)
    ap.add_argument("--variant")
    ap.add_argument("--task")
    ap.add_argument("--speed", type=float, default=0, help="0 for instant, 1 for recorded timing")
    ap.add_argument("--within", type=float, help="Milliseconds before and after the cue")
    ap.add_argument("--verbose", action="store_true", help="Include every stored timing event")
    args = ap.parse_args()
    if not math.isfinite(args.speed) or args.speed < 0:
        ap.error("Choose a finite nonnegative speed")
    if args.within is not None and (not math.isfinite(args.within) or args.within < 0):
        ap.error("Choose a finite nonnegative window in milliseconds")
    try:
        row = next(
            r
            for r in records(args.path)
            if all(
                getattr(args, k) is None or r.get(k) == getattr(args, k)
                for k in ("seed", "variant", "task")
            )
        )
        print_replay(row, verbose=args.verbose, speed=args.speed, within=args.within)
    except StopIteration:
        ap.error("No matching trial")
    except (OSError, KeyError, ValueError, TypeError) as err:
        ap.error(f"Unreadable trial ({type(err).__name__})")


if __name__ == "__main__":
    main()
