"""Launch a private CPU inference server. This utility is never called from the agent."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WEIGHTS = {
    "vision": ("qwen3-vl-2b", "Qwen3-VL-2B-Instruct-Q4_K_M.gguf", "mmproj-F16.gguf"),
    "qwen05": ("qwen05", "qwen2.5-0.5b-instruct-q4_k_m.gguf", None),
    "smol500": (
        "smol500",
        "SmolVLM2-500M-Video-Instruct-Q8_0.gguf",
        "mmproj-SmolVLM2-500M-Video-Instruct-Q8_0.gguf",
    ),
    "smol256": (
        "smol256",
        "SmolVLM-256M-Instruct-Q8_0.gguf",
        "mmproj-SmolVLM-256M-Instruct-Q8_0.gguf",
    ),
}


def _address(path: Path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    parent = path.parent.lstat()
    if (
        path.suffix != ".sock"
        or not stat.S_ISDIR(parent.st_mode)
        or parent.st_uid != os.getuid()
        or parent.st_mode & 0o077
        or len(os.fsencode(path)) > 100
    ):
        raise SystemExit("Use a short .sock path in your own private directory (mode 0700)")
    if path.exists() or path.is_symlink():
        raise SystemExit("Socket path occupied. Choose a fresh AFTERTOUCH_LLAMA_SOCKET")


def _ready(path: Path) -> bool:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.35)
            probe.connect(str(path))
            probe.sendall(b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            return probe.recv(128).startswith((b"HTTP/1.1 200 ", b"HTTP/1.0 200 "))
    except OSError:
        return False


def _command(weights: str, model_dir: Path, address: Path, binary: str, threads: int):
    alias, main, projector = WEIGHTS[weights]
    if not all((model_dir / n).is_file() for n in (main, projector) if n):
        raise SystemExit(f"Missing weights. Run ./scripts/provision {weights} first.")
    args = [
        binary,
        "--offline",
        "--host",
        str(address),
        "--no-ui",
        "--no-slots",
        "--no-agent",
        "--no-ui-mcp-proxy",
        "--alias",
        alias,
        "-m",
        str(model_dir / main),
    ]
    if projector:
        args.extend(("--mmproj", str(model_dir / projector)))
    return [
        *args,
        "-t",
        str(threads),
        "-tb",
        str(threads),
        "-ngl",
        "0",
        "-np",
        "1",
        "-c",
        "4096",
        "--image-max-tokens",
        "256",
        "--cache-ram",
        "0",
        "--log-disable",
    ]


_stopping = False


def _termination(_sig, _frame):
    # Raising during Popen or wait4 could lose a child before we can reap it.
    global _stopping
    _stopping = True


def _check_stop():
    if _stopping:
        raise KeyboardInterrupt


def _stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=4)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def _environment():
    # Keep the server blind to provider keys and inherited LLAMA_ARG_* overrides.
    names = (
        "HOME",
        "PATH",
        "LANG",
        "LD_LIBRARY_PATH",
        "DYLD_LIBRARY_PATH",
        "TMPDIR",
        "OMP_NUM_THREADS",
    )
    return {k: os.environ[k] for k in names if k in os.environ}


@contextlib.contextmanager
def serve(address: Path, weights: str, model_dir: Path, binary: str, threads: int):
    """Start one server and expose its address only after a real readiness response."""
    _address(address)
    command = _command(weights, model_dir, address, binary, threads)
    alias, main, projector = WEIGHTS[weights]
    stats = dict(
        model=main, projector=projector, threads=threads, cpu_only=True, max_image_tokens=256
    )
    start = time.monotonic()
    try:
        child = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=_environment(),
            start_new_session=True,
            umask=0o077,
        )
    except OSError as exc:
        raise SystemExit("Set LLAMA_SERVER to a trusted llama-server executable") from exc
    owned = None
    try:
        while True:
            if child.poll() is not None or time.monotonic() - start > 120:
                raise SystemExit(
                    "Model did not start. Check available memory, weights and llama.cpp version."
                )
            if owned is None and address.exists():
                entry = address.lstat()
                if not stat.S_ISSOCK(entry.st_mode) or entry.st_uid != os.getuid():
                    raise SystemExit("Unexpected local socket")
                owned = (entry.st_dev, entry.st_ino)
            _check_stop()
            if owned and _ready(address):
                break
            time.sleep(0.05)
        _check_stop()
        ready = time.monotonic()
        stats["startup_ms"] = round((ready - start) * 1000, 3)
        print(
            f"{alias} ready · private socket · {stats['startup_ms'] / 1000:.2f} s startup",
            file=sys.stderr,
        )
        yield child, stats
    finally:
        # A wait4 on this exact child keeps the GUI runner and scorer out of
        # the reported server CPU time. No ownership assumption on a stale path.
        if child.poll() is None:
            child.terminate()
            deadline = time.monotonic() + 4
            while True:
                pid, status, rusage = os.wait4(child.pid, os.WNOHANG)
                if pid:
                    child.returncode = os.waitstatus_to_exitcode(status)
                    stats.update(
                        server_cpu_seconds=round(rusage.ru_utime + rusage.ru_stime, 4),
                        server_peak_rss_kib=int(
                            rusage.ru_maxrss / (1024 if sys.platform == "darwin" else 1)
                        ),
                    )
                    break
                if time.monotonic() > deadline:
                    child.kill()
                    child.wait()
                    break
                time.sleep(0.05)
        stats["exit"] = child.returncode
        if owned:
            with contextlib.suppress(FileNotFoundError):
                last = address.lstat()
                if (last.st_dev, last.st_ino) == owned and stat.S_ISSOCK(last.st_mode):
                    address.unlink()


def run(options, address, command):
    with serve(address, options.weights, options.models, options.server, options.threads) as (
        child,
        stats,
    ):
        started = time.monotonic()
        if not command:
            print(f"AFTERTOUCH_LLAMA_SOCKET={address} · Ctrl+C to close", file=sys.stderr)
            while child.poll() is None:
                _check_stop()
                time.sleep(0.1)
            code = child.returncode
        else:
            env = dict(os.environ, AFTERTOUCH_LLAMA_SOCKET=str(address))
            try:
                client = subprocess.Popen(command, env=env)
            except OSError as exc:
                raise SystemExit("Unable to start the local client") from exc
            try:
                while client.poll() is None:
                    _check_stop()
                    if child.poll() is not None:
                        raise SystemExit("The local model stopped during the task")
                    time.sleep(0.06)
                code = client.returncode
            finally:
                _stop(client)
        stats["server_task_wall_ms"] = round(1000 * (time.monotonic() - started), 3)
    if options.metrics:
        options.metrics.parent.mkdir(parents=True, exist_ok=True)
        with options.metrics.open("x", encoding="utf-8") as report:
            json.dump(stats, report, indent=2)
            report.write("\n")
    return code


def main():
    ap = argparse.ArgumentParser(description=__doc__, prog="scripts/llama")
    ap.add_argument("--weights", choices=WEIGHTS, default="vision")
    ap.add_argument("--threads", type=int, default=3)
    ap.add_argument("--metrics", type=Path, help="New JSON file for server resource usage")
    ap.add_argument("--server", default=os.getenv("LLAMA_SERVER", "llama-server"))
    ap.add_argument("--models", type=Path, default=Path(os.getenv("MODELS", ".weights")))
    ap.add_argument("command", nargs=argparse.REMAINDER, help="-- trusted program and arguments")
    options = ap.parse_args()
    if not 1 <= options.threads <= 256:
        ap.error("Invalid thread count")
    if options.metrics and (options.metrics.exists() or options.metrics.is_symlink()):
        ap.error("Select a new metrics file")
    command = options.command
    if command and command[0] == "--":
        command = command[1:]
    signal.signal(signal.SIGTERM, _termination)
    signal.signal(signal.SIGINT, _termination)
    try:
        if command:
            # The launcher owns this socket, even if a long-running server
            # was configured for another terminal.
            with tempfile.TemporaryDirectory(prefix="at-") as root:
                return run(options, Path(root) / "model.sock", command)
        default = Path.home() / ".local/share/aftertouch/local.sock"
        address = Path(os.getenv("AFTERTOUCH_LLAMA_SOCKET", str(default))).expanduser().absolute()
        return run(options, address, command)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
