"""Async child client. The native app speaks the same JSON Lines protocol."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import sys
from collections.abc import AsyncIterator

from . import protocol as p
from .types import Refused


class Client:
    def __init__(self, process: asyncio.subprocess.Process):
        self.process = process
        self._pending: dict[int, asyncio.Future[p.Reply]] = {}
        self._events: asyncio.Queue[p.Notice | None] = asyncio.Queue(maxsize=512)
        self._numbers = itertools.count(1)
        self._reader = asyncio.create_task(self._read(), name="Tandem notices")
        self.closed = False
        self._closing = False
        self.fence = 0

    @classmethod
    async def launch(
        cls,
        *options: str,
        command: tuple[str, ...] | None = None,
        env: dict[str, str] | None = None,
    ):
        """Trusted launch arguments only. No shell, HTTP socket or login."""
        prefix = command or (sys.executable, "-m", "aftertouch", "serve")
        child = await asyncio.create_subprocess_exec(
            *prefix,
            *options,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            limit=p.MAX_PACKET,
            env=env,
        )
        return cls(child)

    async def _read(self):
        assert self.process.stdout
        try:
            while raw := await self.process.stdout.readline():
                message = p.response(raw)
                if isinstance(message, p.Reply):
                    future = self._pending.get(message.reply)
                    if future and not future.done():
                        future.set_result(message)
                else:
                    if self._events.qsize() > 256 and message.event in (
                        "trace",
                        "meter",
                        "observation",
                    ):
                        continue
                    self._events.put_nowait(message)
        except (ValueError, asyncio.QueueFull, OSError):
            if self.process.stdin:
                self.process.stdin.close()
        finally:
            self.closed = True
            for f in self._pending.values():
                if not f.done():
                    f.set_exception(ConnectionError("The session ended"))
            if self._events.full():
                self._events.get_nowait()
            self._events.put_nowait(None)

    async def events(self) -> AsyncIterator[p.Notice]:
        """One event consumer per client. Replies are delivered independently."""
        while (notice := await self._events.get()) is not None:
            yield notice

    async def send(self, action: p.Action) -> dict:
        if self.closed or not self.process.stdin:
            raise ConnectionError("Session ended")
        # Writes happen synchronously before drain, preserving request order.
        num = next(self._numbers)
        line = p.encode(p.Packet(id=num, action=action, fence=self.fence))
        fut = asyncio.get_running_loop().create_future()
        self._pending[num] = fut
        try:
            self.process.stdin.write(line)
            await self.process.stdin.drain()
            reply = await fut
        finally:
            self._pending.pop(num, None)
        if not reply.ok:
            raise Refused(reply.data.get("message", "Request refused"))
        return reply.data

    async def connect(self, **options):
        return await self.send(p.Connect(**options))

    async def command(self, text: str, *, cue_ns: int | None = None):
        return await self.send(p.Command(text=text, cue_ns=cue_ns))

    async def halt(self, reason="stop", *, cue_ns: int | None = None):
        return await self.send(p.Halt(reason=reason, cue_ns=cue_ns))

    async def apply_step(self, token: str) -> dict:
        """Bind a distinct local click to the complete displayed guide edit."""
        return await self.send(p.ApplyStep(token=token))

    async def show_option(self, menu_id: str, number: int) -> dict:
        """Explain one of a question’s choices without sending input."""
        return await self.send(p.ShowOption(id=menu_id, number=number))

    async def choose_sample(self, token: str, choice: str) -> dict:
        """Select an earlier or later reading, or keep the value as it is."""
        return await self.send(p.ChooseSample(token=token, choice=choice))

    async def answer(self, nonce: str, accept: bool):
        return await self.send(p.Answer(nonce=nonce, accept=accept))

    async def close(self):
        if self._closing:
            return
        self._closing = True
        if not self.closed:
            with contextlib.suppress(ConnectionError, Refused, TimeoutError, BrokenPipeError):
                await asyncio.wait_for(self.send(p.Simple(type="disconnect")), 3)
        if self.process.stdin:
            self.process.stdin.close()
        try:
            await asyncio.wait_for(self.process.wait(), 3)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                self.process.kill()
            await self.process.wait()
        await self._reader

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()
