"""Text help should remain readable with a minimal terminal encoding."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run(*args, encoding="ascii"):
    env = {
        **os.environ,
        "LC_ALL": "C",
        "PYTHONCOERCECLOCALE": "0",
        "PYTHONUTF8": "0",
        "PYTHONIOENCODING": encoding + ":strict",
    }
    result = subprocess.run(
        [sys.executable, *args], cwd=ROOT, env=env, capture_output=True, timeout=15
    )
    assert result.returncode == 0, result.stderr.decode("ascii", "replace")[-200:]
    return result.stdout.decode(encoding, "strict")


def test_help_in_a_c_locale():
    help_text = run("-m", "aftertouch", "--help")
    assert "check-model" in help_text and "find-menu" in help_text


def test_model_report_remains_json():
    result = json.loads(run("-m", "aftertouch", "check-model"))
    assert result["status"] == "match" and result["connected"] is False


@pytest.mark.parametrize("encoding", ["ascii", "utf-8", "latin-1"])
def test_all_trial_values_print_in_order(encoding):
    output = run("scripts/evidence.py", encoding=encoding)
    doc = (ROOT / "docs/experiments.md").read_text(encoding="utf-8")
    expected = doc.split("<!-- begin evidence -->")[1].split("<!-- end evidence -->")[0].strip()
    assert output.rstrip() == (expected.replace(" · ", " / ") if encoding == "ascii" else expected)


@pytest.mark.parametrize(
    ("encoding", "expected"),
    [
        ("ascii", r'Image -> Rotate 90 deg / "Stop" - \u6696'),
        ("utf-8", "Image → Rotate 90° · “Stop” • 暖"),
    ],
)
def test_guidance_and_stop_are_readable_without_rewriting_unknown_labels(encoding, expected):
    snippet = (
        r"from aftertouch.cli import _say; "
        r'_say("Image \u2192 Rotate 90\xb0 \xb7 \u201cStop\u201d \u2022 \u6696")'
    )
    assert run("-c", snippet, encoding=encoding).strip() == expected


@pytest.mark.parametrize("encoding", ["ascii", "utf-8", "latin-1"])
def test_peer_failure_replay_survives_basic_terminals(encoding):
    output = run(
        "-m",
        "benchmarks.replay",
        "results/failures/peer-initial.jsonl",
        "--within",
        "80",
        encoding=encoding,
    )
    arrow = "→" if encoding == "utf-8" else "->"
    lines = output.splitlines()
    before, after = (line for line in lines if arrow in line)
    assert before.lstrip().startswith("-10.95") and "change" in before
    assert after.lstrip().startswith("1.09") and "paint" in after
    assert before.endswith(f'"Saturation" {arrow} 3') and after.endswith(f'"Saturation" {arrow} 3')
    assert output.index(before) < output.index("cue_onset") < output.index(after)
    assert "Sampled 2" in output and "saved 3" in output and "match False" in output


@pytest.mark.parametrize("within", ["-5", "nan", "inf"])
def test_replay_rejects_invalid_windows(within):
    result = subprocess.run(
        [sys.executable, "-m", "benchmarks.replay", "--within", within],
        cwd=ROOT,
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 2 and not result.stdout
    assert b"finite nonnegative window" in result.stderr
