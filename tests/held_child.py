"""Deliberately exit the isolated test host between down and up. Never import in production."""

import asyncio
import os
import sys

from Xlib import X

from aftertouch.desktop.x11 import XDesktop, windows
from aftertouch.gate import Kind, Stroke
from aftertouch.session import Session, Settings
from aftertouch.types import Route
from lab.boardtasks import LayoutPlanner, permission, prompts
from lab.environment import require_isolated


class Crash(XDesktop):
    def post(self, frame, c, stroke, ticket):
        super().post(frame, c, stroke, ticket)
        if stroke.kind == Kind.MOVE and self.buttons()[0]:
            os._exit(42)

    def _inject(self, event, detail=0, point=None):
        super()._inject(event, detail, point)
        if event == X.KeyPress:
            self.writer.sync()
            os._exit(43)


async def main():
    require_isolated()
    surface = next(w for w in windows() if w.window == sys.argv[1] and w.app == "Wayfinder")
    desk = Crash([surface])
    async with Session(desk, LayoutPlanner(Route.PIXEL), Settings(route=Route.PIXEL)) as session:
        frame = await session.connect([permission(surface)])
        if sys.argv[2] == "keys":
            ticket = session.gate.begin(surface, 1000)
            session.gate.post(ticket, frame, None, Stroke(Kind.KEY, keys=("ctrl", "end")))
        else:
            await session.command(prompts(641)[1]["drag"][0])
    raise SystemExit("The fault was not reached")


if __name__ == "__main__":
    # A minimal test supervisor reaps the deliberately orphaned release
    # process even inside development containers whose PID 1 does not.
    if sys.platform == "linux" and sys.argv[-1] != "--crash":
        import ctypes
        import subprocess

        if ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
            raise SystemExit("Could not supervise the crash test")
        run = subprocess.run([sys.executable, "-m", "tests.held_child", *sys.argv[1:], "--crash"])
        if run.returncode in (42, 43):
            _, status = os.waitpid(-1, 0)
            if os.waitstatus_to_exitcode(status) != 0:
                raise SystemExit("Release helper did not exit cleanly")
        raise SystemExit(run.returncode)
    asyncio.run(main())
