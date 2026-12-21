"""Regression tests for the root deploy/docker/cleanup/check script cluster (08-L4..L10).

Covers the batch-7 #70 pool items:
- 08-L4: cleanup-containers.sh anchored docker name filter and argv-passed prefix
- 08-L5: check-intranet.sh ambiguous image tar error and real template hint
- 08-L6: docker.sh array COMPOSE_CMD and pinned sandbox image default
- 08-L7: deploy.sh seeds frontend/.env from its example
- 08-L9: deploy.sh down does not print a config.yaml success check
- 08-L10: config-upgrade.sh prints the upgrade banner only when upgrading
"""

from __future__ import annotations

import importlib.util
import json
import os
import shlex
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
from support.fake_container_cli import install_fake_container_clis

REPO_ROOT = Path(__file__).resolve().parents[4]
CLEANUP_SCRIPT = REPO_ROOT / "scripts" / "cleanup-containers.sh"
CHECK_INTRANET_SCRIPT = REPO_ROOT / "scripts" / "check-intranet.sh"
DOCKER_SH = REPO_ROOT / "scripts" / "docker.sh"
DEPLOY_SH = REPO_ROOT / "scripts" / "deploy.sh"
CONFIG_UPGRADE_SH = REPO_ROOT / "scripts" / "config-upgrade.sh"


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_cleanup_containers_uses_anchored_filter_and_argv_prefix(tmp_path: Path) -> None:
    """08-L4: docker name filters must be anchored and PREFIX must reach python via argv."""
    bin_dir = tmp_path / "bin"
    docker_log = tmp_path / "docker-calls.log"
    _write_executable(
        bin_dir / "docker",
        f"""#!/usr/bin/env sh
printf '%s\\n' "$*" >> {shlex.quote(str(docker_log))}
exit 0
""",
    )
    container_log = tmp_path / "container-calls.log"
    # A container id that actually contains the quote-carrying prefix: with the
    # old source interpolation the embedded double quote turned the inline
    # python into a syntax error that the bare except swallowed, so nothing
    # was stopped; with argv passing the match still happens.
    container_log_json = json.dumps([{"configuration": {"id": 'de"er-sandbox-1'}}])
    _write_executable(
        bin_dir / "container",
        f"""#!/usr/bin/env sh
if [ "$1" = "list" ]; then
  printf '%s\\n' {shlex.quote(container_log_json)}
  exit 0
fi
printf '%s\\n' "$*" >> {shlex.quote(str(container_log))}
exit 0
""",
    )
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"

    proc = subprocess.run(
        ["bash", str(CLEANUP_SCRIPT), 'de"er'],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    docker_calls = docker_log.read_text(encoding="utf-8")
    assert 'name=^de"er' in docker_calls, "the docker name filter must be regex-anchored (^prefix); a bare name= filter is a substring match that can stop unrelated containers (08-L4)"
    stops = container_log.read_text(encoding="utf-8")
    assert 'de"er-sandbox-1' in stops, "the Apple Container branch must still match and stop containers when the prefix contains shell/python metacharacters; the prefix travels as argv now (08-L4)"


def test_cleanup_containers_label_filter_stops_only_matching_containers(tmp_path: Path) -> None:
    """Concurrent workers sharing a prefix must only stop containers with their label."""
    clis = install_fake_container_clis(
        tmp_path,
        docker_containers=[
            {"id": "cid-a", "name": "deer-flow-sandbox-worker-a", "labels": {"deerflow.run_id": "worker-a"}},
            {"id": "cid-b", "name": "deer-flow-sandbox-worker-b", "labels": {"deerflow.run_id": "worker-b"}},
            {"id": "cid-unlabeled", "name": "deer-flow-sandbox-smoke-stack", "labels": {}},
        ],
    )
    env = os.environ.copy()
    env["PATH"] = f"{clis.bin_dir}:{env['PATH']}"

    proc = subprocess.run(
        ["bash", str(CLEANUP_SCRIPT), "deer-flow-sandbox", "--label", "deerflow.run_id=worker-a"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = clis.docker_log.read_text(encoding="utf-8").splitlines()
    assert any("name=^deer-flow-sandbox" in line and "label=deerflow.run_id=worker-a" in line for line in calls), calls
    stop_calls = [line for line in calls if line.startswith("stop ")]
    assert stop_calls == ["stop cid-a"], calls


def test_cleanup_containers_label_filter_apple_container_stops_only_matching(tmp_path: Path) -> None:
    """Apple Container cleanup must honor --label filters to avoid stopping sibling runs."""
    clis = install_fake_container_clis(
        tmp_path,
        apple_containers=[
            {"configuration": {"id": "deer-flow-sandbox-a", "labels": {"deerflow.run_id": "run-a"}}},
            {"configuration": {"id": "deer-flow-sandbox-b", "labels": {"deerflow.run_id": "run-b"}}},
            {"configuration": {"id": "deer-flow-sandbox-unlabeled"}},
        ],
        record_container_calls=True,
    )
    env = os.environ.copy()
    env["PATH"] = f"{clis.bin_dir}:{env['PATH']}"

    proc = subprocess.run(
        ["bash", str(CLEANUP_SCRIPT), "--label=deerflow.run_id=run-a", "deer-flow-sandbox"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    stops = clis.container_log.read_text(encoding="utf-8").splitlines()
    assert stops == ["stop deer-flow-sandbox-a"], stops


@pytest.mark.parametrize(
    "bad_args",
    [
        [""],
        ["--", ""],
        ["deer-flow-sandbox", "--label"],
        ["deer-flow-sandbox", "--label", ""],
        ["deer-flow-sandbox", "--label", "missing_equals"],
        ["deer-flow-sandbox", "--label", "=value"],
        ["deer-flow-sandbox", "--label", "deerflow.run_id="],
        ["deer-flow-sandbox", "--label="],
        ["deer-flow-sandbox", "--label=deerflow.run_id="],
        ["deer-flow-sandbox", "extra-positional"],
    ],
)
def test_cleanup_containers_rejects_malformed_args_without_stopping(tmp_path: Path, bad_args: list[str]) -> None:
    """Empty prefixes and malformed scoping flags must fail closed instead of stopping all containers."""
    clis = install_fake_container_clis(
        tmp_path,
        docker_containers=[{"id": "cid-live", "name": "deer-flow-sandbox-live", "labels": {}}],
        apple_containers=[{"configuration": {"id": "deer-flow-sandbox-live"}}],
        record_container_calls=True,
    )
    env = os.environ.copy()
    env["PATH"] = f"{clis.bin_dir}:{env['PATH']}"

    proc = subprocess.run(
        ["bash", str(CLEANUP_SCRIPT), *bad_args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode != 0, f"expected failure for {bad_args}, got stdout={proc.stdout!r}"
    docker_calls = clis.docker_log.read_text(encoding="utf-8") if clis.docker_log.exists() else ""
    apple_calls = clis.container_log.read_text(encoding="utf-8") if clis.container_log.exists() else ""
    assert "stop" not in docker_calls, f"must never stop docker containers on invalid args: {docker_calls}"
    assert "stop" not in apple_calls, f"must never stop apple containers on invalid args: {apple_calls}"


def _load_orphan_e2e_module():
    module_path = REPO_ROOT / "backend" / "tests" / "integration" / "api" / "test_sandbox_orphan_reconciliation_e2e.py"
    spec = importlib.util.spec_from_file_location("orphan_reconciliation_e2e_under_test", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_orphan_e2e_cleanup_helper_isolates_concurrent_runs_and_recovers_unrelated(monkeypatch) -> None:
    """Pure unit test (no host Docker access) verifying E2E prefix and cleanup isolation."""
    module = _load_orphan_e2e_module()

    assert not module.E2E_PREFIX.startswith("deer-flow-sandbox"), f"E2E_PREFIX={module.E2E_PREFIX!r} must not overlap default deer-flow-sandbox prefix"
    assert module.E2E_RUN_ID in module.E2E_PREFIX

    prefix_a = "ideer-e2e-orphan-run-a"
    label_a = "deerflow.test_run=run-a"
    unrelated_a = "unrelated-e2e-run-a"
    prefix_b = "ideer-e2e-orphan-run-b"
    label_b = "deerflow.test_run=run-b"
    unrelated_b = "unrelated-e2e-run-b"

    live = [
        {"name": f"{prefix_a}-orphan01", "labels": {"deerflow.test_run": "run-a"}},
        {"name": unrelated_a, "labels": {"deerflow.test_run": "run-a"}},
        {"name": f"{prefix_b}-orphan01", "labels": {"deerflow.test_run": "run-b"}},
        {"name": unrelated_b, "labels": {"deerflow.test_run": "run-b"}},
        {"name": "deer-flow-sandbox-smoke-live", "labels": {}},
    ]
    removed: list[str] = []

    def fake_run(cmd, **kwargs):
        if cmd[:2] == ["docker", "ps"]:
            label_filter = cmd[cmd.index("--filter") + 1]
            key, _, val = label_filter[len("label=") :].partition("=")
            names = [c["name"] for c in live if c["labels"].get(key) == val]
            return subprocess.CompletedProcess(cmd, 0, stdout="\n".join(names) + ("\n" if names else ""), stderr="")
        if cmd[:3] == ["docker", "rm", "-f"]:
            removed.append(cmd[3])
            live[:] = [c for c in live if c["name"] != cmd[3]]
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"unexpected subprocess call: {cmd}")

    monkeypatch.setattr(subprocess, "run", fake_run)
    module._cleanup_run_containers(prefix_a, label_a, unrelated_name=unrelated_a)

    assert sorted(removed) == sorted([f"{prefix_a}-orphan01", unrelated_a])
    remaining = [c["name"] for c in live]
    assert f"{prefix_b}-orphan01" in remaining
    assert unrelated_b in remaining
    assert "deer-flow-sandbox-smoke-live" in remaining
    assert label_b != label_a


def test_check_intranet_reports_ambiguous_image_tar_and_real_template_hint(tmp_path: Path) -> None:
    """08-L5: multiple image tars are an error (deploy requires uniqueness) and the hint names a real template."""
    (tmp_path / "ideer-images-a.tar").write_text("a", encoding="utf-8")
    (tmp_path / "ideer-images-b.tar").write_text("b", encoding="utf-8")

    proc = subprocess.run(
        ["bash", str(CHECK_INTRANET_SCRIPT)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    output = proc.stdout + proc.stderr
    assert "AMBIGUOUS" in output and "exactly one" in output, output
    assert "copy config.intranet.yaml from the repository" in output, "the config hint must reference the template that actually exists in the repository (config.intranet.yaml), not config.intranet.yaml.example (08-L5)"


def test_docker_sh_uses_array_compose_cmd_and_pinned_sandbox_image() -> None:
    """08-L6: COMPOSE_CMD stays an array and the sandbox default is pinned like setup-sandbox.sh."""
    script = DOCKER_SH.read_text(encoding="utf-8")

    assert 'COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-deer-flow-dev}"' in script
    assert 'COMPOSE_CMD=("${COMPOSE_BIN[@]}" -p "$COMPOSE_PROJECT_NAME" -f "$COMPOSE_FILE")' in script, "COMPOSE_CMD must be an array so repo paths with spaces and the two-word 'docker compose' survive quoting (08-L6)"
    assert '"${COMPOSE_CMD[@]}"' in script, "COMPOSE_CMD call sites must expand the array"
    assert "all-in-one-sandbox:latest" not in script, "the sandbox default must stay pinned: the mirror's :latest tag is frozen on an old pre-1.9.3 digest (see setup-sandbox.sh / #3921) (08-L6)"
    assert "all-in-one-sandbox:1.11.0" in script


def test_deploy_sh_seeds_frontend_env_from_example() -> None:
    """08-L7: deploy.sh must ensure frontend/.env exists (compose declares it required)."""
    script = DEPLOY_SH.read_text(encoding="utf-8")

    assert '[ "$CMD" != "down" ] && [ ! -f "$REPO_ROOT/frontend/.env" ]' in script
    assert 'cp "$REPO_ROOT/frontend/.env.example" "$REPO_ROOT/frontend/.env"' in script, (
        "deploy.sh must seed frontend/.env from frontend/.env.example like docker.sh's ensure_env_files, instead of failing compose parsing on a fresh checkout (08-L7)"
    )


def test_deploy_sh_down_does_not_claim_config_check(tmp_path: Path) -> None:
    """08-L9: 'down' with no config.yaml must not print a green config check that never ran."""
    bin_dir = tmp_path / "bin"
    docker_log = tmp_path / "docker-calls.log"
    _write_executable(
        bin_dir / "docker",
        f"""#!/usr/bin/env sh
printf '%s\\n' "$*" >> {shlex.quote(str(docker_log))}
exit 0
""",
    )
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["IDEER_HOME"] = str(tmp_path / "home")
    (tmp_path / "home").mkdir()
    env["BETTER_AUTH_SECRET"] = "test-secret"
    env["IDEER_INTERNAL_AUTH_TOKEN"] = "test-token"
    (tmp_path / "config.yaml").write_text("models: []\n", encoding="utf-8")
    env["IDEER_CONFIG_PATH"] = str(tmp_path / "config.yaml")

    proc = subprocess.run(
        ["bash", str(DEPLOY_SH), "down"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    assert "✓ config.yaml" not in proc.stdout, "down never verifies config.yaml; printing the green check implies a check that did not happen (08-L9)"
    docker_calls = docker_log.read_text(encoding="utf-8")
    assert "down" in docker_calls


def test_pre_commit_validation_script_does_not_reference_archived_validators() -> None:
    """08-L12: the script header must not claim to call the archived validator skills.

    AGENTS.md: frontend-validator / backend-validator are historical proposals
    and not callable skills; the script actually runs pnpm typecheck/lint/format
    and ruff.
    """
    script = (REPO_ROOT / "scripts" / "pre-commit-validation.sh").read_text(encoding="utf-8")
    assert "frontend-validator" not in script
    assert "backend-validator" not in script
    assert "pnpm typecheck" in script
    assert "ruff check" in script


def test_config_upgrade_current_version_prints_no_upgrade_banner(tmp_path: Path) -> None:
    """08-L10: an already-current config must not also print 'version X -> X'."""
    config = tmp_path / "config.yaml"
    example = REPO_ROOT / "config.example.yaml"
    shutil.copy2(example, config)
    env = os.environ.copy()
    env["CONFIG_WIN"] = str(config)
    env["EXAMPLE_WIN"] = str(example)

    env["IDEER_CONFIG_PATH"] = str(config)

    proc = subprocess.run(
        ["bash", str(CONFIG_UPGRADE_SH)],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    assert "is current" in proc.stdout
    assert "Upgrading config.yaml: version" not in proc.stdout, "the upgrade banner is mutually exclusive with the already-current notice; printing both produced a nonsensical 'version X -> X' line (08-L10)"
