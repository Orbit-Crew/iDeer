"""Offline self-containment regression tests for the ``data-report`` skill.

Background (item 5 / spec §5 T1): reports are opened on offline/intranet
hosts, so the ECharts library must be vendored locally and inlined into the
single-file HTML report — CDN loading is forbidden as a silent fallback.
These tests run the real CLI via subprocess with a proxy-free environment
and assert:

* the vendored ECharts 5.5.0 asset matches its metadata (sha256/bytes,
  Apache-2.0 license, no ``</script``/NUL bytes — safe to inline);
* ``html_report.py --embed-echarts`` replaces the ``<!--__ECHARTS_INLINE__-->``
  placeholder with a license/source/sha annotated inline block, is idempotent,
  writes atomically, and fails loudly on missing placeholder / existing CDN /
  vendor sha mismatch / missing assets;
* ``html_report.py --validate-html --runtime off`` requires exactly one
  complete, sha-matching inline vendor block before the first ``echarts.init``
  and rejects CDN tags, leftover placeholders, tampered/forged blocks, while
  still catching model-authored JS errors after the verified vendor block is
  stripped (stripping must not become a bypass);
* the skill docs no longer carry CDN-selection instructions and the script
  stays pure-stdlib/offline.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
SKILL_DIR = REPO_ROOT / "resources" / "skills" / "data-report"
SCRIPT = SKILL_DIR / "scripts" / "html_report.py"
ASSETS_DIR = SKILL_DIR / "assets"
METADATA_PATH = ASSETS_DIR / "echarts-5.5.0.json"
LIBRARY_PATH = ASSETS_DIR / "echarts.min.js"
LICENSE_PATH = ASSETS_DIR / "echarts-5.5.0.LICENSE.txt"

PLACEHOLDER = "<!--__ECHARTS_INLINE__-->"
VENDOR_OPEN = '<script data-echarts-inline="5.5.0">'
VENDOR_BLOCK_RE = re.compile(
    r'<script[^>]*\bdata-echarts-inline\s*=\s*("[^"]*"|\'[^\']*\')[^>]*>([\s\S]*?)</script>',
    re.IGNORECASE,
)
EXTERNAL_SCRIPT_SRC_RE = re.compile(r'<script[^>]+src\s*=\s*["\']\s*(?:https?:)?//[^"\']*["\']', re.IGNORECASE)
FORBIDDEN_CDN_HOSTS = (
    "npmmirror",
    "bootcdn",
    "baomitu",
    "jsdelivr",
    "unpkg",
    "cdnjs.cloudflare",
    "echarts.apache.org",
)


def _offline_env() -> dict[str, str]:
    """Environment without proxy escape hatches, mimicking an intranet host."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("HTTP_", "HTTPS_", "ALL_PROXY", "http_", "https_", "all_proxy"))}


def _run_cli(args: list[str], *, script: Path = SCRIPT, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        env=_offline_env(),
        cwd=str(cwd),
        timeout=180,
    )


def _run_json(args: list[str], *, script: Path = SCRIPT, cwd: Path) -> tuple[int, dict]:
    proc = _run_cli(args, script=script, cwd=cwd)
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:  # pragma: no cover - failure aid
        raise AssertionError(f"CLI did not emit JSON for {args}: rc={proc.returncode}\nstdout={proc.stdout[:800]}\nstderr={proc.stderr[:800]}\n({exc})") from exc
    return proc.returncode, payload


def _metadata() -> dict:
    return json.loads(METADATA_PATH.read_text(encoding="utf-8"))


def _library_text() -> str:
    return LIBRARY_PATH.read_text(encoding="utf-8")


def _fixture_html(*, with_placeholder: bool = True, extra_body: str = "") -> str:
    placeholder_line = PLACEHOLDER if with_placeholder else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>月度销售报告</title>
{placeholder_line}
</head>
<body>
<h1>月度销售报告</h1>
<div id="chart1" style="width:100%; height:400px;"></div>
{extra_body}
<script>
var CHART_SPECS = [{{"type": "bar", "title": "月度销售额"}}];
var chart = echarts.init(document.getElementById('chart1'));
chart.setOption({{
  xAxis: {{ type: 'category', data: ['1月', '2月', '3月'] }},
  yAxis: {{ type: 'value', name: '销售额' }},
  series: [{{ name: '销售额', type: 'bar', data: [1523, 1089, 876] }}]
}});
</script>
</body>
</html>
"""


def _write_fixture(tmp_path: Path, html: str, name: str = "report.html") -> Path:
    target = tmp_path / name
    target.write_text(html, encoding="utf-8")
    return target


def _vendor_blocks(html: str) -> list[re.Match[str]]:
    return list(VENDOR_BLOCK_RE.finditer(html))


# ── Vendored asset integrity ────────────────────────────────────────────


def test_vendor_asset_matches_metadata_and_is_inline_safe() -> None:
    meta = _metadata()
    assert meta["version"] == "5.5.0"
    assert meta["license"] == "Apache-2.0"
    assert meta["source"] == "https://registry.npmjs.org/echarts/-/echarts-5.5.0.tgz"

    data = LIBRARY_PATH.read_bytes()
    assert hashlib.sha256(data).hexdigest() == meta["sha256"]
    assert len(data) == meta["bytes"]
    # Safe-to-inline guarantees: no NUL bytes and no `</script` sequences.
    assert b"\x00" not in data
    assert b"</script" not in data.lower()

    license_text = LICENSE_PATH.read_text(encoding="utf-8")
    assert "Apache License" in license_text
    assert "Version 2.0" in license_text


def test_html_report_script_is_pure_stdlib() -> None:
    """The validator/embedder must stay runnable offline with stdlib only."""
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    allowed = set(sys.stdlib_module_names) | {"browser_check"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import
                continue
            roots = {(node.module or "").split(".")[0]}
        else:
            continue
        unknown = roots - allowed
        assert not unknown, f"html_report.py imports non-stdlib module(s): {sorted(unknown)}"


# ── --embed-echarts ─────────────────────────────────────────────────────


def test_embed_echarts_inlines_verified_vendor_block(tmp_path: Path) -> None:
    meta = _metadata()
    target = _write_fixture(tmp_path, _fixture_html())

    rc, payload = _run_json(["--embed-echarts", str(target)], cwd=tmp_path)

    assert rc == 0, payload
    assert payload["ok"] is True
    content = target.read_text(encoding="utf-8")

    blocks = _vendor_blocks(content)
    assert len(blocks) == 1
    assert hashlib.sha256(blocks[0].group(2).encode("utf-8")).hexdigest() == meta["sha256"]
    assert PLACEHOLDER not in content
    # License / source / sha provenance comment is present.
    assert meta["source"] in content
    assert meta["sha256"] in content
    assert "Apache-2.0" in content
    # Fully self-contained: no external script src remains.
    assert not EXTERNAL_SCRIPT_SRC_RE.search(content)

    validate_rc, validate_payload = _run_json(["--validate-html", str(target), "--runtime", "off"], cwd=tmp_path)
    assert validate_rc == 0, validate_payload
    assert validate_payload["ok"] is True
    assert validate_payload["validation"]["checks"]["echarts"] == "pass"


def test_embed_echarts_is_idempotent(tmp_path: Path) -> None:
    target = _write_fixture(tmp_path, _fixture_html())

    rc1, payload1 = _run_json(["--embed-echarts", str(target)], cwd=tmp_path)
    assert rc1 == 0, payload1
    assert payload1["ok"] is True
    first_bytes = target.read_bytes()

    rc2, payload2 = _run_json(["--embed-echarts", str(target)], cwd=tmp_path)
    assert rc2 == 0, payload2
    assert payload2["ok"] is True
    assert payload2.get("already_embedded") is True
    assert target.read_bytes() == first_bytes
    assert len(_vendor_blocks(target.read_text(encoding="utf-8"))) == 1


def test_embed_echarts_missing_placeholder_fails(tmp_path: Path) -> None:
    target = _write_fixture(tmp_path, _fixture_html(with_placeholder=False))
    before = target.read_bytes()

    rc, payload = _run_json(["--embed-echarts", str(target)], cwd=tmp_path)

    assert rc != 0
    assert payload["ok"] is False
    assert payload.get("error_class") == "missing_placeholder"
    assert PLACEHOLDER in json.dumps(payload, ensure_ascii=False)
    assert target.read_bytes() == before  # atomic: no partial write


def test_embed_echarts_rejects_existing_cdn_and_leaves_file_untouched(tmp_path: Path) -> None:
    cdn_tag = '<script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>'
    html = _fixture_html(with_placeholder=False).replace("<title>月度销售报告</title>", f"<title>月度销售报告</title>\n{cdn_tag}")
    target = _write_fixture(tmp_path, html)
    before = target.read_bytes()

    rc, payload = _run_json(["--embed-echarts", str(target)], cwd=tmp_path)

    assert rc != 0
    assert payload["ok"] is False
    assert payload.get("error_class") == "external_echarts_cdn"
    assert "CDN" in json.dumps(payload, ensure_ascii=False)
    assert target.read_bytes() == before


def test_embed_echarts_missing_vendor_asset_fails_loudly(tmp_path: Path) -> None:
    lonely_scripts = tmp_path / "lonely" / "scripts"
    lonely_scripts.mkdir(parents=True)
    lonely_script = lonely_scripts / "html_report.py"
    shutil.copyfile(SCRIPT, lonely_script)
    target = _write_fixture(tmp_path, _fixture_html())

    rc, payload = _run_json(["--embed-echarts", str(target)], script=lonely_script, cwd=tmp_path)

    assert rc != 0
    assert payload["ok"] is False
    assert payload.get("error_class") == "vendor_asset_error"
    assert "assets" in json.dumps(payload, ensure_ascii=False)


def test_embed_echarts_tampered_vendor_asset_fails_sha_check(tmp_path: Path) -> None:
    fake_skill = tmp_path / "tampered-skill"
    (fake_skill / "scripts").mkdir(parents=True)
    shutil.copytree(ASSETS_DIR, fake_skill / "assets")
    shutil.copyfile(SCRIPT, fake_skill / "scripts" / "html_report.py")
    lib = fake_skill / "assets" / "echarts.min.js"
    data = bytearray(lib.read_bytes())
    data[5000] ^= 0xFF  # flip one byte so sha256 no longer matches metadata
    lib.write_bytes(bytes(data))
    target = _write_fixture(tmp_path, _fixture_html())

    rc, payload = _run_json(
        ["--embed-echarts", str(target)],
        script=fake_skill / "scripts" / "html_report.py",
        cwd=tmp_path,
    )

    assert rc != 0
    assert payload["ok"] is False
    assert payload.get("error_class") == "vendor_asset_error"
    assert "sha256" in json.dumps(payload, ensure_ascii=False)


# ── --validate-html vendor gate ─────────────────────────────────────────


def test_validate_rejects_cdn_only_report(tmp_path: Path) -> None:
    cdn_tag = '<script src="https://registry.npmmirror.com/echarts/5.5.0/files/dist/echarts.min.js"></script>'
    html = _fixture_html(with_placeholder=False).replace("<title>月度销售报告</title>", f"<title>月度销售报告</title>\n{cdn_tag}")
    target = _write_fixture(tmp_path, html)

    rc, payload = _run_json(["--validate-html", str(target), "--runtime", "off"], cwd=tmp_path)

    assert rc != 0
    assert payload["ok"] is False
    assert payload["validation"]["checks"]["echarts"] == "fail"
    assert "CDN" in json.dumps(payload, ensure_ascii=False)


def test_validate_rejects_leftover_placeholder(tmp_path: Path) -> None:
    target = _write_fixture(tmp_path, _fixture_html(with_placeholder=True))

    rc, payload = _run_json(["--validate-html", str(target), "--runtime", "off"], cwd=tmp_path)

    assert rc != 0
    assert payload["ok"] is False
    assert payload["validation"]["checks"]["echarts"] == "fail"
    assert PLACEHOLDER in json.dumps(payload, ensure_ascii=False)


def test_validate_rejects_tampered_vendor_block(tmp_path: Path) -> None:
    target = _write_fixture(tmp_path, _fixture_html())
    rc, _ = _run_json(["--embed-echarts", str(target)], cwd=tmp_path)
    assert rc == 0
    content = target.read_text(encoding="utf-8")
    tampered = content.replace(VENDOR_OPEN, VENDOR_OPEN + "\n/*tampered*/", 1)
    assert tampered != content
    target.write_text(tampered, encoding="utf-8")

    rc, payload = _run_json(["--validate-html", str(target), "--runtime", "off"], cwd=tmp_path)

    assert rc != 0
    assert payload["ok"] is False
    assert payload["validation"]["checks"]["echarts"] == "fail"
    assert "sha256" in json.dumps(payload, ensure_ascii=False)


def test_validate_rejects_vendor_block_after_init(tmp_path: Path) -> None:
    vendor_block = f"{VENDOR_OPEN}{_library_text()}</script>"
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>月度销售报告</title>
</head>
<body>
<h1>月度销售报告</h1>
<div id="chart1" style="width:100%; height:400px;"></div>
<script>
var chart = echarts.init(document.getElementById('chart1'));
chart.setOption({{ series: [{{ type: 'bar', data: [1, 2, 3] }}] }});
</script>
{vendor_block}
</body>
</html>
"""
    target = _write_fixture(tmp_path, html)

    rc, payload = _run_json(["--validate-html", str(target), "--runtime", "off"], cwd=tmp_path)

    assert rc != 0
    assert payload["ok"] is False
    assert payload["validation"]["checks"]["echarts"] == "fail"
    assert "echarts.init" in json.dumps(payload, ensure_ascii=False)


def test_validate_rejects_forged_echarts_min_js_string(tmp_path: Path) -> None:
    """A stray ``echarts.min.js`` mention must not count as an inline library."""
    html = _fixture_html(with_placeholder=False).replace(
        "<h1>月度销售报告</h1>",
        "<h1>月度销售报告</h1>\n<p>图表库：echarts.min.js（本地文件）</p>",
    )
    target = _write_fixture(tmp_path, html)

    rc, payload = _run_json(["--validate-html", str(target), "--runtime", "off"], cwd=tmp_path)

    assert rc != 0
    assert payload["ok"] is False
    assert payload["validation"]["checks"]["echarts"] == "fail"
    assert "--embed-echarts" in json.dumps(payload, ensure_ascii=False)


def test_validate_rejects_fake_vendor_block_payload(tmp_path: Path) -> None:
    html = _fixture_html(with_placeholder=False).replace(
        "<title>月度销售报告</title>",
        '<title>月度销售报告</title>\n<script data-echarts-inline="5.5.0">var notEcharts = 1;</script>',
    )
    target = _write_fixture(tmp_path, html)

    rc, payload = _run_json(["--validate-html", str(target), "--runtime", "off"], cwd=tmp_path)

    assert rc != 0
    assert payload["ok"] is False
    assert payload["validation"]["checks"]["echarts"] == "fail"
    assert "sha256" in json.dumps(payload, ensure_ascii=False)


def test_validate_rejects_duplicate_vendor_blocks(tmp_path: Path) -> None:
    target = _write_fixture(tmp_path, _fixture_html())
    rc, _ = _run_json(["--embed-echarts", str(target)], cwd=tmp_path)
    assert rc == 0
    content = target.read_text(encoding="utf-8")
    block = content[content.index(VENDOR_OPEN) : content.index("</script>", content.index(VENDOR_OPEN)) + len("</script>")]
    duplicated = content.replace(block, block + "\n" + block, 1)
    assert len(_vendor_blocks(duplicated)) == 2
    target.write_text(duplicated, encoding="utf-8")

    rc, payload = _run_json(["--validate-html", str(target), "--runtime", "off"], cwd=tmp_path)

    assert rc != 0
    assert payload["ok"] is False
    assert payload["validation"]["checks"]["echarts"] == "fail"
    assert "一个" in json.dumps(payload, ensure_ascii=False)


# ── Vendor stripping must not weaken product checks ─────────────────────


def _embedded_with_extra(tmp_path: Path, extra_body: str) -> Path:
    target = _write_fixture(tmp_path, _fixture_html(extra_body=extra_body))
    rc, payload = _run_json(["--embed-echarts", str(target)], cwd=tmp_path)
    assert rc == 0, payload
    return target


@pytest.mark.parametrize(
    ("extra_body", "failed_check", "needle"),
    [
        (
            # node's SyntaxError reports the token, not the source function name;
            # the bracket-balance fallback reports neither. The failing `js` check
            # with a passing `echarts` check is the proof that stripping is not a
            # bypass, so no source needle is asserted here.
            "<script>function oops( {{{</script>",
            "js",
            None,
        ),
        (
            "<div id=\"chart2\" style=\"width:100%; height:300px;\"></div>\n<script>\necharts.init(document.getElementById('chart2')).setOption({ series: [{ type: 'bar', data: [] }] });\n</script>",
            "echarts_empty_data",
            "data",
        ),
        (
            "<script>\nvar fmt = '¥{c:,.0f}';\nconsole.log(fmt);\n</script>",
            "fstring",
            "{c:,.0f}",
        ),
        (
            "<script>\nvar vals = [NaN, 1, 2];\nconsole.log(vals);\n</script>",
            "numeric_literal",
            "NaN",
        ),
    ],
)
def test_validate_still_catches_product_js_errors_after_vendor_strip(tmp_path: Path, extra_body: str, failed_check: str, needle: str | None) -> None:
    target = _embedded_with_extra(tmp_path, extra_body)

    rc, payload = _run_json(["--validate-html", str(target), "--runtime", "off"], cwd=tmp_path)

    assert rc != 0
    assert payload["ok"] is False
    checks = payload["validation"]["checks"]
    assert checks[failed_check] == "fail", checks
    # The verified vendor block itself is fine — the failure must come from
    # model-authored code, proving stripping is not a bypass.
    assert checks["echarts"] == "pass", checks
    if needle is not None:
        assert needle in json.dumps(payload, ensure_ascii=False)


def test_validate_passes_non_echarts_report_without_assets(tmp_path: Path) -> None:
    """Offline stdlib-only execution: no assets needed when echarts is unused."""
    lonely_scripts = tmp_path / "lonely" / "scripts"
    lonely_scripts.mkdir(parents=True)
    lonely_script = lonely_scripts / "html_report.py"
    shutil.copyfile(SCRIPT, lonely_script)
    html = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>纯文本报告</title>
</head>
<body>
<h1>纯文本报告</h1>
<p>本月总销售额 13650 元，环比增长 12%。</p>
</body>
</html>
"""
    target = _write_fixture(tmp_path, html, name="plain.html")

    rc, payload = _run_json(["--validate-html", str(target), "--runtime", "off"], script=lonely_script, cwd=tmp_path)

    assert rc == 0, payload
    assert payload["ok"] is True


# ── Skill docs: no CDN instructions, offline inline workflow ────────────


def test_skill_docs_drop_cdn_instructions_and_document_inline_workflow() -> None:
    docs = {name: (SKILL_DIR / name).read_text(encoding="utf-8") for name in ("SKILL.md", "references/chart-reference.md", "references/validate_details.md")}
    for name, text in docs.items():
        for host in FORBIDDEN_CDN_HOSTS:
            assert host not in text, f"{name} still mentions CDN host {host!r}"
        assert not re.search(r'<script[^>]+src\s*=\s*["\']https?://', text, re.IGNORECASE), f"{name} still contains an external <script src> instruction"

    skill_md = docs["SKILL.md"]
    frontmatter = skill_md.split("---")[1]
    assert "requires-internet: true" not in frontmatter
    # Tool cheat-sheet lists the new embed command and SKILL_DIR is explained.
    assert "--embed-echarts" in skill_md
    assert "SKILL.md 所在目录" in skill_md
    assert PLACEHOLDER in skill_md or "__ECHARTS_INLINE__" in skill_md

    chart_ref = docs["references/chart-reference.md"]
    assert "assets/echarts.min.js" in chart_ref
    assert "__ECHARTS_INLINE__" in chart_ref
    assert "--embed-echarts" in chart_ref

    validate_ref = docs["references/validate_details.md"]
    assert "--embed-echarts" in validate_ref
    assert "assets/echarts.min.js" in validate_ref


def test_skill_md_documents_bash_budget_and_script_batching() -> None:
    """Prevent bash-churn failures observed in D3 smoke attempts 3 & 4:
    SKILL.md must steer file reads/edits to structured file tools, batch
    analysis/HTML generation into scripts instead of repeated bash peeks,
    and avoid reading html_report.py source via sed/grep."""
    skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")

    # Structured file tools preferred over bash sed/grep/cat >>
    assert "优先用 `read_file` / `write_file` / `str_replace`" in skill_md
    assert "不要用 `bash` 反复 `sed` / `grep` / `cat >>`" in skill_md
    # Script batching into analysis_data.json + single HTML generator to outputs
    assert "analysis_data.json" in skill_md
    assert "合并进一个分析脚本写出 `analysis_data.json`" in skill_md
    assert "用一个生成脚本读取 `analysis_data.json` 直接生成 `/mnt/user-data/outputs/" in skill_md
    # Negative polarity: forbid reading html_report.py source via sed/grep
    assert "不要逐段 `sed`/`grep` 翻读 `html_report.py` 源码" in skill_md
    # Explicit present_files delivery after validation passes
    assert "校验通过后, 调用一次 `present_files` 交付 `/mnt/user-data/outputs/" in skill_md


# ── Runtime dependency pins ─────────────────────────────────────────────


def _active_requirements() -> list[str]:
    lines = []
    for raw in (SKILL_DIR / "requirements.txt").read_text(encoding="utf-8").splitlines():
        requirement = raw.split("#", 1)[0].strip()
        if requirement:
            lines.append(requirement)
    return lines


def test_requirements_pin_pandas_2_and_actual_imports() -> None:
    """pandas 3.x regresses xlsx_analyze.py (string columns become str dtype,
    is_object_dtype misses them, and growth_rate/spike/trend/cross_dimension
    analyses disappear), so the skill declares exact pins for what it imports."""
    active = _active_requirements()

    assert set(active) == {"pandas==2.3.3", "openpyxl==3.1.5", "numpy==2.2.6"}
    assert not any(re.match(r"^(defusedxml|lxml)\b", line) for line in active)
    assert not any(line.startswith("pandas") and line != "pandas==2.3.3" for line in active)
    assert not any(re.match(r"^pandas\s*(>=|~=|>|\^)", line) for line in active), "pandas must not allow 3.x"

    text = (SKILL_DIR / "requirements.txt").read_text(encoding="utf-8")
    assert "pandas 3" in text, "requirements.txt must explain why pandas 3.x is forbidden"
    assert "3.0" in text
    assert "# playwright" in text, "playwright stays optional/commented"
