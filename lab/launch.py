"""Small process boundary for the Linux practice desktop. Standard library only.

Use an allowlist before starting the X server or session bus. The server needs
authorization for the outer display. The studio receives a new private home
and display, plus the optional private model address. The editor gets neither
the outer display nor that address. No env filter is an OS sandbox.
"""

import os
import sys


def app_environment():
    """Never give a graphical fixture the test runner's provider credentials."""
    allow = {
        "PATH",
        "HOME",
        "LANG",
        "LANGUAGE",
        "LC_ALL",
        "LC_COLLATE",
        "LC_CTYPE",
        "LC_MESSAGES",
        "LC_MONETARY",
        "LC_NUMERIC",
        "LC_TIME",
        "TZ",
        "LD_LIBRARY_PATH",
        "DISPLAY",
        "XAUTHORITY",
        "DBUS_SESSION_BUS_ADDRESS",
        "AT_SPI_BUS_ADDRESS",
        "NO_AT_BRIDGE",
        "GDK_BACKEND",
        "QT_QPA_PLATFORM",
        "QT_LINUX_ACCESSIBILITY_ALWAYS_ON",
        "QT_SCALE_FACTOR",
        "XDG_RUNTIME_DIR",
        "XDG_DATA_DIRS",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "AFTERTOUCH_LAB",
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "AFTERTOUCH_IP_BLOCKED",
        "FONTCONFIG_PATH",
        "FONTCONFIG_FILE",
    }
    return {key: v for key, v in os.environ.items() if key in allow}


def launch_environment(*, interactive: bool):
    env = app_environment()
    for key in (
        "DBUS_SESSION_BUS_ADDRESS",
        "AT_SPI_BUS_ADDRESS",
        "AFTERTOUCH_LAB",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "XDG_RUNTIME_DIR",
        "QT_SCALE_FACTOR",
        "QT_QPA_PLATFORM",
        "QT_LINUX_ACCESSIBILITY_ALWAYS_ON",
        "GDK_BACKEND",
        "NO_AT_BRIDGE",
    ):
        env.pop(key, None)
    if interactive:
        if address := os.getenv("AFTERTOUCH_LLAMA_SOCKET"):
            env["AFTERTOUCH_LLAMA_SOCKET"] = address
    else:
        for key in ("DISPLAY", "XAUTHORITY", "HOME"):
            env.pop(key, None)
    return env


if __name__ == "__main__":
    if sys.argv[1:] == ["--test"]:
        command = ["./scripts/isolated", sys.executable, "-m", "lab.guide"]
        interactive = False
    elif sys.argv[1:2] == ["--studio"]:
        command = [sys.executable, "-m", "lab.nested", *sys.argv[2:]]
        interactive = True
    else:
        raise SystemExit("Use ./start or ./start --test")
    os.execve(
        "./scripts/offline",
        ["./scripts/offline", *command],
        launch_environment(interactive=interactive),
    )
