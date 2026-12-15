"""Work on a disposable SVG in stock Inkscape. No extensions, commands or editor API."""

from __future__ import annotations

import argparse
import asyncio
import tempfile
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from Xlib import X

from aftertouch.adapters.rules import Rules
from aftertouch.desktop.x11 import XDesktop, windows
from aftertouch.policy import Grant
from aftertouch.session import Session, Settings
from aftertouch.types import Surface

from .environment import Driver, process, require_isolated
from .seaclock import pigment, print_svg

PANEL = frozenset({"Lightness", "Saturation", "Hue"})


COLOR_WORDS = (
    "lightness",
    "hue",
    "raise lightness by one",
    "increase lightness by one",
    "raise lightness by ten",
    "restore lightness",
    "undo lightness",
)


def grant(surface, *, skip_missing=False):
    return Grant(
        surface,
        control=True,
        sliders=True,
        disposable=True,
        number_fields=PANEL,
        two_point_gaps=PANEL if skip_missing else frozenset(),
    )


def canvas(driver):
    # Test-only display. Never part of a grounding capture.
    root = driver.d.screen().root
    size = root.get_geometry()
    data = root.get_image(0, 0, size.width, size.height, X.ZPixmap, 0xFFFFFFFF).data
    return np.frombuffer(data, dtype=np.uint8).reshape(size.height, size.width, 4)[:, :, 2::-1]


def paper(driver):
    """Locate the print using the top band of sky. No editor state is inspected."""
    rgb = canvas(driver)
    mask = np.all(rgb == (155, 178, 194), axis=2)
    rows = np.flatnonzero(mask.sum(axis=1) > 450)
    if len(rows) < 16:
        raise ValueError("Wait for the whole page to appear")
    cols = np.flatnonzero(mask[rows[len(rows) // 3]])
    width = int(cols[-1] - cols[0] + 1)
    if width < 475 or not 0.055 <= len(rows) / width <= 0.137:
        raise ValueError("Fit the page in the viewport")
    return int(cols[0]), int(rows[0]), width


def swatch(driver, point):
    x, y = point
    raw = driver.d.screen().root.get_image(x - 5, y - 5, 11, 11, X.ZPixmap, 0xFFFFFFFF)
    patch = np.frombuffer(raw.data, dtype=np.uint8).reshape(11, 11, 4)[:, :, 2::-1]
    if patch.shape != (11, 11, 3) or not np.all(patch == patch[5, 5]):
        raise ValueError("Color sample obscured")
    return "#" + patch[5, 5].tobytes().hex()


@dataclass
class Study:
    driver: Driver
    surface: Surface
    point: tuple[int, int]

    def sample(self):
        return swatch(self.driver, self.point)


async def find_page(d, window):
    # Zoom is a test-side view operation. A cold start can accept the key
    # before the SVG is loaded. Retry the idempotent zoom once, only if
    # the same window still has focus. Never retry an edit this way.
    started = asyncio.get_running_loop().time()
    fitted = False
    last = None
    async with asyncio.timeout(5):
        while True:
            try:
                current = paper(d)
                if last == current:
                    x, y, w = current
                    return x + round(0.415 * w), y + round(0.241 * w)
                last = current
            except ValueError:
                last = None
                if (
                    not fitted
                    and asyncio.get_running_loop().time() - started > 0.8
                    and d.d.get_input_focus().focus == window
                ):
                    d.key("5")
                    fitted = True
            await asyncio.sleep(0.08)


@asynccontextmanager
async def open_print(path: Path, seed: int, *, selecting: bool, staged: bool = False):
    """Runner acts as the participant before granting control and after returning it."""
    require_isolated()
    async with process("inkscape", str(path)) as initial:
        driver = Driver()
        try:
            await asyncio.sleep(0.30)
            win = driver.d.create_resource_object("window", int(initial.window))
            win.configure(
                width=1380 - 24 * (seed % 3),
                height=690 if staged else 810,
                x=30 + 12 * (seed % 3),
                y=18 if staged else 30,
            )
            driver.focus(initial)
            await asyncio.sleep(0.25)
            if selecting:
                driver.key("Control_L", "Shift_L", "f")
                await asyncio.sleep(0.37)
            driver.key("5")
            await asyncio.sleep(0.28)
            point = await find_page(driver, win)
            if selecting:
                if swatch(driver, point) != pigment(seed):
                    raise ValueError("Cannot identify the editable sun")
                driver.click(*point)
                driver.move(12, 800)
                await asyncio.sleep(0.25)
            (surface,) = (s for s in windows(pid=initial.pid) if s.window == initial.window)
            yield Study(driver, surface, point)
        finally:
            driver.close()


async def save(study: Study):
    study.driver.focus(study.surface)
    study.driver.key("Control_L", "s")
    await asyncio.sleep(0.42)


def inspector(surface, *, exact_color=False):
    return XDesktop(
        [surface],
        numbers_only=True,
        hsl_srgb8=True,
        rgba_windows=(surface,) if exact_color else (),
    )


def controls(study, *, exact_color=False):
    return Session(inspector(study.surface, exact_color=exact_color), Rules(), Settings(fps=8))


async def interactive(seed, exact_color=False):
    require_isolated()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "Signal.svg"
        path.write_text(print_svg(seed))
        async with open_print(path, seed, selecting=True) as study:
            async with controls(study, exact_color=exact_color) as s:
                frame = await s.connect([grant(study.surface)])
                print(
                    "Disposable Inkscape print. In this private session only the sun is selected."
                )
                print("Try ‘show me saturation’, ‘raise it slowly’, ‘there’ and ‘undo saturation’.")
                print("Use ‘stop’, ‘resume’ or ‘disconnect’. The runner saves after disconnect.")
                print(
                    "   ".join(f"{c.name} {c.value:g}" for c in frame.controls if c.name in PANEL)
                )
                tasks = set()

                async def request(line):
                    response = await s.command(line)
                    print(f"\n{response.message}   {study.sample()}", flush=True)

                while s.grants:
                    try:
                        line = await asyncio.to_thread(input, "› ")
                    except EOFError:
                        break
                    if line.strip().casefold() == "disconnect":
                        await s.disconnect()
                        break
                    item = asyncio.create_task(request(line))
                    tasks.add(item)
                    item.add_done_callback(tasks.discard)
                    await asyncio.sleep(0.12)
                await asyncio.gather(*tasks)
            await save(study)
        async with open_print(path, seed, selecting=False) as reopened:
            print("Reopened in a fresh Inkscape process", reopened.sample())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=151)
    parser.add_argument(
        "--exact-color",
        action="store_true",
        help="Permit exact undo through the matching visible RGBA field",
    )
    asyncio.run(interactive(**vars(parser.parse_args())))
