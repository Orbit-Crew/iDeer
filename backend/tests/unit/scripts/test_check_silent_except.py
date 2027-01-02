"""Tests for scripts/check_silent_except.py via its CLI seam."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "check_silent_except.py"


def _run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(_SCRIPT), *[str(a) for a in args]], capture_output=True, text=True, cwd=cwd)


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_bare_except_reports_e722(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.py", "try:\n    f()\nexcept:\n    recover()\n")
    result = _run("--files", path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"{path}:3: [E722]" in result.stdout


def test_except_exception_pass_reports_s110(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.py", "try:\n    f()\nexcept Exception:\n    pass\n")
    result = _run("--files", path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"{path}:3: [S110]" in result.stdout


def test_logged_return_and_reraise_are_clean(tmp_path: Path) -> None:
    logged = _write(tmp_path, "a.py", "import logging\nlogger = logging.getLogger(__name__)\ntry:\n    f()\nexcept Exception as exc:\n    logger.warning('x: %s', exc)\n    return None\n")
    assert _run("--files", logged).returncode == 0
    assert _run("--files", _write(tmp_path, "b.py", "try:\n    f()\nexcept Exception:\n    raise\n")).returncode == 0


def test_broad_except_without_log_or_raise_reports_ble001(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.py", "try:\n    f()\nexcept Exception:\n    return None\n")
    result = _run("--files", path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"{path}:3: [BLE001]" in result.stdout


def test_noqa_exempts_matching_code_only(tmp_path: Path) -> None:
    ok = _write(tmp_path, "a.py", "try:\n    f()\nexcept Exception:  # noqa: S110\n    pass\n")
    assert _run("--files", ok).returncode == 0
    wrong = _write(tmp_path, "b.py", "try:\n    f()\nexcept Exception:  # noqa: BLE001\n    pass\n")
    assert _run("--files", wrong).returncode == 1


def test_clean_file_exits_zero(tmp_path: Path) -> None:
    assert _run("--files", _write(tmp_path, "a.py", "try:\n    f()\nexcept ValueError:\n    raise\n")).returncode == 0


def test_diff_mode_only_checks_added_lines(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    for cmd in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run(["git", *cmd], cwd=repo, check=True)
    _write(repo, "a.py", "try:\n    f()\nexcept:\n    recover()\n")  # pre-existing bare except
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, check=True)
    _write(repo, "a.py", "try:\n    f()\nexcept:\n    recover()\n\ntry:\n    g()\nexcept Exception:\n    pass\n")
    subprocess.run(["git", "commit", "-qam", "add silent"], cwd=repo, check=True)
    result = _run("--diff", "HEAD~1...HEAD", cwd=repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "a.py:8: [S110]" in result.stdout
    assert "a.py:3:" not in result.stdout


def _init_repo(repo: Path) -> None:
    repo.mkdir()
    for cmd in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run(["git", *cmd], cwd=repo, check=True)


def test_diff_detects_change_only_inside_except_body(tmp_path: Path) -> None:
    # Only the body line changes (logging.warning -> pass); the except header
    # line itself is not in the added set, so filtering by node.lineno alone
    # would miss the new S110.
    repo = tmp_path / "repo"
    _init_repo(repo)
    _write(repo, "a.py", "import logging\ntry:\n    f()\nexcept Exception:\n    logging.warning('x')\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, check=True)
    _write(repo, "a.py", "import logging\ntry:\n    f()\nexcept Exception:\n    pass\n")
    subprocess.run(["git", "commit", "-qam", "silence body"], cwd=repo, check=True)
    result = _run("--diff", "HEAD~1...HEAD", cwd=repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "a.py:4: [S110]" in result.stdout


def test_diff_reads_head_content_not_drifted_worktree(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    _write(repo, "a.py", "x = 1\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, check=True)
    _write(repo, "a.py", "try:\n    f()\nexcept Exception:\n    pass\n")
    subprocess.run(["git", "commit", "-qam", "add silent"], cwd=repo, check=True)
    _write(repo, "a.py", "\n\n\nx = 1\n")  # worktree drifts clean; HEAD still has the silent except
    result = _run("--diff", "HEAD~1...HEAD", cwd=repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "a.py:3: [S110]" in result.stdout


def test_diff_two_dot_and_three_dot_keep_distinct_semantics(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    _write(repo, "a.py", "x = 1\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "common"], cwd=repo, check=True)
    bad = "try:\n    f()\nexcept Exception:\n    pass\n"
    # Both branches independently add the identical bad file content.
    subprocess.run(["git", "checkout", "-qb", "feature"], cwd=repo, check=True)
    _write(repo, "a.py", bad)
    subprocess.run(["git", "commit", "-qam", "feature bad"], cwd=repo, check=True)
    subprocess.run(["git", "checkout", "-q", "main"], cwd=repo, check=True)
    _write(repo, "a.py", bad)
    subprocess.run(["git", "commit", "-qam", "main bad"], cwd=repo, check=True)
    main_hash = subprocess.run(["git", "rev-parse", "main"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
    feature_hash = subprocess.run(["git", "rev-parse", "feature"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
    # Two-dot: no added lines between the identical files -> clean.
    assert _run("--diff", f"{main_hash}..{feature_hash}", cwd=repo).returncode == 0
    # Three-dot: diff vs merge-base adds the bad except -> finding.
    result = _run("--diff", f"{main_hash}...{feature_hash}", cwd=repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "a.py:3: [S110]" in result.stdout
