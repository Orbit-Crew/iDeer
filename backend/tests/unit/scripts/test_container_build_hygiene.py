"""Contract: container build hygiene and offline tiktoken cache (Issue #255, P0-8).

Pins five production/offline hygiene invariants:

1. ``backend/Dockerfile`` pre-bakes the ``cl100k_base`` tiktoken BPE encoding
   into an explicit, world-readable ``TIKTOKEN_CACHE_DIR`` in the builder stage
   and copies it into the runtime stage with the same env var so air-gapped
   memory token counting never attempts public downloads or 600s retry stalls.
2. ``backend/Dockerfile`` re-declares ``ARG APT_MIRROR`` inside Stage 3
   (runtime) so mirror overrides remain in scope after ``FROM``, and
   ``scripts/package-intranet-offline.sh`` forwards aligned gateway build args
   (pinned ``UV_IMAGE``, ``NODE_IMAGE``, ``NPM_REGISTRY``,
   ``LARK_CLI_NPM_VERSION``) and fingerprints all of them.
3. ``NEXT_TELEMETRY_DISABLED=1`` is set in ``frontend/Dockerfile`` (build and
   runtime stages), all three Compose files, and the Helm frontend chart.
4. ``frontend/Dockerfile`` builds Next.js ``standalone`` output, drops
   ``corepack``/``pnpm`` from the ``prod`` stage, copies ``.next/standalone``,
   ``.next/static``, and ``public``, binds ``HOSTNAME=0.0.0.0``, runs as
   non-root ``USER node``, and starts with ``CMD ["node", "server.js"]``; the
   Helm frontend deployment invokes the standalone server instead of ``pnpm``.
5. ``docker/docker-compose.intranet.yaml`` sets
   ``DEER_FLOW_INTERNAL_GATEWAY_BASE_URL=http://gateway:8001`` on ``frontend``,
   matching the exact variable consumed by ``frontend/next.config.js``.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND_DOCKERFILE = REPO_ROOT / "backend" / "Dockerfile"
FRONTEND_DOCKERFILE = REPO_ROOT / "frontend" / "Dockerfile"
FRONTEND_NEXT_CONFIG = REPO_ROOT / "frontend" / "next.config.js"
PACKAGE_SCRIPT = REPO_ROOT / "scripts" / "package-intranet-offline.sh"
HELM_FRONTEND = REPO_ROOT / "deploy" / "helm" / "deer-flow" / "templates" / "frontend-deployment.yaml"
COMPOSE_FILES = {
    "prod": REPO_ROOT / "docker" / "docker-compose.yaml",
    "intranet": REPO_ROOT / "docker" / "docker-compose.intranet.yaml",
    "dev": REPO_ROOT / "docker" / "docker-compose-dev.yaml",
}


def _env_map(compose_path: Path, service: str) -> dict[str, str]:
    doc = yaml.safe_load(compose_path.read_text(encoding="utf-8")) or {}
    raw = ((doc.get("services") or {}).get(service) or {}).get("environment") or {}
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    result: dict[str, str] = {}
    for entry in raw:
        key, _, value = str(entry).partition("=")
        result[key.strip()] = value.strip()
    return result


def _dockerfile_stages(path: Path) -> list[tuple[str, str]]:
    """Split a Dockerfile into ``(from_line, stage_body)`` pairs."""
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"(?m)^(FROM\b[^\n]*)$", text)
    stages: list[tuple[str, str]] = []
    for i in range(1, len(parts), 2):
        stages.append((parts[i], parts[i + 1]))
    return stages


def _stage_by_alias(path: Path, alias: str) -> str:
    for header, body in _dockerfile_stages(path):
        if re.search(rf"\bAS\s+{re.escape(alias)}\b", header, re.IGNORECASE):
            return header + "\n" + body
    raise AssertionError(f"{path} has no stage aliased {alias!r}")


def _pinned_arg(dockerfile_text: str, arg_name: str) -> str:
    match = re.search(rf"^ARG\s+{re.escape(arg_name)}=(?P<value>\S+)\s*$", dockerfile_text, re.MULTILINE)
    assert match is not None, f"missing pinned ARG {arg_name}=... in backend/Dockerfile"
    return match.group("value")


# ── 1. Gateway offline tiktoken cache ────────────────────────────────────────


def _runtime_stage(path: Path) -> str:
    """Return the final ``FROM`` stage body (ignoring header comments)."""
    stages = _dockerfile_stages(path)
    assert stages, f"{path} has no FROM stages"
    header, body = stages[-1]
    return header + "\n" + body


def test_backend_dockerfile_prebakes_tiktoken_cache_for_offline_runtime() -> None:
    builder = _stage_by_alias(BACKEND_DOCKERFILE, "builder")
    runtime = _runtime_stage(BACKEND_DOCKERFILE)

    assert "ENV TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache" in builder
    assert "tiktoken.get_encoding" in builder and "cl100k_base" in builder
    assert "chmod -R a+rX" in builder and "TIKTOKEN_CACHE_DIR" in builder

    assert "ENV TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache" in runtime
    assert "COPY --from=builder /opt/tiktoken-cache /opt/tiktoken-cache" in runtime


# ── 2. Runtime APT_MIRROR scoping & packager build-arg alignment ─────────────


def test_backend_runtime_stage_declares_apt_mirror_before_use() -> None:
    runtime = _runtime_stage(BACKEND_DOCKERFILE)
    arg_pos = runtime.find("ARG APT_MIRROR")
    use_pos = runtime.find('if [ -n "${APT_MIRROR}" ]')
    assert arg_pos != -1, "Stage 3 (runtime) must re-declare ARG APT_MIRROR after FROM"
    assert use_pos != -1, "Stage 3 (runtime) must still apply APT_MIRROR before apt-get update"
    assert arg_pos < use_pos, "ARG APT_MIRROR must be declared before it is referenced in Stage 3"


def test_package_script_forwards_aligned_gateway_build_args(tmp_path: Path) -> None:
    dockerfile_text = BACKEND_DOCKERFILE.read_text(encoding="utf-8")
    expected_uv = _pinned_arg(dockerfile_text, "UV_IMAGE")
    expected_node = _pinned_arg(dockerfile_text, "NODE_IMAGE")
    expected_lark = _pinned_arg(dockerfile_text, "LARK_CLI_NPM_VERSION")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker_log = tmp_path / "docker.log"
    docker_bin = bin_dir / "docker"
    docker_bin.write_text(
        """#!/usr/bin/env sh
set -eu
case "$1" in
  compose|pull|tag|load) exit 0 ;;
  version) echo "28.0.0"; exit 0 ;;
  info)
    if [ "${2:-}" = "--format" ]; then
      case "${3:-}" in
        *Architecture*) echo "x86_64"; exit 0 ;;
        *ServerVersion*) echo "28.0.0"; exit 0 ;;
      esac
    fi
    exit 0
    ;;
  build) printf '%s\\n' "build $*" >> "${FAKE_DOCKER_LOG}"; exit 0 ;;
  save)
    while [ "$#" -gt 0 ]; do
      if [ "$1" = "-o" ]; then printf 'fake\\n' > "$2"; exit 0; fi
      shift
    done
    exit 2
    ;;
  image)
    if [ "${2:-}" = "inspect" ]; then echo "amd64"; exit 0; fi
    exit 0
    ;;
  *) exit 0 ;;
esac
""",
        encoding="utf-8",
    )
    docker_bin.chmod(docker_bin.stat().st_mode | stat.S_IXUSR)
    # Stub `python3 -m pip` so the test never reaches PyPI while delegating all
    # other Python calls (manifest hashing, consistency check) to the real runtime.
    python_bin = bin_dir / "python3"
    python_bin.write_text(
        f"""#!{sys.executable}
import os
import sys

args = sys.argv[1:]
if len(args) >= 3 and args[0] == "-m" and args[1] == "pip":
    if args[2:] == ["--version"]:
        print("pip 24.0 from fake")
        sys.exit(0)
    if args[2:3] == ["download"]:
        sys.exit(0)
os.execv({sys.executable!r}, [{sys.executable!r}, *args])
""",
        encoding="utf-8",
    )
    python_bin.chmod(python_bin.stat().st_mode | stat.S_IXUSR)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["FAKE_DOCKER_LOG"] = str(docker_log)
    env["NPM_REGISTRY"] = "https://registry.example.internal"
    env["APT_MIRROR"] = "mirrors.example.internal"

    # Put a stub python3? No, real python3 is needed for manifest consistency.
    # Run packager with --no-sandbox and --force into tmp_path.
    output_dir = tmp_path / "bundle"
    result = subprocess.run(
        [
            "bash",
            str(PACKAGE_SCRIPT),
            "--version",
            "test-args",
            "--output-dir",
            str(output_dir),
            "--no-sandbox",
            "--force",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, f"package script failed: {result.stderr}\n{result.stdout}"

    build_lines = [line for line in docker_log.read_text(encoding="utf-8").splitlines() if "backend/Dockerfile" in line]
    assert len(build_lines) == 1, f"expected one gateway docker build call, got: {build_lines}"
    gateway_build = build_lines[0]
    assert f"--build-arg UV_IMAGE={expected_uv}" in gateway_build
    assert f"--build-arg NODE_IMAGE={expected_node}" in gateway_build
    assert f"--build-arg LARK_CLI_NPM_VERSION={expected_lark}" in gateway_build
    assert "--build-arg NPM_REGISTRY=https://registry.example.internal" in gateway_build
    assert "--build-arg APT_MIRROR=mirrors.example.internal" in gateway_build

    script_text = PACKAGE_SCRIPT.read_text(encoding="utf-8")
    assert "GATEWAY_FINGERPRINT=" in script_text
    fingerprint_line = next(line for line in script_text.splitlines() if line.startswith("GATEWAY_FINGERPRINT="))
    for var_name in ("UV_IMAGE", "NODE_IMAGE", "NPM_REGISTRY", "LARK_CLI_NPM_VERSION", "APT_MIRROR"):
        assert var_name in fingerprint_line, f"GATEWAY_FINGERPRINT must include {var_name} so incremental builds invalidate cleanly"


# ── 3. Next.js telemetry disabled across build & runtime ────────────────────


def test_frontend_dockerfile_disables_telemetry_in_build_and_prod() -> None:
    base = _stage_by_alias(FRONTEND_DOCKERFILE, "base")
    prod = _stage_by_alias(FRONTEND_DOCKERFILE, "prod")
    assert "NEXT_TELEMETRY_DISABLED=1" in base
    assert "NEXT_TELEMETRY_DISABLED=1" in prod


@pytest.mark.parametrize("name,path", sorted(COMPOSE_FILES.items()))
def test_compose_files_disable_nextjs_telemetry(name: str, path: Path) -> None:
    env = _env_map(path, "frontend")
    assert env.get("NEXT_TELEMETRY_DISABLED") == "1", f"{path.name} ({name}) frontend must set NEXT_TELEMETRY_DISABLED=1"


# ── 4. Frontend standalone, non-root, no runtime Corepack ───────────────────


def test_frontend_prod_image_is_standalone_non_root_without_corepack() -> None:
    builder = _stage_by_alias(FRONTEND_DOCKERFILE, "builder")
    prod = _stage_by_alias(FRONTEND_DOCKERFILE, "prod")

    assert "NEXT_CONFIG_BUILD_OUTPUT=standalone" in builder
    assert "ARG DEER_FLOW_INTERNAL_GATEWAY_BASE_URL=http://gateway:8001" in builder
    assert 'DEER_FLOW_INTERNAL_GATEWAY_BASE_URL="${DEER_FLOW_INTERNAL_GATEWAY_BASE_URL}"' in builder
    assert "corepack" not in prod.lower(), "prod stage must not install or invoke Corepack"
    assert "pnpm" not in prod.lower(), "prod stage must not require pnpm at container runtime"
    assert ".next/standalone" in prod
    assert ".next/static" in prod
    assert "/app/frontend/public" in prod
    assert "HOSTNAME=0.0.0.0" in prod
    assert "--chown=node:node" in prod
    user_lines = [line.strip() for line in prod.splitlines() if line.strip().startswith("USER ")]
    assert user_lines == ["USER node"], f"prod stage must run as non-root USER node, got {user_lines!r}"
    assert 'CMD ["node", "server.js"]' in prod


def test_helm_frontend_template_runs_standalone_without_telemetry() -> None:
    text = HELM_FRONTEND.read_text(encoding="utf-8")
    assert '["pnpm", "start"]' not in text, "Helm frontend must not invoke pnpm after prod image switches to standalone"
    assert '["node", "server.js"]' in text
    assert "NEXT_TELEMETRY_DISABLED" in text
    assert 'value: "1"' in text


# ── 5. Intranet SSR rewrite gateway base URL ────────────────────────────────


def test_intranet_compose_sets_internal_gateway_var_read_by_next_config() -> None:
    next_config = FRONTEND_NEXT_CONFIG.read_text(encoding="utf-8")
    match = re.search(r'getInternalServiceURL\(\s*"(?P<env_key>[A-Z0-9_]+)"', next_config)
    assert match is not None, "could not locate getInternalServiceURL env key in frontend/next.config.js"
    env_key = match.group("env_key")

    env = _env_map(COMPOSE_FILES["intranet"], "frontend")
    assert env.get(env_key) == "http://gateway:8001", f"docker-compose.intranet.yaml frontend must define {env_key}=http://gateway:8001 for Next.js SSR rewrites"
