"""Exercise CI transport retries and one-shot remote actions without network access."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
PASSWORD = "fake-secret-marker $token 'with spaces'"
CLOSED = "Connection closed by 192.0.2.7 port 40022"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash unavailable")

STUB = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

name, args = Path(sys.argv[0]).name, sys.argv[1:]
action = name
if name == "ssh":
    if "-MNf" in args:
        action = "connect"
    elif "-O" in args:
        action = "close"
    elif "mkdir" in " ".join(args):
        action = "mkdir"
    else:
        action = "remote"
        Path("input").write_bytes(sys.stdin.buffer.read())
with open("calls", "a") as log:
    print(json.dumps([action, " ".join(args)]), file=log)
failure = os.environ["FAILURE"]
if action == "connect" and failure == "once":
    if Path("tried").exists():
        sys.exit(0)
    Path("tried").touch()
    failure = os.environ["CLOSED"]
if action == "connect" and failure not in ("", "remote"):
    print(failure, file=sys.stderr)
    sys.exit(255)
if action == failure == "remote":
    print(os.environ["CLOSED"], file=sys.stderr)
    sys.exit(255)
"""


def run_ssh(tmp_path, stage, failure):
    # Isolate release.env, control sockets and HOME from the checkout and local SSH config.
    (tmp_path / "deploy").mkdir()
    for file in ("ci-ssh.sh", "init-production.sh", "deploy.sh", "compose.prod.yml"):
        shutil.copy(DEPLOY / file, tmp_path / "deploy")
    for name in ("ssh", "scp", "sleep"):
        stub = tmp_path / name
        stub.write_text(STUB)
        stub.chmod(0o755)
    result = subprocess.run(
        ["bash", "deploy/ci-ssh.sh", stage], cwd=tmp_path,
        env=dict(PATH=f"{tmp_path}:{os.environ['PATH']}", HOME=str(tmp_path),
                 RUNNER_TEMP=str(tmp_path), DEPLOY_USER="ci", DEPLOY_HOST="example.test",
                 DEPLOY_PORT="40022", GITHUB_SHA="a" * 40, GITHUB_RUN_ID="11",
                 GITHUB_RUN_ATTEMPT="1", IMAGE_PREFIX="registry.test/example/app",
                 JB_POSTGRES_IMAGE="db:dev", JB_REDIS_IMAGE="redis:dev", REGISTRY="registry.test",
                 REGISTRY_USERNAME="builder", REGISTRY_PASSWORD=PASSWORD, FAILURE=failure, CLOSED=CLOSED),
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15,
    )
    calls = [json.loads(line) for line in (tmp_path / "calls").read_text().splitlines()]
    assert "fake-secret-marker" not in result.stdout + result.stderr + " ".join(a for _, a in calls)
    return result, calls


@pytest.mark.parametrize("stage", ["init", "release"])
@pytest.mark.parametrize("failure", ["once", "remote"])
def test_ci_retries_only_before_remote_work(tmp_path, stage, failure):
    result, calls = run_ssh(tmp_path, stage, failure)
    assert (result.returncode == 0) == (failure == "once"), result.stderr
    start = ["connect", "sleep", "connect"] if failure == "once" else ["connect"]
    work = ["mkdir", "scp", "remote"] if stage == "release" else ["remote"]
    assert [action for action, _ in calls] == start + work + ["close"]
    master = calls[len(start) - 1][1]
    for option in ("Port=40022", "BatchMode=yes", "StrictHostKeyChecking=yes", "ci@example.test"):
        assert option in master
    socket = next(arg for arg in master.split() if arg.startswith("ControlPath="))
    for action, args in calls[len(start):]:
        assert socket in args
        if action != "close":
            assert "ProxyCommand=false" in args
    assert "-O exit" in calls[-1][1]
    remote = calls[-2][1]
    data = (tmp_path / "input").read_text()
    if stage == "init":
        assert "docker compose version" in remote and "bash -s" in remote
        assert data == (DEPLOY / "init-production.sh").read_text()
    else:
        assert "compose.prod.yml" in calls[-3][1] and "release.env" in calls[-3][1]
        assert all(token in remote for token in ("docker login", "--password-stdin", "deploy.sh"))
        assert data.rstrip("\n") == PASSWORD


@pytest.mark.parametrize("failure,attempts", [
    (CLOSED, 3), ("Permission denied (publickey).", 1), ("Host key verification failed.", 1),
])
def test_ci_connection_failure_stops_before_work(tmp_path, failure, attempts):
    result, calls = run_ssh(tmp_path, "release", failure)
    assert result.returncode != 0
    assert [action for action, _ in calls if action != "close"] == (
        ["connect", "sleep"] * (attempts - 1) + ["connect"]
    )
    if attempts == 3:
        first, second = [float(delay) for action, delay in calls if action == "sleep"]
        assert 0 < first < second
