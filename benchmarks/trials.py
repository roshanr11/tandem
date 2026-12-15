"""Paired, seeded trials on disposable desktops. Failures stay in the denominator."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import random
import resource
import statistics
import time
from pathlib import Path

from aftertouch.adapters.rules import Simulator
from aftertouch.session import Settings
from aftertouch.timing import MS
from aftertouch.types import Route


def quantiles(items):
    values = sorted(x for x in items if x is not None)
    if not values:
        return {"n": 0}
    result = {"n": len(values), "p50": round(statistics.median(values), 3)}
    if len(values) >= 20:
        result["p95"] = round(values[math.ceil(len(values) * 0.95) - 1], 3)
    return result


def inspect(row):
    invalid = 0
    obsolete = 0
    frames = 0
    sent = 0
    early = 0
    wrong = 0
    times = {}
    for event in row.get("trace", []):
        k = event["kind"]
        data = event["data"]
        if k in ("brake", "ack", "invalidate"):
            # A brake creates a tombstone. Only a later begin() can mint a new ticket.
            invalid = max(invalid, event["epoch"] + int(k != "invalidate"))
        if k == "dispatch":
            obsolete += int(event["epoch"] < invalid)
        if k == "frame":
            frames += 1
        if k == "observation":
            sent += 1
        if k == "cue" and data.get("early"):
            early += 1
        if k == "early_result" and not data["matched"]:
            wrong += 1
        if k == "speech":
            times.setdefault("actionable", data["onset_ns"])
            if data["final"]:
                times.setdefault("final", data["end_ns"])
        times.setdefault(k, event["ns"])
    row["obsolete"] = obsolete
    row["frames"] = frames
    row["sent"] = sent
    row["early_cues"] = early
    row["wrong_early"] = wrong
    row["prefetch"] = sum(e["kind"] == "prefetch" for e in row.get("trace", []))
    row["reused"] = sum(e["kind"] == "draft_reused" for e in row.get("trace", []))
    for target, a, b in [
        ("cue_ms", "actionable", "cue"),
        ("speech_end_to_cue_ms", "final", "cue"),
        ("handoff_ms", "actionable", "handoff"),
        ("end_to_handoff_ms", "final", "handoff"),
    ]:
        if a in times and b in times:
            row[target] = (times[b] - times[a]) / MS
    row["exact"] = bool(
        row["passed"] and row.get("document", {}).get("cue_exact") and not obsolete and not wrong
    )
    return row


def summarize(rows):
    summary = {}
    for name in dict.fromkeys(row["variant"] for row in rows):
        sample = [r for r in rows if r["variant"] == name]

        def metrics(kind, key, sample=sample):
            return quantiles(
                e["data"][key]
                for r in sample
                for e in r.get("trace", [])
                if e["kind"] == kind and key in e["data"]
            )

        s = summary[name] = {
            "attempts": len(sample),
            "timeouts": sum(
                any(term in r.get("failure", "").lower() for term in ("timed out", "timeout"))
                for r in sample
            ),
            "audit_missing": sum("document" not in r for r in sample),
            "unpainted_changes": sum(
                r.get("document", {}).get("unpainted_changes", 0) for r in sample
            ),
            "app_render_ms": quantiles(
                (preview["paint_ns"] - preview["change_ns"]) / MS
                for r in sample
                for preview in r.get("document", {}).get("previews", ())
            ),
            "cue_mismatch": sum(r.get("document", {}).get("cue_exact") is False for r in sample),
            "corrected_automatically": sum(
                r.get("brake", {}).get("corrected") is True for r in sample
            ),
            "corrected_on_request": sum(
                r.get("outcomes", {}).get("correction") == "verified" for r in sample
            ),
            "completed": sum(r.get("completed", r["passed"]) for r in sample),
            "exact": sum(r["exact"] for r in sample),
            "failures": [
                [r["seed"], r.get("failure", "cue or score mismatch")]
                for r in sample
                if not r["exact"]
            ],
        }
        for field in (
            "obsolete",
            "frames",
            "sent",
            "early_cues",
            "wrong_early",
            "requests",
            "prefetch",
            "reused",
        ):
            s[field] = sum(r.get(field, 0) for r in sample)
        for field in (
            "completion_ms",
            "reopened_ms",
            "end_to_handoff_ms",
            "cue_ms",
            "speech_end_to_cue_ms",
            "handoff_ms",
            "cpu_seconds",
            "elapsed",
            "residual_before",
        ):
            s[field] = quantiles(r.get(field) for r in sample if r["exact"])
        for output, kind, key in [
            ("capture_ms", "frame", "cost_ms"),
            ("planner_ms", "proposal", "delay_ms"),
            ("observation_age_ms", "observation", "age_ms"),
            ("policy_ms", "policy", "cost_ms"),
            ("age_at_dispatch_ms", "dispatch", "age_ms"),
            ("post_ms", "dispatch", "post_ms"),
            ("visible_ms", "effect", "observed_ms"),
            ("brake_ms", "brake", "latency_ms"),
            ("sample_age_ms", "settled", "sample_age_ms"),
        ]:
            s[output] = metrics(kind, key)
    return summary


def cpu():
    stats = [resource.getrusage(r) for r in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
    return sum(r.ru_utime + r.ru_stime for r in stats)


def system():
    info = platform.uname()
    cpuinfo = Path("/proc/cpuinfo")
    lines = cpuinfo.read_text().splitlines() if cpuinfo.is_file() else []
    return {
        "os": info.system,
        "kernel": info.release,
        "arch": info.machine,
        "cpu": next(
            (line.split(":", 1)[-1].strip() for line in lines if line.startswith("model name")),
            platform.processor() or "unknown",
        ),
        "cores": os.cpu_count(),
        "python": platform.python_version(),
        "cpu_max": Path("/sys/fs/cgroup/cpu.max").read_text().strip()
        if Path("/sys/fs/cgroup/cpu.max").is_file()
        else None,
    }


VARIANTS = {
    "serial": (True, False, Route.AX),
    "concurrent": (False, False, Route.AX),
    "early": (False, True, Route.AX),
    "prepared": (False, True, Route.AX),
    "pixel": (False, True, Route.PIXEL),
}


async def trials(output: Path, seeds: list[int], variants: list[str]):
    from lab.run import run

    await asyncio.to_thread(output.mkdir, parents=True, exist_ok=True)
    rows = []
    for seed in seeds:
        order = variants.copy()
        rng = random.Random(seed)
        delay = rng.randint(110, 275)
        offset = rng.randint(30, 184)
        latency = rng.uniform(0.05, 0.15)
        rng.shuffle(order)
        for name in order:
            print(f"{seed:04d} {name:12s}", end=" ", flush=True)
            serial, early, route = VARIANTS[name]
            settings = Settings(
                serial=serial,
                early=early,
                reuse_drafts=name != "early",
                autocorrect=True,
                route=route,
                pace=0.18,
            )
            started = time.monotonic()
            initial = cpu()
            try:
                async with asyncio.timeout(25):
                    row = await run(
                        seed,
                        settings=settings,
                        planner=Simulator(default=latency),
                        stall=False,
                        delay_ms=delay,
                        offset_ms=offset,
                    )
            except Exception as err:
                row = {"passed": False, "seed": seed, "failure": type(err).__name__, "trace": []}
            row.update(
                variant=name,
                delay_ms=delay,
                offset_ms=offset,
                latency_ms=1000 * latency,
                elapsed=time.monotonic() - started,
                cpu_seconds=cpu() - initial,
            )
            inspect(row)
            rows.append(row)
            print("exact" if row["exact"] else row.get("failure", "mismatch"), flush=True)
            (output / f"{seed:04d}-{name}.json").write_text(json.dumps(row) + "\n")
    results = {
        "hardware": system(),
        "ip_filter": os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        "seeds": seeds,
        "summary": summarize(rows),
        "trials": [{k: v for k, v in row.items() if k != "trace"} for row in rows],
    }
    (output / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", type=int, default=101)
    ap.add_argument("--count", type=int, default=20)
    ap.add_argument("--output", type=Path, default=Path("runs/paired"))
    ap.add_argument("--variants", nargs="+", choices=list(VARIANTS), default=list(VARIANTS))
    args = ap.parse_args()
    asyncio.run(
        trials(args.output, list(range(args.start, args.start + args.count)), args.variants)
    )
