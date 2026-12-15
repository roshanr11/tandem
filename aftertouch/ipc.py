"""Small local channel with bounded writers. No shared port or external listener."""

from __future__ import annotations

import asyncio
import os
import queue
import threading
import time
from collections.abc import Callable

from . import protocol as p
from .service import Service


def _lines(fd):
    buffer = bytearray()
    while data := os.read(fd, 8192):
        buffer.extend(data)
        while (end := buffer.find(b"\n")) >= 0:
            yield bytes(buffer[: end + 1])
            del buffer[: end + 1]
        if len(buffer) >= p.MAX_PACKET:
            raise ValueError("Line too long")
    if buffer:
        raise ValueError("Truncated message")


class Output:
    def __init__(self, fd: int, failed: Callable[[], None]):
        self.fd = fd
        self.failed = failed
        self.queue: queue.Queue[p.Notice | p.Reply | None] = queue.Queue(256)
        self.thread = threading.Thread(target=self._write, daemon=True, name="control output")
        self.thread.start()

    def send(self, message):
        if isinstance(message, p.Notice) and message.event in ("observation", "trace", "meter"):
            if self.queue.qsize() > 96:
                return
        try:
            self.queue.put_nowait(message)
        except queue.Full as err:
            # Never wait for a client while the gate might be held.
            self.failed()
            raise BrokenPipeError("Control receiver unresponsive") from err

    def _write(self):
        try:
            while (msg := self.queue.get()) is not None:
                view = memoryview(p.encode(msg))
                while view:
                    count = os.write(self.fd, view)
                    if not count:
                        raise BrokenPipeError()
                    view = view[count:]
        except Exception:
            self.failed()

    def close(self):
        try:
            self.queue.put_nowait(None)
        except queue.Full:
            return
        self.thread.join(0.5)


async def serve(factory: Callable, *, rx=0, tx=1):
    loop = asyncio.get_running_loop()
    failed = threading.Event()
    incoming = threading.BoundedSemaphore(48)
    tasks: set[asyncio.Task] = set()

    def signal_failure():
        if not failed.is_set():
            failed.set()
            if service.session:
                # This may run inside the final dispatch lock. Never re-enter it.
                service.session.trace.unavailable.set()
            if not loop.is_closed():
                loop.call_soon_threadsafe(service.changed.set)

    out = Output(tx, signal_failure)
    service: Service = factory(out.send)

    def schedule(msg, receipt):
        if service.closing or failed.is_set():
            incoming.release()
            return
        task = asyncio.create_task(service.respond(msg, receipt))
        tasks.add(task)

        def done(finished):
            tasks.discard(finished)
            incoming.release()
            if not finished.cancelled() and finished.exception():
                signal_failure()

        task.add_done_callback(done)

    def read():
        last = 0
        try:
            for line in _lines(rx):
                if failed.is_set() or service.closing:
                    return
                ns = time.monotonic_ns()
                msg = p.packet(line)
                if msg.id <= last:
                    raise ValueError("Request identifiers must increase")
                last = msg.id
                receipt = service.preempt(msg, ns)
                if not incoming.acquire(blocking=False):
                    raise ValueError("Too much pending work")
                loop.call_soon_threadsafe(schedule, msg, receipt)
                if msg.action.type == "disconnect" or (receipt and receipt.reason == "disconnect"):
                    return
        except Exception:
            pass
        if service.session:
            try:
                service.session.brake_now("host")
            except Exception:
                pass
        signal_failure()

    try:
        service.welcome()
        threading.Thread(target=read, daemon=True, name="priority control input").start()
        await service.changed.wait()
        if failed.is_set() and service.session:
            service.session.brake_now("host")
        await service.close()
        if tasks:
            pending = list(tasks)
            _, unfinished = await asyncio.wait(pending, timeout=2.5)
            for t in unfinished:
                t.cancel()
    finally:
        await asyncio.to_thread(out.close)
