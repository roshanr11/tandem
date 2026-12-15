"""External operator for the isolated Kdenlive trials. No private app interface."""

from __future__ import annotations

import asyncio
import re
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from PIL import Image
from Xlib import X

from aftertouch.desktop.x11 import windows
from aftertouch.types import Rect

from .environment import Driver, process, require_isolated
from .ruler import ClipMonitor, words


def photograph(operator: Driver, bounds: Rect) -> Image.Image:
    """An independent view of what was actually visible on the private display."""
    root = operator.d.screen().root
    raw = root.get_image(*bounds.xywh, X.ZPixmap, 0xFFFFFFFF)
    return Image.frombytes("RGB", (bounds.w, bounds.h), raw.data, "raw", "BGRX")


def ready(button: Image.Image) -> bool:
    """Wait for startup checks to enable the English default button."""
    if button.size != (80, 29):
        return False
    r, g, b = button.getpixel((17, 9))
    if not (b > g > r + 14 and button.convert("L").getextrema()[1] >= 230):
        return False
    return [w for w, _, _ in words(button)] == ["OK"]


async def main_window(child, operator, seed, *, project=None, dimensions=None):
    """Bring the synthetic source into view as the user, before granting control."""
    dismissed = set()
    seen_warnings = 0
    main = None
    async with asyncio.timeout(32):
        while child.returncode is None:
            await asyncio.sleep(0.21)
            visible = windows(pid=child.pid)
            if not visible:
                continue
            first = visible[0]
            if first.window in dismissed:
                continue
            if first.document == "Welcome to Kdenlive" and first.bounds.w == 500:
                # The dialog can appear before the default action is
                # enabled. Only accept the identified, unchanged button.
                operator.focus(first)
                r = first.bounds
                box = Rect(r.x + r.w - 92, r.y + r.h - 40, 80, 29)
                image = photograph(operator, box)
                if not await asyncio.to_thread(ready, image):
                    continue
                if windows(pid=child.pid)[:1] != [first] or photograph(operator, box) != image:
                    continue
                operator.click(*box.center)
                operator.move(6, 5)
                dismissed.add(first.window)
            elif first.document.startswith("Question"):
                # Never reset settings, even in a disposable project.
                raise RuntimeError("Unexpected Kdenlive question during startup")
            elif first.document.startswith("Warning") and first.bounds.w < 710:
                operator.focus(first)
                await asyncio.sleep(0.18)
                crop = photograph(operator, first.bounds)
                line = " ".join(w.lower() for w, _, _ in await asyncio.to_thread(words, crop))
                if not (
                    line.startswith("no profile found for your clip ")
                    and "new profile" in line
                    and re.search(r"640[x*×]360, 25\.00fps", line)
                    and "continue" in line
                ):
                    # A mapped dialog may not have painted its text yet.
                    # Re-observe without sending any key or click. A persistent
                    # mismatch must stop setup with the dialog untouched.
                    seen_warnings += 1
                    if seen_warnings < 4:
                        continue
                    raise RuntimeError("Unfamiliar Kdenlive dialog. Setup stopped.")
                # Accept a new local project profile only for the synthetic clip.
                if (
                    windows(pid=child.pid)[:1] != [first]
                    or photograph(operator, first.bounds) != crop
                ):
                    continue
                operator.key("Return")
                dismissed.add(first.window)
            elif (
                first.document.startswith(project.stem + " / " if project else "Untitled")
                and "640x360" in first.document
                and "Kdenlive" in first.document
            ):
                main = first
                break
    if not main:
        raise RuntimeError("Kdenlive quit before it showed the clip")
    operator.focus(main)
    window = operator.d.create_resource_object("window", int(main.window))
    window.configure(
        x=13 + seed % 19,
        y=16 + seed % 17,
        width=dimensions[0] if dimensions else 2048 - (seed % 4) * 22,
        height=dimensions[1] if dimensions else 1100 - (seed % 3) * 18,
    )
    operator.d.sync()
    await asyncio.sleep(0.62)
    visible = windows(pid=child.pid)
    if not visible or visible[0].window != main.window:
        raise RuntimeError("Select one Kdenlive project")
    return visible[0]


async def configure(child, operator, seed):
    chosen = await main_window(child, operator, seed)
    r = chosen.bounds
    tab = Rect(r.x + r.w - 564, r.y, 564, 30)
    captions = await asyncio.to_thread(words, photograph(operator, tab))
    matches = [(x, y) for name, x, y in captions if name == "Logging"]
    if len(matches) != 1:
        raise RuntimeError("Kdenlive's Logging workspace is unavailable")
    if windows(pid=child.pid)[0] != chosen:
        raise RuntimeError("Workspace changed")
    x, y = matches[0]
    operator.click(tab.x + x, tab.y + y)
    operator.move(6, 5)
    await asyncio.sleep(0.94)
    area = photograph(operator, r)
    lane, clip = await asyncio.to_thread(ClipMonitor().read, chosen, area)
    if lane.value != 0:
        raise RuntimeError("Select the start of the film")
    return chosen, lane, clip


@asynccontextmanager
async def application(path: Path, *, reopen=False, size=(2112, 1188)):
    require_isolated()
    with tempfile.TemporaryDirectory(prefix="screening-") as root:
        source = await asyncio.to_thread(path.absolute)
        operator = Driver()
        try:
            screen = operator.d.screen()
            if screen.width_in_pixels < size[0] or screen.height_in_pixels < size[1]:
                raise RuntimeError("Use ./scripts/isolated --wide")
            # Killing a disposable editor can leave a stale startup marker.
            # HOME alone is insufficient. Allocate *all* writable Qt state
            # per run so later trials cannot see old recovery prompts.
            await asyncio.to_thread((Path(root) / "run").mkdir, mode=0o700)
            await asyncio.to_thread((Path(root) / "tmp").mkdir, mode=0o700)
            env = dict(
                HOME=root,
                TMPDIR=root + "/tmp",
                XDG_RUNTIME_DIR=root + "/run",
                XDG_STATE_HOME=root + "/state",
                XDG_DATA_HOME=root + "/data",
                XDG_CONFIG_HOME=root + "/config",
                XDG_CACHE_HOME=root + "/cache",
                LIBGL_ALWAYS_SOFTWARE="1",
                QT_OPENGL="software",
                SDL_AUDIODRIVER="dummy",
                MLT_LOG_LEVEL="error",
                LP_NUM_THREADS="2",
                LC_ALL="C.UTF-8",
            )
            async with process(
                "kdenlive",
                *(() if reopen else ("-i",)),
                str(source),
                wait_for_window=False,
                extra_env=env,
            ) as child:
                yield child, operator
        finally:
            operator.close()


@asynccontextmanager
async def monitor(path: Path, seed: int = 0):
    async with application(path) as (child, operator):
        context = await configure(child, operator, seed)
        yield (*context, operator)
