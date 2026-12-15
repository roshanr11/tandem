"""Optional standalone Python 3.13 inference child for the pinned Dexter server.

A private length-framed pipe carries one subgoal at a time. No desktop imports,
OS input, sockets, planner, application state, credentials or capture facilities.
Run via aftertouch.adapters.dexter, using a separately provisioned environment.
"""

from __future__ import annotations

import io
import os
import struct
import sys
import time
from pathlib import Path

import msgpack

MAX_BYTES = 12 * 1024 * 1024


def receive():
    data = sys.stdin.buffer.read(4)
    if not data:
        return None
    (size,) = struct.unpack(">I", data)
    if not 0 < size <= MAX_BYTES:
        raise ValueError("Packet size")
    chunk = sys.stdin.buffer.read(size)
    return msgpack.unpackb(chunk, raw=False, strict_map_key=True)


def respond(pipe, data):
    body = msgpack.packb(data, use_bin_type=True)
    pipe.write(struct.pack(">I", len(body)) + body)
    pipe.flush()


def serve(out):
    started = time.monotonic()
    import resource

    from dexter_model.episode import format_task_prompt
    from dexter_server.config import PROMPT_DEVICE
    from dexter_server.server import load_runner
    from dexter_server.session import (
        ConnectionState,
        JpegFrame,
        Observation,
        build_probe,
        decide_step_status,
    )
    from PIL import Image
    from vla_protocol.messages import ActionsMessage, ObsMessage

    model = load_runner(Path(sys.argv[1]), sys.argv[2])
    import torch

    # The upstream loader caps torch at one thread even on multi-core CPUs.
    # The isolated child has no competing inference sessions.
    if sys.argv[2] == "cpu":
        torch.set_num_threads(int(os.environ["OMP_NUM_THREADS"]))
    config = model.checkpoint
    respond(
        out,
        {
            "kind": "ready",
            "threads": torch.get_num_threads(),
            "hz": config.control_hz,
            "offset": config.action_offset,
            "rows": config.chunk_size,
            "columns": config.action_dim,
            "load_ms": (time.monotonic() - started) * 1000,
        },
    )
    state = None
    size = None
    while True:
        request = receive()
        if request is None:
            return
        kind = request["kind"]
        if kind == "reset":
            if state is not None:
                state.end(request["session_id"])
            state = None
            respond(out, {"kind": "reset", "session_id": request["session_id"]})
            continue
        if kind == "warm" and state is None:
            width, height = request["size"]
            if (width, height) not in ((1024, 768), (1280, 800), (1366, 768), (1512, 982)):
                raise ValueError("Unsupported frame")
            size = width, height
            jpeg = io.BytesIO()
            Image.new("RGB", size, (56, 64, 76)).save(jpeg, "JPEG")
            task = format_task_prompt("Move to the middle.", PROMPT_DEVICE, width, height)
            fire = build_probe(config, task, JpegFrame.read(jpeg.getvalue()))
            t0 = time.monotonic()
            model.run(fire)
            respond(
                out,
                {
                    "kind": "warm",
                    "warm_ms": (time.monotonic() - t0) * 1000,
                    "rss": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                },
            )
            continue
        if kind != "predict" or not size:
            raise ValueError("Unexpected worker message")
        session = request["session_id"]
        if state is None:
            prompt = format_task_prompt(request["goal"], PROMPT_DEVICE, *size)
            state = ConnectionState(config, prompt)
            state.begin(session)
        for sample in request["observations"]:
            obs = ObsMessage.from_map(sample)
            frame = JpegFrame.read(obs.jpeg)
            if frame.hw != (size[1], size[0]):
                raise ValueError("Image dimensions")
            state.observe(
                Observation(
                    obs.session_id, frame, list(obs.state), obs.frame_id, obs.t, obs.request
                )
            )
        call = state.take_call()
        if not call or call.session_id != session:
            raise ValueError("No model input")
        start = time.monotonic_ns()
        result = model.run(call.fire)
        elapsed = (time.monotonic_ns() - start) / 1e6
        proposal = ActionsMessage(
            session_id=session,
            rows=tuple(map(tuple, result.actions.tolist())),
            first_frame_id=call.frame_id + config.action_offset,
            read_frame_id=call.frame_id,
            inference_ms=elapsed,
            step_status=decide_step_status(result.task_status),
        )
        respond(
            out,
            {
                "kind": "actions",
                "message": proposal.to_map(),
                "rss": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            },
        )
        # Images live only in the worker's bounded history until reset.
        del request, sample, obs, frame, call, result, proposal


if __name__ == "__main__":
    channel = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    try:
        serve(channel)
    except Exception as exc:
        respond(channel, {"kind": "failed", "reason": type(exc).__name__})
        raise SystemExit(1) from None
