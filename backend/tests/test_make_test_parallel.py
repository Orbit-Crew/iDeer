"""Exercise the backend test entry points with offline worker doubles.

``make test`` delegates to ``scripts/run-test-lane.sh backend-standard``
(the iDeer lane system; upstream's ``make -j`` four-shard orchestration was
deliberately not adopted).  These tests stage a real copy of that lane
script and its Python helpers next to a copied ``backend/Makefile`` so the
delegation is exercised end to end, with a stub ``uv`` standing in for the
pytest worker.  ``make test-shard`` still runs one duration-aware shard
directly, and is exercised through the group-aware worker double.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
MAKE = shutil.which("make")
pytestmark = pytest.mark.skipif(MAKE is None or os.name == "nt", reason="requires POSIX make")


@pytest.fixture
def test_project(tmp_path: Path) -> Path:
    project = tmp_path / "backend"
    project.mkdir()
    shutil.copyfile(BACKEND_ROOT / "Makefile", project / "Makefile")
    (project / ".test_durations").write_text("{}\n", encoding="utf-8")
    # ``make test`` invokes ../scripts/run-test-lane.sh, so stage the real
    # lane script and its Python helpers at the project-root layout.
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copyfile(REPO_ROOT / "scripts" / "run-test-lane.sh", scripts / "run-test-lane.sh")
    for helper in sorted((REPO_ROOT / "scripts").glob("*.py")):
        shutil.copyfile(helper, scripts / helper.name)
    bin_dir = project / "bin"
    bin_dir.mkdir()
    worker = project / "worker.py"
    worker.write_text(
        """import json
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]
group = args[args.index('--group') + 1] if '--group' in args else '0'
Path(f'{group}.started').write_text(json.dumps(args), encoding='utf-8')
if group == '0':
    sys.exit(0)
if os.environ.get('EXPECT_PARALLEL') == '1':
    deadline = time.monotonic() + 10
    while not all(Path(f'{other}.started').exists() for other in range(1, 5)):
        if time.monotonic() > deadline:
            sys.exit('workers did not start concurrently')
        time.sleep(0.01)
Path(f'{group}.finished').write_text('done', encoding='utf-8')
sys.exit(7 if group == os.environ.get('FAIL_GROUP') else 0)
""",
        encoding="utf-8",
    )
    uv = bin_dir / "uv"
    uv.write_text(
        """#!/bin/sh
# Evidence collection probes `uv --version`; lane runs record their
# pytest arguments and exit with UV_EXIT; direct `make test-shard` runs
# delegate to the group-aware worker double.
if [ "$1" = "--version" ]; then
    echo "uv 0.0.0-test"
    exit 0
fi
for arg in "$@"; do
    if [ "$arg" = "--group" ]; then
        exec "$TEST_WORKER_PYTHON" "$TEST_WORKER_SCRIPT" "$@"
    fi
done
exec "$TEST_WORKER_PYTHON" -c 'import json, os, sys
with open("uv-invocations.jsonl", "a", encoding="utf-8") as handle:
    handle.write(json.dumps(sys.argv[1:]) + "\\n")
sys.exit(int(os.environ.get("UV_EXIT", "0")))' "$@"
""",
        encoding="utf-8",
    )
    uv.chmod(0o755)
    return project


def run_make(
    project: Path,
    *args: str,
    fail_group: str = "",
    parallel: bool = True,
    uv_exit: str = "",
    lane_shard: str = "",
) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PATH": str(project / "bin") + os.pathsep + os.environ.get("PATH", ""),
        "TEST_WORKER_PYTHON": sys.executable,
        "TEST_WORKER_SCRIPT": str(project / "worker.py"),
        "EXPECT_PARALLEL": "1" if parallel else "0",
        "FAIL_GROUP": fail_group,
        "UV_EXIT": uv_exit,
        # Keep the staged lane script offline and deterministic: no
        # preflight probes, and artifacts stay inside the tmp project.
        "TEST_LANE_SKIP_PREFLIGHT": "1",
        "TEST_LANE_ARTIFACT_DIR": str(project.parent / "logs"),
    }
    if lane_shard:
        env["TEST_LANE_SHARDS"], env["TEST_LANE_SHARD_INDEX"] = lane_shard.split(":", 1)
    # Make exports command-line variables to pytest. This copied project must
    # exercise its own defaults, not the outer test runner's shard/job settings.
    for name in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES", "TEST_JOBS", "SPLITS", "GROUP", "DURATIONS_FILE", "TEST_LANE_SHARDS", "TEST_LANE_SHARD_INDEX"):
        if name not in ("TEST_LANE_SHARDS", "TEST_LANE_SHARD_INDEX") or not lane_shard:
            env.pop(name, None)
    return subprocess.run([MAKE, *args], cwd=project, env=env, capture_output=True, text=True, encoding="utf-8", check=False, timeout=30)


def lane_invocations(project: Path) -> list[list[str]]:
    path = project / "uv-invocations.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


@pytest.mark.parametrize("uv_exit", ["0", "7"])
def test_make_test_delegates_to_backend_standard_lane(test_project: Path, uv_exit: str) -> None:
    result = run_make(test_project, "test", uv_exit=uv_exit)

    assert (result.returncode == 0) == (uv_exit == "0"), result.stdout + result.stderr
    invocations = lane_invocations(test_project)
    assert len(invocations) == 1, invocations
    args = invocations[0]
    assert args[:3] == ["run", "--no-sync", "pytest"]
    assert args[args.index("-p") + 1] == "no:rerunfailures"
    assert "tests/" in args
    assert "--ignore=tests/blocking_io" in args
    assert args[args.index("-m") + 1] == "not serial and not requires_llm and not live and not external"
    assert args[args.index("-n") + 1] == "auto"
    assert args[args.index("--dist") + 1] == "loadfile"
    # Unsharded lanes run the whole selection in one xdist invocation.
    assert "--splits" not in args
    assert "--group" not in args
    assert "--splitting-algorithm" not in args
    assert "--store-durations" not in args


def test_make_test_can_run_one_lane_shard(test_project: Path) -> None:
    result = run_make(test_project, "test", lane_shard="4:2", parallel=False)

    assert result.returncode == 0, result.stdout + result.stderr
    assert {path.stem for path in test_project.glob("*.finished")} == {"2"}
    # A --group invocation is delegated to the worker double, which records
    # the exact pytest arguments it received.
    args = json.loads((test_project / "2.started").read_text(encoding="utf-8"))
    assert args[args.index("--splits") + 1] == "4"
    assert args[args.index("--group") + 1] == "2"
    assert args[args.index("--splitting-algorithm") + 1] == "least_duration"
    assert "--store-durations" not in args


def test_ci_can_still_run_one_shard(test_project: Path) -> None:
    result = run_make(test_project, "test-shard", "SPLITS=4", "GROUP=2", parallel=False)

    assert result.returncode == 0, result.stdout + result.stderr
    assert {path.stem for path in test_project.glob("*.finished")} == {"2"}


def test_make_test_shard_reports_missing_durations(test_project: Path) -> None:
    (test_project / ".test_durations").unlink()

    result = run_make(test_project, "test-shard")

    assert result.returncode != 0
    assert "make test-shard-durations" in result.stdout + result.stderr
    assert not list(test_project.glob("*.started"))
