"""An explicitly authorized, one-turn, read-only smoke test on a synthetic window."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from dataclasses import asdict, replace
from pathlib import Path

from aftertouch.config import load
from aftertouch.desktop.x11 import XDesktop
from aftertouch.policy import Grant
from aftertouch.session import Session
from aftertouch.timing import Words

from .audio import synthesize
from .environment import editor

ASK = "Show me saturation"
KEYS = {"responses": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}


async def exercise(provider, settings, *, consent, audio=False):
    if (
        settings.local_only
        or provider.capabilities.local
        or consent != provider.capabilities.destination
    ):
        await provider.close()
        raise ValueError("Missing destination consent")
    if os.getenv("AFTERTOUCH_LAB") != "private":
        await provider.close()
        raise ValueError("Requires scripts/isolated")
    if audio and "audio/pcm;rate=16000" not in provider.capabilities.modalities:
        await provider.close()
        raise ValueError("Audio not supported by this profile")
    pcm = synthesize(ASK) if audio else b""
    async with editor(71) as trial:
        desktop = XDesktop([trial.surface])
        options = replace(
            settings, early=False, request_budget=1, session_seconds=55, autocorrect=False
        )
        async with Session(desktop, provider, options) as session:
            await session.connect([Grant(trial.surface)], consent=consent)
            if audio:
                session.mic(True)
                await session.start_live_audio(consent)
                then = time.monotonic_ns()
                for index in range(0, len(pcm), 640):
                    frame = pcm[index : index + 640]
                    ns = then + index * 31250
                    await asyncio.sleep(
                        max(0, (ns + len(frame) * 31250 - time.monotonic_ns()) / 1e9)
                    )
                    session.live_chunk(ns, frame)
                result = await session.hear(
                    Words("synthetic", 1, ASK, then, time.monotonic_ns(), True)
                )
            else:
                result = await session.command(ASK)
            mark = desktop.overlay.mark
            target = session.timeline.latest and session.timeline.latest.find("Saturation")
            trace = session.trace.snapshot()
            success = bool(
                result.status == "shown"
                and mark
                and target
                and mark.rect == target.rect
                and not any(e.kind == "dispatch" for e in trace)
            )
    return {
        "passed": success,
        "status": result.status,
        "audio": audio,
        "statistics": getattr(provider, "stats", None),
        "inference": [asdict(row) for row in getattr(provider, "history", ())],
    }


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=KEYS)
    parser.add_argument("--consent", help="Exact destination receiving synthetic content")
    parser.add_argument("--allow-provider-charges", action="store_true")
    parser.add_argument("--include-synthetic-audio", action="store_true")
    args = parser.parse_args()
    profile = load(Path("configs") / (args.mode + ".toml"))
    if profile.planner.adapter != args.mode:
        parser.error("Profile changed")
    provider = profile.planner.create()
    destination = provider.capabilities.destination
    if args.consent != destination or not args.allow_provider_charges:
        await provider.close()
        parser.error("Requires --consent " + destination + " --allow-provider-charges")
    if not os.getenv(KEYS[args.mode]):
        await provider.close()
        parser.error("No credential in environment for this provider")
    if os.getenv("AFTERTOUCH_LAB") != "private":
        await provider.close()
        parser.error("Run under scripts/isolated")
    try:
        data = await exercise(
            provider,
            profile.settings(),
            consent=destination,
            audio=args.include_synthetic_audio,
        )
    except Exception as err:
        # Avoid printing provider error bodies, headers or caller-supplied media.
        raise SystemExit("Smoke test failed (" + type(err).__name__ + ")") from None
    print(json.dumps(data, indent=2))
    raise SystemExit(0 if data["passed"] else 1)


if __name__ == "__main__":
    asyncio.run(main())
