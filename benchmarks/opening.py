"""Send Connect and a human interruption together to the real private X11 service.

Never try an edit in interrupted trials. Measure the state left by the two packets.
The ordinary trials deliberately request one adjustment and check the editor audit.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sys
import time
from pathlib import Path

from aftertouch import protocol as p
from lab.environment import app_environment, editor, require_isolated

from .trials import system

MODES = ("stop", "takeover", "ordinary")


def verdict(row):
    if not row["clean_exit"] or not row["replied"]:
        return False
    if row["mode"] == "ordinary":
        return row["phase"] == "ready" and row["verified"] and row["changes"] == [["Exposure", 1]]
    return row["phase"] in {"paused", "disconnected"} and not row["changes"] and not row["verified"]


async def exchange(child, mode):
    async def read():
        line = await child.stdout.readline()
        return p.response(line) if line else None

    async def write(*packets):
        # One write, no wait for the Connect acknowledgement between packets.
        child.stdin.write(
            b"".join(p.encode(p.Packet(id=i, action=action)) for i, action in packets)
        )
        await child.stdin.drain()

    phase = "unknown"
    replies = {}

    async def wait_for(*ids):
        nonlocal phase
        while not all(i in replies for i in ids):
            msg = await read()
            if msg is None:
                return False
            if isinstance(msg, p.Notice):
                if msg.event == "state" and msg.data.get("phase") == "disconnected":
                    phase = "disconnected"
                continue
            replies[msg.reply] = msg
        return True

    hello = await read()
    if not isinstance(hello, p.Notice) or hello.event != "welcome":
        raise ValueError("Missing greeting")
    connect = (1, p.Connect(control=True, sliders=True))
    if mode == "ordinary":
        await write(connect)
        first = await wait_for(1)
    else:
        signal = p.Halt() if mode == "stop" else p.Physical(ns=time.monotonic_ns(), event="key")
        await write(connect, (2, signal))
        first = await wait_for(1, 2)
    if phase != "disconnected":
        await write((3, p.Simple(type="status")))
        if await wait_for(3) and replies[3].ok:
            answer = replies[3].data.get("phase")
            if answer in {"disconnected", "ready", "paused", "teaching"}:
                phase = answer
    verified = False
    if mode == "ordinary" and phase == "ready":
        await write((4, p.Command(text="Raise exposure by one")))
        if await wait_for(4):
            verified = replies[4].ok and replies[4].data.get("status") == "verified"
    observed = phase
    if phase != "disconnected" or 3 in replies:
        await write((5, p.Simple(type="disconnect")))
        await wait_for(5)
    await child.wait()
    return dict(phase=observed, replied=first, verified=verified, clean_exit=child.returncode == 0)


async def attempt(seed, mode):
    row = dict(
        seed=seed,
        mode=mode,
        replied=False,
        clean_exit=False,
        phase="unobserved",
        verified=False,
        changes=[],
    )
    try:
        async with editor(seed) as trial:
            child = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "aftertouch",
                "serve",
                "--window",
                trial.surface.window,
                "--allow",
                "sliders",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env=app_environment(),
                limit=p.MAX_PACKET,
            )
            try:
                row.update(await asyncio.wait_for(exchange(child, mode), 15))
            finally:
                if child.returncode is None:
                    child.kill()
                    await child.wait()
            for line in trial.audit.read_text(encoding="utf-8").splitlines():
                event = json.loads(line)
                if event["kind"] == "change":
                    name = (
                        event["name"]
                        if event["name"] in {"Exposure", "Warmth", "Saturation"}
                        else "other"
                    )
                    row["changes"].append([name, int(event["value"])])
    except Exception as exc:
        row.update(failure=type(exc).__name__, clean_exit=False)
    row["passed"] = verdict(row)
    return row


async def run(output, count):
    require_isolated()
    if os.getenv("AFTERTOUCH_IP_BLOCKED") != "1":
        raise SystemExit("Use scripts/offline scripts/isolated")
    if not 1 <= count <= 100 or output.exists():
        raise SystemExit("Use a new file and 1-100 seeds")
    output.parent.mkdir(parents=True, exist_ok=True)
    trials = []
    for seed in range(4110, 4110 + count):
        order = list(MODES)
        random.Random(seed).shuffle(order)
        for mode in order:
            row = await attempt(seed, mode)
            print(
                seed,
                mode,
                row["phase"],
                row.get("failure", "pass" if row["passed"] else "miss"),
                flush=True,
            )
            trials.append(row)
    data = dict(system=system(), ip_filter=True, trials=trials)
    with output.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    return 0 if all(t["passed"] for t in trials) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--output", type=Path, required=True)
    raise SystemExit(asyncio.run(run(**vars(parser.parse_args()))))
