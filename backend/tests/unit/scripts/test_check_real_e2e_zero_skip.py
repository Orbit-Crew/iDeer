import re
from pathlib import Path

from test_inventory import _lanes, _target_bucket

_REPO_ROOT = Path(__file__).resolve().parents[4]

_SKIP_PATTERN = re.compile(r"\btest\.(?:skip|fixme)\s*\(")


def find_zero_skip_violations(directory: Path) -> list[tuple[Path, int, str]]:
    """Return ``(path, line_number, line)`` for every ``test.skip(`` /
    ``test.fixme(`` call in a ``*.spec.ts`` file under ``directory``.

    The real E2E suites must run unconditionally: a skip or fixme would
    silently drop coverage while the lane still reports green. Only spec
    files are scanned; helper modules may mention the calls in prose.
    """
    violations: list[tuple[Path, int, str]] = []
    for spec in sorted(directory.rglob("*.spec.ts")):
        for line_number, line in enumerate(spec.read_text(encoding="utf-8").splitlines(), start=1):
            if _SKIP_PATTERN.search(line):
                violations.append((spec, line_number, line.strip()))
    return violations


def test_inventory_classifies_real_external_as_frontend_real() -> None:
    assert _lanes(Path("frontend/tests/e2e/real-external/foo.spec.ts")) == ["frontend-real"]
    assert _target_bucket(Path("frontend/tests/e2e/real-external/foo.spec.ts")) == "frontend/e2e/real"


def test_inventory_keeps_existing_real_paths_as_frontend_real() -> None:
    assert _lanes(Path("frontend/tests/e2e/real/foo.spec.ts")) == ["frontend-real"]
    assert _lanes(Path("frontend/tests/e2e-real-backend/foo.spec.ts")) == ["frontend-real"]


def test_real_external_config_points_at_real_external_test_dir() -> None:
    config = _REPO_ROOT / "frontend" / "playwright.real-external.config.ts"
    assert config.is_file()
    text = config.read_text(encoding="utf-8")
    assert 'testDir: "./tests/e2e/real-external"' in text
    assert 'testDir: "./tests/e2e/real"' not in text


def test_zero_skip_detector_flags_skip_and_fixme(tmp_path: Path) -> None:
    spec = tmp_path / "nested" / "external.spec.ts"
    spec.parent.mkdir(parents=True)
    spec.write_text(
        "import { test } from '@playwright/test';\ntest.skip('skipped case', async () => {});\ntest('clean case', async () => {});\ntest.fixme('known broken', async () => {});\n",
        encoding="utf-8",
    )
    violations = find_zero_skip_violations(tmp_path)
    assert [(path, line_number) for path, line_number, _line in violations] == [
        (spec, 2),
        (spec, 4),
    ]


def test_zero_skip_detector_passes_when_clean(tmp_path: Path) -> None:
    spec = tmp_path / "external.spec.ts"
    spec.write_text(
        "import { test } from '@playwright/test';\ntest('clean case', async () => {});\n",
        encoding="utf-8",
    )
    assert find_zero_skip_violations(tmp_path) == []
    assert find_zero_skip_violations(tmp_path / "empty") == []


def test_zero_skip_detector_ignores_non_spec_files(tmp_path: Path) -> None:
    helper = tmp_path / "helpers.ts"
    helper.write_text("// test.skip( is only mentioned in prose here\n", encoding="utf-8")
    assert find_zero_skip_violations(tmp_path) == []


def test_live_real_e2e_dir_has_zero_skips() -> None:
    real_dir = _REPO_ROOT / "frontend" / "tests" / "e2e" / "real"
    assert real_dir.is_dir()
    assert find_zero_skip_violations(real_dir) == []
