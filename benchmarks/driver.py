"""Isolated generators and scorekeepers. No provider credentials."""

from __future__ import annotations

import asyncio
import json
import sys
import time

from lab.environment import app_environment


async def helper(module, *args, stdin=b""):
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        module,
        *map(str, args),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        env=app_environment(),
    )
    try:
        raw, _ = await child.communicate(stdin)
        if child.returncode:
            raise RuntimeError(f"{module} unavailable")
        return json.loads(raw)
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


def milestone(trace, name, **data):
    trace.append(
        dict(ns=time.monotonic_ns(), kind="runner", epoch=0, data=dict(event=name, **data))
    )
