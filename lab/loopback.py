"""An isolated virtual microphone for the bench. Only run in a fresh process."""

from __future__ import annotations

import asyncio
import contextlib
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from aftertouch.speech import voice_energy
from aftertouch.timing import MS, SECOND

from .environment import require_isolated

# module-pipe-source consumes a FIFO. There is no monitor, hardware source,
# default startup script, TCP socket, connection to the user's audio server
# or fallback to another ALSA device.
BLOCK = 640
SILENCE = bytes(BLOCK)


class Feed:
    def __init__(self, path):
        self.speech_lag_ns = 0
        self.path = path
        self.pending = queue.Queue(maxsize=1)
        self.stop = threading.Event()
        self.blocks = 0
        self.lag_ns = 0
        self.thread = threading.Thread(target=self._stream, daemon=True, name="synthetic source")
        self.thread.start()

    def _stream(self):
        with self.path.open("wb", buffering=0) as pipe:
            due = time.monotonic_ns()
            pcm = b""
            while not self.stop.is_set():
                if not pcm:
                    try:
                        pcm, stamps = self.pending.get_nowait()
                    except queue.Empty:
                        pass
                packet = pcm[:BLOCK].ljust(BLOCK, b"\0") if pcm else SILENCE
                pcm = pcm[BLOCK:]
                # Choose a packet before its 20 ms capture period. Never
                # flush an accumulated backlog in a burst after a stall.
                began = time.monotonic_ns()
                due = max(due, began - MS) + 20 * MS
                self.stop.wait(max(0, due - began) / SECOND)
                now = time.monotonic_ns()
                self.lag_ns = max(self.lag_ns, now - due)
                if packet is not SILENCE:
                    self.speech_lag_ns = max(self.speech_lag_ns, now - due)
                try:
                    pipe.write(packet)
                except BrokenPipeError:
                    return
                if packet is not SILENCE and not stamps and voice_energy(packet):
                    stamps.append((began, now))
                self.blocks += 1

    async def play(self, pcm: bytes) -> tuple[int, int]:
        """Start and FIFO write times of the first above-threshold audio packet."""
        stamps = []
        self.pending.put_nowait((pcm, stamps))
        async with asyncio.timeout(5):
            while not stamps:  # noqa: ASYNC110 - a synchronous hardware clock
                if not self.thread.is_alive():
                    raise OSError("Source ended")
                await asyncio.sleep(0.004)
        return stamps[0]


@contextmanager
def microphone():
    require_isolated()
    if os.environ.get("AFTERTOUCH_IP_BLOCKED") != "1" or "sounddevice" in sys.modules:
        raise RuntimeError("Use ./scripts/offline ./scripts/isolated in a fresh process")
    if not shutil.which("pulseaudio"):
        raise RuntimeError("Install PulseAudio, ALSA Pulse plugins and libportaudio2")
    with tempfile.TemporaryDirectory(dir=os.environ["XDG_RUNTIME_DIR"]) as tmp:
        folder = Path(tmp)
        fifo = folder / "input"
        socket = folder / "audio"
        alsa = folder / "asound.conf"
        config = folder / "pulse.pa"
        key = folder / "cookie"
        key.write_bytes(os.urandom(256))
        key.chmod(0o600)
        config.write_text(
            f"load-module module-native-protocol-unix socket={socket} auth-cookie={key}\n"
            f"load-module module-pipe-source source_name=synthetic file={fifo} "
            "format=s16le rate=16000 channels=1\n"
            "set-default-source synthetic\n"
        )
        alsa.write_text(
            f'pcm.!default {{ type pulse server "unix:{socket}" device "synthetic" }}\n'
        )
        os.environ.update(
            PULSE_RUNTIME_PATH=tmp,
            PULSE_SERVER=f"unix:{socket}",
            PULSE_COOKIE=str(key),
            PULSE_SOURCE="synthetic",
            ALSA_CONFIG_PATH=str(alsa),
        )
        modules = os.getenv("AFTERTOUCH_PULSE_MODULES")
        proc = subprocess.Popen(
            [
                "pulseaudio",
                "--realtime=no",
                "--high-priority=no",
                "--use-pid-file=no",
                "--daemonize=no",
                "--exit-idle-time=-1",
                "--log-level=error",
                *(["-p", modules] if modules else []),
                "-nF",
                config,
            ]
        )
        feed = None
        try:
            for _ in range(150):
                if proc.poll() is not None:
                    break
                if fifo.is_fifo() and socket.is_socket():
                    break
                time.sleep(0.02)
            if not fifo.is_fifo() or not socket.is_socket():
                raise RuntimeError("Could not start private audio source")
            feed = Feed(fifo)
            import sounddevice

            inputs = [
                (d["name"], d["hostapi"])
                for d in sounddevice.query_devices()
                if d["max_input_channels"] > 0
            ]
            if (
                len(inputs) != 1
                or inputs[0][0] != "default"
                or (sounddevice.query_hostapis(inputs[0][1])["name"] != "ALSA")
            ):
                raise RuntimeError("Expected only the private ALSA source")
            yield feed
        finally:
            if feed:
                feed.stop.set()
            proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(3)
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if feed:
                feed.thread.join(1)
