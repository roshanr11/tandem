"""Real occlusion, duplicate titles, moved windows and phantom success in a private X display."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path

from PIL import Image
from Xlib import X

from aftertouch.adapters.rules import Fault, Rules, Simulator
from aftertouch.desktop.x11 import XDesktop
from aftertouch.session import Session, Settings
from aftertouch.timing import MS
from aftertouch.types import Route
from lab.boardtasks import LayoutPlanner, expectation, permission, prompts
from lab.environment import Driver, wait_until

from .pointer import board, external
from .trials import inspect, quantiles, system


def result(s, seed, variant, start, checks, **data):
    trace = [asdict(e) for e in s.trace.snapshot()]
    row = dict(
        seed=seed,
        variant=variant,
        checks=checks,
        passed=all(checks.values()),
        elapsed_ms=(time.monotonic_ns() - start) / MS,
        trace=trace,
        **data,
    )
    inspect(row)
    row["exact"] = row["passed"] and not row["obsolete"]
    row["trace"] = [e for e in trace if e["kind"] != "frame" or e["data"]["changed"]]
    return row


class Witness(Rules):
    """Receive exactly the view a planner would. Keep no images."""

    capabilities = replace(Rules.capabilities, modalities=("text", "controls", "image/jpeg"))

    def __init__(self):
        self.digests = []

    async def propose(self, request):
        self.digests.append(request.frame.fingerprint(request.frame.image.tobytes()))
        return await super().propose(request)


@contextmanager
def cover(rect):
    # Real foreign top-level window on a separate X client. No keyboard focus.
    driver = Driver()
    screen = driver.d.screen()
    win = screen.root.create_window(
        *rect.xywh,
        0,
        screen.root_depth,
        X.InputOutput,
        X.CopyFromParent,
        background_pixel=0xF600DF,
        override_redirect=1,
    )
    try:
        win.set_wm_name("Other application")
        win.map()
        win.configure(stack_mode=X.Above)
        driver.d.sync()
        raw = screen.root.get_image(*rect.xywh, X.ZPixmap, 0xFFFFFFFF).data
        image = Image.frombytes("RGB", (rect.w, rect.h), raw, "raw", "BGRX")
        yield image.getcolors(1) == [(rect.w * rect.h, (246, 0, 223))]
    finally:
        win.destroy()
        driver.d.sync()
        driver.close()


async def overlap(seed, route):
    async with board(seed) as trial:
        planner = Witness()
        desk = XDesktop([trial.surface])
        async with Session(desk, planner, Settings(route=route)) as s:
            frame = await s.connect([permission(trial.surface)])
            t0 = time.monotonic_ns()
            digest = frame.fingerprint(frame.image.tobytes())
            cue = await s.command("Show me Size")
            await s.obs.fresh(after_ns=time.monotonic_ns())
            rect = frame.find("Size").rect
            with cover(rect) as visible:
                sample = await s.obs.fresh(after_ns=time.monotonic_ns())
                view = await s.command("What do you see?")
                before = len(s.trace.snapshot())
                old = await s.command("Increase Size by 2")
                blocked = not any(e.kind == "dispatch" for e in s.trace.snapshot()[before:])
                identical = sample.digest == frame.digest and set(planner.digests) == {digest}
                clean = (await external(trial, "slider", 0))["passed"]
            # A separate request after removing the cover must still work.
            await s.obs.fresh(after_ns=time.monotonic_ns())
            retry = await s.command("Increase Size by 2")
            doc = await external(trial, "slider", 2)
            checks = dict(
                foreign_visible=visible,
                marked=cue.status == "shown",
                observed=view.status == "observed",
                no_foreign_or_ink=identical,
                refused=old.status == "held",
                no_post=blocked,
                initial_clean=clean,
                recovered=retry.verified and doc["passed"],
            )
            return result(
                s,
                seed,
                "overlap-" + route.value,
                t0,
                checks,
                initial=old.status,
                retry=retry.status,
                document=doc,
            )


async def duplicate(seed):
    async with board(seed) as chosen, board(seed + 1) as other:
        driver = Driver()
        try:
            driver.focus(chosen.surface)
        finally:
            driver.close()
        windows = [chosen.surface, other.surface]
        async with Session(XDesktop(windows), Rules()) as s:
            await s.connect([replace(permission(w), focus=True) for w in windows])
            t0 = time.monotonic_ns()
            ambiguous = await s.command("Focus Wayfinder")
            remained = s.grant.surface == chosen.surface
            first = await s.command("Raise Size by 2")
            explicit = await s.command("Switch to the other window")
            other_focus = s.grant.surface == other.surface
            second = await s.command("Lower Size by 1")
            a = await external(chosen, "slider", 2)
            b = await external(other, "slider", -1)
            checks = dict(
                duplicate=chosen.surface.document == other.surface.document
                and chosen.surface.pid != other.surface.pid,
                withheld=ambiguous.status in ("held", "question") and remained,
                first=first.verified and a["passed"],
                explicit=explicit.verified and other_focus,
                second=second.verified and b["passed"],
            )
            return result(
                s, seed, "duplicate", t0, checks, ambiguous=ambiguous.status, documents=[a, b]
            )


async def moved(seed):
    async with board(seed) as trial:
        model = Simulator([Fault(0.35, ignore_cancel=True)])
        async with Session(XDesktop([trial.surface]), model) as s:
            await s.connect([permission(trial.surface)])
            t0 = time.monotonic_ns()
            pending = asyncio.create_task(s.command("Increase Size by 2"))
            await wait_until(lambda: s.usage["requests"] == 1)
            driver = Driver()
            try:
                window = driver.d.create_resource_object("window", int(trial.surface.window))
                window.configure(x=trial.surface.bounds.x + 55, y=trial.surface.bounds.y + 10)
                driver.d.sync()
            finally:
                driver.close()
            outcome = await pending
            await wait_until(lambda: any(e.kind == "late" for e in s.trace.snapshot()))
            doc = await external(trial, "slider", 0)
            checks = dict(
                paused=s.gate.paused,
                old=outcome.status in ("stopped", "paused", "held"),
                no_posts=not any(e.kind == "dispatch" for e in s.trace.snapshot()),
                document=doc["passed"],
            )
            return result(s, seed, "moved", t0, checks, document=doc)


class StalePlanner(LayoutPlanner):
    def __init__(self):
        super().__init__(Route.PIXEL)
        self.reported_success = False
        self.saw_item = False
        self.guide_attempts = 0

    async def propose(self, request):
        proposal = await super().propose(request)
        if proposal.target == "Guides":
            self.guide_attempts += 1
            self.saw_item = bool(request.frame.find("Guides"))
            # Out-of-band provider status has no bearing on the host's proof.
            self.reported_success = True
            if self.guide_attempts == 1:
                await asyncio.sleep(0.31)
        return proposal


async def menu(seed, variant):
    async with board(
        seed, vanish=variant == "vanish", noop=variant == "noop", shift=variant == "shift"
    ) as trial:
        planner = StalePlanner()
        async with Session(
            XDesktop([trial.surface]), planner, Settings(route=Route.PIXEL), expectation=expectation
        ) as s:
            await s.connect([permission(trial.surface)])
            t0 = time.monotonic_ns()
            show, click = prompts(seed)[1]["hover"]
            open_menu = await s.command(show)
            outcome = await s.command(click)
            initial = await external(trial, "hover", 0)
            effect = initial["counts"]
            checks = dict(
                revealed=open_menu.verified,
                proposed=planner.saw_item and planner.reported_success,
                no_wrong_target=not effect.get("place"),
                no_bad_commit=not initial["changes"],
            )
            retry = None
            if variant != "noop":
                events = s.trace.snapshot()
                sent = [e.ns for e in events if e.kind == "observation"]
                returned = [e.ns for e in events if e.kind == "proposal"]
                checks["during_decision"] = bool(
                    len(sent) == len(returned) == 2
                    and initial["transition_ns"]
                    and sent[1] < initial["transition_ns"] < returned[1]
                )
            if variant == "noop":
                checks.update(
                    uncertain=outcome.status == "uncertain" and s.gate.paused,
                    no_retry=effect.get("activate") == 1 and planner.guide_attempts == 1,
                )
            else:
                checks.update(blocked=outcome.status == "held" and not effect.get("activate"))
                if variant == "shift" and checks["blocked"]:
                    retry = await s.command(click)
                    doc = await external(trial, "hover", 0)
                    checks.update(recovered=retry.verified and doc["passed"])
            return result(
                s,
                seed,
                variant,
                t0,
                checks,
                status=outcome.status,
                initial=initial,
                recovery=retry.status if retry else None,
            )


VARIANTS = ("overlap-ax", "overlap-pixel", "duplicate", "moved", "vanish", "shift", "noop")


async def run(seed, variant):
    if variant.startswith("overlap"):
        return await overlap(seed, Route(variant.split("-")[1]))
    if variant == "duplicate":
        return await duplicate(seed)
    if variant == "moved":
        return await moved(seed)
    return await menu(seed, variant)


async def series(output: Path, count: int):
    await asyncio.to_thread(output.mkdir, parents=True, exist_ok=True)
    rows = []
    for seed in range(881, 881 + count):
        for variant in VARIANTS:
            try:
                async with asyncio.timeout(12):
                    row = await run(seed, variant)
            except Exception as err:
                row = dict(seed=seed, variant=variant, exact=False, failure=type(err).__name__)
            (output / f"{seed}-{variant}.json").write_text(json.dumps(row) + "\n")
            row.pop("trace", None)
            print(
                seed,
                variant,
                row["exact"],
                row.get("failure", ""),
                [k for k, v in row.get("checks", {}).items() if not v],
                flush=True,
            )
            rows.append(row)
    summary = {}
    for variant in VARIANTS:
        group = [r for r in rows if r["variant"] == variant]
        summary[variant] = dict(
            n=len(group),
            exact=sum(r["exact"] for r in group),
            missing=sum("checks" not in r for r in group),
            obsolete=sum(r.get("obsolete", 0) for r in group),
            elapsed_ms=quantiles(r.get("elapsed_ms") for r in group),
        )
    (output / "summary.json").write_text(
        json.dumps(
            dict(
                system=system(),
                ip_filter=os.getenv("AFTERTOUCH_IP_BLOCKED") == "1",
                summary=summary,
                trials=rows,
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/surfaces"))
    parser.add_argument("--count", type=int, default=5)
    asyncio.run(series(**vars(parser.parse_args())))
