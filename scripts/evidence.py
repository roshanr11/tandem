"""Recompute the illustrated experiments from committed trial data, with no dependencies."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import Counter
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
ROUTES = {
    "serial": "Serial",
    "concurrent": "Concurrent",
    "early": "Early cue",
    "prepared": "Prepared",
    "pixel": "Pixel route",
}


def read(name):
    return json.loads((ROOT / "results" / (name + ".json")).read_text(encoding="utf-8"))


def require(ok, why):
    if not ok:
        raise ValueError(why)


def p95(values):
    numbers = sorted(values)
    require(len(numbers) >= 20, "Not enough observations for p95")
    return numbers[math.ceil(0.95 * len(numbers)) - 1]


def paired(file="slider/paired4"):
    source = read(file)
    seeds = source["seeds"]
    require(len(set(seeds)) == len(seeds) == 20, "Expected 20 different seeds")
    arms = {key: {} for key in ROUTES}
    for row in source["trials"]:
        arm = arms[row["variant"]]
        seed = row["seed"]
        require(seed in seeds and seed not in arm, "Missing or duplicate pairing")
        require(row["provider"] == "simulation", "Unexpected planner")
        require(math.isfinite(row["cue_ms"]) and row["cue_ms"] >= 0, "Missing or invalid cue time")
        exact = bool(
            row["passed"]
            and row.get("document", {}).get("cue_exact")
            and not row["obsolete"]
            and not row["wrong_early"]
        )
        require(row["exact"] is exact, "Inconsistent task verdict")
        arm[seed] = row
    for key, arm in arms.items():
        require(set(arm) == set(seeds), f"Incomplete {key} arm")
        for seed, row in arm.items():
            require(
                all(
                    row[field] == arms["serial"][seed][field]
                    for field in ("latency_ms", "delay_ms", "offset_ms")
                ),
                "Mismatched trial timing",
            )
        exact = [r for r in arm.values() if r["exact"]]
        summary = source["summary"][key]
        require(len(exact) == summary["exact"], f"Exact count changed in {key}")
        # The original benchmark reported latency only for exact completions.
        old = round(statistics.median(r["cue_ms"] for r in exact), 3)
        require(old == summary["cue_ms"]["p50"], f"Original median mismatch in {key}")
    return arms


def stalled():
    pair = []
    for file in ("stop-before-check", "stop-reserved"):
        data = read("control/" + file)
        rows = sorted(data["trials"], key=lambda row: (row["variant"], row["seed"]))
        require(Counter(row["variant"] for row in rows) == {"before": 24, "held": 24}, file)
        require(len({(r["variant"], r["seed"]) for r in rows}) == len(rows), "Repeated stop probe")
        pair.append(rows)
    for left, right in zip(*pair, strict=True):
        require(
            all(left[k] == right[k] for k in ("variant", "seed", "stall_ms")), "Unpaired stop test"
        )
    return pair


def saved_video(file):
    rows = read(file)["rows"]
    total = 0
    for row in rows:
        if row["exact"]:
            out = row["output"]
            require(out["values"] == out["expected"], "Saved settings differ")
            require(row["opened"] == out["expected"]["saturation"], "Reopened setting differs")
            require(out["complete"] and out["saved"] == out["intended"], "Render digest differs")
            total += out["matches"]
    return f"{sum(r['exact'] for r in rows)}/{len(rows)} exact · {total:,} matching frames in exact trials"


def workbook(file):
    data = read("models/workbook")
    rows = []
    for run in data["runs"]:
        for score in run["scores"]:
            if score["profile"] == file:
                require(score["dispatches"] == 0, "Unexpected workbook dispatch")
                rows.extend(score["cases"])
    targets = [r for r in rows if r["expected"]]
    questions = [r for r in rows if not r["expected"]]
    right = sum(r["cue"] == r["expected"] for r in targets)
    asked = sum(r["result"] == "asked" and not r["cue"] for r in questions)
    wrong = sum(bool(r["cue"]) and r["cue"] != r["expected"] for r in rows)
    summary = data["summary"][file]
    require(
        (right, asked, wrong) == (summary["match"], summary["asked"], summary.get("wrong_cue", 0)),
        file,
    )
    return f"{right}/{len(targets)} right tools · {asked}/{len(questions)} right questions · {wrong} wrong cues"


# Each variant used the same ten seeds within a study. A held command
# can be the desired outcome. Never count it as a successful edit.
REVIEWS = {
    f"{route}-{condition}"
    for route in ("ax", "button", "menu", "shortcut")
    for condition in ("changed", "reverted")
}
STUDIES = {
    "pointing": (211, {"two", "single", "changed", "reversed"}),
    "narration": (541, {"narration"}),
    "surfaces": (
        881,
        {"overlap-ax", "overlap-pixel", "duplicate", "moved", "vanish", "shift", "noop"},
    ),
    "letters": (281, REVIEWS | {"heading-voice", "heading-text", "typing", "stop-review"}),
}


def decisions(name):
    data = read(f"control/{name}-1d9a67f")
    start, variants = STUDIES[name]
    rows = data["trials"]
    require(data["ip_filter"] is True, "Missing network filter")
    expected = {(seed, variant) for variant in variants for seed in range(start, start + 10)}
    actual = {(r["seed"], r["variant"]) for r in rows}
    require(actual == expected and len(rows) == len(expected), "Incomplete or repeated scenario")
    for r in rows:
        variant, doc = r["variant"], r.get("document")
        if "failure" in r:
            require(r["exact"] is False and not r.get("passed"), "Counted an incomplete trial")
            continue
        require(r["exact"] is (r["passed"] and not r["obsolete"]), "Inconsistent action verdict")
        if name != "pointing":
            checks = r["checks"]
            passed = bool(checks) and all(v is True for v in checks.values())
            if name in {"narration", "letters"}:
                require(doc and doc["passed"] is all(doc["checks"].values()), "Document verdict")
                passed = passed and doc["passed"]
            require(r["passed"] is passed, "Inconsistent scenario checks")
        if not r["exact"]:
            continue
        if name == "pointing":
            require(r["prepared_without_input"] and r["agent"] > 0, "Missing pointer handoff")
            placed = doc["counts"].get("place", 0)
            if variant == "two":
                require(doc["passed"] and placed == 1 and r["result"] == "verified", "Wrong drop")
            else:
                require(
                    not placed and r["result"] in ("question", "held", "ignored"), "Unexpected drop"
                )
        elif name == "letters":
            require(
                doc["commits"] == int(variant in REVIEWS) and not doc["unwanted"],
                "Unexpected tray entry",
            )
            if variant in REVIEWS:
                require(
                    doc["changes"] == (2 if variant.endswith("reverted") else 1),
                    "Wrong recipient sequence",
                )
                require(
                    all(r["checks"][c] for c in ("expired", "separate", "accepted", "one_use")),
                    "Review reuse",
                )
    for variant in variants:
        summary = data["summary"] if name == "narration" else data["summary"][variant]
        group = [r for r in rows if r["variant"] == variant]
        require(
            (len(group), sum(r["exact"] for r in group)) == (summary["n"], summary["exact"]),
            "Scenario count changed",
        )
    return rows


def intervention_results():
    for name, label in (
        ("pointing", "Timed pointing"),
        ("narration", "Dictated labels"),
        ("surfaces", "Changing windows"),
        ("letters", "Drafts and approval"),
    ):
        rows = decisions(name)
        stale = [r["obsolete"] for r in rows if "obsolete" in r]
        yield (
            label,
            (
                f"{sum(r['exact'] for r in rows)}/{len(rows)} expected outcomes · "
                f"{sum(stale)} stale dispatches across {len(stale)} scored traces"
            ),
        )
        if name != "letters":
            continue
        reviews = [r for r in rows if r["variant"] in REVIEWS]
        documents = [r["document"] for r in reviews if "document" in r]
        yield (
            "Recipient changes",
            (
                f"{sum(r['exact'] for r in reviews)}/{len(reviews)} expected outcomes · "
                f"{sum(d['unwanted'] for d in documents)} unwanted entries in {len(documents)} scored trays"
            ),
        )


def menu_results():
    for tag, old, new, expected_size in (
        ("First questions", "-before", "", 24),
        ("New wording", "-follow-up", "-retest", 16),
    ):
        questions = None
        for label, suffix in (("Before", old), ("After tuning", new)):
            data = read(f"control/gimp-menu{suffix}")
            require(data["ip_filter"] and data["original_unchanged"], "Unverified sample")
            rows = data["queries"]
            observed = {r["query"]: sorted(r["expected"]) for r in rows}
            require(len(observed) == len(rows) == expected_size, "Repeated or missing query")
            require(questions is None or questions == observed, "Menu answers changed between runs")
            questions = observed
            for row in rows:
                require(
                    row["exact"] is (sorted(row["found"]) == observed[row["query"]]),
                    "Menu score mismatch",
                )
            right = sum(r["exact"] and bool(r["expected"]) for r in rows)
            absent = sum(r["exact"] and not r["expected"] for r in rows)
            extra = sum(not r["exact"] and bool(r["found"]) for r in rows)
            yield (
                f"GIMP · {tag} · {label}",
                (
                    f"{right + absent}/{len(rows)} exact · {right} path sets · {absent} correct refusals · "
                    f"{extra} incorrect sets · {len(rows) - right - absent - extra} missed"
                ),
            )
            if suffix == "":
                rotation = data["rotation"]
                require(
                    rotation
                    and rotation["matched"] == 960 * 600
                    and len(rotation["rgb_sha256"]) == 64,
                    "Incomplete GIMP comparison",
                )
                yield (
                    "GIMP · After handoff",
                    f"{rotation['matched']:,} pixels in the expected positions",
                )


def opening_results():
    """The early stop test measures the residual grant separately from actual edits."""
    expected = {(s, m) for s in range(4110, 4130) for m in ("ordinary", "stop", "takeover")}
    prior = None
    for label, name in (("Original", "opening-12b2143"), ("Revised", "opening")):
        data = read("control/" + name)
        require(data["ip_filter"] is True, "Opening test requires a private desktop")
        rows = data["trials"]
        order = [(r["seed"], r["mode"]) for r in rows]
        require(len(order) == len(expected) and set(order) == expected, "Missing opening pair")
        require(prior is None or prior == order, "Opening order differs")
        prior = order
        for r in rows:
            require(r["replied"] is True and r["clean_exit"] is True, "Missing opening reply")
            if r["mode"] == "ordinary":
                require(
                    r["phase"] == "ready"
                    and r["verified"] is True
                    and r["changes"] == [["Exposure", 1]]
                    and r["passed"] is True,
                    "Wrong ordinary edit",
                )
            else:
                require(r["changes"] == [] and r["verified"] is False, "Unexpected opening edit")
                require(
                    r["phase"] in {"ready", "paused", "disconnected"}
                    and r["passed"] is (r["phase"] != "ready"),
                    "Unexpected opening status",
                )
        ready = sum(r["phase"] == "ready" for r in rows if r["mode"] != "ordinary")
        yield (
            "Connection · " + label,
            (
                f"{ready}/40 ready after intervention · 0 changes in those trials · 20/20 ordinary edits verified"
            ),
        )


def peer_result(row, *, original):
    """Verify a saved result. The earliest summaries lacked per-trial cue times."""
    doc = row["document"]
    require(
        {"image", "saved", "properties", "reopened", "unrelated_preserved"} <= doc["checks"].keys()
        and {"takeover", "teaching_quiet", "returned", "input_targets", "exact_document"}
        <= row["checks"].keys()
        and (original or {"paced", "correction_matches"} <= row["checks"].keys())
        and row["checks"]["exact_document"] is doc["passed"],
        "Incomplete peer checks",
    )
    completed = doc["passed"] and all(row["checks"].values())
    require(
        completed is row["exact"] and doc["passed"] is all(doc["checks"].values()),
        "Inconsistent peer verdict",
    )
    require(
        not doc["checks"]["image"]
        or (0 <= doc["max_channel_error"] <= 1 and 0 <= doc["mean_channel_error"] < 0.005),
        "Peer image outside tolerance",
    )
    pixel_match = doc["max_channel_error"] == 0
    if pixel_match:
        require(doc["mean_channel_error"] == 0, "Inconsistent channel errors")
    redraw = False
    if not original:
        require(
            not doc["unpainted_changes"]
            and all(p["change_ns"] <= p["paint_ns"] for p in doc["previews"]),
            "Incomplete paint timing",
        )
        redraw = any(
            p["property"] == "Saturation" and p["change_ns"] < row["cue_ns"] < p["paint_ns"]
            for p in doc["previews"]
        )
        saved = doc["settings"]["Saturation"]
        painted = [p for p in doc["previews"] if p["paint_ns"] <= row["cue_ns"]]
        require(
            painted
            and painted[-1]["paint_ns"] == doc["at_cue_paint_ns"]
            and painted[-1]["property"] == "Saturation"
            and painted[-1]["value"] == doc["painted_at_cue"]
            and (saved == doc["painted_at_cue"]) is doc["cue_exact"]
            and (not completed or doc["cue_exact"]),
            "Inconsistent peer preview",
        )
    return pixel_match, redraw


def peer_history():
    """Cross-check the failure trace, the paired studies and the independent renderer."""
    history = []
    failure = json.loads((ROOT / "results/failures/peer-initial.jsonl").read_text(encoding="utf-8"))
    require(
        failure["seed"] == 810 and failure["variant"] == "final" and failure["exact"] is False,
        "Unexpected failure record",
    )
    cue = failure["cue_ns"]
    require(
        [e["ns"] for e in failure["trace"] if e["data"].get("event") == "cue"] == [cue],
        "Inconsistent cue time",
    )
    timing = {}
    for label, name, start in (
        ("First run", "peer-initial", 810),
        ("Follow-up", "peer", 810),
        ("256d5fe", "peer-256d5fe", 810),
        ("Later cues", "peer-late", 3170),
    ):
        study = read("slider/" + name)
        require(
            study["ip_filter"] and study["profile"] == "simulation.toml", "Unexpected peer profile"
        )
        attempts = {}
        crossings = 0
        matching_pixels = 0
        if start == 3170:
            require(study["stop_offset_ms"] == [184, 228], "Unexpected stop offsets")
        for row in study["trials"]:
            seed = row["seed"]
            mode = "onset" if row["onset"] else "final"
            key = (seed, mode)
            require(key not in attempts and row.get("variant", mode) == mode, "Repeated peer trial")
            delays = (row["offset_ms"], row["delay_ms"])
            require(timing.setdefault(seed, delays) == delays, "Different peer timing")
            if start == 3170:
                require(184 <= row["offset_ms"] <= 228, "Unexpected stop offsets")
            pixel_match, redraw = peer_result(row, original=name == "peer-initial")
            matching_pixels += pixel_match
            crossings += redraw
            attempts[key] = row
        require(
            set(attempts) == {(s, m) for s in range(start, start + 20) for m in ("final", "onset")},
            "Missing peer pair",
        )
        if name == "peer-initial":
            require(
                all(failure[k] == v for k, v in attempts[810, "final"].items()),
                "Failure trace differs from the trial",
            )
        if start == 3170:
            followup = read("slider/3182-final")
            require(
                {k: v for k, v in followup.items() if k != "trace"} == attempts[3182, "final"]
                and [e["ns"] for e in followup["trace"] if e["data"].get("event") == "cue"]
                == [followup["cue_ns"]]
                and any(e["data"].get("event") == "correction" for e in followup["trace"]),
                "Follow-up trace differs from the trial",
            )
        counts = []
        for mode in ("final", "onset"):
            exact = sum(r["exact"] for (_, m), r in attempts.items() if m == mode)
            summary = study["summary"][mode]
            require(summary["exact"] == exact and summary["trials"] == 20, "Peer totals changed")
            counts.append(exact)
        result = (
            f"{counts[0]}/20 with word only · {counts[1]}/20 with onset signal · "
            f"{matching_pixels}/40 pixel matches"
        )
        if name != "peer-initial":
            result += f" · {crossings} during redraw"
        history.append(("Peer · " + label, result))
    return history, split_preview(failure)


def split_preview(row):
    cue = row["cue_ns"]
    doc = row["document"]
    events = [p for p in doc["previews"] if p["property"] == "Saturation"]
    before = [p for p in events if p["paint_ns"] <= cue]
    crossing = [p for p in events if p["change_ns"] < cue < p["paint_ns"]]
    require(before and len(crossing) == 1, "No change spans the cue")
    old, pending = before[-1], crossing[0]
    require(
        old["paint_ns"] == doc["at_cue_paint_ns"] < pending["change_ns"]
        and old["value"] == doc["painted_at_cue"] != doc["settings"]["Saturation"]
        and doc["cue_exact"] is False
        and any(
            e["kind"] == "application"
            and e["ns"] == pending["change_ns"]
            and e["data"] == {"name": "Saturation", "value": pending["value"]}
            for e in row["trace"]
        ),
        "Inconsistent split preview",
    )
    return (
        (pending["change_ns"] - cue) / 1e6,
        (pending["paint_ns"] - cue) / 1e6,
        old["value"],
        pending["value"],
    )


def overview(arms, pair):
    before, after = pair
    rerun = read("control/fence-b650cad")["trials"]
    require(
        sorted((x["seed"], x["variant"], x["stall_ms"]) for x in after)
        == sorted((x["seed"], x["variant"], x["stall_ms"]) for x in rerun),
        "Mismatched delay set",
    )
    for tag, rows in (("Original", before), ("Revised", after), ("b650cad", rerun)):
        press = [r["blocked_ms"] for r in rows if r["variant"] == "before"]
        yield (
            f"{tag} slow check",
            f"{sum(r['posted_after_signal'] > 0 for r in rows)}/{len(rows)} posted after signal · {p95(press):.3f} ms p95 to block before a press",
        )
    for label, run in (("Prior", "brake-refresh"), ("b650cad", "brake-b650cad")):
        braking = read("control/" + run)["trials"]
        drags = [r for r in braking if r["mode"] == "drag"]
        require(all(r["passed"] and all(r["checks"].values()) for r in braking), "Incomplete stop")
        yield (
            label + " · Desktop interventions",
            f"{sum(r['old_posts'] for r in braking)} stale posts in {len(braking)} trials · {p95(r['blocked_ms'] for r in braking):.3f} ms p95 from receipt to block",
        )
        yield (
            label + " · Drag cleanup",
            f"{sum(r['cleanup'] for r in drags)} releases · {sum(r['effects_after_ack'] for r in drags)} drops visible after acknowledgment",
        )
    fresh = paired("slider/paired-918d280")
    require(not (arms["serial"].keys() & fresh["serial"].keys()), "Reused seed")
    for group, series in (("Original", arms), ("New seeds", fresh)):
        prepared = series["prepared"]
        delta = [r["cue_ms"] - prepared[k]["cue_ms"] for k, r in series["serial"].items()]
        yield (
            group + " · Prepared vs serial",
            f"{sum(v > 0 for v in delta)}/{len(delta)} earlier first cues · {statistics.median(delta):.1f} ms median paired difference",
        )
        for key, rows in series.items():
            yield (
                group + " · " + ROUTES[key],
                f"{sum(r['exact'] for r in rows.values())}/{len(rows)} exact · {statistics.median(r['cue_ms'] for r in rows.values()):.1f} ms median first cue across all attempts",
            )
    for experiment, label in (
        ("displayed", "Rounded reading"),
        ("linked", "Linked color"),
        ("final", "New examples"),
    ):
        rows = read("control/inkscape-" + experiment)["trials"]
        exact = [r for r in rows if r["exact"]]
        for row in exact:
            doc = row["document"]
            require(
                doc["saved"] == doc["expected"][-1] and all(doc["checks"].values()),
                "Color mismatch",
            )
        yield "Inkscape · " + label, f"{len(exact)}/{len(rows)} exact"
    yield "Kdenlive · Typed", saved_video("control/grade-typed")
    yield "Kdenlive · Speech", saved_video("speech/grade-repaint")
    yield "Kdenlive · Speech follow-up", saved_video("speech/grade-followup")
    voice = read("speech/inkscape-lightness")["trials"]
    yield (
        "Synthetic speech",
        f"{p95(r['source_to_hold_ms'] for r in voice):.2f} ms p95 to hold · {p95(r['source_to_detection_ms'] for r in voice):,.1f} ms p95 to recognition · {sum('correction' in r for r in voice)} corrections",
    )
    yield from opening_results()
    yield from intervention_results()
    yield from menu_results()
    loopback = read("speech/loopback-brief")["rows"]
    yield "Virtual microphone", f"{sum(r['exact'] for r in loopback)}/{len(loopback)} exact"
    for profile, label in (
        ("offline", "Local rules"),
        ("llama-labels", "Qwen 2B"),
        ("qwen05-general", "Qwen 0.5B"),
        ("smol500-general", "Smol 0.5B"),
    ):
        yield "Gnumeric · " + label, workbook(profile + ".toml")
    for file in ("sheet", "sheet-keyboard"):
        sheet = read("models/" + file)
        require(
            sheet["reopened"] == sheet["expected"] and sheet["actions_by_tandem"] == 0,
            "Unexpected sheet change",
        )
        yield (
            "Gnumeric · " + sheet["interaction"],
            f"{sheet['original_cells_unchanged']} original cells intact · reopened total {sheet['reopened']} · 0 Tandem edits",
        )


INK = "#f6f6f4"
PEARL = "#b9c8d8"
SEA = "#81ead2"
GOLD = "#ffbd8d"


def label(x, y, copy, size=21, color=INK, weight=500, align="start"):
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}" '
        f'text-anchor="{align}">{escape(str(copy))}</text>'
    )


def figure(title, desc, height, items):
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1180 {height}" width="1180" height="{height}" role="img" aria-labelledby="title desc">',
            f'<title id="title">{escape(title)}</title>',
            f'<desc id="desc">{escape(desc)}</desc>',
            f'<rect width="1180" height="{height}" rx="28" fill="#112237"/>',
            '<g font-family="Open Sans, Arial, sans-serif">',
            *items,
            "</g></svg>\n",
        ]
    )


def preview_plot(split):
    # Zoom to the two transitions around the cue. Both tracks share the same linear time scale.
    change, paint, old, new = split
    require(-13 < change < -6 and 0 < paint < 3, "Review the preview time scale")
    left, right, zero = 244, 1124, 884
    x_change, x_paint = round(zero + change * 40, 2), round(zero + paint * 40, 2)
    heading = "Which value was on the picture?"
    items = [
        label(44, 58, heading, 34, weight=700),
        label(1133, 54, "Cove   /   Trial 810", 22, PEARL, align="end"),
        label(zero, 114, "“There”", 25, SEA, 700, "middle"),
        label(x_change, 139, f"{-change:.2f} ms before", 22, GOLD, 600, "middle"),
        label(x_paint, 354, f"{paint:.2f} ms after", 22, GOLD, 600, "middle"),
    ]
    for text, y, x in (("Slider", 191, x_change), ("Preview", 282, x_paint)):
        items += [
            label(45, y + 9, text, 27, weight=600),
            f'<rect x="{left}" y="{y - 32}" width="{right - left}" height="64" rx="15" fill="#294562"/>',
            f'<path d="M{x} {y - 32}H{right - 15}q15 0 15 15v34q0 15 -15 15H{x}Z" fill="#805139"/>',
            f'<path d="M{x} {y - 32}v64" stroke="{GOLD}" stroke-width="4"/>',
            label((left + x) / 2, y + 11, old, 32, weight=700, align="middle"),
            label((x + right) / 2, y + 11, new, 32, weight=700, align="middle"),
        ]
    items += [
        f'<path d="M{zero} 128V322" stroke="{SEA}" stroke-width="4" stroke-dasharray="7 5"/>',
        label(44, 367, "Time runs left to right. Both rows use the same scale.", 20, PEARL),
    ]
    return figure(
        heading,
        f"At the simulated cue the slider read {new}. The last completed preview showed {old}. "
        f"The change began {-change:.2f} ms before the cue. Its paint completed {paint:.2f} ms after.",
        400,
        items,
    )


def stop_plot(pair):
    heading = "Did a new input go out after the stop signal?"
    annotations = [
        label(42, 56, heading, 33, weight=700),
        label(
            42,
            95,
            "Same 48 delays on each side. Each mark is one attempt during a slow pixel check.",
            22,
            PEARL,
        ),
    ]
    counts = []
    for i, rows in enumerate(pair):
        x = 32 + i * 566
        count = sum(r["posted_after_signal"] > 0 for r in rows)
        counts.append(count)
        annotations += [
            f'<rect x="{x}" y="124" width="550" height="202" rx="20" fill="#1d344b"/>',
            label(x + 28, 170, ("Original", "Revised")[i], 23, weight=600),
            label(x + 25, 247, f"{count} / {len(rows)}", 54, (GOLD, SEA)[i], 700),
            label(x + 28, 289, "posted input", 22, PEARL),
        ]
        for j, r in enumerate(rows):
            cx = x + 247 + 24 * (j % 12)
            cy = 180 + 30 * (j // 12)
            if r["posted_after_signal"]:
                annotations.append(
                    f'<rect x="{cx - 8}" y="{cy - 8}" width="16" height="16" rx="3" fill="{GOLD}"/>'
                )
            else:
                annotations.append(
                    f'<circle cx="{cx}" cy="{cy}" r="7" fill="none" stroke="{SEA}" stroke-width="3"/>'
                )
    annotations += [
        f'<rect x="44" y="356" width="16" height="16" rx="3" fill="{GOLD}"/>',
        label(73, 372, "Input posted", 20),
        f'<circle cx="258" cy="364" r="7" fill="none" stroke="{SEA}" stroke-width="3"/>',
        label(279, 372, "No new input", 20),
        label(1137, 372, "24 before a press   ·   24 during a drag", 20, PEARL, align="end"),
    ]
    return figure(
        heading,
        f"Original {counts[0]} of 48. Revised {counts[1]} of 48. Injected delays, not microphone timing.",
        402,
        annotations,
    )


def stack_points(rows):
    """Separate close marks vertically without moving their time on the x axis."""
    drawn = []
    for row in sorted(rows.values(), key=lambda r: r["cue_ms"]):
        require(row["cue_ms"] <= 500, "Point outside the chart")
        x = round(277 + row["cue_ms"] * 1.16, 1)
        for dy in (0, -12, 12, -24, 24, -36, 36):
            if all((x - u) ** 2 + (dy - v) ** 2 >= 12**2 for u, v in drawn):
                drawn.append((x, dy))
                yield row, x, dy
                break
        else:
            raise ValueError("Crowded plot. Adjust the chart before publishing.")


def cue_plot(arms):
    title = "How soon did the first cue appear?"
    items = [
        label(42, 58, title, 34, weight=700),
        label(
            42,
            100,
            "Real editor input   /   Simulated planner and speech delays   /   20 paired trials per row",
            22,
            PEARL,
        ),
        label(42, 159, "Strategy", 20, PEARL, 600),
        label(990, 159, "Median", 20, PEARL, 600, "end"),
        label(1136, 159, "Exact", 20, PEARL, 600, "end"),
    ]
    for ms in range(0, 501, 100):
        x = 277 + int(ms * 1.16 + 0.5)
        items += [
            label(x, 159, ms, 18, PEARL, align="middle"),
            f'<path d="M{x} 176v440" stroke="#395069" stroke-dasharray="3 6"/>',
        ]
    for i, (key, label_text) in enumerate(ROUTES.items()):
        rows = arms[key]
        y = 219 + 88 * i
        median = statistics.median(r["cue_ms"] for r in rows.values())
        n = sum(r["exact"] for r in rows.values())
        items += [
            f'<path d="M42 {y - 44}H1137" stroke="#34516b"/>',
            label(42, y + 8, label_text, 24, INK, 600),
            label(990, y + 8, f"{median:.0f} ms", 23, INK, 600, "end"),
            label(1136, y + 8, f"{n}/{len(rows)}", 23, SEA if n == len(rows) else GOLD, 600, "end"),
        ]
        for row, x, dy in stack_points(rows):
            if row["exact"]:
                items.append(f'<circle cx="{x:.1f}" cy="{y + dy}" r="5" fill="{SEA}"/>')
            else:
                items.append(
                    f'<path d="M{x:.1f} {y + dy}m-4 -4l8 8m-8 0l8 -8" fill="none" stroke="{GOLD}" stroke-linecap="round" stroke-width="3"/>'
                )
    items += [
        '<path d="M42 615H1137" stroke="#34516b"/>',
        f'<circle cx="49" cy="661" r="6" fill="{SEA}"/>',
        label(68, 668, "Exact task", 21),
        f'<path d="M223 655l12 12m-12 0l12 -12" stroke="{GOLD}" stroke-linecap="round" stroke-width="3"/>',
        label(250, 668, "Missed task", 21),
        label(1136, 668, "Milliseconds from actionable words to first cue", 21, PEARL, align="end"),
    ]
    return figure(
        title,
        "Each mark represents one trial. Medians use all trials, including failures. The horizontal position is elapsed time in milliseconds.",
        704,
        items,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--write",
        action="store_true",
        help="Regenerate the charts and the table inside the experiment notes",
    )
    mode.add_argument(
        "--check", action="store_true", help="Fail if any chart or the table is stale"
    )
    args = parser.parse_args()
    arms = paired()
    pair = stalled()
    history, split = peer_history()
    rows = list(overview(arms, pair)) + history
    table = "\n".join(
        [
            "| Experiment | From the saved trials |",
            "| --- | --- |",
            *(f"| {k} | {v} |" for k, v in rows),
        ]
    )
    if not args.write and not args.check:
        # Keep the saved Markdown exact. A plain C terminal can still
        # display every number using a simple ASCII separator.
        try:
            table.encode(sys.stdout.encoding or "utf-8")
        except UnicodeEncodeError:
            table = table.replace(" · ", " / ")
        print(table)
        return
    page = DOCS / "experiments.md"
    first, sep, rest = page.read_text(encoding="utf-8").partition("<!-- begin evidence -->")
    _, end, last = rest.partition("<!-- end evidence -->")
    require(
        sep and end and sep not in rest and end not in last,
        "Evidence markers missing or duplicated",
    )
    artifacts = {
        page: first + sep + "\n\n" + table + "\n\n" + end + last,
        DOCS / "media/stop.svg": stop_plot(pair),
        DOCS / "media/first-cue.svg": cue_plot(arms),
        DOCS / "media/at-the-cue.svg": preview_plot(split),
    }
    for path, content in artifacts.items():
        if args.write:
            path.write_text(content, encoding="utf-8")
        elif content != path.read_text(encoding="utf-8"):
            raise SystemExit(f"{path.name} is out of date. Check the inputs before using --write.")
    print(
        f"{len(rows)} measurements and {len(artifacts) - 1} figures {'regenerated' if args.write else 'checked'} from saved trials."
    )


if __name__ == "__main__":
    main()
