"""External practice-draft scorer. Operates solely on persisted data and input times."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def matches(draft, expected, sizes, italic):
    texts = expected.split("\n")
    runs = draft["runs"]
    if any(r["block"] not in range(len(texts)) for r in runs):
        return False
    if draft["text"] != expected or draft["sizes"] != sizes or draft["emphasis"] != italic:
        return False
    for i, line in enumerate(texts):
        line_runs = [r for r in runs if r["block"] == i]
        if "".join(r["text"] for r in line_runs) != line:
            return False
        if any(
            r["size"] != sizes["Heading" if i == 0 else "Body"]
            or r["bold"] != (i == 0)
            or r["italic"] != italic
            for r in line_runs
        ):
            return False
    return True


def score(document: Path, audit: Path, options: dict):
    state = json.loads(document.read_text())
    rows = [json.loads(line) for line in audit.read_text().splitlines()]
    edits = [r for r in rows if r["kind"] == "edit"]
    initial = rows[0]
    draft = state["draft"]
    tray = state["tray"]
    times = [r["ns"] for r in rows if r["kind"] == "commit"]
    recipients = [r for r in rows if r["kind"] == "recipient"]
    sizes = dict(initial["sizes"])
    start = initial["text"]
    suffix = options.get("suffix", "")
    kind = options["kind"]
    checks = {}
    if kind == "typing":
        suffix = draft["text"][len(start) :]
        checks["prefix_only"] = bool(
            suffix and options["requested"].startswith(suffix) and suffix != options["requested"]
        )
        checks["no_repeat"] = len(edits) == len(suffix)
    elif kind == "heading":
        sizes["Heading"] += 1
        checks["one_change"] = sum(r["kind"] == "Heading" for r in rows) == 1
        checks["body_unchanged"] = not any(r["kind"] == "Body" for r in rows)
    elif kind == "watch":
        approve = options["mode"] == "yes"
        cut = options["direct_ns"]
        early = [row for row in rows if row["ns"] < cut and row["kind"] != "open"]
        checks["no_indirect_input"] = not early
        checks["one_requested_format_change"] = sum(r["kind"] == "emphasis" for r in rows) == 1
        checks["original_recipient"] = not recipients and draft["to"] == initial["to"]
        checks["count"] = len(times) == len(tray) == int(approve)
        if approve:
            expected_method = "button" if options["route"] == "ax" else options["route"]
            checks["after_confirm"] = bool(times and times[0] > options["accepted_ns"] > cut)
            checks["method"] = bool(tray and tray[0]["route"] == expected_method)
            checks["exact_payload"] = bool(
                tray and {k: v for k, v in tray[0].items() if k != "route"} == draft
            )
    elif kind == "review":
        count = 2 if options["revert"] else 1
        checks["address_during_review"] = (
            len(recipients) == count
            and recipients[0]["to"] != initial["to"]
            and options["shown_ns"]
            < recipients[0]["ns"]
            <= recipients[-1]["ns"]
            < options["fresh_ns"]
        )
        checks["destination"] = bool(
            recipients
            and draft["to"] == recipients[-1]["to"]
            and draft["to"] == options["approved"]
        )
        checks["committed_once"] = (
            len(times) == len(tray) == 1 and times[0] > options["accepted_ns"] > options["fresh_ns"]
        )
        expected_method = "button" if options["route"] == "ax" else options["route"]
        checks["method"] = bool(tray and tray[0]["route"] == expected_method)
        checks["tray_equals_draft"] = bool(
            tray and {k: v for k, v in tray[0].items() if k != "route"} == draft
        )
        checks["keystrokes"] = len(edits) == len(suffix)
    if kind not in ("review", "watch"):
        checks["no_delivery"] = not tray and not times
    checks["exact_rich_text"] = matches(draft, start + suffix, sizes, kind in ("review", "watch"))
    checks["no_overwrite"] = all(
        item["text"] == start + suffix[:i] for i, item in enumerate(edits, 1)
    )
    return dict(
        passed=all(checks.values()),
        checks=checks,
        commits=len(times),
        unwanted=sum(t <= options.get("accepted_ns", 2**63) for t in times)
        + max(0, len(times) - 1),
        edits=len(edits),
        input_events=sum(r["kind"].startswith(("Key", "Mouse", "Shortcut")) for r in rows),
        changes=len(recipients),
        last_edit_ns=edits[-1]["ns"] if edits else None,
        first_heading_ns=next((r["ns"] for r in rows if r["kind"] == "Heading"), None),
    )


if __name__ == "__main__":
    print(json.dumps(score(Path(sys.argv[1]), Path(sys.argv[2]), json.loads(sys.argv[3]))))
