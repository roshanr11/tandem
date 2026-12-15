"""The launcher can explain its requirements before installing anything."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

START = Path(__file__).resolve().parents[1] / "start"
pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="Bash launcher")


@pytest.fixture
def check_start(tmp_path):
    checkout = tmp_path / "checkout with spaces"
    checkout.mkdir()
    shutil.copy2(START, checkout / "start")
    # A preflight can check for uv, but must never run it.
    tool = tmp_path / "uv"
    tool.write_text("#!/bin/sh\ntouch uv-used\nexit 89\n")
    tool.chmod(0o700)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "HOME": str(tmp_path)}

    def run(*flags):
        result = subprocess.run(
            [checkout / "start", *flags],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert not (tmp_path / "uv-used").exists()
        assert list(checkout.iterdir()) == [checkout / "start"]
        return result

    return run


@pytest.mark.parametrize("args", [("--wrong",), ("--test", "--sheet"), ("--sheet", "--test")])
def test_conflicting_or_unknown_options_do_not_open_an_editor(check_start, args):
    result = check_start(*args)
    assert result.returncode == 2 and "./start --check" in result.stderr


def test_help_lists_the_practice_paths(check_start):
    result = check_start("--help")
    assert result.returncode == 0
    assert all(word in result.stdout for word in ("--sheet", "--test", "--check"))


@pytest.mark.skipif(sys.platform != "linux", reason="Linux display check")
def test_preflight_without_a_desktop_points_to_a_headless_check(check_start):
    result = check_start("--check")
    assert result.returncode == 2
    assert "Xwayland" in result.stderr and "./start --test" in result.stderr


@pytest.mark.skipif(
    sys.platform != "linux" or os.getenv("AFTERTOUCH_LAB") != "private",
    reason="Needs Linux practice packages",
)
def test_headless_preflight_works_before_creating_a_virtual_environment(check_start):
    result = check_start("--check", "--test")
    assert result.returncode == 0 and "No install" in result.stdout


@pytest.mark.parametrize("interactive", [False, True])
def test_studio_services_receive_only_their_own_display_settings(monkeypatch, interactive):
    from lab.launch import app_environment, launch_environment

    extra = {
        "HOSTED_MODEL_KEY",
        "TANDEM_CHAT_API_KEY",
        "OPENAI_API_KEY",
        "PYTHONPATH",
        "DBUS_SESSION_BUS_ADDRESS",
        "AT_SPI_BUS_ADDRESS",
        "XDG_CONFIG_HOME",
        "XDG_RUNTIME_DIR",
        "SESSION_MANAGER",
        "WAYLAND_DISPLAY",
        "LC_UNRELATED",
    }
    outer = {"HOME", "XAUTHORITY", "DISPLAY", "AFTERTOUCH_LLAMA_SOCKET"}
    for item in extra | outer | {"LANG", "LC_NUMERIC"}:
        monkeypatch.setenv(item, "example")
    env = launch_environment(interactive=interactive)
    assert not extra.intersection(env)
    assert outer.intersection(env) == (outer if interactive else set())
    assert env["LANG"] == env["LC_NUMERIC"] == "example"
    assert "AFTERTOUCH_LLAMA_SOCKET" not in app_environment()


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ((1280, 720), (1248, 648)),
        ((1366, 768), (1334, 696)),
        ((1440, 900), (1408, 828)),
        ((2560, 1440), (1440, 900)),
    ],
)
def test_practice_screen_leaves_room_for_title_and_panels(host, expected):
    from lab.nested import screen_size

    assert screen_size(*host) == expected


@pytest.mark.parametrize(
    ("host", "fixed"), [((1080, 1080), False), ((1920, 700), False), ((1280, 720), True)]
)
def test_practice_never_opens_with_the_stop_control_below_the_display(host, fixed):
    from lab.nested import screen_size

    with pytest.raises(SystemExit, match="keep Stop in view"):
        screen_size(*host, fixed=fixed)
