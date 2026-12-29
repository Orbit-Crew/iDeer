"""Keep the iDeer skill regression suite wired into CI.

iDeer keeps runtime skills under ``resources/skills/`` (``skills/public/`` is
the upstream landing zone only) and the skill script tests under
``backend/tests/unit/skills/``. The backend-standard lane runs pytest from
``backend/``, so those test modules are covered there; Skill Review CI is
review-only and must at least trigger on skill package changes.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
SKILL_TESTS_DIR = BACKEND_DIR / "tests" / "unit" / "skills"
ROOT_SKILL_TESTS = ("test_skills_bundled.py",)


def _workflow() -> dict:
    # BaseLoader preserves GitHub Actions' `on` key rather than treating it as
    # YAML 1.1's boolean True.
    return yaml.load((REPO_ROOT / ".github/workflows/skill-review-ci.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


@pytest.mark.parametrize("event", ["push", "pull_request"])
def test_skill_script_changes_trigger_skill_review_ci(event: str) -> None:
    paths = _workflow()["on"][event]["paths"]
    assert "resources/skills/**" in paths


def test_backend_skill_test_modules_all_collect() -> None:
    """Every ``backend/tests/unit/skills/test_*.py`` module and root ``test_skills_bundled.py`` must collect.

    The backend-standard lane runs pytest from ``backend/`` over the whole
    test tree, so a module that fails collection would surface there — this
    pins the inventory locally, with the same basename-equality check the
    upstream root ``tests/skills`` version used, including the Decision 3
    root-relocated ``tests/test_skills_bundled.py``.
    """
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    targets = ["tests/unit/skills", *(f"tests/{name}" for name in ROOT_SKILL_TESTS)]
    result = subprocess.run(
        [sys.executable, "-m", "pytest", *targets, "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    collected = {Path(line.split("::", 1)[0]).name for line in result.stdout.splitlines() if "::" in line}
    expected = {path.name for path in SKILL_TESTS_DIR.glob("test_*.py")} | set(ROOT_SKILL_TESTS)
    assert expected
    assert collected == expected, output
