"""Offline-safety regression tests for bundled skill scripts and manifests.

Background: intranet deployments run with no network access. Skill scripts
must never attempt runtime dependency installation or extension downloads,
and internet-only skills must be flagged with ``requires-internet: true`` so
the platform filters them out in offline mode (see
``ideer/skills/storage/skill_storage.py``).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
RESOURCES_SKILLS = REPO_ROOT / "resources" / "skills"
DATA_ANALYSIS_SCRIPT = RESOURCES_SKILLS / "data-analysis" / "scripts" / "analyze.py"
PPT_SCRIPT = RESOURCES_SKILLS / "ppt-generation" / "scripts" / "generate.py"

SKILLS_REQUIRING_INTERNET_FLAG = (
    "find-skills",
    "deep-research",
    "newsletter-generation",
)


def _offline_env() -> dict[str, str]:
    """Environment without proxy escape hatches, mimicking an intranet host."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("HTTP_", "HTTPS_", "ALL_PROXY", "http_", "https_", "all_proxy"))}


@pytest.mark.parametrize(
    ("skill", "forbidden"),
    [
        (
            "data-analysis/scripts/analyze.py",
            ("-m pip", "subprocess", "INSTALL spatial", "fetchdf", "st_read"),
        ),
        ("ppt-generation/scripts/generate.py", ("-m pip", "subprocess")),
        ("open-code-review/scripts/render_report.py", ("-m pip", "subprocess", "urllib", "socket")),
    ],
)
def test_skill_scripts_have_no_runtime_network_calls(skill: str, forbidden: tuple[str, ...]) -> None:
    source = (RESOURCES_SKILLS / skill).read_text(encoding="utf-8")
    for token in forbidden:
        assert token not in source, f"{skill} must not contain {token!r}: intranet hosts have no network"


@pytest.mark.parametrize("skill", SKILLS_REQUIRING_INTERNET_FLAG)
def test_internet_only_skills_are_flagged(skill: str) -> None:
    frontmatter = (RESOURCES_SKILLS / skill / "SKILL.md").read_text(encoding="utf-8").split("---")[1]
    assert "requires-internet: true" in frontmatter, f"{skill} must be hidden in offline mode"


# Issue #261 (P0-13): an offline-promised skill must ship no executable
# Python file that can make a direct outbound HTTP request. Patterns are
# deliberately precise: ``urllib.parse`` (pure string handling) and
# AF_UNIX ``socket.socket`` (local soffice control) are not egress.
_OUTBOUND_HTTP_PATTERNS = (
    re.compile(r"\brequests\.(?:get|post|put|patch|delete|head|options|request)\s*\("),
    re.compile(r"\burllib\.request\b"),
    re.compile(r"\burlopen\s*\("),
    re.compile(r"\bhttpx\.(?:get|post|put|patch|delete|head|options|request|Client|AsyncClient)\b"),
    re.compile(r"\bsocket\.create_connection\s*\("),
    re.compile(r"^\s*(?:import requests\b|from requests\b|import httpx\b|from httpx\b)", re.MULTILINE),
)


def _frontmatter(skill_dir: Path) -> str:
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    return text.split("---", 2)[1] if text.startswith("---") else ""


def _offline_skill_dirs() -> list[Path]:
    return sorted(skill_dir for skill_dir in RESOURCES_SKILLS.iterdir() if skill_dir.is_dir() and "requires-internet: false" in _frontmatter(skill_dir))


def test_offline_skills_ship_no_outbound_http_python() -> None:
    offline = _offline_skill_dirs()
    assert offline, "expected at least one requires-internet: false skill"
    offenders: list[str] = []
    for skill_dir in offline:
        for py_file in sorted(skill_dir.rglob("*.py")):
            source = py_file.read_text(encoding="utf-8", errors="ignore")
            for pattern in _OUTBOUND_HTTP_PATTERNS:
                if pattern.search(source):
                    offenders.append(f"{py_file.relative_to(REPO_ROOT)}: {pattern.pattern}")
    assert not offenders, "offline skills must not make outbound HTTP requests: " + "; ".join(offenders)


def test_summarize_legacy_cli_has_no_url_fetcher_and_keeps_local_heuristic(tmp_path: Path) -> None:
    legacy_cli = RESOURCES_SKILLS / "summarize" / "references" / "legacy-cli.py"
    assert legacy_cli.is_file(), "summarize local heuristic fallback must remain available"

    refused = subprocess.run(
        [sys.executable, str(legacy_cli), "--url", "https://example.invalid/article"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert refused.returncode != 0, "offline summarize fallback must not accept --url fetching"
    assert "https://example.invalid" not in refused.stdout + refused.stderr

    local = subprocess.run(
        [
            sys.executable,
            str(legacy_cli),
            "The offline summary tool keeps local files. It never fetches web pages. Local files stay local.",
            "--length",
            "short",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert local.returncode == 0, local.stderr
    assert "Local files stay local" in local.stdout or "local" in local.stdout.lower()


def test_landing_zone_reconciliation_documents_five_governance_and_two_only() -> None:
    # Issue #261 (P0-13): skills/public/ is the upstream landing zone only;
    # resources/skills/ is authoritative. Five common skills carry
    # runtime-only ``requires-internet`` governance frontmatter, and two
    # skills exist only in the landing zone. Both facts must stay
    # documented (and the five flags must stay as documented), not drift.
    readme = (REPO_ROOT / "skills" / "public" / "README.md").read_text(encoding="utf-8")
    expected = {
        "academic-paper-review": "false",
        "chart-visualization": "true",
        "music-generation": "true",
        "newsletter-generation": "true",
        "systematic-literature-review": "true",
    }
    for skill, flag in expected.items():
        assert skill in readme, f"reconciliation must name {skill}"
        frontmatter = _frontmatter(REPO_ROOT / "resources" / "skills" / skill)
        assert f"requires-internet: {flag}" in frontmatter, f"{skill} runtime flag drifted from reconciliation"
        assert "requires-internet" not in _frontmatter(REPO_ROOT / "skills" / "public" / skill)
    for skill in ("claude-to-deerflow", "skill-reviewer"):
        assert skill in readme, f"reconciliation must disposition landing-zone-only {skill}"
        assert not (REPO_ROOT / "resources" / "skills" / skill).exists(), f"{skill} must stay landing-zone-only"
    assert "claude-to-ideer" in readme, "claude-to-deerflow disposition must name its runtime successor"


def _make_xlsx(path: Path) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["product", "amount"])
    ws.append(["A", 100])
    ws.append(["B", 250.5])
    ws.append(["A", None])
    ws.append(["B", 49.5])
    wb.save(path)


def test_data_analysis_end_to_end_offline(tmp_path: Path) -> None:
    pytest.importorskip("duckdb")
    pytest.importorskip("openpyxl")
    xlsx = tmp_path / "data.xlsx"
    _make_xlsx(xlsx)

    result = subprocess.run(
        [
            sys.executable,
            str(DATA_ANALYSIS_SCRIPT),
            "--files",
            str(xlsx),
            "--action",
            "query",
            "--sql",
            "SELECT product, SUM(amount) AS total FROM Sales GROUP BY product ORDER BY product",
        ],
        capture_output=True,
        text=True,
        env=_offline_env(),
        cwd=tmp_path,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "A" in result.stdout and "100" in result.stdout
    assert "B" in result.stdout and "300" in result.stdout


def test_data_analysis_summary_and_export_offline(tmp_path: Path) -> None:
    pytest.importorskip("duckdb")
    pytest.importorskip("openpyxl")
    xlsx = tmp_path / "data.xlsx"
    _make_xlsx(xlsx)
    output_csv = tmp_path / "out.csv"

    summary = subprocess.run(
        [sys.executable, str(DATA_ANALYSIS_SCRIPT), "--files", str(xlsx), "--action", "summary", "--table", "Sales"],
        capture_output=True,
        text=True,
        env=_offline_env(),
        cwd=tmp_path,
        timeout=120,
    )
    assert summary.returncode == 0, summary.stderr
    assert "Statistical Summary: Sales" in summary.stdout

    query = subprocess.run(
        [
            sys.executable,
            str(DATA_ANALYSIS_SCRIPT),
            "--files",
            str(xlsx),
            "--action",
            "query",
            "--sql",
            "SELECT * FROM Sales WHERE amount > 50 ORDER BY amount DESC",
            "--output-file",
            str(output_csv),
        ],
        capture_output=True,
        text=True,
        env=_offline_env(),
        cwd=tmp_path,
        timeout=120,
    )
    assert query.returncode == 0, query.stderr
    content = output_csv.read_text(encoding="utf-8")
    assert content.splitlines()[0] == "product,amount"
    assert "250.5" in content


def test_data_analysis_missing_dependency_fails_without_installing(tmp_path: Path) -> None:
    """Simulate a missing duckdb install: script exits with guidance, no pip."""
    blocked_dir = tmp_path / "blocked"
    blocked_dir.mkdir()
    (blocked_dir / "duckdb.py").write_text("raise ImportError('no duckdb')\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(DATA_ANALYSIS_SCRIPT), "--files", "ignored.csv", "--action", "inspect"],
        capture_output=True,
        text=True,
        env={**_offline_env(), "PYTHONPATH": f"{blocked_dir}{os.pathsep}{os.environ.get('PYTHONPATH', '')}"},
        cwd=tmp_path,
        timeout=60,
    )
    assert result.returncode != 0
    assert "pip install --no-index" in result.stdout + result.stderr
    assert "Installing" not in result.stdout


def test_ppt_generation_missing_dependency_fails_without_installing(tmp_path: Path) -> None:
    blocked_dir = tmp_path / "blocked"
    blocked_dir.mkdir()
    (blocked_dir / "pptx.py").write_text("raise ImportError('no pptx')\n", encoding="utf-8")
    (blocked_dir / "PIL.py").write_text("raise ImportError('no PIL')\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(PPT_SCRIPT)],
        capture_output=True,
        text=True,
        env={**_offline_env(), "PYTHONPATH": f"{blocked_dir}{os.pathsep}{os.environ.get('PYTHONPATH', '')}"},
        cwd=tmp_path,
        timeout=60,
    )
    assert result.returncode != 0
    assert "pip install --no-index" in result.stdout + result.stderr
