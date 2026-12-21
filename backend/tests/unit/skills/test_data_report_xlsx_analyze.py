"""Regression tests for ``data-report``'s ``xlsx_analyze.py`` CLI.

Background (item 5 / P2): passing a small ``--head`` (such as ``--head 3``)
to ``xlsx_analyze.py`` on a normal 54-row sales workbook caused
``_classify_sheet_role`` to inspect the sampled row count (3) instead of the
true sheet row count (54), misclassifying the sheet as ``role="config"`` and
skipping analysis with empty ``raw_stats`` and ``findings``.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
SKILL_DIR = REPO_ROOT / "resources" / "skills" / "data-report"
SCRIPT = SKILL_DIR / "scripts" / "xlsx_analyze.py"

CATEGORIES = ("家电", "服饰", "食品")
REGIONS = ("华东", "华北", "华南")
MONTHS = ("2026-01-15", "2026-02-15", "2026-03-15", "2026-04-15", "2026-05-15", "2026-06-15")


def _sales_rows() -> list[tuple[str, str, str, float, int]]:
    """Deterministic 54-row sales table matching the ``sales_d3rev.xlsx`` schema."""
    rows: list[tuple[str, str, str, float, int]] = []
    idx = 0
    for month in MONTHS:
        for cat_i, cat in enumerate(CATEGORIES):
            for reg_i, reg in enumerate(REGIONS):
                idx += 1
                amount = round(18000.0 + idx * 1234.56 + cat_i * 5000.0 + reg_i * 1500.0, 2)
                qty = 40 + idx * 2 + cat_i * 5 + reg_i * 3
                rows.append((month, cat, reg, amount, qty))
    assert len(rows) == 54
    return rows


def _write_xlsx(
    path: Path,
    sheets: dict[str, tuple[list[str], list[tuple[object, ...]]]],
) -> Path:
    wb = openpyxl.Workbook()
    first = True
    for sheet_name, (headers, rows) in sheets.items():
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = sheet_name
        ws.append(headers)
        for row in rows:
            ws.append(list(row))
    wb.save(path)
    return path


def _write_csv(path: Path, headers: list[str], rows: list[tuple[object, ...]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)
    return path


def _run_analyze(args: list[str], *, cwd: Path) -> tuple[int, dict]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HTTP_", "HTTPS_", "ALL_PROXY", "http_", "https_", "all_proxy"))}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(cwd),
        timeout=60,
    )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:  # pragma: no cover - failure aid
        raise AssertionError(f"xlsx_analyze.py did not emit JSON for {args}: rc={proc.returncode}\nstdout={proc.stdout[:800]}\nstderr={proc.stderr[:800]}\n({exc})") from exc
    return proc.returncode, payload


def _stats_by_column(payload: dict) -> dict[str, dict]:
    return {entry["column"]: entry for entry in payload["raw_stats"]}


@pytest.mark.parametrize("head_n", [3, 5])
def test_head_sampling_on_54_row_sales_xlsx_stays_data(tmp_path: Path, head_n: int) -> None:
    rows = _sales_rows()
    xlsx = _write_xlsx(tmp_path / "sales.xlsx", {"sales": (["日期", "品类", "区域", "销售额", "数量"], rows)})

    rc, payload = _run_analyze([str(xlsx), "--head", str(head_n)], cwd=tmp_path)

    assert rc == 0, payload
    assert payload["ok"] is True
    assert payload["sampling"]["mode"] == "head"
    assert payload["sampling"]["n"] == head_n
    profile = payload["profile"][0]
    assert profile["sheet"] == "sales"
    assert profile["role"] == "data"
    assert profile["rows"] == head_n
    assert profile["rows_total"] == 54
    assert payload["skipped"] == []

    stats = _stats_by_column(payload)
    expected_rev = round(sum(r[3] for r in rows[:head_n]), 2)
    expected_qty = sum(r[4] for r in rows[:head_n])
    assert stats["销售额"]["count"] == head_n
    assert stats["销售额"]["sum"] == pytest.approx(expected_rev, abs=0.01)
    assert stats["数量"]["count"] == head_n
    assert stats["数量"]["sum"] == expected_qty
    assert "54" in payload["human_summary"]


def test_full_analyze_on_54_row_sales_xlsx_reports_full_stats(tmp_path: Path) -> None:
    rows = _sales_rows()
    xlsx = _write_xlsx(tmp_path / "sales.xlsx", {"sales": (["日期", "品类", "区域", "销售额", "数量"], rows)})

    rc, payload = _run_analyze([str(xlsx)], cwd=tmp_path)

    assert rc == 0, payload
    assert payload["ok"] is True
    assert payload["sampling"]["mode"] is None
    profile = payload["profile"][0]
    assert profile["role"] == "data"
    assert profile["rows"] == 54
    assert "rows_total" not in profile

    stats = _stats_by_column(payload)
    assert stats["销售额"]["count"] == 54
    assert stats["销售额"]["sum"] == pytest.approx(round(sum(r[3] for r in rows), 2), abs=0.01)
    assert stats["数量"]["count"] == 54
    assert stats["数量"]["sum"] == sum(r[4] for r in rows)


@pytest.mark.parametrize(("flag", "n"), [("--head", 3), ("--head", 5), ("--sample", 3), ("--sample", 5)])
def test_sampling_on_54_row_sales_csv_stays_data(tmp_path: Path, flag: str, n: int) -> None:
    rows = _sales_rows()
    csv_path = _write_csv(tmp_path / "sales.csv", ["日期", "品类", "区域", "销售额", "数量"], rows)

    rc, payload = _run_analyze([str(csv_path), flag, str(n)], cwd=tmp_path)

    assert rc == 0, payload
    assert payload["ok"] is True
    profile = payload["profile"][0]
    assert profile["role"] == "data"
    assert profile["rows"] == n
    assert payload["skipped"] == []
    stats = _stats_by_column(payload)
    assert stats["销售额"]["count"] == n
    assert stats["数量"]["count"] == n


@pytest.mark.parametrize("sheet_name", ["config", "配置", "参数"])
@pytest.mark.parametrize("extra_args", [[], ["--head", "3"]])
def test_config_named_sheet_remains_skipped(tmp_path: Path, sheet_name: str, extra_args: list[str]) -> None:
    xlsx = _write_xlsx(
        tmp_path / "cfg.xlsx",
        {sheet_name: (["key", "value", "amount"], [(f"k{i}", f"v{i}", i * 10.5) for i in range(54)])},
    )

    rc, payload = _run_analyze([str(xlsx), *extra_args], cwd=tmp_path)

    assert rc == 0, payload
    assert payload["profile"][0]["role"] == "config"
    assert payload["raw_stats"] == []
    assert payload["skipped"] == [{"sheet": sheet_name, "reason": "角色为 config，跳过分析"}]


@pytest.mark.parametrize("row_count", [2, 3])
@pytest.mark.parametrize("extra_args", [[], ["--head", "3"]])
def test_real_small_xlsx_without_keyword_remains_config(tmp_path: Path, row_count: int, extra_args: list[str]) -> None:
    xlsx = _write_xlsx(
        tmp_path / "tiny.xlsx",
        {"Sheet1": (["key", "amount"], [(f"k{i}", float(i + 1)) for i in range(row_count)])},
    )

    rc, payload = _run_analyze([str(xlsx), *extra_args], cwd=tmp_path)

    assert rc == 0, payload
    assert payload["profile"][0]["role"] == "config"
    assert payload["raw_stats"] == []
    assert any(item["sheet"] == "Sheet1" and "config" in item["reason"] for item in payload["skipped"])


def test_real_tiny_csv_under_larger_head_remains_config(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path / "tiny.csv", ["key", "amount"], [("tax", 0.13), ("fee", 5.0)])

    rc, payload = _run_analyze([str(csv_path), "--head", "3"], cwd=tmp_path)

    assert rc == 0, payload
    assert payload["profile"][0]["role"] == "config"
    assert payload["raw_stats"] == []


@pytest.mark.parametrize("extra_args", [[], ["--head", "5"]])
def test_real_small_wide_xlsx_remains_summary(tmp_path: Path, extra_args: list[str]) -> None:
    xlsx = _write_xlsx(
        tmp_path / "summary.xlsx",
        {"Sheet1": (["区域", "品类", "销售额", "数量"], [("华东", "家电", 100.5, 10), ("华北", "服饰", 200.5, 20), ("华南", "食品", 300.5, 30), ("西北", "家电", 400.5, 40)])},
    )

    rc, payload = _run_analyze([str(xlsx), *extra_args], cwd=tmp_path)

    assert rc == 0, payload
    assert payload["profile"][0]["role"] == "summary"
    assert any(item["sheet"] == "Sheet1" and "summary" in item["reason"] for item in payload["skipped"])


def test_summary_named_sheet_not_downgraded_to_config_under_head_3(tmp_path: Path) -> None:
    rows = _sales_rows()
    xlsx = _write_xlsx(tmp_path / "sum.xlsx", {"汇总": (["日期", "品类", "区域", "销售额", "数量"], rows)})

    rc, payload = _run_analyze([str(xlsx), "--head", "3"], cwd=tmp_path)

    assert rc == 0, payload
    assert payload["profile"][0]["role"] == "summary"
    assert payload["profile"][0]["rows_total"] == 54


def test_mixed_workbook_classifies_each_sheet_independently(tmp_path: Path) -> None:
    rows = _sales_rows()
    xlsx = _write_xlsx(
        tmp_path / "mixed.xlsx",
        {
            "sales": (["日期", "品类", "区域", "销售额", "数量"], rows),
            "配置": (["k", "v"], [("a", "1"), ("b", "2")]),
            "notes": (["k", "amount"], [("x", 10.0), ("y", 20.0)]),
        },
    )

    rc, payload = _run_analyze([str(xlsx), "--head", "3"], cwd=tmp_path)

    assert rc == 0, payload
    roles = {p["sheet"]: p["role"] for p in payload["profile"]}
    assert roles == {"sales": "data", "配置": "config", "notes": "config"}
    assert {s["sheet"] for s in payload["raw_stats"]} == {"sales"}


def test_skill_docs_warn_against_small_head_sampling() -> None:
    skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    analysis_md = (SKILL_DIR / "references" / "analysis_details.md").read_text(encoding="utf-8")

    assert "--head 100000" in skill_md
    assert "超大文件" in skill_md
    assert "--head 3" in analysis_md or "小" in analysis_md
    assert "200 MB" in analysis_md
