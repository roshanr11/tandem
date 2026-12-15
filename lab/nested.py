"""Private nested X server for the interactive practice bar."""

from __future__ import annotations

import contextlib
import os
import secrets
import select
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .launch import launch_environment


def authorize(path: Path, number: int, cookie: str):
    path.touch(mode=0o600)
    subprocess.run(
        ["xauth", "-q", "-f", str(path)],
        input=f"add :{number} MIT-MAGIC-COOKIE-1 {cookie}\n",
        text=True,
        check=True,
    )


@contextlib.contextmanager
def nested():
    if not os.getenv("DISPLAY") or any(
        not shutil.which(p) for p in ("Xephyr", "xauth", "dbus-run-session")
    ):
        raise SystemExit("Use an X11 or Xwayland desktop with xserver-xephyr, xauth and dbus-x11.")
    with tempfile.TemporaryDirectory(prefix="aftertouch-") as workspace:
        base = Path(workspace)
        path = base / "server"
        cookie = secrets.token_hex(16)
        # The X server reads the cookie independently of the display number.
        # Write a separate client authority only once it reports its own display.
        authorize(path, 0, cookie)
        with contextlib.ExitStack() as stack:
            read, write = os.pipe()
            stack.callback(os.close, read)
            try:
                server = subprocess.Popen(
                    [
                        "Xephyr",
                        "-displayfd",
                        str(write),
                        "-auth",
                        str(path),
                        "-screen",
                        "1440x900x24",
                        "-dpi",
                        "96",
                        "-noreset",
                        "-nolisten",
                        "tcp",
                        "-no-host-grab",
                        "-title",
                        "Tandem  ·  Local practice",
                    ],
                    pass_fds=(write,),
                    stdin=subprocess.DEVNULL,
                )
            finally:
                os.close(write)
            try:
                if not select.select([read], [], [], 8)[0]:
                    raise RuntimeError("Nested display took too long to start")
                number = os.read(read, 16).strip()
                if not number.isdigit() or server.poll() is not None:
                    raise RuntimeError("Couldn't open the private practice desktop")
                authority = base / "client"
                authorize(authority, int(number), cookie)
                runtime = base / "run"
                runtime.mkdir(mode=0o700)
                env = launch_environment(interactive=True)
                env.update(
                    HOME=str(base),
                    XAUTHORITY=str(authority),
                    DISPLAY=":" + number.decode("ascii"),
                    XDG_RUNTIME_DIR=str(runtime),
                    XDG_CONFIG_HOME=str(base / "config"),
                    XDG_CACHE_HOME=str(base / "cache"),
                    QT_QPA_PLATFORM="xcb",
                    QT_LINUX_ACCESSIBILITY_ALWAYS_ON="1",
                    QT_SCALE_FACTOR="1",
                    GDK_BACKEND="x11",
                    NO_AT_BRIDGE="0",
                    AFTERTOUCH_LAB="private",
                    OPENBLAS_NUM_THREADS="1",
                    OMP_NUM_THREADS="1",
                )
                yield env
            finally:
                server.terminate()
                try:
                    server.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__ == "__main__":
    with nested() as env:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "scripts/reap",
                "dbus-run-session",
                "--",
                sys.executable,
                "-m",
                "lab.studio",
                *sys.argv[1:],
            ],
            env=env,
        )
    sys.exit(result.returncode)
