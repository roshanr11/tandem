"""Prepare one disposable clip and two neutral effects as the test participant.

The operator's GUI setup runs before the grant. Only the verifier sees the
project file. All changes between connect and disconnect come from Session.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import tempfile
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from Xlib import X
from Xlib.ext import xtest

from aftertouch.adapters.rules import Rules
from aftertouch.desktop.x11 import XDesktop, windows
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.types import Rect, Refused, Route, Surface

from .environment import Driver, wait_until
from .grade import Inspector
from .reel import application, main_window, monitor, photograph

FIELDS = frozenset({"Saturation", "Exposure"})


def grant(surface, *, control=True):
    return Grant(
        surface,
        control=control,
        sliders=True,
        disposable=True,
        number_fields=FIELDS,
    )


def host(surface, lens):
    return XDesktop([surface], pixel_only=True, visual=lens, visual_fields=True)


@dataclass
class Suite:
    driver: Driver
    surface: Surface
    lens: Inspector

    def session(self, **settings):
        return Session(
            host(self.surface, self.lens),
            Rules(),
            Settings(route=Route.PIXEL, fps=14, **settings),
        )

    def photograph(self):
        return photograph(self.driver, self.surface.bounds)


def current(base: Surface):
    frames = windows(pid=base.pid)
    if len(frames) != 1:
        raise RuntimeError("A dialog is open")
    now = frames[0]
    if (
        now.window != base.window
        or now.bounds != base.bounds
        or (
            not now.document.startswith("Untitled")
            and now.document != "review / 640x360 25.00fps — Kdenlive"
        )
        or now.app != "kdenlive"
    ):
        raise RuntimeError("Select the disposable Kdenlive window")
    return now


async def type_keys(driver, text):
    for ch in text:
        if ch == "_":
            driver.key("Shift_L", "minus")
        elif ch.isupper():
            driver.key("Shift_L", ch.lower())
        else:
            driver.key({" ": "space", ".": "period", "/": "slash", "-": "minus"}.get(ch, ch))
        await asyncio.sleep(0.016)


async def drag(driver, start, end):
    driver.move(*start)
    xtest.fake_input(driver.d, X.ButtonPress, 1)
    driver.d.sync()
    try:
        for i in range(1, 17):
            await asyncio.sleep(0.035)
            driver.move(*(a + round((b - a) * i / 16) for a, b in zip(start, end, strict=True)))
        # This is the participant arranging a disposable workspace before
        # connection. Let Qt resize the splitter at the last point before
        # releasing it. A missing final move used to shift the rail by 6 px.
        await asyncio.sleep(0.12)
    finally:
        xtest.fake_input(driver.d, X.ButtonRelease, 1)
        driver.d.sync()
    driver.move(3, 3)
    await asyncio.sleep(0.53)


async def resize(driver, base, area):
    window = driver.d.create_resource_object("window", int(base.window))
    window.configure(x=area.x, y=area.y, width=area.w, height=area.h)
    driver.d.sync()
    await asyncio.sleep(0.47)
    first = windows(pid=base.pid)[0]
    if first.window != base.window or first.bounds != area:
        raise RuntimeError("Check the video workspace size")
    return current(first)


async def prepare(base, driver, *, small=False):
    """Drag a new source to V1 and add neutral controls in a fresh default layout."""
    r = base.bounds
    if (r.w, r.h) != ((1400, 854) if small else (2048, 1100)):
        raise RuntimeError("Expected a fresh Editing layout")

    def point(x, y):
        return (r.x + x, r.y + y)

    def click(x, y):
        current(base)
        driver.click(*point(x, y))

    if not small:
        click(1877, 15)  # Editing workspace
    await asyncio.sleep(0.88)
    current(base)
    if small:
        await drag(driver, point(71, 129), point(168, 634))
        click(1325, 13)
    else:
        await drag(driver, point(130, 123), point(171, 684))
        click(1973, 15)  # Effects workspace
    driver.move(3, 3)
    await asyncio.sleep(0.98)
    if small:
        # The mixer may impose a wider minimum when this default workspace
        # first opens. Keep the same process and adjust the new dock splits.
        base = await resize(driver, base, r)
        click(515, 637)
        click(537, 771)
    else:
        click(484, 636)
        click(534, 768)
    for i, name in enumerate(("video equalizer", "exposure")):
        click(61 if small else 90, 78)
        if i:
            driver.key("Control_L", "a")
        await type_keys(driver, name)
        await asyncio.sleep(0.49)
        current(base)
        driver.key("Return")
        driver.move(3, 3)
        await asyncio.sleep(0.48)
    click(301 if small else 450, 436)  # Previous keyframe
    driver.move(3, 3)
    await asyncio.sleep(0.43)
    if small:
        return await fit(driver, base)
    return current(base)


async def fit(driver, base):
    """Fit the effect stack above the bar. Leave room for both rows."""
    r = current(base).bounds
    if r != Rect(13, 16, 1400, 854):
        raise RuntimeError("Unexpected initial size")
    driver.click(r.x + 1389, r.y + 579)  # Close the mixer
    driver.move(3, 3)
    await asyncio.sleep(0.4)
    base = await resize(driver, base, Rect(14, 12, 1410, 702))
    await drag(driver, (249, 250), (140, 250))
    await drag(driver, (826, 245), (927, 245))
    base = await resize(driver, base, Rect(14, 6, 1410, 741))
    await drag(driver, (580, 523), (580, 563))
    return await resize(driver, base, Rect(15, 1, 1410, 741))


@asynccontextmanager
async def edit(source: Path, seed: int, font):
    async with monitor(source, seed * 12) as (base, _lane, _clip, driver):
        surface = await prepare(base, driver)
        lens = Inspector(font)
        suite = Suite(driver, surface, lens)
        lens.bind(surface, suite.photograph())
        yield suite


async def save(suite: Suite, project: Path):
    """Save As, only to a fresh trial path and only after the agent has left."""
    driver, base = suite.driver, suite.surface
    current(base)

    def occupied():
        return project.exists() or project.is_symlink()

    if (
        project.name != "review.kdenlive"
        or not project.is_absolute()
        or not re.fullmatch(r"[/A-Za-z0-9._-]+", str(project))
        or occupied()
    ):
        raise RuntimeError("Use a fresh trial file")
    driver.focus(base)
    driver.move(3, 3)
    driver.key("Control_L", "Shift_L", "s")

    def saving():
        found = windows(pid=base.pid)
        return (
            len(found) == 2
            and found[1].window == base.window
            and found[0].document == "Save As — Kdenlive"
            and found[0].app == "kdenlive"
        )

    await wait_until(saving, 5)
    await asyncio.sleep(0.34)
    if not saving():
        raise RuntimeError("No Save As dialog")
    await type_keys(driver, str(project))
    if not saving() or occupied():
        raise RuntimeError("The save destination changed")
    driver.key("Return")

    def saved():
        found = windows(pid=base.pid)
        return (
            len(found) == 1
            and found[0].window == base.window
            and found[0].document.startswith(project.stem + " / ")
            and project.is_file()
        )

    await wait_until(saved, 7)
    await asyncio.sleep(0.15)


@asynccontextmanager
async def reopened(project: Path, seed: int, *, compact=False):
    """Start again with a clean profile, locate the clip and select its effect stack."""
    if compact:
        async with application(project, reopen=True, size=(1440, 900)) as (child, operator):
            main = await main_window(child, operator, 0, project=project, dimensions=(1400, 854))
            r = current(main).bounds
            operator.click(r.x + 1325, r.y + 13)  # Effects
            operator.move(3, 3)
            await asyncio.sleep(0.98)
            main = await resize(operator, main, r)
            operator.click(r.x + 537, r.y + 771)  # V1
            operator.move(3, 3)
            await asyncio.sleep(0.86)
            yield await fit(operator, main), operator
        return
    async with application(project, reopen=True) as (child, operator):
        main = await main_window(child, operator, seed * 12, project=project)
        r = main.bounds
        for x, y in ((1877, 15), (1973, 15), (530, 762)):
            if windows(pid=child.pid) != [main]:
                raise RuntimeError("Reopened project changed")
            operator.click(r.x + x, r.y + y)
            operator.move(3, 3)
            await asyncio.sleep(0.86)
        if windows(pid=child.pid) != [main]:
            raise RuntimeError("Check the file outside the test")
        yield main, operator


def footage(seed: int, path: Path):
    """A double balloon and a flock at sunrise. A single 12-second shot."""
    from .flight import Shot, encode, frames, scenes

    subject, companion, shots = scenes(seed)
    dawn = shots[0]
    pair = (subject, companion) if seed % 2 else (companion, subject)
    encode(path, frames([Shot(0, 300, *pair, dawn.sky, dawn.offset)]))


@asynccontextmanager
async def compact(source: Path, font, *, project: Path | None = None):
    async with application(source, size=(1440, 900)) as (child, driver):
        start = await main_window(child, driver, 0, dimensions=(1400, 854))
        surface = await prepare(start, driver, small=True)
        suite = Suite(driver, surface, Inspector(font))
        if project:
            await save(suite, project)
            suite.surface = windows(pid=child.pid)[0]
            driver.focus(suite.surface)
            await asyncio.sleep(0.42)
        suite.lens.bind(suite.surface, suite.photograph())
        yield suite


async def save_existing(suite: Suite, project: Path):
    """A participant requests Save for a fresh, pre-named disposable file."""
    if project.name != "review.kdenlive" or await asyncio.to_thread(project.is_symlink):
        raise RuntimeError("Expected the temporary project")
    original = await asyncio.to_thread(project.read_bytes)
    driver = suite.driver
    current(suite.surface)
    driver.focus(suite.surface)
    driver.move(3, 3)
    if windows(pid=suite.surface.pid) != [suite.surface]:
        raise RuntimeError("The document changed")
    driver.key("Control_L", "s")
    await wait_until(lambda: project.is_file() and project.read_bytes() != original, 7)
    await asyncio.sleep(0.46)
    if windows(pid=suite.surface.pid) != [suite.surface]:
        raise RuntimeError("The editor opened a dialog")


def new_cut(folder: Path):
    path = folder.absolute()
    if ".." in path.parts or not re.fullmatch(r"[/A-Za-z0-9._-]+", str(path)):
        raise Refused("Use a path with unaccented letters, digits, periods, _ and -")
    try:
        path.mkdir(mode=0o700)
    except OSError as error:
        raise Refused("Use a new folder in a writable directory") from error
    return path


async def practice(desk, profile, seed, destination=None):
    """An isolated working copy. Only an explicit Save in Kdenlive keeps an edit."""
    for binary in ("kdenlive", "ffmpeg", "tesseract"):
        if not shutil.which(binary):
            raise Refused(f"Install {binary} to use the video workspace")
    with tempfile.TemporaryDirectory(prefix="aftertouch-film-") as temp:
        root = await asyncio.to_thread(new_cut, destination) if destination else Path(temp)
        source = root / "dawn.mp4"
        project = root / "review.kdenlive" if destination else None
        await asyncio.to_thread(footage, seed, source)
        try:
            async with compact(source, desk.app.font(), project=project) as suite:
                await desk.practice(suite, profile)
        except (RuntimeError, TimeoutError) as error:
            raise Refused(
                "Unable to prepare the Kdenlive practice project. Check the documented version and layout."
            ) from error
