"""Contract tests for GitHub Actions workflow alignment (F6 deploy/CI convergence)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"


def _load_workflow(filename: str) -> dict:
    return yaml.safe_load((WORKFLOWS_DIR / filename).read_text(encoding="utf-8")) or {}


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys.

    ``yaml.safe_load`` silently overwrites duplicate keys (last wins), so a
    duplicated key in a workflow parses cleanly here while GitHub Actions
    rejects the file with a 0s failure and no jobs. The strict loader makes
    such duplicates observable in CI.
    """


def _construct_mapping_no_duplicates(loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
    seen: dict[object, int] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r} (first at line {seen[key] + 1}, duplicate at line {key_node.start_mark.line + 1})",
                key_node.start_mark,
            )
        seen[key] = key_node.start_mark.line
        loader.construct_object(value_node, deep=deep)
    return {loader.construct_object(key, deep=deep): loader.construct_object(value, deep=deep) for key, value in node.value}


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping_no_duplicates)


def _load_workflow_strict(filename: str) -> dict:
    return yaml.load((WORKFLOWS_DIR / filename).read_text(encoding="utf-8"), Loader=_StrictLoader) or {}


def test_workflows_have_no_duplicate_yaml_keys() -> None:
    """Every workflow must parse under a duplicate-key-rejecting loader.

    ``yaml.safe_load`` masks duplicate mapping keys, which GitHub Actions
    rejects before any job starts (0s failure, ``jobs: []``). This guard
    covers all ``.github/workflows/*.y*ml`` files.
    """
    failures: list[str] = []
    for path in sorted(WORKFLOWS_DIR.glob("*.y*ml")):
        try:
            _load_workflow_strict(path.name)
        except Exception as exc:  # noqa: BLE001 - report every bad file, not just the first
            failures.append(f"{path.name}: {exc}")
    assert not failures, "duplicate YAML keys in workflow files:\n" + "\n".join(failures)


def _triggers(workflow: dict) -> dict:
    # PyYAML 1.1 parses bare ``on:`` as boolean ``True``.
    return workflow.get("on") or workflow.get(True) or {}


def _all_run_commands(workflow: dict) -> str:
    parts: list[str] = []
    for job in (workflow.get("jobs") or {}).values():
        if not isinstance(job, dict):
            continue
        for step in job.get("steps") or []:
            if isinstance(step, dict) and isinstance(step.get("run"), str):
                parts.append(step["run"])
    return "\n".join(parts)


def test_container_workflow_bakes_postgres_extra_and_publishes_provisioner() -> None:
    """STD-H2: container.yaml must match chart.yaml / nightly.yaml release images."""
    workflow = _load_workflow("container.yaml")
    jobs = workflow.get("jobs") or {}

    backend_steps = jobs["backend-container"]["steps"]
    build_step = next(step for step in backend_steps if str(step.get("uses", "")).startswith("docker/build-push-action@"))
    build_args = str((build_step.get("with") or {}).get("build-args", ""))
    assert "UV_EXTRAS=postgres" in build_args

    assert "provisioner-container" in jobs, "container.yaml must publish the provisioner image referenced by the Helm chart"
    prov_steps = jobs["provisioner-container"]["steps"]
    prov_build = next(step for step in prov_steps if str(step.get("uses", "")).startswith("docker/build-push-action@"))
    assert prov_build["with"]["context"] == "docker/provisioner"
    assert prov_build["with"]["file"] == "docker/provisioner/Dockerfile"


@pytest.mark.parametrize(
    "workflow_name",
    [
        "backend-blocking-io-tests.yml",
        "replay-e2e.yml",
        "skill-review-ci.yml",
    ],
)
def test_security_and_contract_workflows_run_on_team_branch_pushes(workflow_name: str) -> None:
    """STD-H3: push triggers must cover develop and product/offline-*."""
    workflow = _load_workflow(workflow_name)
    branches = _triggers(workflow)["push"]["branches"]
    assert "develop" in branches
    assert "product/offline-*" in branches


def test_windows_live_policy_watches_existing_paths() -> None:
    """STD-M2: path filter must point to backend/tests/unit/models/test_client_live.py."""
    workflow = _load_workflow("backend-windows-live-policy.yml")
    paths = _triggers(workflow)["pull_request"]["paths"]
    assert "backend/tests/unit/models/test_client_live.py" in paths
    assert "backend/tests/test_client_live.py" not in paths
    for entry in paths:
        if any(char in entry for char in "*?["):
            continue
        assert (REPO_ROOT / entry).exists(), f"workflow path filter points to missing path: {entry}"


def test_pr_and_push_ci_gates_are_symmetric() -> None:
    """STD-M3: PR runs label-declarations + depcruise; push runs sync_agent_guidance --check."""
    pr_workflow = _load_workflow("test-lane-shadow.yml")
    push_workflow = _load_workflow("lint-check.yml")

    pr_runs = _all_run_commands(pr_workflow)
    push_runs = _all_run_commands(push_workflow)

    assert "scripts/check_label_declarations.py" in pr_runs
    assert "depcruise src/ --config .dependency-cruiser.cjs" in pr_runs
    assert "scripts/sync_agent_guidance.py --check" in push_runs


def test_replay_e2e_uses_node_22() -> None:
    """STD-L2: align replay-e2e.yml Node version with the rest of CI (22)."""
    workflow = _load_workflow("replay-e2e.yml")
    versions = [
        str((step.get("with") or {}).get("node-version"))
        for job in (workflow.get("jobs") or {}).values()
        if isinstance(job, dict)
        for step in (job.get("steps") or [])
        if isinstance(step, dict) and str(step.get("uses", "")).startswith("actions/setup-node@")
    ]
    assert versions, "expected at least one actions/setup-node step in replay-e2e.yml"
    assert all(version == "22" for version in versions), f"expected Node 22 everywhere, got {versions}"


def test_verify_versions_comments_reference_existing_files() -> None:
    """STD-L2: verify-versions.yml comments must point to the actual test path and script."""
    text = (WORKFLOWS_DIR / "verify-versions.yml").read_text(encoding="utf-8")
    assert "backend/tests/unit/scripts/test_ci_uv_version_pin.py" in text
    assert "backend/tests/test_ci_uv_version_pin.py" not in text
    assert "scripts/check_product_release.sh" in text
    assert "Logic lives in scripts/check_product_release.sh" in text


def test_srs_offline_smoke_installs_dotnet_10_and_preflights_officecli() -> None:
    """The vendored officecli is a .NET 10 single-file bundle. The smoke
    must run against a pinned .NET 10 toolchain and a completed bundle
    extraction: the first ``batch`` on a runner failed loading
    System.Private.Xml (job 162228307673) because extraction raced the
    resident daemon. A pre-flight exercising create+batch+close with the
    same DOTNET_BUNDLE_EXTRACT_BASE_DIR completes extraction before the
    smoke's foreground/daemon split."""
    workflow = _load_workflow("srs-writing-offline.yml")
    steps = (workflow.get("jobs") or {})["offline-smoke"]["steps"]
    uses = [str(step.get("uses", "")) for step in steps if isinstance(step, dict)]

    dotnet_idx = next(i for i, use in enumerate(uses) if use.startswith("actions/setup-dotnet@"))
    dotnet_version = str((steps[dotnet_idx].get("with") or {}).get("dotnet-version", ""))
    assert dotnet_version.startswith("10."), f"srs offline-smoke must pin .NET 10, got {dotnet_version!r}"

    smoke_idx = next(i for i, step in enumerate(steps) if isinstance(step, dict) and "smoke_srs_flow.py" in str(step.get("run", "")))
    assert dotnet_idx < smoke_idx, "setup-dotnet must run before the smoke step"

    preflights = [step for step in steps[dotnet_idx + 1 : smoke_idx] if isinstance(step, dict) and "officecli" in str(step.get("run", "")) and "batch" in str(step.get("run", ""))]
    assert preflights, "an officecli pre-flight (create + batch + close) must run before the smoke"
    assert "DOTNET_BUNDLE_EXTRACT_BASE_DIR" in (preflights[0].get("env") or {}), "the pre-flight must share the smoke's DOTNET_BUNDLE_EXTRACT_BASE_DIR so its extraction is reused"

    # The resident daemon and the foreground client extract the bundle into
    # the same cache concurrently; on runners that race surfaced as random
    # framework assemblies missing (System.Private.Xml, then
    # System.Collections.NonGeneric). Every invocation must run as an
    # independent process instead.
    for step, label in ((preflights[0], "pre-flight"), (steps[smoke_idx], "smoke")):
        assert str((step.get("env") or {}).get("OFFICECLI_NO_AUTO_RESIDENT")) == "1", f"the {label} step must set OFFICECLI_NO_AUTO_RESIDENT=1 so no resident daemon races extraction"

    # The vendored bundle is mmap'd from the executable (no on-disk
    # extraction happens: DOTNET_BUNDLE_EXTRACT_BASE_DIR yields zero files
    # locally), and on runners a single process intermittently fails to
    # load a framework assembly from the bundle (System.Private.Xml, then
    # System.Collections.NonGeneric, then System.Linq.Expressions). The
    # same commands must therefore be retried unchanged until a full
    # sequence succeeds; a persistent failure still fails the step.
    assert "for attempt in" in str(preflights[0].get("run", "")), "the pre-flight must retry the full officecli sequence so one transient bundle-reader failure does not fail the job"
    assert "for attempt in" in str(steps[smoke_idx].get("run", "")), "the smoke must retry the identical generation + validation commands on a transient officecli failure"


def test_srs_offline_smoke_is_blocking_and_runs_on_develop() -> None:
    """Issue #261 (P0-13): the offline SRS smoke must fail CI, not annotate it.

    ``develop`` pushes are already a trigger; the gap was
    ``continue-on-error: true``, which masked every failure. The officecli
    bundle-reader flake (issue #174) is mitigated by the in-step retries,
    not by masking the job — this test pins both halves without claiming
    the underlying flake is fixed.
    """
    workflow = _load_workflow("srs-writing-offline.yml")
    assert "develop" in _triggers(workflow)["push"]["branches"]
    for name, job in (workflow.get("jobs") or {}).items():
        assert not job.get("continue-on-error"), f"{name} must not mask failures with continue-on-error"
        for step in job.get("steps") or []:
            assert not (isinstance(step, dict) and step.get("continue-on-error")), f"{name} step {step.get('name')!r} must not mask failures"


@pytest.mark.parametrize(
    "workflow_name",
    [
        "chart.yaml",
        "container.yaml",
        "lark-cli-images.yaml",
        "lint-check.yml",
        "sandbox-network-proxy-image.yaml",
        "triage.yml",
    ],
)
def test_wave_c_workflows_declare_concurrency_group(workflow_name: str) -> None:
    """Wave C: publish/lint/triage workflows must serialize per ref with a
    non-empty concurrency group so overlapping runs do not race publishes."""
    workflow = _load_workflow(workflow_name)
    concurrency = workflow.get("concurrency")
    assert isinstance(concurrency, dict), f"{workflow_name} must declare a concurrency mapping"
    group = concurrency.get("group")
    assert isinstance(group, str) and group.strip(), f"{workflow_name} concurrency.group must be a non-empty string"


@pytest.mark.parametrize(
    "workflow_name",
    [
        "backend-unit-tests.yml",
        "frontend-unit-tests.yml",
        "e2e-tests.yml",
        "lint-check.yml",
    ],
)
def test_wave_c_workflows_declare_push_paths(workflow_name: str) -> None:
    """Wave C: push triggers must declare a non-empty ``paths:`` filter so
    unrelated pushes do not trigger these workflows."""
    workflow = _load_workflow(workflow_name)
    push = _triggers(workflow).get("push")
    assert isinstance(push, dict), f"{workflow_name} on.push must be a mapping"
    paths = push.get("paths")
    assert isinstance(paths, list) and paths, f"{workflow_name} on.push must declare a non-empty paths filter"
    assert all(isinstance(entry, str) and entry.strip() for entry in paths), f"{workflow_name} on.push.paths entries must be non-empty strings"


@pytest.mark.parametrize(
    "workflow_name",
    [
        "container.yaml",
        "lark-cli-images.yaml",
    ],
)
def test_tag_only_publish_workflows_have_tags_only_push_trigger(workflow_name: str) -> None:
    """Tag-only publish workflows must not declare ``paths:``/``branches:``.

    GitHub Actions does not evaluate path filters for tag pushes, so a
    ``paths:`` block on a tags-only ``on.push`` is dead and misleading: if a
    mirror runner evaluated it (or ``branches:`` were added later), a release
    tag cut on a commit touching only unlisted paths would silently skip
    publishing. Their ``on.push`` must be ``tags``-only.
    """
    workflow = _load_workflow(workflow_name)
    push = _triggers(workflow).get("push")
    assert isinstance(push, dict), f"{workflow_name} on.push must be a mapping"
    assert "paths" not in push, f"{workflow_name} on.push must not declare paths: on a tag-only trigger"
    assert "branches" not in push, f"{workflow_name} on.push must not declare branches: on a tag-only trigger"
    tags = push.get("tags")
    assert isinstance(tags, list) and tags, f"{workflow_name} on.push must declare a non-empty tags filter"
    assert all(isinstance(entry, str) and entry.strip() for entry in tags), f"{workflow_name} on.push.tags entries must be non-empty strings"


@pytest.mark.parametrize(
    ("workflow_name", "expected_cancel_in_progress"),
    [
        ("chart.yaml", "${{ github.event_name == 'pull_request' }}"),
        ("sandbox-network-proxy-image.yaml", "${{ github.event_name == 'pull_request' }}"),
        ("container.yaml", False),
        ("lark-cli-images.yaml", False),
    ],
)
def test_publish_workflows_do_not_cancel_in_flight_publishes(workflow_name: str, expected_cancel_in_progress: object) -> None:
    """Publish workflows must never cancel a release/tag/main publish.

    ``cancel-in-progress`` may only be truthy for ``pull_request`` runs
    (chart/sandbox-proxy) or disabled outright (container/lark-cli, which
    publish on tags/dispatch only); an unconditional ``true`` would abort a
    publish mid-flight and corrupt tags/manifests.
    """
    workflow = _load_workflow(workflow_name)
    concurrency = workflow.get("concurrency")
    assert isinstance(concurrency, dict), f"{workflow_name} must declare a concurrency mapping"
    assert "cancel-in-progress" in concurrency, f"{workflow_name} must declare concurrency.cancel-in-progress"
    assert concurrency["cancel-in-progress"] is not True, f"{workflow_name} must not cancel publishes unconditionally"
    assert concurrency["cancel-in-progress"] == expected_cancel_in_progress, f"{workflow_name} cancel-in-progress must be {expected_cancel_in_progress!r}, got {concurrency['cancel-in-progress']!r}"


def test_triage_concurrency_group_is_scoped_by_event_name() -> None:
    """triage.yml must scope its workflow-level concurrency by event name.

    ``pull_request`` and ``pull_request_review`` for the same PR must
    never share a queue: with at most one pending run per group, a third
    event would cancel the pending review triage and drop its labels.
    """
    workflow = _load_workflow("triage.yml")
    concurrency = workflow.get("concurrency")
    assert isinstance(concurrency, dict), "triage.yml must declare a concurrency mapping"
    group = concurrency.get("group")
    assert isinstance(group, str) and "github.event_name" in group, "triage.yml concurrency.group must be scoped by github.event_name"
    assert concurrency.get("cancel-in-progress") == "${{ github.event_name == 'pull_request' }}", "triage.yml must only cancel in-progress runs for pull_request"


@pytest.mark.parametrize(
    ("workflow_name", "required_paths"),
    [
        (
            "backend-unit-tests.yml",
            [
                "resources/**",
                "bundled-resources.json",
                "docker/**",
                "deploy/**",
                "docs/governance/**",
                "docs/deployment/禁公网内网离线部署作业指导书.md",
                "workflows/**",
                "contracts/**",
                "UPSTREAM_PATCH_LEDGER.md",
                "config.example.yaml",
                "Makefile",
                ".github/workflows/**",
            ],
        ),
        ("lint-check.yml", ["**/*.md"]),
        ("frontend-unit-tests.yml", ["contracts/**"]),
    ],
)
def test_push_paths_cover_live_test_and_gate_inputs(workflow_name: str, required_paths: list[str]) -> None:
    """Push ``paths:`` filters must cover every live input of the tests/gates
    the workflow runs, or pushes to develop/product/offline-* touching those
    inputs silently skip the workflow until the nightly run."""
    workflow = _load_workflow(workflow_name)
    paths = (_triggers(workflow).get("push") or {}).get("paths") or []
    for required in required_paths:
        assert required in paths, f"{workflow_name} on.push.paths must include {required!r}"


def test_wave_c_srs_blocking_develop_trigger_preserved() -> None:
    """Wave C lock: PR #274's blocking develop trigger for the SRS smoke
    must stay in place (push on ``develop``, no failure masking)."""
    workflow = _load_workflow("srs-writing-offline.yml")
    push = _triggers(workflow).get("push")
    assert isinstance(push, dict) and "develop" in (push.get("branches") or []), "srs-writing-offline.yml must keep a blocking push trigger on develop"
    for name, job in (workflow.get("jobs") or {}).items():
        assert not job.get("continue-on-error"), f"{name} must not mask failures with continue-on-error"
        for step in job.get("steps") or []:
            assert not (isinstance(step, dict) and step.get("continue-on-error")), f"{name} step {step.get('name')!r} must not mask failures"


def test_frontend_declares_dependency_cruiser_for_ci_boundary_check() -> None:
    """CI invokes ``npx depcruise``; without dependency-cruiser declared, npx resolves a placeholder stub."""
    package_json = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    dev_deps = package_json.get("devDependencies") or {}
    assert "dependency-cruiser" in dev_deps, "frontend/package.json devDependencies must declare dependency-cruiser"


def test_pr_workflow_runs_changed_blocking_io_and_intranet_contract_tests() -> None:
    """W0-2b-2: PRs report changed blocking IO (advisory) and fail on intranet-guide edits.

    The static blocking-IO scan is an intentionally over-reporting,
    zero-waiver AST triage tool (see ``scripts/AGENTS.md`` and
    ``backend/docs/BLOCKING_IO_DETECTION.md``): findings are review
    candidates, not proof of a bug, so the PR step runs it
    summary-only — without ``--fail-on-findings`` — and never blocks
    ``test-contracts``. The hard PR gate is the Blockbuster runtime check
    in ``backend-blocking-io-tests.yml``. ``test_intranet_deploy_scripts.py``
    also runs when only the intranet deploy guide changes, which
    ``select_test_lanes.py`` would otherwise classify as ``docs_only`` and
    skip.
    """
    workflow = _load_workflow("test-lane-shadow.yml")
    job = (workflow.get("jobs") or {})["test-contracts"]
    steps = [step for step in job.get("steps") or [] if isinstance(step, dict)]

    scan_steps = [step for step in steps if "scripts/scan_changed_blocking_io.py" in str(step.get("run", ""))]
    assert scan_steps, "test-contracts must scan changed Python lines for blocking IO"
    assert all("--fail-on-findings" not in str(step["run"]) for step in scan_steps), "blocking-IO scan must be advisory: no --fail-on-findings"

    intranet_steps = [step for step in steps if "tests/unit/scripts/test_intranet_deploy_scripts.py" in str(step.get("run", ""))]
    assert intranet_steps, "test-contracts must run the intranet deploy scripts contract tests"
    detection_steps = [step for step in steps if step.get("id") == "intranet-guide"]
    assert detection_steps and any("docs/deployment/禁公网内网离线部署作业指导书.md" in str(step.get("run", "")) for step in detection_steps), "a detection step must diff the PR for the intranet deploy guide"
    assert any("steps.intranet-guide.outputs.changed" in str(step.get("if", "")) for step in intranet_steps), "intranet contract tests must run when only the intranet deploy guide changes"
    assert any("backend-standard" in str(step.get("if", "")) for step in intranet_steps), "intranet contract tests must still run for backend-standard PRs"

    install_steps = [step for step in steps if step.get("name") == "Install backend collection dependencies"]
    assert install_steps and any("intranet-guide" in str(step.get("if", "")) for step in install_steps), "backend deps must also install for guide-only PRs so the intranet tests can run"
