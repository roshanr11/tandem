"""Continuous, paced speech in Inkscape. No forced recognition endpoints."""

import argparse
import asyncio
import json
import os
import random
import traceback
from collections import Counter
from pathlib import Path

from lab.environment import require_isolated
from lab.printvoice import run

from .printshop import runner_event
from .trials import quantiles, system
from .voice import HELD_OUT, VOICES


def summary(rows):
    voice = [r for r in rows if "spoken" in r]
    return dict(
        attempts=len(rows),
        exact=sum(r["exact"] for r in rows),
        audited=sum("document" in r for r in rows),
        obsolete=sum(r.get("obsolete", 0) for r in rows),
        wrong_early=sum(r.get("wrong_early", 0) for r in rows),
        stop_reports=len(voice),
        cue_status=dict(Counter(r["cue_status"] for r in voice)),
        followups=dict(Counter(item for r in rows for item in r.get("followups", []))),
        exact_without_followup=sum(r["exact"] and not r.get("followups") for r in rows),
        optical_bracketed=sum(r["optical_bracketed"] for r in voice),
        two_point=sum(r.get("two_point", 0) for r in rows),
        with_two_point=sum(r.get("two_point", 0) > 0 for r in rows),
        sample_source=dict(Counter(r["brake"]["sample_source"] for r in voice)),
        changed_since_onset=sum(r["spoken"] != r["settled_rgb"] for r in voice),
        corrections=sum("correction" in r for r in rows),
        matched_after=sum(r.get("document", {}).get("cue_exact", False) for r in rows),
        timeouts=sum(
            "Timed out" in r.get("failure", "") or "Timeout" in r.get("failure", "") for r in rows
        ),
        **{
            key: quantiles(r.get(key) for r in rows)
            for key in (
                "source_to_hold_ms",
                "source_to_detection_ms",
                "onset_to_hold_ms",
                "onset_to_detection_ms",
                "detection_to_block_ms",
                "optical_age_ms",
                "session_ms",
                "worst_source_lag_ms",
            )
        },
    )


async def series(
    model, count, start, output, held_out, skip_missing, recover=False, cue_phrase="there"
):
    require_isolated()
    voices = HELD_OUT if held_out else VOICES
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for i in range(count):
        seed = start + i
        voice = voices[i % len(voices)]
        delay = random.Random(seed).uniform(0.78, 1.28)
        opened = runner_event("start")
        try:
            async with asyncio.timeout(45):
                row = await run(
                    model,
                    seed=seed,
                    voice=voice,
                    hold_delay=delay,
                    skip_missing=skip_missing,
                    recover=recover,
                    cue_phrase=cue_phrase,
                )
        except Exception as exc:
            traceback.print_exc()
            row = dict(
                seed=seed,
                voice=voice,
                variant="inkscape",
                passed=False,
                exact=False,
                failure=type(exc).__name__,
                trace=[opened, runner_event(type(exc).__name__)],
            )
        (output / f"{seed}.json").write_text(json.dumps(row) + "\n")
        row.pop("trace", None)
        transcript = row.pop("commands", [])
        row["final"] = [item.get("final", "") for item in transcript]
        print(
            "TRIAL",
            seed,
            voice,
            row["exact"],
            row.get("failure", ""),
            row.get("brake", {}).get("sample_source"),
            row.get("final"),
            flush=True,
        )
        rows.append(row)
    report = dict(
        system=system(),
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        method="Vosk small en-us 0.15, eSpeak NG at 145, local commands. New print and hold delay each trial. Independent optical and saved SVG checks.",
        voices=list(voices),
        skip_missing=skip_missing,
        recover=recover,
        cue_phrase=cue_phrase,
        summary=summary(rows),
        trials=rows,
    )
    (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model", type=Path)
    ap.add_argument("--count", type=int, default=20)
    ap.add_argument("--start", type=int, default=8101)
    ap.add_argument("--held-out", action="store_true")
    ap.add_argument("--skip-missing", action="store_true")
    ap.add_argument(
        "--recover", action="store_true", help="Allow one spoken response per clarification"
    )
    ap.add_argument(
        "--cue-phrase", choices=("there", "right there", "that is enough"), default="there"
    )
    ap.add_argument("--output", type=Path, default=Path("runs/inkvoice"))
    asyncio.run(series(**vars(ap.parse_args())))
