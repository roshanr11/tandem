"""Public slider task. The actor gets frames and typed/spoken instructions only."""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import subprocess
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path

from aftertouch.adapters.rules import Fault, Simulator
from aftertouch.config import load
from aftertouch.desktop.x11 import XDesktop
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.timing import MS, Words
from aftertouch.types import Refused, Route

from .environment import Driver, editor, save_reopen, wait_until
from .variations import variation


def task(seed: int):
    randomizer = random.Random(seed)
    return {
        "show": randomizer.choice(
            [
                "Show me where to adjust saturation.",
                "Where is the saturation slider?",
                "Point to saturation.",
            ]
        ),
        "move": randomizer.choice(
            [
                "Okay, you do it. Bring it up slowly.",
                "Raise saturation gradually.",
                "Keep turning saturation up slowly.",
            ]
        ),
        "more": "A bit more.",
        "stop": randomizer.choice(["There.", "Right there.", "That's it."]),
        "expose": randomizer.choice(["Now raise exposure by one.", "Increase exposure by 1."]),
        "undo": randomizer.choice(
            [
                "Actually, undo just that. Keep the color.",
                "Restore exposure.",
                "Undo only exposure.",
            ]
        ),
        "handoff": "Show me what you changed. I'll do the next one.",
    }


async def run(
    seed=5,
    *,
    planner=None,
    settings: Settings | None = None,
    verbose=False,
    delay_ms=220,
    render_delay=0,
    record=None,
    reporter=None,
    stall=True,
    offset_ms=115,
    consent=None,
    pointer=None,
    unfamiliar=False,
):
    scene = variation(seed) if unfamiliar else None
    prompts = scene.words if scene else task(seed)
    labels = scene.labels if scene else ("Saturation", "Exposure", "Warmth")
    direction = scene.direction if scene else 1
    exposure = scene.exposure if scene else 1
    settings = settings or Settings(autocorrect=True, pace=0.18)
    provider = planner or Simulator()
    start = time.monotonic_ns()
    outcomes = {}
    result = {
        "seed": seed,
        "provider": provider.capabilities.name,
        "route": settings.route.value,
        "serial": settings.serial,
        "early": settings.early,
        "passed": False,
        "completed": False,
        "outcomes": outcomes,
    }

    def say(*args):
        if verbose:
            print(*args, flush=True)
        if reporter:
            reporter(*args)

    if scene:
        result["variation"] = asdict(scene)
    async with editor(seed, render_delay, labels=scene.labels if scene else None) as trial:
        # The planner receives neither the editor arguments nor the oracle or log path.
        desktop = XDesktop([trial.surface], pixel_only=settings.route == Route.PIXEL)
        async with Session(desktop, provider, settings, pointer=pointer) as session:

            def note(key, outcome):
                outcomes[key] = outcome.status
                say("·", outcome.message)

            async def command(key):
                say("›", prompts[key])
                outcome = await session.command(prompts[key])
                note(key, outcome)
                return outcome

            try:
                await session.connect(
                    [Grant(trial.surface, True, sliders=True, disposable=True)], consent=consent
                )
                if record:
                    record.start()
                start = time.monotonic_ns()
                session.mic(True)  # Transcript events only, no physical microphone opened.
                onset = time.monotonic_ns()
                await session.hear(
                    Words("show", 1, prompts["show"], onset, onset, False), stable=True
                )
                await asyncio.sleep(0.23)
                say("›", prompts["show"])
                shown = await session.hear(
                    Words("show", 2, prompts["show"], onset, time.monotonic_ns(), True)
                )
                note("show", shown)
                original = session.timeline.latest
                if shown.status != "shown" or not desktop.overlay.mark:
                    raise AssertionError("No visible cue")
                cue = desktop.overlay.mark
                intended = original.find(labels[0]) if original else None
                if not intended or cue.rect != intended.rect:
                    raise AssertionError("Wrong cue")
                result["grounded"] = True
                while_marked = await session.obs.fresh(after_ns=time.monotonic_ns())
                if original.digest != while_marked.digest or any(
                    e.kind == "dispatch" for e in session.trace.events
                ):
                    raise AssertionError("Teaching changed the captured document")
                result["cue_clean"] = True
                say("›", prompts["move"])
                moving = asyncio.create_task(session.command(prompts["move"]))
                await wait_until(
                    lambda: (
                        moving.done()
                        or (
                            session.actions.moving and direction * session.actions.moving.after >= 2
                        )
                    ),
                    settings.lease_seconds + 2,
                )
                if moving.done():
                    note("move", moving.result())
                    raise AssertionError("No renewable movement")
                await command("more")
                # A superseded response which will outlive cancellation.
                if (
                    stall
                    and isinstance(provider, Simulator)
                    and settings.early
                    and not settings.serial
                ):
                    provider.faults.append(Fault(2, ignore_cancel=True))
                started = time.monotonic_ns()
                await session.hear(Words("more", 1, prompts["more"], started, started, False))
                await asyncio.sleep(offset_ms / 1000)
                speech = time.monotonic_ns()
                result["cue_ns"] = speech
                await asyncio.sleep(delay_ms / 1000)
                say("›", prompts["stop"])
                stopped = await session.command(prompts["stop"], cue_ns=speech)
                note("stop", stopped)
                await moving
                report = stopped.brake
                if not report or report.cue is None or report.settled is None:
                    raise AssertionError("Could not reconstruct the cue")
                result["brake"] = {**asdict(report), "estimate": report.estimate}
                result["residual_before"] = report.settled - report.cue
                if report.cue != report.settled and not report.corrected:
                    corrected = await session.command("Back to cue.")
                    note("correction", corrected)
                    if not corrected.verified:
                        raise AssertionError("Correction failed")
                saturation = report.estimate
                if direction * saturation <= 0:
                    raise AssertionError("No saturation change")
                await command("expose")
                # An independent participant edits a different control between
                # the exposure edit and the request to restore just that edit.
                f = await session.obs.fresh()
                c = f.find(labels[2])
                if not c:
                    raise AssertionError("The participant could not locate Warmth")
                driver = Driver()
                try:
                    say("↳", "Participant adjusts", labels[2])
                    driver.click(c.rect.x + round(c.rect.w * 0.61), c.rect.center[1])
                finally:
                    driver.close()
                await asyncio.sleep(0.14)
                if session.gate.paused:
                    await session.resume()
                updated = await session.obs.fresh(after_ns=time.monotonic_ns())
                warmth = updated.find(labels[2]).value
                if not warmth:
                    raise AssertionError("No participant edit")
                await command("undo")
                await command("handoff")
                handoff = time.monotonic_ns()
                if session.gate.enabled or not desktop.overlay.mark:
                    raise AssertionError("Control was not handed back with a cue")
                await session.command("Clear cue")
                if desktop.overlay.mark:
                    raise AssertionError("Overlay not cleared")
                session.obs.pause()
                await save_reopen(trial)
                result["reopened_ms"] = (time.monotonic_ns() - start) / MS
                expected = {"Saturation": int(saturation), "Exposure": 0, "Warmth": int(warmth)}
                # A distinct, unprivileged process owns the score.
                args = (
                    sys.executable,
                    "-m",
                    "lab.score",
                    str(trial.document),
                    str(trial.audit),
                    json.dumps(expected),
                    str(handoff),
                    str(speech),
                    "--exposure-step",
                    str(exposure),
                )
                scored = await asyncio.to_thread(subprocess.check_output, args, text=True)
                result["document"] = json.loads(scored)
                result["completion_ms"] = (time.monotonic_ns() - start) / MS
                if (
                    stall
                    and isinstance(provider, Simulator)
                    and settings.early
                    and not settings.serial
                ):
                    await wait_until(lambda: any(e.kind == "late" for e in session.trace.events), 3)
                say(
                    "✓" if result["document"]["passed"] else "×",
                    "Reopened",
                    result["document"]["settings"],
                )
                result["completed"] = (
                    result["document"]["passed"]
                    and outcomes["show"] == "shown"
                    and outcomes.get("more") == "renewed"
                    and (
                        outcomes["expose"] == outcomes["undo"] == "verified"
                        and outcomes["handoff"] == "handoff"
                    )
                )
                result["passed"] = result["completed"] and result["document"]["cue_exact"]
                if not result["passed"]:
                    if result["completed"]:
                        painted = result["document"]["painted_at_cue"]
                        result["failure"] = (
                            f"Cue mismatch. Editor showed {painted}, saved {saturation:g}"
                        )
                    else:
                        result["failure"] = "Verification failed"
                    say("×", result["failure"])
            except (TimeoutError, AssertionError, Refused) as err:
                result["failure"] = str(err) or "Timed out"
                say("×", result["failure"])
            finally:
                if record:
                    record.stop()
                result["trace"] = [asdict(e) for e in session.trace.snapshot()]
                result["requests"] = session.usage["requests"]
                if hasattr(provider, "history"):
                    result["inference"] = [asdict(i) for i in provider.history]
                    result["model"] = provider.model
                if hasattr(provider, "stats"):
                    result["live"] = dict(provider.stats)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=5)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--config", type=Path, help="Use a specific planner profile")
    parser.add_argument("--consent", help="Exact destination required by hosted profiles")
    parser.add_argument("--delay", type=int, default=220, help="Injected cue detection delay in ms")
    parser.add_argument("--render-delay", type=int, default=0)
    parser.add_argument(
        "--offer", action="store_true", help="Require a separate correction instruction"
    )
    parser.add_argument("--pixel", action="store_true")
    parser.add_argument(
        "--unfamiliar",
        action="store_true",
        help="Alternate labels, wording, direction and magnitude",
    )
    args = parser.parse_args()
    selected = load(args.config) if args.config else None
    provider = selected.planner.create() if selected else Simulator()
    settings = selected.settings() if selected else Settings(pace=0.18)
    settings = replace(
        settings, autocorrect=not args.offer, route=Route.PIXEL if args.pixel else settings.route
    )
    cap = provider.capabilities
    if not cap.local and (settings.local_only or args.consent != cap.destination):
        parser.error("Explicit --consent for " + cap.destination + " required")
    print(
        f"Tandem  /  real X11 desktop · {cap.name} planner · simulated speech timing · synthetic content"
    )
    result = asyncio.run(
        run(
            args.seed,
            settings=settings,
            consent=args.consent,
            planner=provider,
            pointer=selected.mouse() if selected and settings.route == Route.DEXTER else None,
            verbose=True,
            delay_ms=args.delay,
            render_delay=args.render_delay,
            unfamiliar=args.unfamiliar,
        )
    )
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    if "brake" in result:
        b = result["brake"]
        print(
            f"Last sample before cue {b['cue']:g} · estimate {b['estimate']:g} · brake {b['brake']} · settled {b['settled']:g}"
        )
    print("PASS" if result["passed"] else "FAIL")
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
