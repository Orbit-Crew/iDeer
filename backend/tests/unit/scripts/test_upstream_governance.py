"""Registration gates read candidate evidence and fail closed."""

import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("upstream_gate", ROOT / "scripts/check_upstream_patches.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def run(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def make_repo(tmp_path):
    run(tmp_path, "init")
    run(tmp_path, "config", "user.email", "test@example.com")
    run(tmp_path, "config", "user.name", "Test")
    path = tmp_path / "backend/packages/harness/deerflow/runtime.py"
    path.parent.mkdir(parents=True)
    path.write_text("original\n")
    run(tmp_path, "add", ".")
    run(tmp_path, "commit", "-m", "baseline")
    return path, run(tmp_path, "rev-parse", "HEAD")


def ledger(root, entries, budget=44, basis=None):
    code_budget = min(budget, 43)
    document_budget = budget - code_budget
    if basis is None:
        basis = {"code_files": code_budget, "document_files": document_budget, "previous_code_files": code_budget, "previous_document_files": document_budget, "amendment": "Test fixture budget allocation."}
    registry = {
        "schema_version": 1,
        "upstream_baseline": run(root, "rev-parse", "HEAD"),
        "file_budget": budget,
        "budget_basis": basis,
        "patches": entries,
    }
    sources = []
    for item in entries:
        sources.append(
            f"### {item['id']}: test source\n\n"
            f"- **原因**: {item['reason']}\n"
            f"- **上游替代方案**: {item['alternative']}\n"
            f"- **修改**: {item['impact']}\n"
            f"- **Owner**: {item['owner']}\n"
            f"- **移除条件**: {item['removal']}\n"
            f"- **测试**: {', '.join(item['verification'])}\n"
        )
    (root / "UPSTREAM_PATCH_LEDGER.md").write_text("\n".join(sources) + "<!-- upstream-registry:start -->\n```json\n" + json.dumps(registry) + "\n```\n<!-- upstream-registry:end -->\n")


def entry(status="current"):
    return {
        "id": "PATCH-001",
        "paths": ["backend/packages/harness/deerflow/runtime.py"],
        "reason": "contract",
        "alternative": "no extension hook",
        "impact": "runtime",
        "owner": "runtime team",
        "removal": "upstream hook",
        "verification": ["tests/test_runtime_contract.py::test_contract"],
        "verification_status": status,
        "lifecycle_status": "open",
        "current_verification": {"command": "pytest tests/test_runtime_contract.py -q", "result": "1 passed"},
    }


def test_unregistered_and_missing_current_evidence_are_blocked(tmp_path):
    path, baseline = make_repo(tmp_path)
    path.write_text("changed\n")
    ledger(tmp_path, [])
    assert any("unregistered" in e for e in gate.check(tmp_path, baseline, None, baseline)["errors"])
    ledger(tmp_path, [entry("historical")])
    assert any("current verification" in e for e in gate.check(tmp_path, baseline, None, baseline)["errors"])
    ledger(tmp_path, [entry()])
    assert gate.check(tmp_path, baseline, None, baseline)["status"] == "pass"


def test_revision_check_uses_candidate_ledger_and_total_budget(tmp_path):
    path, baseline = make_repo(tmp_path)
    path.write_text("changed\n")
    ledger(tmp_path, [entry()], budget=0)
    run(tmp_path, "add", ".")
    run(tmp_path, "commit", "-m", "candidate")
    head = run(tmp_path, "rev-parse", "HEAD")
    ledger(tmp_path, [], budget=44)
    report = gate.check(tmp_path, baseline, head, baseline)
    assert report["total_files"] == 1
    assert any("budget exceeded" in e for e in report["errors"])
    assert not any("unregistered" in e for e in report["errors"])


def test_non_fast_forward_mirror_is_blocked(tmp_path):
    _, baseline = make_repo(tmp_path)
    run(tmp_path, "branch", "-M", "main")
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "clone", "--bare", str(tmp_path), str(origin)], check=True, capture_output=True)
    upstream = tmp_path / "upstream.git"
    subprocess.run(["git", "clone", "--bare", str(tmp_path), str(upstream)], check=True, capture_output=True)
    run(tmp_path, "remote", "add", "origin", str(origin))
    (tmp_path / "local.txt").write_text("local fork")
    run(tmp_path, "add", "local.txt")
    run(tmp_path, "commit", "-m", "fork")
    run(tmp_path, "push", "origin", "main")
    import os

    result = subprocess.run(["bash", str(ROOT / "scripts/sync_upstream_mirror.sh")], cwd=tmp_path, env={**os.environ, "UPSTREAM_MIRROR_URL": str(upstream), "UPSTREAM_MIRROR_APPLY": "1"}, capture_output=True, text=True)
    assert result.returncode != 0
    assert "cannot fast-forward" in result.stderr
    assert run(origin, "rev-parse", "main") == run(tmp_path, "rev-parse", "HEAD")
    assert run(upstream, "rev-parse", "main") == baseline


def test_upstream_baseline_must_match_the_ledger_pin(tmp_path):
    path, baseline = make_repo(tmp_path)
    path.write_text("changed\n")
    ledger(tmp_path, [entry()])
    run(tmp_path, "commit", "--allow-empty", "-m", "other pin")
    other = run(tmp_path, "rev-parse", "HEAD")

    report = gate.check(tmp_path, baseline, None, other)

    assert any("baseline pin mismatch" in error for error in report["errors"])


def test_deleted_harness_path_remains_registered_and_requires_candidate_evidence(tmp_path):
    path, baseline = make_repo(tmp_path)
    path.unlink()
    ledger(tmp_path, [entry()])

    report = gate.check(tmp_path, baseline, None, baseline)

    assert report["total_files"] == 1
    assert report["deleted_files"] == 1
    assert report["status"] == "pass"


def test_revision_deleted_harness_path_is_counted_and_registered(tmp_path):
    path, baseline = make_repo(tmp_path)
    path.unlink()
    ledger(tmp_path, [entry()])
    run(tmp_path, "add", "-A")
    run(tmp_path, "commit", "-m", "delete patched file")
    head = run(tmp_path, "rev-parse", "HEAD")

    report = gate.check(tmp_path, baseline, head, baseline)

    assert report["total_files"] == 1
    assert report["deleted_files"] == 1
    assert report["status"] == "pass"


def test_new_entry_needs_current_command_and_result(tmp_path):
    path, baseline = make_repo(tmp_path)
    path.write_text("changed\n")
    changed = entry("historical")
    changed["current_verification"] = {"command": "", "result": ""}
    ledger(tmp_path, [changed])

    errors = gate.check(tmp_path, baseline, None, baseline)["errors"]

    assert any("current verification command" in error for error in errors)
    assert any("current verification result" in error for error in errors)


def test_failed_current_verification_result_blocks_candidate(tmp_path):
    path, baseline = make_repo(tmp_path)
    path.write_text("changed\n")
    changed = entry()
    # Prose mentioning failure/error must not trigger the retired regex.
    changed["current_verification"]["result"] = "3 passed; 0 failed (fixed error path)"
    ledger(tmp_path, [changed])

    report = gate.check(tmp_path, baseline, None, baseline)

    assert report["status"] == "pass"
    assert not any("must report success" in error for error in report["errors"])

    # An empty result still fails closed.
    changed["current_verification"]["result"] = ""
    ledger(tmp_path, [changed])

    errors = gate.check(tmp_path, baseline, None, baseline)["errors"]

    assert any("current verification result" in error for error in errors)

    # A structured non-zero exit_code fails closed; zero passes.
    changed["current_verification"] = {
        "command": "pytest tests/test_runtime_contract.py -q",
        "result": "1 passed",
        "exit_code": 1,
    }
    ledger(tmp_path, [changed])

    report = gate.check(tmp_path, baseline, None, baseline)

    assert report["status"] == "fail"
    assert any("exit_code" in error for error in report["errors"])

    changed["current_verification"]["exit_code"] = 0
    ledger(tmp_path, [changed])

    assert gate.check(tmp_path, baseline, None, baseline)["status"] == "pass"


def test_placeholder_metadata_and_invalid_paths_are_rejected(tmp_path):
    path, baseline = make_repo(tmp_path)
    path.write_text("changed\n")
    broken = entry()
    broken["reason"] = "See PATCH-001 rationale in this ledger"
    broken["paths"] = ["backend/packages/harness/deerflow/../outside.py"]
    ledger(tmp_path, [broken])

    errors = gate.check(tmp_path, baseline, None, baseline)["errors"]

    assert any("placeholder" in error for error in errors)
    assert any("invalid harness path" in error for error in errors)


def test_document_budget_amendment_cannot_raise_code_file_budget(tmp_path):
    path, baseline = make_repo(tmp_path)
    path.write_text("changed\n")
    registry_entry = entry()
    registry_entry["paths"] = [str(path.relative_to(tmp_path)), str(path.relative_to(tmp_path)).replace("runtime.py", "runtime.md")]
    path.rename(path.with_suffix(".md"))
    ledger(tmp_path, [registry_entry], budget=2)
    content = (tmp_path / "UPSTREAM_PATCH_LEDGER.md").read_text()
    content = content.replace('"code_files": 2, "document_files": 0, "previous_code_files": 2, "previous_document_files": 0', '"code_files": 0, "document_files": 2, "previous_code_files": 0, "previous_document_files": 2')
    (tmp_path / "UPSTREAM_PATCH_LEDGER.md").write_text(content)

    report = gate.check(tmp_path, baseline, None, baseline)

    assert any("code patch budget exceeded" in error for error in report["errors"])


def commit_base_allocation(tmp_path, budget=1):
    ledger(tmp_path, [], budget=budget)
    run(tmp_path, "add", "-A")
    run(tmp_path, "commit", "-m", "base allocation")
    return run(tmp_path, "rev-parse", "HEAD")


def new_patch_entry():
    """Section-parsed fixture entry (PATCH-016+) for a patch absent from the base."""
    amended = entry()
    amended["id"] = "PATCH-016"
    return amended


def growth_candidate(tmp_path):
    """Base allocation capping code at 1, plus one changed code file to register."""
    path, _ = make_repo(tmp_path)
    base = commit_base_allocation(tmp_path)
    path.write_text("changed\n")
    return base


def growth_basis(**overrides):
    basis = {"code_files": 2, "document_files": 0, "previous_code_files": 1, "previous_document_files": 0, "amendment": "Amendment: the newly registered code patch needs one more file."}
    basis.update(overrides)
    return basis


def test_code_budget_growth_with_amendment_passes(tmp_path):
    base = growth_candidate(tmp_path)
    ledger(tmp_path, [new_patch_entry()], budget=2, basis=growth_basis())

    report = gate.check(tmp_path, base, None, base)

    assert report["status"] == "pass"


def test_code_budget_growth_requires_amendment(tmp_path):
    base = growth_candidate(tmp_path)
    ledger(tmp_path, [new_patch_entry()], budget=2, basis=growth_basis(amendment=""))

    report = gate.check(tmp_path, base, None, base)

    assert report["status"] == "fail"
    assert any("code-file budget growth requires an explicit amendment" in error for error in report["errors"])


def test_amendment_exempts_previous_code_files_from_base_allocation(tmp_path):
    base = growth_candidate(tmp_path)
    ledger(tmp_path, [new_patch_entry()], budget=2, basis=growth_basis(previous_code_files=2))

    report = gate.check(tmp_path, base, None, base)

    assert report["status"] == "pass"

    ledger(tmp_path, [new_patch_entry()], budget=2, basis=growth_basis(previous_code_files=2, amendment=""))

    errors = gate.check(tmp_path, base, None, base)["errors"]

    assert any("previous_code_files must match the base ledger allocation" in error for error in errors)


def test_amendment_exempts_previous_document_files_from_base_allocation(tmp_path):
    """Re-anchoring onto an advanced develop base (PR #86 retro): the
    document-line mismatch carries the same amendment escape as the code
    line, so a cross-sweep branch re-anchors instead of hard-failing."""
    base = growth_candidate(tmp_path)
    ledger(tmp_path, [new_patch_entry()], budget=2, basis=growth_basis(previous_document_files=1))

    report = gate.check(tmp_path, base, None, base)

    assert report["status"] == "pass"

    ledger(tmp_path, [new_patch_entry()], budget=2, basis=growth_basis(previous_document_files=1, amendment=""))

    errors = gate.check(tmp_path, base, None, base)["errors"]

    assert any("previous_document_files must match the base ledger allocation" in error for error in errors)


def test_readability_patch_references_retained_root_test_file():
    ledger_text = (ROOT / "UPSTREAM_PATCH_LEDGER.md").read_text()

    assert "backend/tests/unit/utils/test_readability.py::test_extract_article_falls_back_when_readability_js_fails" in ledger_text
    assert "backend/tests/unit/tools/test_readability.py" not in ledger_text


def test_patch_036_registered_in_structured_registry():
    # Issue #261 (P0-13): PATCH-036 (code-evidence read-only access +
    # mixed-language scanning) has a detailed ledger section, but was
    # missing from the structured registry, so audit tooling could not see
    # it. Both of its files are shared with PATCH-008 / PATCH-017 /
    # PATCH-047, so registration must not change the file budget.
    import json
    import re

    ledger_text = (ROOT / "UPSTREAM_PATCH_LEDGER.md").read_text()
    match = re.search(
        r"<!-- upstream-registry:start -->\s*```json\s*(.*?)\s*```\s*<!-- upstream-registry:end -->",
        ledger_text,
        re.DOTALL,
    )
    assert match, "structured registry missing from ledger"
    entries = {entry["id"]: entry for entry in json.loads(match.group(1))["patches"]}
    assert "PATCH-036" in entries, "PATCH-036 must be registered in the structured registry"
    assert entries["PATCH-036"]["paths"] == [
        "backend/packages/harness/deerflow/uploads/code_analysis.py",
        "backend/packages/harness/deerflow/sandbox/tools.py",
    ]
    assert entries["PATCH-036"]["lifecycle_status"] == "open"
    assert entries["PATCH-036"]["verification_status"] in {"current", "historical", "unexecuted", "pending"}


def test_harness_pyproject_offline_deps_live_in_host_manifest():
    # Item 72 (Wave 0-E): PATCH-037 retired — the harness manifest stays
    # zero-diff against upstream v2.1.0, and the offline document-conversion
    # deps the app layer imports directly (docx_rich parser, file_conversion
    # auto mode) are declared by the host backend manifest instead, so
    # offline images still ship them while the harness degrades quietly.
    # The harness `pymupdf` extra is upstream and must stay untouched.
    import tomllib

    harness = tomllib.loads((ROOT / "backend/packages/harness/pyproject.toml").read_text())
    host = tomllib.loads((ROOT / "backend/pyproject.toml").read_text())

    harness_core = " ".join(harness["project"]["dependencies"])
    assert "python-docx" not in harness_core
    assert "pymupdf4llm" not in harness_core

    host_main = " ".join(host["project"]["dependencies"])
    assert "python-docx>=1.1.2" in host_main
    assert "pymupdf4llm>=0.0.17,<2" in host_main

    # PATCH-037 never occupied the structured registry or the file budget;
    # retirement keeps the section as the historical record with a dated note.
    ledger_text = (ROOT / "UPSTREAM_PATCH_LEDGER.md").read_text()
    sections = ledger_text.split("### PATCH-037:", 1)
    assert len(sections) == 2, "PATCH-037 section must remain as the retirement record"
    body = sections[1].split("\n### ", 1)[0]
    assert "**Retired 2026-12-22" in body


def test_harness_pyproject_is_byte_identical_to_upstream_baseline():
    # PR #235 review MED-1: the zero-diff invariant the PATCH-037 retirement
    # rests on was previously unguarded — the tomllib checks in the test above
    # only block python-docx/pymupdf4llm re-entry, and check_upstream_patches.py
    # is scoped to backend/packages/harness/deerflow/, which excludes this file
    # (the very blind spot PATCH-037 was born from). Any drift in the harness
    # manifest (a third dependency, comment edits, version bumps) must now fail
    # closed here instead of waiting for the next Wave 0 sweep.
    # Expected blob: git rev-parse
    # 58fc5bd5b8e6ea46538e9481ba06ca2a46e14e2a:backend/packages/harness/pyproject.toml
    # (upstream v2.2.0 baseline, an ancestor of develop). hash-object works at
    # any checkout depth, so the gate holds in shallow CI clones too.
    expected_blob = "4ad9b780622af9c3ea4618f069a00bda2da15bde"
    actual_blob = run(ROOT, "hash-object", "backend/packages/harness/pyproject.toml")
    assert actual_blob == expected_blob, (
        "backend/packages/harness/pyproject.toml drifted from the upstream "
        f"v2.2.0 baseline blob {expected_blob} (found {actual_blob}); the "
        "PATCH-037 retirement promised zero diff — restore the upstream "
        "content, or record an intentional divergence in the ledger first"
    )

    # The upstream `pymupdf` extra is baseline content the retirement note
    # claims is untouched; assert it rather than only claiming it.
    import tomllib

    harness = tomllib.loads((ROOT / "backend/packages/harness/pyproject.toml").read_text())
    assert harness["project"]["optional-dependencies"]["pymupdf"] == ["pymupdf4llm>=0.0.17"]


def _make_extension_api_repo(tmp_path):
    run(tmp_path, "init")
    run(tmp_path, "config", "user.email", "test@example.com")
    run(tmp_path, "config", "user.name", "Test")
    ext_path = tmp_path / "backend/packages/extension-api/deerflow_extension_api/contracts.py"
    ext_path.parent.mkdir(parents=True)
    ext_path.write_text("original contract\n")
    run(tmp_path, "add", ".")
    run(tmp_path, "commit", "-m", "baseline")
    return ext_path, run(tmp_path, "rev-parse", "HEAD")


def _extension_api_entry(paths=None, status="current"):
    item = entry(status)
    item["id"] = "PATCH-058"
    item["paths"] = paths or ["backend/packages/extension-api/deerflow_extension_api/contracts.py"]
    return item


def test_extension_api_unregistered_change_is_blocked(tmp_path):
    ext_path, baseline = _make_extension_api_repo(tmp_path)
    ext_path.write_text("changed contract\n")
    ledger(tmp_path, [], budget=1)

    report = gate.check(tmp_path, baseline, None, baseline)

    assert report["status"] == "fail"
    assert report["total_files"] == 1
    assert "unregistered patch: backend/packages/extension-api/deerflow_extension_api/contracts.py" in report["errors"]


def test_extension_api_registered_change_with_evidence_passes(tmp_path):
    ext_path, baseline = _make_extension_api_repo(tmp_path)
    ext_path.write_text("changed contract\n")
    ledger(tmp_path, [_extension_api_entry()], budget=1)

    report = gate.check(tmp_path, baseline, None, baseline)

    assert report["status"] == "pass"
    assert report["total_files"] == 1
    assert report["code_files"] == 1
    assert report["errors"] == []


def test_non_governed_package_path_is_rejected_in_registry(tmp_path):
    _, baseline = _make_extension_api_repo(tmp_path)
    bad_paths = [
        "backend/packages/agentplatform-extension/mod.py",
        "backend/packages/extension-api/../agentplatform-extension/mod.py",
    ]
    ledger(tmp_path, [_extension_api_entry(paths=bad_paths)], budget=1)

    report = gate.check(tmp_path, baseline, None, baseline)

    assert report["status"] == "fail"
    for bad_path in bad_paths:
        assert any(f"invalid harness path {bad_path}" in error for error in report["errors"])


def _make_harness_pyproject_repo(tmp_path):
    run(tmp_path, "init")
    run(tmp_path, "config", "user.email", "test@example.com")
    run(tmp_path, "config", "user.name", "Test")
    pyproject = tmp_path / "backend/packages/harness/pyproject.toml"
    pyproject.parent.mkdir(parents=True)
    pyproject.write_text('[project]\nname = "harness"\n')
    run(tmp_path, "add", ".")
    run(tmp_path, "commit", "-m", "baseline")
    return pyproject, run(tmp_path, "rev-parse", "HEAD")


def _harness_pyproject_entry(paths=None, status="current"):
    item = entry(status)
    item["id"] = "PATCH-059"
    item["paths"] = paths or ["backend/packages/harness/pyproject.toml"]
    return item


def test_harness_pyproject_unregistered_change_is_blocked(tmp_path):
    pyproject, baseline = _make_harness_pyproject_repo(tmp_path)
    pyproject.write_text('[project]\nname = "harness"\n# changed\n')
    ledger(tmp_path, [], budget=1)

    report = gate.check(tmp_path, baseline, None, baseline)

    assert report["status"] == "fail"
    assert report["total_files"] == 1
    assert "unregistered patch: backend/packages/harness/pyproject.toml" in report["errors"]

    ledger(tmp_path, [_harness_pyproject_entry()], budget=1)

    report = gate.check(tmp_path, baseline, None, baseline)

    assert report["status"] == "pass"
    assert report["total_files"] == 1
    assert report["code_files"] == 1
    assert report["errors"] == []

    # The exact-path match must not be bypassed by a suffixed sibling.
    ledger(
        tmp_path,
        [_harness_pyproject_entry(paths=["backend/packages/harness/pyproject.toml.bak"])],
        budget=1,
    )

    report = gate.check(tmp_path, baseline, None, baseline)

    assert report["status"] == "fail"
    assert any("invalid harness path backend/packages/harness/pyproject.toml.bak" in error for error in report["errors"])


def test_agents_and_claude_md_excluded_from_patch_budget(tmp_path):
    run(tmp_path, "init")
    run(tmp_path, "config", "user.email", "test@example.com")
    run(tmp_path, "config", "user.name", "Test")
    agents = tmp_path / "backend/packages/harness/deerflow/AGENTS.md"
    claude = tmp_path / "backend/packages/harness/deerflow/CLAUDE.md"
    agents.parent.mkdir(parents=True)
    agents.write_text("# Agents\n")
    claude.write_text("# Claude\n")
    run(tmp_path, "add", ".")
    run(tmp_path, "commit", "-m", "baseline")
    baseline = run(tmp_path, "rev-parse", "HEAD")

    agents.write_text("# Agents changed\n")
    claude.write_text("# Claude changed\n")
    ledger(tmp_path, [], budget=0)

    report = gate.check(tmp_path, baseline, None, baseline)

    assert report["total_files"] == 0
    assert report["code_files"] == 0
    assert report["document_files"] == 0
    assert report["status"] == "pass"
    assert report["errors"] == []
