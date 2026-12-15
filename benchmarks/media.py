"""A Gemini Live wire test under a genuine mid-utterance layout change.

A local WebSocket peer receives PCM and clean JPEGs. A deterministic optical
routine chooses a color from either the first or the last image it has received
by end-of-speech. The host still gets to refuse stale coordinates.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import random
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
from PIL import Image
from websockets.asyncio.client import unix_connect
from websockets.asyncio.server import unix_serve

from aftertouch.adapters.live import Gemini
from aftertouch.desktop.x11 import XDesktop
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.timing import MS, Words
from aftertouch.types import Route
from lab.audio import synthesize
from lab.environment import Driver

from .reaction import SWATCHES, expectation, proof, score, task, wait_for
from .trials import inspect, quantiles, system


def locate(jpeg, word):
    """A deliberately narrow optical peer. Inputs are a color word and a JPEG."""
    with Image.open(io.BytesIO(jpeg)) as image:
        hsv = np.asarray(image.convert("HSV"))
    hue, saturation, level = (hsv[:, :, i] for i in range(3))
    lo, hi = {
        "Cobalt": (141, 173),
        "Fern": (91, 114),
        "Plum": (204, 245),
        "Lagoon": (116, 140),
        "Ochre": (18, 39),
        "Poppy": (0, 16),
    }[word]
    y, x = np.nonzero((hue >= lo) & (hue <= hi) & (saturation >= 80) & (level >= 82))
    if x.size < 500:
        raise ValueError("No strong color match")
    return [int(np.median(x)), int(np.median(y))]


class Peer:
    def __init__(self, variant):
        self.variant = variant
        self.frames = []
        self.locations = []
        self.samples = 0
        self.status = None
        self.proposed_ns = None
        self.moved_during_audio = False
        self.started = False
        self.ended = False

    async def serve(self, ws):
        prompt = ""
        first = latest = None
        async for raw in ws:
            obj = json.loads(raw)
            if "setup" in obj:
                await ws.send(json.dumps({"setupComplete": {}}))
                continue
            if "toolResponse" in obj:
                response = obj["toolResponse"]["functionResponses"][0]
                if response["id"] == "swatch":
                    self.status = response["response"]["output"]["status"]
                continue
            message = obj["realtimeInput"]
            if "activityStart" in message:
                self.started = True
            if "audio" in message:
                self.samples += len(base64.b64decode(message["audio"]["data"], validate=True)) // 2
            if "video" in message:
                image = base64.b64decode(message["video"]["data"], validate=True)
                if not first:
                    first = image
                elif image != first and self.samples and not self.ended:
                    self.moved_during_audio = True
                latest = image
                self.frames.append(time.monotonic_ns())
            if "text" in message:
                prompt = message["text"]
            if "activityEnd" in message:
                self.ended = True
                key = prompt.splitlines()[0].split()[-1]
                instruction = json.loads(prompt.rsplit("\nUser instruction ", 1)[1])
                color = instruction.split()[-1]
                # Never inspect the test fixture, AX centers, scorer or seed.
                self.locations = [locate(img, color) for img in (first, latest)]
                point = self.locations[0 if self.variant == "start" else 1]
                args = {"op": "click", "target": color, "point": point, "request_id": key}
                self.proposed_ns = time.monotonic_ns()
                call = {"name": "propose", "id": "swatch", "args": args}
                await ws.send(json.dumps({"toolCall": {"functionCalls": [call]}}))


async def run(seed, variant):
    spec = task(seed, "moving")
    # Spoken clip and a separately injected, matching transcript. No ASR or
    # foundation model is under test in this protocol experiment.
    text = "Please choose " + spec["target"]
    pcm = await asyncio.to_thread(synthesize, text, "en-us")
    pcm = pcm.ljust(1600 * 32, b"\x00")
    with tempfile.TemporaryDirectory(prefix="proof-ws-") as folder:
        sock = str(Path(folder) / "turn.sock")
        peer = Peer(variant)
        async with unix_serve(peer.serve, sock), proof(seed, spec, "moving") as trial:
            planner = Gemini(connector=lambda: unix_connect(sock))
            cap = planner.capabilities
            settings = Settings(local_only=False, request_budget=2, route=Route.PIXEL)
            host = XDesktop([trial.surface])
            async with Session(host, planner, settings, expectation=expectation) as s:
                await s.connect(
                    [
                        Grant(
                            trial.surface,
                            control=True,
                            disposable=True,
                            approved_controls=frozenset(SWATCHES),
                        )
                    ],
                    consent=cap.destination,
                )
                s.set_control(False)
                d = Driver()
                try:
                    d.move(7, 7)
                    d.key("F6")
                finally:
                    d.close()
                await asyncio.sleep(0.105)
                s.set_control(True)
                s.mic(True)
                await s.start_live_audio(cap.destination)
                onset = time.monotonic_ns()
                await s.hear(Words("color", 1, "Please choose", onset, onset, False))
                for offset in range(0, len(pcm), 640):
                    chunk = pcm[offset : offset + 640]
                    await wait_for(onset, (offset + len(chunk)) / 32)
                    s.live_chunk(onset + offset * 31250, chunk)
                final = time.monotonic_ns()
                out = await s.hear(Words("color", 2, text, onset, final, True))
                await asyncio.sleep(0.115)
                log = [asdict(e) for e in s.trace.snapshot()]
            doc = await score(
                trial,
                target=spec["target"],
                ink=SWATCHES[spec["target"]],
                onset_ns=onset,
                final_ns=final,
                arrived_ns=peer.proposed_ns,
                situation="moving",
            )
            posts = [e for e in log if e["kind"] == "dispatch"]
            intervals = [(b - a) / MS for a, b in zip(peer.frames, peer.frames[1:], strict=False)]
            checks = {
                "pcm_complete": peer.started and peer.ended and peer.samples * 2 == len(pcm),
                "updated_pixels": peer.moved_during_audio
                and len(peer.locations) == 2
                and peer.locations[0] != peer.locations[1],
                "rate": bool(intervals and min(intervals) >= 990),
                "commit_after_final": all(e["ns"] >= final for e in posts),
                "status": peer.status == out.status and planner.stats["responses"] == 1,
                "correct_effect": doc["passed"] and out.verified,
                "mid_speech": doc["checks"]["timing"],
            }
            row = dict(
                seed=seed,
                variant=variant,
                status=out.status,
                checks=checks,
                passed=all(checks.values()),
                trace=log,
                document=doc,
                cue_ns=final,
                peer_frames=len(peer.frames),
                frame_age_ms=[e["data"]["age_ms"] for e in log if e["kind"] == "observation"],
                posts=len(posts),
                metrics=planner.stats,
                frame_intervals_ms=intervals,
                proposal_ms=(peer.proposed_ns - final) / MS if peer.proposed_ns else None,
                visible_to_proposal_ms=(peer.proposed_ns - doc["visible_ns"]) / MS
                if peer.proposed_ns and doc["visible_ns"]
                else None,
            )
            inspect(row)
            row["exact"] = row["passed"] and row["obsolete"] == 0
            return row


async def series(output, count, start):
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for seed in range(start, start + count):
        variants = ["start", "latest"]
        random.Random(seed).shuffle(variants)
        for variant in variants:
            try:
                async with asyncio.timeout(11):
                    row = await run(seed, variant)
            except Exception as error:
                row = dict(seed=seed, variant=variant, exact=False, failure=type(error).__name__)
            (output / f"{seed}-{variant}.json").write_text(json.dumps(row) + "\n")
            row.pop("trace", None)
            print(
                seed,
                variant,
                row["exact"],
                row.get("failure", row.get("status")),
                [k for k, v in row.get("checks", {}).items() if not v],
                flush=True,
            )
            rows.append(row)
    summary = {}
    for variant in variants:
        group = [r for r in rows if r["variant"] == variant]
        summary[variant] = dict(
            n=len(group),
            exact=sum(r["exact"] for r in group),
            missing=sum("document" not in r for r in group),
            wrong=sum(r.get("document", {}).get("wrong", 0) for r in group),
            posts=sum(r.get("posts", 0) for r in group),
            obsolete=sum(r.get("obsolete", 0) for r in group),
            held=sum(r.get("status") == "held" for r in group),
            frames_captured=sum(r.get("frames", 0) for r in group),
            frames_observed=sum(r.get("peer_frames", 0) for r in group),
            frame_age_ms=quantiles(i for r in group for i in r.get("frame_age_ms", [])),
            end_to_proposal_ms=quantiles(r.get("proposal_ms") for r in group),
            visible_to_proposal_ms=quantiles(r.get("visible_to_proposal_ms") for r in group),
            end_to_activation_ms=quantiles(
                r.get("document", {}).get("final_to_selection_ms") for r in group
            ),
            frame_interval_ms=quantiles(i for r in group for i in r.get("frame_intervals_ms", [])),
        )
    result = dict(
        hardware=system(),
        provider="local optical WebSocket stub, synthetic speech and injected text",
        ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
        summary=summary,
        trials=rows,
    )
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--count", type=int, default=10)
    ap.add_argument("--start", type=int, default=618)
    ap.add_argument("--output", type=Path, default=Path("runs/media"))
    asyncio.run(series(**vars(ap.parse_args())))
