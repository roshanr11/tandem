"""Two unmodified Mousepad processes. Only the runner creates and scores the files."""

from __future__ import annotations

import argparse
import asyncio
import tempfile
from contextlib import AsyncExitStack
from pathlib import Path

from Xlib import display

from aftertouch.adapters.rules import Rules
from aftertouch.desktop.x11 import XDesktop, windows
from aftertouch.policy import Grant
from aftertouch.session import Session

from .environment import Driver, process, require_isolated, wait_until


async def run(interactive=False):
    require_isolated()
    expected = [
        "Meet at the quay with Jo, Inez, and Jules.",
        "Aftertouch / Tide log  |  Moonrise 19:04.",
    ]
    with tempfile.TemporaryDirectory() as folder:
        files = [Path(folder) / name for name in ("Harbor.txt", "Breakwater.txt")]
        async with AsyncExitStack() as stack:
            surfaces = []
            for index, path in enumerate(files):
                path.write_text("")
                f = await stack.enter_async_context(
                    process("mousepad", "--disable-server", str(path))
                )
                conn = display.Display()
                try:
                    win = conn.create_resource_object("window", int(f.window))
                    win.configure(x=60 + index * 670, y=160)
                    conn.sync()
                finally:
                    conn.close()
                surfaces.append(windows(pid=f.pid)[0])
            driver = Driver()
            driver.focus(surfaces[0])
            driver.close()
            desktop = XDesktop(surfaces, text_windows=tuple(surfaces))
            grants = [
                Grant(
                    surface,
                    control=True,
                    editable=True,
                    focus=True,
                    disposable=True,
                    shortcuts=frozenset([("ctrl", "s"), ("ctrl", "end")]),
                )
                for surface in surfaces
            ]
            async with Session(desktop, Rules()) as session:
                await session.connect(grants)
                if interactive:
                    print(
                        "Two disposable Mousepad documents. Try ‘type Hello’, ‘save’, ‘switch to the other window’."
                    )
                    while session.grants:
                        try:
                            command = await asyncio.to_thread(input, "› ")
                        except EOFError:
                            break
                        print((await session.command(command)).message)
                else:
                    commands = [
                        f'type "{expected[0]}"',
                        "save",
                        "switch to the other window",
                        'insert "Aftertouch / Tide log"',
                        'type "  |  Moonrise 19:04."',
                        "save",
                        "switch to the other window",
                    ]
                    for instruction in commands:
                        result = await session.command(instruction)
                        print(f"{instruction}   {result.status}", flush=True)
                        if not result.verified:
                            raise AssertionError((instruction, result))
                    assert session.grant.surface == surfaces[0]
                    await wait_until(
                        lambda: all(
                            path.read_text() == text
                            for path, text in zip(files, expected, strict=True)
                        )
                    )
                print("Saved documents", *[f"{p.name}: {p.read_text()!r}" for p in files], sep="\n")
                return [p.read_text() for p in files]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--interactive", action="store_true")
    asyncio.run(run(ap.parse_args().interactive))
