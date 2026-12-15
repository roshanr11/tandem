"""Run with ./scripts/offline ./scripts/isolated python -m examples.session.

Only a synthetic Postscript draft is open. The default client declines every
commit. Pass --interactive to decide about a copy in the local practice tray.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from collections import Counter

from aftertouch import protocol as wire
from aftertouch.sdk import Client
from aftertouch.types import Refused
from lab.letters import draft


async def exercise(interactive=False, *, verbose=True):
    events = Counter()
    editing = asyncio.Event()
    choice = False
    async with draft() as app:
        # The example host has an inert-draft resolver. Ordinary callers use
        # Client.launch("--window", id, "--allow", "text") on the private display.
        host = (sys.executable, "-m", "lab.letters", app.surface.window)
        client = await Client.launch(command=host)

        async def updates():
            nonlocal choice
            async for notice in client.events():
                kind, data = notice.event, notice.data
                events[kind] += 1
                if kind == "trace" and data["kind"] == "dispatch":
                    events["inputs"] += 1
                    if data["data"]["op"] == "text":
                        editing.set()
                if kind == "state" and verbose:
                    print(data["phase"], data["message"])
                if kind == "review":
                    # Display exactly what the independent host observed.
                    # Never accept a model's suggested answer.
                    if interactive:
                        print("Practice tray only", data["destination"], data["payload"], sep="\n")
                        try:
                            reply = await asyncio.to_thread(input, "Save this local copy? [y/N] ")
                            choice = reply.lower() == "y"
                        except EOFError:
                            choice = False
                    try:
                        await client.answer(data["nonce"], choice)
                    except Refused:
                        if verbose:
                            print("Details changed or the review ended.")

        watch = asyncio.create_task(updates())
        try:
            async with client:
                await client.connect(control=True, text=True, sliders=True, request_budget=10)
                # Feed two transcript revisions for one interval. This example
                # injects words and never opens a real microphone.
                await client.send(wire.Microphone(enabled=True))
                t0 = time.monotonic_ns()
                for rev, phrase in enumerate(("Show me Body", "Show me Heading"), 1):
                    await client.send(
                        wire.Speech(
                            interval="first",
                            revision=rev,
                            start_ns=t0,
                            end_ns=time.monotonic_ns(),
                            text="Tandem, " + phrase,
                            final=rev == 2,
                        )
                    )
                await client.send(wire.Microphone(enabled=False))
                await client.command("Make the heading bigger")
                sent = await client.command("Click Send")
                # Interrupt a second, unrelated edit after an actual OS post.
                typing = asyncio.create_task(client.command('type ", and a pad of tracing paper."'))
                await asyncio.wait_for(editing.wait(), 4)
                await client.halt("cancel")
                outcome = await typing
                # Context exit requests disconnect and waits for the host.
        finally:
            await watch
    summary = dict(
        observations=events["observation"],
        actions=events["inputs"],
        reviews=events["review"],
        commit=sent["status"],
        edit=outcome["status"],
        exit=client.process.returncode,
    )
    if verbose:
        print(summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interactive", action="store_true")
    asyncio.run(exercise(parser.parse_args().interactive))
