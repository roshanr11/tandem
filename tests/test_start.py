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
