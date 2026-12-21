"""Regression tests for docker sandbox mode detection logic."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from shutil import which

import pytest
from support.shell import find_script_bash

REPO_ROOT = Path(__file__).resolve().parents[4]
SCRIPT_PATH = REPO_ROOT / "scripts" / "docker.sh"
BASH_EXECUTABLE = find_script_bash()

if BASH_EXECUTABLE is None:
    pytestmark = pytest.mark.skip(reason="Git Bash is required for docker.sh detection tests")


def _detect_mode_with_config(config_content: str) -> str:
    """Write config content into a temp project root and execute detect_sandbox_mode."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        (tmp_root / "config.yaml").write_text(config_content, encoding="utf-8")

        command = f"source '{SCRIPT_PATH}' && PROJECT_ROOT='{tmp_root}' && detect_sandbox_mode"

        output = subprocess.check_output(
            [BASH_EXECUTABLE, "-lc", command],
            text=True,
            encoding="utf-8",
        ).strip()

        return output


def test_detect_mode_defaults_to_local_when_config_missing():
    """No config file should default to local mode."""
    with tempfile.TemporaryDirectory() as tmpdir:
        command = f"source '{SCRIPT_PATH}' && PROJECT_ROOT='{tmpdir}' && detect_sandbox_mode"
        output = subprocess.check_output(
            [BASH_EXECUTABLE, "-lc", command],
            text=True,
            encoding="utf-8",
        ).strip()

    assert output == "local"


def test_detect_mode_local_provider():
    """Local sandbox provider should map to local mode."""
    config = """
sandbox:
  use: deerflow.sandbox.local:LocalSandboxProvider
""".strip()

    assert _detect_mode_with_config(config) == "local"


def test_detect_mode_aio_without_provisioner_url():
    """AIO sandbox without provisioner_url should map to aio mode."""
    config = """
sandbox:
  use: deerflow.community.aio_sandbox:AioSandboxProvider
""".strip()

    assert _detect_mode_with_config(config) == "aio"


def test_detect_mode_provisioner_with_url():
    """AIO sandbox with provisioner_url should map to provisioner mode."""
    config = """
sandbox:
  use: deerflow.community.aio_sandbox:AioSandboxProvider
  provisioner_url: http://provisioner:8002
""".strip()

    assert _detect_mode_with_config(config) == "provisioner"


def test_detect_mode_ignores_commented_provisioner_url():
    """Commented provisioner_url should not activate provisioner mode."""
    config = """
sandbox:
  use: deerflow.community.aio_sandbox:AioSandboxProvider
  # provisioner_url: http://provisioner:8002
""".strip()

    assert _detect_mode_with_config(config) == "aio"


def test_detect_mode_unknown_provider_falls_back_to_local():
    """Unknown sandbox provider should default to local mode."""
    config = """
sandbox:
  use: custom.module:UnknownProvider
""".strip()

    assert _detect_mode_with_config(config) == "local"


def _seed_compose_file(tmp_root: Path) -> None:
    """Give require_compose_file the file it validates."""
    (tmp_root / "docker-compose-dev.yaml").write_text("services: {}\n", encoding="utf-8")


def _seed_env_examples(tmp_root: Path) -> None:
    """Provide the templates ensure_env_files copies from."""
    (tmp_root / ".env.example").write_text("# test\n", encoding="utf-8")
    frontend = tmp_root / "frontend"
    frontend.mkdir(exist_ok=True)
    (frontend / ".env.example").write_text("# test\n", encoding="utf-8")


def _install_fake_container_clis(
    tmp_root: Path,
    containers: list[dict[str, object]] | None = None,
) -> tuple[Path, Path]:
    """Install stub docker/container binaries so tests never touch the shared host daemon."""
    bin_dir = tmp_root / "fake-bin"
    bin_dir.mkdir(exist_ok=True)
    docker_log = tmp_root / "docker-calls.log"
    state_path = tmp_root / "containers.json"
    state_path.write_text(json.dumps(containers or []), encoding="utf-8")

    fake_docker = bin_dir / "docker"
    fake_docker.write_text(
        f"""#!/usr/bin/env python3
import json
import re
import sys
from pathlib import Path

args = sys.argv[1:]
with Path({str(docker_log)!r}).open("a", encoding="utf-8") as log:
    log.write(" ".join(args) + "\\n")

if args and args[0] == "ps":
    quiet = "-q" in args
    name_filters = []
    label_filters = []
    i = 1
    while i < len(args):
        if args[i] == "--filter" and i + 1 < len(args):
            flt = args[i + 1]
            if flt.startswith("name="):
                name_filters.append(flt[len("name="):])
            elif flt.startswith("label="):
                label_filters.append(flt[len("label="):])
            i += 2
            continue
        i += 1
    containers = json.loads(Path({str(state_path)!r}).read_text(encoding="utf-8"))
    for c in containers:
        if any(not re.search(pat, c["name"]) for pat in name_filters):
            continue
        labels = c.get("labels", {{}})
        if any(labels.get(lf.partition("=")[0]) != lf.partition("=")[2] for lf in label_filters):
            continue
        if quiet:
            print(c["id"])
        else:
            print(f"{{c['id']}}\\t{{c['name']}}\\tUp")
    sys.exit(0)

sys.exit(0)
""",
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)

    fake_container = bin_dir / "container"
    fake_container.write_text("#!/usr/bin/env sh\nprintf '[]\\n'\n", encoding="utf-8")
    fake_container.chmod(0o755)
    return bin_dir, docker_log


def _run_docker_sh(
    tmp_root: Path,
    body: str,
    *,
    containers: list[dict[str, object]] | None = None,
    extra_env: dict[str, str] | None = None,
) -> Path:
    """Run docker.sh against a temp checkout with stubbed compose and container CLIs.

    Keep SCRIPT_DIR at the real scripts/ directory so stop's cleanup-containers.sh
    path still resolves; only PROJECT_ROOT / DOCKER_DIR are redirected, and PATH
    prepends fake docker/container binaries so cleanup never touches host Docker.
    """
    bin_dir, docker_log = _install_fake_container_clis(tmp_root, containers=containers)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env.pop("DEER_FLOW_SANDBOX_CLEANUP_PREFIX", None)
    env.pop("DEER_FLOW_SANDBOX_CLEANUP_LABEL", None)
    if extra_env:
        env.update(extra_env)
    command = f"""
source '{SCRIPT_PATH}'
PROJECT_ROOT='{tmp_root}'
DOCKER_DIR='{tmp_root}'
require_compose_version() {{ :; }}
{body}
"""
    subprocess.check_call([BASH_EXECUTABLE, "-lc", command], env=env)
    return docker_log


@pytest.mark.parametrize(
    "config_content",
    [
        None,
        "sandbox:\n  use: deerflow.sandbox.local:LocalSandboxProvider\n",
        "sandbox:\n  use: deerflow.community.aio_sandbox:AioSandboxProvider\n  provisioner_url: http://provisioner:8002\n",
    ],
    ids=["missing-config-local", "explicit-local", "provisioner"],
)
def test_stop_skips_sandbox_cleanup_in_non_aio_modes(config_content):
    """Non-AIO stacks create no local Docker sandbox containers and must not stop any."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)
        if config_content is not None:
            (tmp_root / "config.yaml").write_text(config_content, encoding="utf-8")

        docker_log = _run_docker_sh(
            tmp_root,
            "COMPOSE_CMD=true\nstop",
            containers=[{"id": "cid-other", "name": "deer-flow-sandbox-other", "labels": {}}],
        )

        calls = docker_log.read_text(encoding="utf-8") if docker_log.exists() else ""
        assert "stop " not in calls, f"non-AIO stop must not stop sandbox containers: {calls}"


def test_stop_uses_configured_sandbox_prefix_and_cleanup_label():
    """stop in AIO mode must honor container_prefix and DEER_FLOW_SANDBOX_CLEANUP_LABEL."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)
        (tmp_root / "config.yaml").write_text(
            'sandbox:\n  use: deerflow.community.aio_sandbox:AioSandboxProvider\n  container_prefix: "smoke-a" # inline comment\n',
            encoding="utf-8",
        )

        docker_log = _run_docker_sh(
            tmp_root,
            "COMPOSE_CMD=true\nstop",
            containers=[
                {"id": "cid-ours", "name": "smoke-a-01", "labels": {"deerflow.run_id": "run-a"}},
                {"id": "cid-peer", "name": "smoke-a-02", "labels": {"deerflow.run_id": "run-b"}},
                {"id": "cid-other-stack", "name": "deer-flow-sandbox-other", "labels": {}},
            ],
            extra_env={"DEER_FLOW_SANDBOX_CLEANUP_LABEL": "deerflow.run_id=run-a"},
        )

        calls = docker_log.read_text(encoding="utf-8").splitlines()
        stop_calls = [line for line in calls if line.startswith("stop ")]
        assert stop_calls == ["stop cid-ours"], calls


def test_stop_uses_configured_prefix_without_label_in_aio_mode():
    """stop in AIO mode without a label must still scope cleanup to config.yaml's container_prefix."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)
        (tmp_root / "config.yaml").write_text(
            "sandbox:\n  use: deerflow.community.aio_sandbox:AioSandboxProvider\n  container_prefix: 'smoke-custom'\n",
            encoding="utf-8",
        )

        docker_log = _run_docker_sh(
            tmp_root,
            "COMPOSE_CMD=true\nstop",
            containers=[
                {"id": "cid-custom", "name": "smoke-custom-01", "labels": {}},
                {"id": "cid-default", "name": "deer-flow-sandbox-other", "labels": {}},
            ],
        )

        calls = docker_log.read_text(encoding="utf-8").splitlines()
        stop_calls = [line for line in calls if line.startswith("stop ")]
        assert stop_calls == ["stop cid-custom"], calls


def test_stop_defaults_to_deer_flow_sandbox_prefix_in_aio_mode():
    """stop in AIO mode preserves default deer-flow-sandbox cleanup when container_prefix is unset."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)
        (tmp_root / "config.yaml").write_text(
            "sandbox:\n  use: deerflow.community.aio_sandbox:AioSandboxProvider\n",
            encoding="utf-8",
        )

        docker_log = _run_docker_sh(
            tmp_root,
            "COMPOSE_CMD=true\nstop",
            containers=[
                {"id": "cid-default", "name": "deer-flow-sandbox-01", "labels": {}},
                {"id": "cid-unrelated", "name": "other-app-01", "labels": {}},
            ],
        )

        calls = docker_log.read_text(encoding="utf-8").splitlines()
        stop_calls = [line for line in calls if line.startswith("stop ")]
        assert stop_calls == ["stop cid-default"], calls


def test_stop_explicit_cleanup_label_and_prefix_override_non_aio_mode():
    """Explicit cleanup scope env vars still allow targeted cleanup even outside AIO config."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)

        docker_log = _run_docker_sh(
            tmp_root,
            "COMPOSE_CMD=true\nstop",
            containers=[
                {"id": "cid-target", "name": "override-prefix-1", "labels": {"deerflow.run_id": "run-x"}},
                {"id": "cid-other", "name": "override-prefix-2", "labels": {"deerflow.run_id": "run-y"}},
            ],
            extra_env={
                "DEER_FLOW_SANDBOX_CLEANUP_PREFIX": "override-prefix",
                "DEER_FLOW_SANDBOX_CLEANUP_LABEL": "deerflow.run_id=run-x",
            },
        )

        calls = docker_log.read_text(encoding="utf-8").splitlines()
        stop_calls = [line for line in calls if line.startswith("stop ")]
        assert stop_calls == ["stop cid-target"], calls


@pytest.mark.parametrize("docker_command", ["logs --gateway", "stop", "restart"])
def test_compose_commands_set_deer_flow_root_before_compose(docker_command):
    """Read-only compose commands should resolve mounts from the repository root."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)
        _run_docker_sh(
            tmp_root,
            f"""
COMPOSE_CMD=capture_compose
capture_compose() {{ test "${{DEER_FLOW_ROOT:-}}" = "$PROJECT_ROOT"; }}
unset DEER_FLOW_ROOT
{docker_command}
""",
        )


@pytest.mark.parametrize("docker_command", ["logs --gateway", "stop", "restart"])
def test_read_only_commands_do_not_create_env_files(docker_command):
    """Only start may write configuration; logs/stop/restart must leave a checkout alone."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)
        _seed_env_examples(tmp_root)

        _run_docker_sh(tmp_root, f"COMPOSE_CMD=true\n{docker_command}")

        assert not (tmp_root / ".env").exists(), f"{docker_command} created .env"
        assert not (tmp_root / "frontend" / ".env").exists(), f"{docker_command} created frontend/.env"


@pytest.mark.parametrize("docker_command", ["logs --gateway", "stop", "restart"])
def test_read_only_commands_run_without_env_examples(docker_command):
    """A missing .env.example must never block stopping or inspecting containers."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)

        _run_docker_sh(tmp_root, f"COMPOSE_CMD=true\n{docker_command}")


def test_ensure_env_files_copies_from_examples():
    """start's env-file step should create .env files from their examples when missing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_env_examples(tmp_root)

        command = f"""
source '{SCRIPT_PATH}'
PROJECT_ROOT='{tmp_root}'
ensure_env_files
"""
        subprocess.check_call([BASH_EXECUTABLE, "-lc", command])

        assert (tmp_root / ".env").is_file()
        assert (tmp_root / "frontend" / ".env").is_file()
        assert (tmp_root / ".env").read_text(encoding="utf-8") == "# test\n"
        assert (tmp_root / "frontend" / ".env").read_text(encoding="utf-8") == "# test\n"


def test_ensure_env_files_leaves_existing_env_untouched():
    """ensure_env_files must not overwrite an already-present .env."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_env_examples(tmp_root)
        (tmp_root / ".env").write_text("KEEP=me\n", encoding="utf-8")
        frontend = tmp_root / "frontend"
        (frontend / ".env").write_text("KEEP=frontend\n", encoding="utf-8")

        command = f"""
source '{SCRIPT_PATH}'
PROJECT_ROOT='{tmp_root}'
ensure_env_files
"""
        subprocess.check_call([BASH_EXECUTABLE, "-lc", command])

        assert (tmp_root / ".env").read_text(encoding="utf-8") == "KEEP=me\n"
        assert (frontend / ".env").read_text(encoding="utf-8") == "KEEP=frontend\n"


@pytest.mark.parametrize(
    ("reported_version", "expected_returncode"),
    [
        ("2.23.3", 1),
        ("2.5.0", 1),
        ("2.24.0", 0),
        ("v2.40.2-desktop.1", 0),
        ("3.0.1", 0),
        ("", 0),  # undetectable: warn, but do not block
    ],
)
def test_require_compose_version_enforces_minimum(reported_version, expected_returncode):
    """Old clients get our actionable message instead of a raw Compose parser error."""
    # Stub both binaries so an empty plugin probe cannot fall through to the
    # real hyphenated docker-compose installed on the developer machine.
    command = f"""
source '{SCRIPT_PATH}'
docker() {{ echo '{reported_version}'; }}
docker-compose() {{ echo '{reported_version}'; }}
require_compose_version
"""
    result = subprocess.run(
        [BASH_EXECUTABLE, "-lc", command],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )

    assert result.returncode == expected_returncode, result.stdout + result.stderr
    if expected_returncode != 0:
        assert "too old" in result.stdout
        assert "docs.docker.com/compose/install" in result.stdout


def test_require_compose_version_falls_back_to_hyphenated_binary():
    """Plugin missing + docker-compose 2.24: version check passes and stop uses that binary.

    Regression for the half-fallback where require_compose_version accepted
    docker-compose but COMPOSE_CMD stayed hardcoded to `docker compose`.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)
        marker = tmp_root / "hyphenated_invoke.txt"
        bin_dir, docker_log = _install_fake_container_clis(
            tmp_root,
            containers=[{"id": "cid-host", "name": "deer-flow-sandbox-host", "labels": {}}],
        )
        env = os.environ.copy()
        env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"

        command = f"""
source '{SCRIPT_PATH}'
PROJECT_ROOT='{tmp_root}'
DOCKER_DIR='{tmp_root}'
docker() {{
  if [ "$1" = compose ]; then
    echo "docker: unknown command" >&2
    return 1
  fi
  return 0
}}
docker-compose() {{
  if [ "$1" = version ]; then
    echo '2.24.0'
    return 0
  fi
  # Real wrapper ops (down/logs/...) must hit this binary, not `docker compose`.
  printf '%s\n' "$*" > '{marker}'
}}
unset DEER_FLOW_ROOT
stop
"""
        result = subprocess.run(
            [BASH_EXECUTABLE, "-lc", command],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

        assert result.returncode == 0, result.stdout + result.stderr
        assert marker.is_file(), "stop never invoked docker-compose for the compose operation"
        assert "down" in marker.read_text(encoding="utf-8")
        calls = docker_log.read_text(encoding="utf-8") if docker_log.exists() else ""
        assert "stop " not in calls, f"fallback test must never stop sandbox containers: {calls}"


def test_require_compose_version_rejects_old_hyphenated_binary():
    """An old docker-compose binary must still fail the floor check."""
    command = f"""
source '{SCRIPT_PATH}'
docker() {{
  if [ "$1" = compose ]; then
    return 1
  fi
  command docker "$@"
}}
docker-compose() {{ echo '2.23.3'; }}
require_compose_version
"""
    result = subprocess.run(
        [BASH_EXECUTABLE, "-lc", command],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "too old" in result.stdout


def test_aio_dood_socket_preflight_allows_windows_when_docker_reachable():
    """Windows Git Bash without /var/run/docker.sock proceeds when Docker daemon is reachable."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)
        _seed_env_examples(tmp_root)
        (tmp_root / "config.yaml").write_text(
            "sandbox:\n  use: deerflow.community.aio_sandbox:AioSandboxProvider\n",
            encoding="utf-8",
        )
        command = f"""
source '{SCRIPT_PATH}'
PROJECT_ROOT='{tmp_root}'
DOCKER_DIR='{tmp_root}'
require_compose_version() {{ :; }}
uname() {{ echo 'MINGW64_NT-10.0'; }}
docker() {{
  if [ "$1" = info ]; then
    return 0
  fi
  return 0
}}
DEER_FLOW_DOCKER_SOCKET='/var/run/docker.sock'
COMPOSE_CMD=echo
start
"""
        result = subprocess.run(
            [BASH_EXECUTABLE, "-lc", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

        assert result.returncode == 0, result.stdout + result.stderr
        assert "docker-compose.dood.yaml" in result.stdout


def test_aio_dood_socket_preflight_rejects_missing_socket_on_posix():
    """POSIX hosts without a physical socket file must fail fast."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)
        _seed_env_examples(tmp_root)
        (tmp_root / "config.yaml").write_text(
            "sandbox:\n  use: deerflow.community.aio_sandbox:AioSandboxProvider\n",
            encoding="utf-8",
        )
        command = f"""
source '{SCRIPT_PATH}'
PROJECT_ROOT='{tmp_root}'
DOCKER_DIR='{tmp_root}'
require_compose_version() {{ :; }}
uname() {{ echo 'Linux'; }}
DEER_FLOW_DOCKER_SOCKET='/nonexistent/docker.sock'
COMPOSE_CMD=echo
start
"""
        result = subprocess.run(
            [BASH_EXECUTABLE, "-lc", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

        assert result.returncode == 1, result.stdout + result.stderr
        assert "Docker socket not found" in result.stdout


def test_aio_dood_socket_preflight_rejects_missing_custom_socket_on_windows():
    """Windows Git Bash must fail if a custom non-existent socket path is specified."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)
        _seed_env_examples(tmp_root)
        (tmp_root / "config.yaml").write_text(
            "sandbox:\n  use: deerflow.community.aio_sandbox:AioSandboxProvider\n",
            encoding="utf-8",
        )
        command = f"""
source '{SCRIPT_PATH}'
PROJECT_ROOT='{tmp_root}'
DOCKER_DIR='{tmp_root}'
require_compose_version() {{ :; }}
uname() {{ echo 'MINGW64_NT-10.0'; }}
docker() {{
  if [ "$1" = info ]; then
    return 0
  fi
  return 0
}}
DEER_FLOW_DOCKER_SOCKET='/nonexistent/docker.sock'
COMPOSE_CMD=echo
start
"""
        result = subprocess.run(
            [BASH_EXECUTABLE, "-lc", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

        assert result.returncode == 1, result.stdout + result.stderr
        assert "Docker socket not found" in result.stdout


@pytest.mark.skipif(
    Path("/var/run/docker.sock").is_socket(),
    reason="Host has real /var/run/docker.sock",
)
def test_aio_dood_socket_preflight_rejects_windows_when_docker_unreachable():
    """Windows Git Bash must fail if Docker daemon is not reachable."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        _seed_compose_file(tmp_root)
        _seed_env_examples(tmp_root)
        (tmp_root / "config.yaml").write_text(
            "sandbox:\n  use: deerflow.community.aio_sandbox:AioSandboxProvider\n",
            encoding="utf-8",
        )
        command = f"""
source '{SCRIPT_PATH}'
PROJECT_ROOT='{tmp_root}'
DOCKER_DIR='{tmp_root}'
require_compose_version() {{ :; }}
uname() {{ echo 'MINGW64_NT-10.0'; }}
docker() {{
  if [ "$1" = info ]; then
    return 1
  fi
  return 0
}}
DEER_FLOW_DOCKER_SOCKET='/var/run/docker.sock'
COMPOSE_CMD=echo
start
"""
        result = subprocess.run(
            [BASH_EXECUTABLE, "-lc", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

        assert result.returncode == 1, result.stdout + result.stderr
        assert "Docker socket not found" in result.stdout


def _setup_deploy_worktree(tmp_path: Path) -> Path:
    worktree = tmp_path / "repo"
    shutil.copytree(REPO_ROOT / "scripts", worktree / "scripts")
    shutil.copytree(REPO_ROOT / "docker", worktree / "docker")
    (worktree / "backend").mkdir()
    (worktree / "config.yaml").write_text(
        "sandbox:\n  use: deerflow.community.aio_sandbox:AioSandboxProvider\n",
        encoding="utf-8",
    )
    (worktree / "extensions_config.json").write_text("{}\n", encoding="utf-8")
    (worktree / "frontend").mkdir(exist_ok=True)
    (worktree / "frontend" / ".env.example").write_text("# frontend env\n", encoding="utf-8")
    (worktree / ".env").write_text("TEST=1\n", encoding="utf-8")
    return worktree


def test_aio_deploy_socket_preflight_allows_windows_when_docker_reachable(tmp_path):
    """deploy.sh on Windows Git Bash proceeds past preflight when Docker daemon is reachable."""
    worktree = _setup_deploy_worktree(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    capture_args = tmp_path / "docker_args.txt"
    docker = bin_dir / "docker"
    docker.write_text(
        f'#!/usr/bin/env sh\nif [ "$1" = "info" ]; then exit 0; fi\nfor arg in "$@"; do printf "%s\\n" "$arg"; done > "{capture_args}"\nexit 0\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)

    bash_env = tmp_path / "env.sh"
    bash_env.write_text("uname() { echo 'MINGW64_NT-10.0'; }\n", encoding="utf-8")

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["BASH_ENV"] = str(bash_env)
    env["DEER_FLOW_DOCKER_SOCKET"] = "/var/run/docker.sock"
    env["BETTER_AUTH_SECRET"] = "test-secret"
    env["DEER_FLOW_INTERNAL_AUTH_TOKEN"] = "test-token"
    env["UV_EXTRAS"] = "redis"

    result = subprocess.run(
        [BASH_EXECUTABLE, str(worktree / "scripts" / "deploy.sh"), "start"],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "docker-compose.dood.yaml" in capture_args.read_text(encoding="utf-8")


def test_aio_deploy_socket_preflight_rejects_missing_socket_on_posix(tmp_path):
    """deploy.sh on POSIX hosts without a physical socket file fails fast."""
    worktree = _setup_deploy_worktree(tmp_path)
    bash_env = tmp_path / "env.sh"
    bash_env.write_text("uname() { echo 'Linux'; }\n", encoding="utf-8")

    env = os.environ.copy()
    env["BASH_ENV"] = str(bash_env)
    env["DEER_FLOW_DOCKER_SOCKET"] = "/nonexistent/docker.sock"
    env["BETTER_AUTH_SECRET"] = "test-secret"
    env["DEER_FLOW_INTERNAL_AUTH_TOKEN"] = "test-token"
    env["UV_EXTRAS"] = "redis"

    result = subprocess.run(
        [BASH_EXECUTABLE, str(worktree / "scripts" / "deploy.sh"), "start"],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Docker socket not found" in result.stdout + result.stderr


def test_aio_deploy_socket_preflight_rejects_missing_custom_socket_on_windows(tmp_path):
    """deploy.sh on Windows Git Bash fails if a custom non-existent socket path is specified."""
    worktree = _setup_deploy_worktree(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        '#!/usr/bin/env sh\nif [ "$1" = "info" ]; then exit 0; fi\nexit 0\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)

    bash_env = tmp_path / "env.sh"
    bash_env.write_text("uname() { echo 'MINGW64_NT-10.0'; }\n", encoding="utf-8")

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["BASH_ENV"] = str(bash_env)
    env["DEER_FLOW_DOCKER_SOCKET"] = "/nonexistent/docker.sock"
    env["BETTER_AUTH_SECRET"] = "test-secret"
    env["DEER_FLOW_INTERNAL_AUTH_TOKEN"] = "test-token"
    env["UV_EXTRAS"] = "redis"

    result = subprocess.run(
        [BASH_EXECUTABLE, str(worktree / "scripts" / "deploy.sh"), "start"],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Docker socket not found" in result.stdout + result.stderr


@pytest.mark.skipif(
    Path("/var/run/docker.sock").is_socket(),
    reason="Host has real /var/run/docker.sock",
)
def test_aio_deploy_socket_preflight_rejects_windows_when_docker_unreachable(tmp_path):
    """deploy.sh on Windows Git Bash fails if Docker daemon is not reachable."""
    worktree = _setup_deploy_worktree(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text('#!/usr/bin/env sh\nif [ "$1" = "info" ]; then exit 1; fi\nexit 0\n', encoding="utf-8")
    docker.chmod(0o755)

    bash_env = tmp_path / "env.sh"
    bash_env.write_text("uname() { echo 'MINGW64_NT-10.0'; }\n", encoding="utf-8")

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["BASH_ENV"] = str(bash_env)
    env["DEER_FLOW_DOCKER_SOCKET"] = "/var/run/docker.sock"
    env["BETTER_AUTH_SECRET"] = "test-secret"
    env["DEER_FLOW_INTERNAL_AUTH_TOKEN"] = "test-token"
    env["UV_EXTRAS"] = "redis"

    result = subprocess.run(
        [BASH_EXECUTABLE, str(worktree / "scripts" / "deploy.sh"), "start"],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Docker socket not found" in result.stdout + result.stderr


def test_aio_deploy_socket_unsets_default_on_windows(tmp_path):
    """deploy.sh on Windows Git Bash unsets default /var/run/docker.sock before calling Compose."""
    worktree = _setup_deploy_worktree(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    capture_socket_env = tmp_path / "docker_socket_env.txt"
    docker = bin_dir / "docker"
    docker.write_text(
        f'#!/usr/bin/env sh\nif [ "$1" = "info" ]; then exit 0; fi\nprintf "%s" "$DEER_FLOW_DOCKER_SOCKET" > "{capture_socket_env}"\nexit 0\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)

    bash_env = tmp_path / "env.sh"
    bash_env.write_text("uname() { echo 'MINGW64_NT-10.0'; }\n", encoding="utf-8")

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["BASH_ENV"] = str(bash_env)
    env["DEER_FLOW_DOCKER_SOCKET"] = "/var/run/docker.sock"
    env["BETTER_AUTH_SECRET"] = "test-secret"
    env["DEER_FLOW_INTERNAL_AUTH_TOKEN"] = "test-token"
    env["UV_EXTRAS"] = "redis"

    result = subprocess.run(
        [BASH_EXECUTABLE, str(worktree / "scripts" / "deploy.sh"), "start"],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert capture_socket_env.read_text(encoding="utf-8") == ""


def test_aio_deploy_socket_preserves_unset_default_on_windows(tmp_path):
    """deploy.sh does not export default /var/run/docker.sock when unset initially."""
    worktree = _setup_deploy_worktree(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    capture_socket_env = tmp_path / "docker_socket_env.txt"
    docker = bin_dir / "docker"
    docker.write_text(
        f'#!/usr/bin/env sh\nif [ "$1" = "info" ]; then exit 0; fi\nprintf "%s" "$DEER_FLOW_DOCKER_SOCKET" > "{capture_socket_env}"\nexit 0\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)

    bash_env = tmp_path / "env.sh"
    bash_env.write_text("uname() { echo 'MINGW64_NT-10.0'; }\n", encoding="utf-8")

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["BASH_ENV"] = str(bash_env)
    env.pop("DEER_FLOW_DOCKER_SOCKET", None)
    env["BETTER_AUTH_SECRET"] = "test-secret"
    env["DEER_FLOW_INTERNAL_AUTH_TOKEN"] = "test-token"
    env["UV_EXTRAS"] = "redis"

    result = subprocess.run(
        [BASH_EXECUTABLE, str(worktree / "scripts" / "deploy.sh"), "start"],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert capture_socket_env.read_text(encoding="utf-8") == ""


def test_aio_deploy_socket_preserves_custom_socket_on_windows(tmp_path):
    """deploy.sh preserves and exports custom DEER_FLOW_DOCKER_SOCKET on Windows."""
    worktree = _setup_deploy_worktree(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    capture_socket_env = tmp_path / "docker_socket_env.txt"
    docker = bin_dir / "docker"
    docker.write_text(
        f'#!/usr/bin/env sh\nif [ "$1" = "info" ]; then exit 0; fi\nprintf "%s" "$DEER_FLOW_DOCKER_SOCKET" > "{capture_socket_env}"\nexit 0\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)

    bash_env = tmp_path / "env.sh"
    bash_env.write_text(
        'uname() { echo "MINGW64_NT-10.0"; }\n[() {\n    if [[ "$1" == "!" && "$2" == "-S" ]]; then\n        return 1\n    fi\n    builtin [ "$@"\n}\n',
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["BASH_ENV"] = str(bash_env)
    env["DEER_FLOW_DOCKER_SOCKET"] = "/custom/docker.sock"
    env["BETTER_AUTH_SECRET"] = "test-secret"
    env["DEER_FLOW_INTERNAL_AUTH_TOKEN"] = "test-token"
    env["UV_EXTRAS"] = "redis"

    result = subprocess.run(
        [BASH_EXECUTABLE, str(worktree / "scripts" / "deploy.sh"), "start"],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert capture_socket_env.read_text(encoding="utf-8") == "/custom/docker.sock"


def test_aio_deploy_socket_reads_from_dotenv(tmp_path):
    """deploy.sh resolves DEER_FLOW_DOCKER_SOCKET from .env when unset in shell environment."""
    worktree = _setup_deploy_worktree(tmp_path)
    (worktree / ".env").write_text("DEER_FLOW_DOCKER_SOCKET=/var/run/docker.sock\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    capture_socket_env = tmp_path / "docker_socket_env.txt"
    docker = bin_dir / "docker"
    docker.write_text(
        f'#!/usr/bin/env sh\nif [ "$1" = "info" ]; then exit 0; fi\nprintf "%s" "$DEER_FLOW_DOCKER_SOCKET" > "{capture_socket_env}"\nexit 0\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)

    bash_env = tmp_path / "env.sh"
    bash_env.write_text("uname() { echo 'MINGW64_NT-10.0'; }\n", encoding="utf-8")

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["BASH_ENV"] = str(bash_env)
    env.pop("DEER_FLOW_DOCKER_SOCKET", None)
    env["BETTER_AUTH_SECRET"] = "test-secret"
    env["DEER_FLOW_INTERNAL_AUTH_TOKEN"] = "test-token"
    env["UV_EXTRAS"] = "redis"

    result = subprocess.run(
        [BASH_EXECUTABLE, str(worktree / "scripts" / "deploy.sh"), "start"],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert capture_socket_env.read_text(encoding="utf-8") == ""


# --- merged from test_docker_sandbox_mode_detection.py (subdir-only tests; root copy is the dedup base) ---
BASH_CANDIDATES = [
    Path(r"C:\Program Files\Git\bin\bash.exe"),
    Path(which("bash")) if which("bash") else None,
]
