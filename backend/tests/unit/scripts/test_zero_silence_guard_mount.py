"""Spy test: the zero-silence guard mounts on @pytest.mark.asyncio tests under uvloop."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[3]
_NODE = "tests/contracts/test_rbac_matrix.py::TestFailClosedBehavior::test_db_failure_returns_503"


def test_unretrieved_exception_recorder_mounts_on_asyncio_contract_test(tmp_path: Path) -> None:
    count_file = tmp_path / "mounts.txt"
    plugin = tmp_path / "zero_silence_spy_plugin.py"
    plugin.write_text(
        "import os\n"
        "def pytest_configure(config):\n"
        "    count_file = os.environ['SPY_COUNT_FILE']\n"
        "    from support.zero_silence import UnretrievedExceptionRecorder\n"
        "    orig = UnretrievedExceptionRecorder.__init__\n"
        "    def counting(self, loop=None, *a, **kw):\n"
        "        with open(count_file, 'a') as fh:\n"
        "            fh.write('mount\\n')\n"
        "        return orig(self, loop, *a, **kw)\n"
        "    UnretrievedExceptionRecorder.__init__ = counting\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["SPY_COUNT_FILE"] = str(count_file)
    env["PYTHONPATH"] = os.pathsep.join([str(_BACKEND / "packages" / "harness"), str(_BACKEND), str(_BACKEND / "tests"), str(tmp_path)])
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "zero_silence_spy_plugin", _NODE, "-q"],
        cwd=_BACKEND,
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    mounts = count_file.read_text(encoding="utf-8").splitlines() if count_file.exists() else []
    assert len(mounts) >= 1, f"UnretrievedExceptionRecorder mounted {len(mounts)} times; expected >= 1"
