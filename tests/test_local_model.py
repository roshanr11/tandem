"""Exercise a separate, harmless process and a real Unix socket off the network."""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from aftertouch import local_model
from aftertouch.config import load

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Unix socket launcher")

STUB = r"""
import os, socket, sys
assert 'LLAMA_ARG_HOST' not in os.environ
assert 'OPENAI_API_KEY' not in os.environ
assert '--offline' in sys.argv
assert '--no-ui' in sys.argv
assert '--log-disable' in sys.argv
assert '--mmproj' not in sys.argv
with socket.socket(socket.AF_UNIX) as s:
    s.bind(sys.argv[sys.argv.index("--host")+1])
    s.listen(5)
    while True:
        client,_ = s.accept()
        with client:
            data = client.recv(1024)
            if data.startswith(b'GET /health '):
                client.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}')
            else:
                client.sendall(b'ready')
"""


@pytest.fixture
def sandbox(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="uds-") as folder:
        root = Path(folder)
        fake = root / "fake"
        fake.write_text(f"#!{sys.executable}\n" + STUB)
        fake.chmod(0o700)
        (root / local_model.WEIGHTS["qwen05"][1]).touch()
        monkeypatch.setenv("OPENAI_API_KEY", "fixture")
        monkeypatch.setenv("LLAMA_ARG_HOST", "127.0.0.1")
        monkeypatch.setenv("LLAMA_SERVER", str(fake))
        monkeypatch.setenv("MODELS", str(root))
        monkeypatch.setenv("AFTERTOUCH_LLAMA_SOCKET", str(root / "parent.sock"))
        yield root


def test_private_address_required(sandbox):
    path = sandbox / "foo.sock"
    local_model._address(path)
    with pytest.raises(SystemExit):
        local_model._address(sandbox / "bad.txt")
    path.symlink_to("nowhere")
    with pytest.raises(SystemExit):
        local_model._address(path)
    path.unlink()
    sandbox.chmod(0o755)
    with pytest.raises(SystemExit):
        local_model._address(path)
    sandbox.chmod(0o700)
    alias = sandbox / "link"
    alias.symlink_to(sandbox, target_is_directory=True)
    with pytest.raises(SystemExit):
        local_model._address(alias / "ok.sock")
    assert not local_model._ready(path)


def test_never_take_or_remove_another_socket(sandbox):
    path = sandbox / "local.sock"
    with socket.socket(socket.AF_UNIX) as peer:
        peer.bind(str(path))
        with pytest.raises(SystemExit):
            with local_model.serve(path, "qwen05", sandbox, str(sandbox / "fake"), 1):
                pytest.fail("Cannot replace live socket")
        assert stat.S_ISSOCK(path.stat().st_mode)
    path.unlink()
    with local_model.serve(path, "qwen05", sandbox, str(sandbox / "fake"), 1):
        path.unlink()
        path.write_text("unrelated")
    assert path.read_text() == "unrelated"


CLI = [sys.executable, "-m", "aftertouch.local_model", "--weights", "qwen05"]


def test_lifetime_and_metrics(sandbox):
    parent = sandbox / "parent.sock"
    parent.write_text("untouched")
    stats = sandbox / "metrics.json"
    client = r"""
import os, socket,sys,pathlib
path=os.environ['AFTERTOUCH_LLAMA_SOCKET']
assert path.endswith('/model.sock') and not os.stat(os.path.dirname(path)).st_mode & 0o077
with socket.socket(socket.AF_UNIX) as c:
    c.connect(path)
    c.sendall(b'status')
    assert c.recv(64)==b'ready'
pathlib.Path(sys.argv[1]).write_text(path)
sys.exit(42)
"""
    record = sandbox / "path"
    args = [*CLI, "--metrics", str(stats), "--", sys.executable, "-c", client, str(record)]
    completed = subprocess.run(args, timeout=12)
    assert completed.returncode == 42
    assert parent.read_text() == "untouched"
    assert not Path(record.read_text()).exists()
    report = json.loads(stats.read_text())
    assert report["startup_ms"] > 0 and report["server_task_wall_ms"] > 0
    assert report["server_peak_rss_kib"] > 0 and report["server_cpu_seconds"] >= 0
    assert "fixture" not in stats.read_text()
    assert subprocess.run(args, timeout=12).returncode == 2
    assert json.loads(stats.read_text()) == report


def test_term_stops_server_and_cleans_up(sandbox):
    path = sandbox / "parent.sock"
    server = subprocess.Popen(CLI)
    try:
        deadline = time.monotonic() + 5
        while not local_model._ready(path):
            assert time.monotonic() < deadline and server.poll() is None
            time.sleep(0.01)
        server.terminate()
        assert server.wait(timeout=8) == 130
        assert not path.exists()
    finally:
        if server.poll() is None:
            server.kill()
            server.wait()


def test_profile_names_are_server_aliases():
    assert len(local_model.WEIGHTS) == 4
    for path in Path("benchmarks/profiles").glob("*.toml"):
        model = load(path).planner
        assert model.adapter == "llama"
        assert model.model in [x[0] for x in local_model.WEIGHTS.values()]
        if model.model == "qwen05":
            assert model.options["labels_only"]


def test_weights_required(sandbox):
    with pytest.raises(SystemExit, match="provision"):
        local_model._command("vision", sandbox, sandbox / "a.sock", "unused", 3)
    with pytest.raises(SystemExit, match="trusted"):
        with local_model.serve(sandbox / "a.sock", "qwen05", sandbox, "/missing/binary", 1):
            pytest.fail("Unstartable process")


def test_cli_and_managed_server_share_a_private_directory(sandbox):
    path = sandbox / "fresh" / "local.sock"
    for _ in range(2):
        local_model._address(path)
        assert path.parent.stat().st_mode & 0o077 == 0
    # Do not change the permissions of an existing shared directory.
    path.parent.chmod(0o755)
    with pytest.raises(SystemExit):
        local_model._address(path)
    assert path.parent.stat().st_mode & 0o777 == 0o755
