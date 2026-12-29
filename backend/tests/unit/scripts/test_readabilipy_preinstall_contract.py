"""Regression contract for the readabilipy JavaScript preinstall step.

Since the SPEC-M5 de-gating, ``_readability_js_available()`` skips
``have_node()`` whenever ``readabilipy/javascript/node_modules`` is missing
and falls back to pure-Python extraction. The ``backend-standard`` suite
includes ``test_web_fetch_relative_links.py`` cases that require the real
Node extractor, so every backend job that runs that lane must preinstall
the JS dependencies after ``uv sync`` — otherwise those cases fail on any
runner without a pre-populated venv.

``test-lane-shadow.yml`` (pull requests) already carries the step; the
push/schedule pipeline ``backend-unit-tests.yml`` must carry the identical
step in both jobs that run ``backend-standard``.
"""

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND_UNIT_TESTS = REPO_ROOT / ".github/workflows/backend-unit-tests.yml"
TEST_LANE_SHADOW = REPO_ROOT / ".github/workflows/test-lane-shadow.yml"

PREINSTALL_NAME = "Preinstall readabilipy JavaScript dependencies"
INSTALL_NAME = "Install backend dependencies"

# Jobs in backend-unit-tests.yml that run the backend-standard lane.
BACKEND_STANDARD_JOBS = ["backend-unit-tests", "backend-full"]


def _load(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def _reference_preinstall_step() -> dict:
    steps = _load(TEST_LANE_SHADOW)["jobs"]["backend-unit-tests"]["steps"]
    matches = [step for step in steps if step.get("name") == PREINSTALL_NAME]
    assert len(matches) == 1, "test-lane-shadow.yml must define exactly one preinstall step"
    return matches[0]


@pytest.mark.parametrize("job_name", BACKEND_STANDARD_JOBS)
def test_backend_standard_job_preinstalls_readabilipy_js_dependencies(job_name):
    steps = _load(BACKEND_UNIT_TESTS)["jobs"][job_name]["steps"]
    matches = [step for step in steps if step.get("name") == PREINSTALL_NAME]
    assert len(matches) == 1, f"{job_name} must preinstall readabilipy JS dependencies exactly once"


@pytest.mark.parametrize("job_name", BACKEND_STANDARD_JOBS)
def test_preinstall_step_immediately_follows_dependency_install(job_name):
    steps = _load(BACKEND_UNIT_TESTS)["jobs"][job_name]["steps"]
    install_index = next(i for i, step in enumerate(steps) if step.get("name") == INSTALL_NAME)
    assert steps[install_index + 1].get("name") == PREINSTALL_NAME, f"{job_name}: preinstall step must run immediately after {INSTALL_NAME} so the tests that follow see node_modules"


@pytest.mark.parametrize("job_name", BACKEND_STANDARD_JOBS)
def test_preinstall_step_matches_test_lane_shadow_reference(job_name):
    steps = _load(BACKEND_UNIT_TESTS)["jobs"][job_name]["steps"]
    actual = next(step for step in steps if step.get("name") == PREINSTALL_NAME)
    # Command and install path must stay byte-identical to the PR pipeline:
    # drifting either reintroduces the missing-node_modules fallback.
    assert actual == _reference_preinstall_step()
