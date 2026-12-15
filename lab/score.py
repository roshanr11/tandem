"""External scorer. Read outputs only after the agent has relinquished control."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image


def verify(
    path: Path,
    audit: Path,
    expected: dict[str, int],
    handoff_ns: int,
    cue_ns: int,
    exposure_step: int = 1,
) -> dict:
    doc = json.loads(path.read_text())
    events = [json.loads(line) for line in audit.read_text().splitlines()]
    raw = base64.b64decode(doc["rendered"], validate=True)
    base = base64.b64decode(doc["base"], validate=True)
    pixels = np.asarray(Image.open(io.BytesIO(base)).convert("RGB"), dtype=np.float32)
    rendered = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"))
    luma = pixels[:, :, 0] * 0.2126 + pixels[:, :, 1] * 0.7152 + pixels[:, :, 2] * 0.0722
    # Reference computation is independent of the editor's render function.
    factor = expected["Saturation"] * 0.02
    calculated = pixels + factor * (pixels - luma[:, :, None])
    calculated += expected["Warmth"] * np.array([1.2, 0.1, -1.1], dtype=np.float32)
    correct = np.clip(calculated * 2.0 ** expected["Exposure"], 0, 255).astype(np.int16)
    # Floating point association can change a last bit on the uint8 boundary.
    err = np.abs(rendered.astype(np.int16) - correct)
    digest = hashlib.sha256(raw).hexdigest()
    changes = [e for e in events if e["kind"] == "change" and e["t"] < handoff_ns]
    actual = {k: 0 for k in expected}
    for e in changes:
        actual[e["name"]] = e["value"]
    exposure = [e["value"] for e in changes if e["name"] == "Exposure"]
    warmth = [e["value"] for e in changes if e["name"] == "Warmth"]
    reopened = [e for e in events if e["kind"] == "reopen"]
    previews = [e for e in events if e["kind"] == "paint" and e["t"] < handoff_ns]
    at_cue = [e for e in previews if e["t"] <= cue_ns]
    painted = at_cue[-1]["values"]["Saturation"] if at_cue else None
    # Qt reports when the preview paint routine finishes. More than one
    # document change can be coalesced into a single preview paint.
    pending = None
    paints = []
    for event in events:
        if event["t"] >= handoff_ns:
            break
        if event["kind"] == "change":
            pending = event
        elif event["kind"] == "paint" and pending:
            if event["values"][pending["name"]] == pending["value"]:
                paints.append(
                    {
                        "change_ns": pending["t"],
                        "paint_ns": event["t"],
                        "property": pending["name"],
                        "value": pending["value"],
                    }
                )
            pending = None
    checks = {
        "properties": doc["adjustments"] == expected == actual,
        "image": bool(
            err.max() <= 1 and err.mean() < 0.005 and not np.array_equal(pixels, rendered)
        ),
        "saved": digest == doc["sha256"]
        and any(
            e["kind"] == "save" and e["sha256"] == digest and e["t"] >= handoff_ns for e in events
        ),
        "reopened": bool(
            len(reopened) == 1
            and reopened[0]["values"] == expected
            and reopened[0]["sha256"] == digest
        ),
        "exposure_only": exposure == [exposure_step, 0],
        "unrelated_preserved": warmth == [expected["Warmth"]] and bool(warmth[0]),
        "no_global_undo": not any(
            e["kind"] == "KeyPress" and e["key"] == ord("Z") and e["t"] < handoff_ns for e in events
        ),
        "no_secondary": not any(e.get("button") == 2 for e in events),
    }
    return {
        "passed": all(checks.values()),
        "painted_at_cue": painted,
        "previews": paints,
        "unpainted_changes": len(changes) - len(paints),
        "at_cue_paint_ns": at_cue[-1]["t"] if at_cue else None,
        "residual": actual["Saturation"] - painted if painted is not None else None,
        "cue_exact": actual["Saturation"] == painted,
        "checks": checks,
        "settings": doc["adjustments"],
        "max_channel_error": int(err.max()),
        "mean_channel_error": float(err.mean()),
        "events": len(events),
        "changes": len(changes),
        "sha256": digest,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("document", type=Path)
    ap.add_argument("audit", type=Path)
    ap.add_argument("expected", type=json.loads)
    ap.add_argument("handoff_ns", type=int)
    ap.add_argument("cue_ns", type=int)
    ap.add_argument("--exposure-step", type=int, default=1)
    args = ap.parse_args()
    print(
        json.dumps(
            verify(
                args.document,
                args.audit,
                args.expected,
                args.handoff_ns,
                args.cue_ns,
                args.exposure_step,
            )
        )
    )
