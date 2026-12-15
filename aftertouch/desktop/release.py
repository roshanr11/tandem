"""Private Xvfb crash cleanup. One tiny packet describes a single in-flight post.

The helper can issue releases only. Parent death closes the socket. A stalled
gesture also expires. The X server has to be available to accept the releases.
"""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

from Xlib import X, display
from Xlib.ext import xtest


def _release(d, packet):
    if not packet:
        return
    button, *keys = packet
    if button:
        if button not in (1, 4, 5) or keys:
            return
        mask = d.screen().root.query_pointer().mask
        if mask & (X.Button1Mask << (button - 1)):
            xtest.fake_input(d, X.ButtonRelease, button)
    elif keys:
        keymap = d.query_keymap()
        for key in reversed(keys):
            if keymap[key // 8] & (1 << (key % 8)):
                xtest.fake_input(d, X.KeyRelease, key)
    d.sync()


def child(fd):
    if os.getenv("AFTERTOUCH_LAB") != "private" or not os.getenv("XAUTHORITY"):
        return 2
    d = display.Display()
    packet = None
    try:
        with socket.socket(fileno=fd) as channel:
            channel.sendall(b"ok")
            while True:
                channel.settimeout(0.7 if packet and packet != b"\0" else None)
                try:
                    data = channel.recv(8)
                except (TimeoutError, OSError):
                    return 1
                if not data:
                    return 0
                if len(data) > 5:
                    return 2
                packet = data
    finally:
        _release(d, packet)
        d.close()


class ReleaseGuard:
    def __init__(self, failed):
        self.closed = False
        self.packet = b"\0"
        self.socket, child_fd = socket.socketpair(type=socket.SOCK_SEQPACKET)
        env = {
            k: os.environ[k]
            for k in ("DISPLAY", "XAUTHORITY", "HOME", "AFTERTOUCH_LAB", "LANG")
            if k in os.environ
        }
        with child_fd:
            self.proc = subprocess.Popen(
                [sys.executable, "-I", str(Path(__file__).resolve()), str(child_fd.fileno())],
                pass_fds=(child_fd.fileno(),),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        try:
            self.socket.settimeout(3)
            if self.socket.recv(2) != b"ok":
                raise OSError("Release helper unavailable")
            self.socket.settimeout(0.015)
        except BaseException:
            self.close()
            raise

        def watch():
            self.proc.wait()
            if not self.closed:
                failed()

        self.thread = threading.Thread(target=watch, name="release guard", daemon=True)
        self.thread.start()

    def arm(self, button=0, keys=()):
        if self.closed:
            raise OSError("Release guard closed")
        packet = bytes((button, *keys))
        self.socket.sendall(packet)
        self.packet = packet

    def close(self):
        self.closed = True
        self.socket.close()
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.proc.wait(1)


if __name__ == "__main__":
    raise SystemExit(child(int(sys.argv[1])))
