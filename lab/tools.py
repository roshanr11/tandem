"""Find real controls in an unmodified editor or file manager without a screenshot."""

from __future__ import annotations

import argparse
import asyncio
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from Xlib import X, display

from aftertouch.adapters.rules import Rules
from aftertouch.desktop.tools import ToolDesktop
from aftertouch.desktop.x11 import windows
from aftertouch.menus import describe
from aftertouch.policy import Grant
from aftertouch.session import Session

from .environment import Driver, process, require_isolated

TASKS = {
    "mousepad": (
        ("How do I look for a word?", "Search"),
        ("Where can I show line numbers?", "View"),
        ("What do I use to select everything?", "Edit"),
    ),
    "thunar": (
        ("Help me find the containing folder", "Open Parent"),
        ("How do I look for my files?", "Search for Files..."),
        ("Show me the View menu", "View"),
    ),
}


@asynccontextmanager
async def selected(app):
    require_isolated()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "Tides.txt"
        path.write_text("The tide turns at noon.\n")
        options = ("--disable-server", str(path)) if app == "mousepad" else (folder,)
        async with process(app, *options, extra_env={"LC_ALL": "C.UTF-8"}) as first:
            driver = Driver()
            try:
                driver.focus(first)
            finally:
                driver.close()
            (target,) = windows(pid=first.pid)
            yield target, path


async def run(app: str, interactive=False, menu=None):
    async with selected(app) as (target, path):
        original = path.read_bytes()
        host = ToolDesktop(target)
        if menu:
            try:
                print(describe(host.find_menu(target, menu)))
                assert path.read_bytes() == original
                assert windows(pid=target.pid) == [target]
            finally:
                host.close()
            return
        async with Session(host, Rules()) as session:
            first = await session.connect([Grant(target)])
            print(f"{app} · {len(first.controls)} controls · local teaching")
            assert session.teaching and not session.gate.enabled
            assert not first.digest and first.image.size == (1, 1)
            if interactive:
                while session.grants:
                    try:
                        words = await asyncio.to_thread(input, "› ")
                    except EOFError:
                        break
                    result = await session.command(words)
                    print(session.step.advice if session.step else result.message)
            else:
                conn = display.Display()
                try:
                    for words, expected in TASKS[app]:
                        result = await session.command(words)
                        cue = host.overlay.mark
                        assert result.status in {"guided", "shown"}
                        assert cue and cue.owner[0] == expected and cue.surface == target
                        assert cue.rect == first.find(expected).rect
                        assert not session.step or not session.step.edit
                        outline = conn.create_resource_object("window", host.overlay.id)
                        assert outline.get_attributes().map_state == X.IsViewable
                        requests = session.usage["requests"]
                        response = await session.command("What does this do?")
                        assert response.status == "guided" and session.step
                        assert session.step.edit is None and expected in session.step.advice
                        assert host.overlay.mark == cue and session.usage["requests"] == requests
                        print(f"{words} → {expected} · {session.step.advice}")
                        await session.command("Clear cue")
                        assert host.overlay.id is None
                finally:
                    conn.close()
            assert not any(e.kind == "dispatch" for e in session.trace.snapshot())
            assert path.read_bytes() == original
            assert windows(pid=target.pid) == [target]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", choices=tuple(TASKS), default="mousepad")
    parser.add_argument("--interactive", action="store_true")
    parser.add_argument("--menu", help="Read a menu path for a sample query without opening it")
    args = parser.parse_args()
    asyncio.run(run(args.app, args.interactive, args.menu))
