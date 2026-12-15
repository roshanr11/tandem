"""Opt-in, private stdio adapter. The separately installed model worker sees no display."""

from __future__ import annotations

import asyncio
import contextlib
import math
import os
import struct
import tempfile
import time
from pathlib import Path

import msgpack

from ..pointer import HZ, OFFSET, ROWS, Observation, Predictions, State
from ..types import Refused
from .base import Capabilities

MAX_RESPONSE = 32 * 1024
MAX_REQUEST = 12 * 1024 * 1024


def pairs(items):
    obj = {}
    for key, value in items:
        if not isinstance(key, str) or key in obj:
            raise ValueError("Invalid or duplicate field")
        obj[key] = value
    return obj


class Dexter:
    capabilities = Capabilities(
        "dexter-1-0.8b",
        ("image/jpeg", "pointer history", "text"),
        "Dexter ActionsMessage over MessagePack",
        "normalized selected-window xy, left, right, scroll",
        "local row expiry, end history or terminate child",
        "private inherited pipes",
        256,
        HZ,
        True,
        "local inference child",
    )

    def __init__(
        self,
        python: Path,
        model: Path,
        *,
        device="cpu",
        threads=3,
        measure=False,
        cursor_hint=False,
    ):
        if device not in ("cpu", "cuda", "mps", "mlx") or not 1 <= threads <= 64:
            raise ValueError("Invalid pointer model settings")
        if (
            not python.is_absolute()
            or not python.is_file()
            or not model.is_absolute()
            or not model.is_dir()
        ):
            raise Refused("Provision a separate Dexter environment and model directory")
        self.python = python
        self.model = model
        self.device = device
        self.threads = threads
        if type(cursor_hint) is not bool:
            raise Refused("Use a boolean cursor setting")
        self.cursor_hint = cursor_hint
        self.measure = measure
        self.process = None
        self._reapers: set[asyncio.Task] = set()
        self.closed = False
        self.size = None
        self.home = None
        self.busy = False
        self.active = None
        self.stats = {
            "starts": 0,
            "cursor_hint": cursor_hint,
            "packets": 0,
            "request_bytes": 0,
            "inference_ms": 0.0,
            "resets": 0,
        }

    async def _start(self):
        if self.process is not None:
            return
        if self.closed:
            raise Refused("The pointer model has been closed")
        self.home = tempfile.TemporaryDirectory(prefix="aftertouch-model-")
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": self.home.name,
            "TMPDIR": self.home.name,
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "HF_HUB_DISABLE_PROGRESS_BARS": "1",
            "WANDB_MODE": "disabled",
            "OMP_NUM_THREADS": str(self.threads),
            "MKL_NUM_THREADS": str(self.threads),
            "OPENBLAS_NUM_THREADS": "1",
            "TOKENIZERS_PARALLELISM": "false",
        }
        # Avoid resolving a venv's interpreter symlink back to the base Python.
        script = Path(__file__).with_name("dexter_worker.py").absolute()
        self.process = await asyncio.create_subprocess_exec(
            str(self.python),
            "-I",
            str(script),
            str(self.model),
            self.device,
            stdout=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=env,
            cwd=self.home.name,
        )
        self.stats["starts"] += 1
        msg = await self._read("ready")
        if (msg.get("hz"), msg.get("offset"), msg.get("rows"), msg.get("columns")) != (
            HZ,
            OFFSET,
            ROWS,
            5,
        ):
            raise Refused("Incompatible pointer checkpoint")
        self.stats["load_ms"] = float(msg["load_ms"])
        self.stats["threads"] = int(msg["threads"])

    async def _read(self, kind):
        proc = self.process
        if proc is None:
            raise Refused("No pointer worker")
        try:
            (size,) = struct.unpack(">I", await proc.stdout.readexactly(4))
            if not 0 < size <= MAX_RESPONSE:
                raise ValueError("Oversized pointer reply")
            raw = await proc.stdout.readexactly(size)
            message = msgpack.unpackb(
                raw,
                raw=False,
                strict_map_key=True,
                use_list=False,
                object_pairs_hook=pairs,
                max_array_len=64,
                max_map_len=64,
            )
            if not isinstance(message, dict) or message.get("kind") != kind:
                raise ValueError("Wrong pointer reply")
            if "rss" in message:
                self.stats["peak_rss"] = int(message["rss"])
            return message
        except (ValueError, TypeError, EOFError, OSError, OverflowError) as err:
            raise Refused("Could not verify the isolated pointer worker response") from err

    async def _exchange(self, message, kind):
        if self.busy or not self.process:
            raise Refused("Pointer worker unavailable")
        proc = self.process
        self.busy = True
        try:
            raw = msgpack.packb(message, use_bin_type=True)
            if not 0 < len(raw) <= MAX_REQUEST:
                raise Refused("Pointer frame exceeds the local limit")
            proc.stdin.write(struct.pack(">I", len(raw)) + raw)
            self.stats["request_bytes"] += len(raw) + 4
            await proc.stdin.drain()
            return await self._read(kind)
        except BaseException:
            # An incomplete read can leave bytes in the pipe. Never interpret
            # those bytes as a later request's response.
            await self._discard()
            raise
        finally:
            self.busy = False

    async def warm(self, size):
        if self.size == size and self.process and not self.closed:
            return
        then = time.monotonic_ns()
        try:
            async with asyncio.timeout(120):
                await self._start()
                msg = await self._exchange({"kind": "warm", "size": size}, "warm")
                self.stats["warm_ms"] = float(msg["warm_ms"])
                self.stats["startup_ms"] = (time.monotonic_ns() - then) / 1e6
                self.size = size
        except BaseException:
            await self._discard()
            raise

    async def predict(
        self, session_id: str, goal: str, samples: tuple[Observation, ...]
    ) -> Predictions:
        if (
            self.active not in (None, session_id)
            or not self.size
            or not self.process
            or self.closed
        ):
            raise Refused("The pointer worker must be warmed and synchronized first")
        if not 0 < len(samples) <= ROWS or not 0 < len(goal) <= self.capabilities.context_limit:
            raise Refused("Pointer context exceeds its limits")
        self.active = session_id
        observations = [
            {
                "session_id": session_id,
                "frame": s.jpeg,
                "frame_id": s.tick,
                "state": s.state,
                "t": s.ns / 1e9,
                "request": i == len(samples) - 1,
            }
            for i, s in enumerate(samples)
        ]
        reply = await self._exchange(
            {
                "kind": "predict",
                "session_id": session_id,
                "goal": goal,
                "observations": observations,
            },
            "actions",
        )
        try:
            values = reply["message"]
            data = Predictions.model_validate(values)
            if not math.isfinite(data.inference_ms):
                raise ValueError("Invalid timing")
        except (KeyError, TypeError, ValueError) as err:
            raise Refused("The pointer packet is invalid") from err
        self.stats["packets"] += 1
        self.stats["inference_ms"] += data.inference_ms
        return data

    async def reset(self, session_id: str, state: State | None):
        if self.active != session_id or not self.process or self.closed:
            return
        try:
            async with asyncio.timeout(0.25):
                response = await self._exchange(
                    {"kind": "reset", "session_id": session_id, "accepted": state}, "reset"
                )
                if response.get("session_id") != session_id:
                    raise Refused("Could not reset pointer worker")
                self.stats["resets"] += 1
        except Exception:
            await self._discard()
        finally:
            self.active = None

    async def _discard(self):
        proc, self.process = self.process, None
        home, self.home = self.home, None
        self.size = self.active = None
        if proc is None and home is None:
            return
        # A prediction can time out and detach from the gate. Keep ownership
        # of child reaping even if its original coroutine is cancelled twice.
        cleanup = asyncio.create_task(self._reap(proc, home), name="retire pointer worker")
        self._reapers.add(cleanup)
        cleanup.add_done_callback(self._reapers.discard)
        await asyncio.shield(cleanup)

    @staticmethod
    async def _reap(proc, home):
        try:
            if proc:
                proc.stdin.close()
                if proc.returncode is None:
                    with contextlib.suppress(ProcessLookupError):
                        proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), 0.55)
                    except TimeoutError:
                        with contextlib.suppress(ProcessLookupError):
                            proc.kill()
                        await proc.wait()
                with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                    await proc.stdin.wait_closed()
        finally:
            if home:
                await asyncio.to_thread(home.cleanup)

    async def close(self):
        self.closed = True
        await self._discard()
        if self._reapers:
            await asyncio.gather(*(asyncio.shield(t) for t in tuple(self._reapers)))


def configured(options=None, *, measure=False):
    options = dict(options or {})
    if (
        set(options) - {"device", "threads", "adapter", "cursor_hint"}
        or options.pop("adapter", "dexter") != "dexter"
    ):
        raise Refused("Unknown pointer configuration")
    try:
        python = Path(os.environ["AFTERTOUCH_DEXTER_PYTHON"]).expanduser()
        model = Path(os.environ["AFTERTOUCH_DEXTER_MODEL"]).expanduser()
    except KeyError as err:
        raise Refused("Set AFTERTOUCH_DEXTER_PYTHON and AFTERTOUCH_DEXTER_MODEL") from err
    return Dexter(python, model, measure=measure, **options)
