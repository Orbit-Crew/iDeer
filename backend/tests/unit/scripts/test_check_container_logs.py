"""Tests for scripts/check_container_logs.py via its CLI seam."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "check_container_logs.py"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_SCRIPT), *[str(a) for a in args]],
        capture_output=True,
        text=True,
    )


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_clean_log_exits_zero(tmp_path: Path) -> None:
    log = _write(tmp_path, "ok.log", "INFO started\nINFO request done status=200\n")
    assert _run(log).returncode == 0


@pytest.mark.parametrize(
    ("text", "expected_line", "category"),
    [
        ('INFO boot\nTraceback (most recent call last):\n  File "x.py", line 1\n', 2, "traceback"),
        ("INFO boot\nERROR gateway failed\n", 2, "ERROR"),
        ("CRITICAL database unreachable\n", 1, "CRITICAL"),
        ("Task exception was never retrieved\n", 1, "unretrieved"),
    ],
)
def test_undeclared_problem_exits_one_and_locates_line(tmp_path: Path, text: str, expected_line: int, category: str) -> None:
    log = _write(tmp_path, "bad.log", text)
    result = _run(log)
    assert result.returncode == 1, result.stdout + result.stderr
    output = result.stdout + result.stderr
    assert f"{log}:{expected_line}:" in output
    assert category.lower() in output.lower()


def test_allowlist_exempts_only_matching_lines(tmp_path: Path) -> None:
    log = _write(tmp_path, "bad.log", "ERROR expected bootstrap failure\nERROR unexpected failure\n")
    allow = _write(tmp_path, "allow.txt", "# known issue\n\nERROR expected bootstrap failure\n")
    result = _run(log, "--allowlist", allow)
    assert result.returncode == 1, result.stdout + result.stderr
    output = result.stdout + result.stderr
    assert f"{log}:2:" in output and f"{log}:1:" not in output


def test_allowlist_regex_fully_exempting_exits_zero(tmp_path: Path) -> None:
    log = _write(tmp_path, "bad.log", "ERROR disk full on /var\n")
    allow = _write(tmp_path, "allow.txt", r"ERROR disk full on /.*")
    assert _run(log, "--allowlist", allow).returncode == 0


def test_missing_log_file_is_non_zero_and_named(tmp_path: Path) -> None:
    result = _run(tmp_path / "nope.log")
    assert result.returncode != 0
    assert "nope.log" in result.stdout + result.stderr


def test_default_sinkhole_marker_exits_one(tmp_path: Path) -> None:
    log = _write(tmp_path, "bad.log", "INFO dns sinkhole: external_dns_query blocked\n")
    result = _run(log)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "sinkhole" in (result.stdout + result.stderr).lower()


def test_custom_sinkhole_pattern_exits_one(tmp_path: Path) -> None:
    log = _write(tmp_path, "bad.log", "WARN upstream.example.net queried\n")
    assert _run(log, "--sinkhole-pattern", r"upstream\.example\.net").returncode == 1


def test_multiple_files_scan_all(tmp_path: Path) -> None:
    good = _write(tmp_path, "good.log", "INFO ok\n")
    bad = _write(tmp_path, "bad.log", "INFO ok\nERROR boom\n")
    result = _run(good, bad)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"{bad}:2:" in result.stdout + result.stderr
