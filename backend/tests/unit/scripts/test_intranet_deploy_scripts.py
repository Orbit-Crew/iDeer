"""Regression tests for intranet offline deployment scripts."""

from __future__ import annotations

import ast
import http.server
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
DEPLOY_SCRIPT = REPO_ROOT / "scripts" / "deploy-intranet.sh"
PACKAGE_SCRIPT = REPO_ROOT / "scripts" / "package-intranet-offline.sh"
MANIFEST_SCRIPT = REPO_ROOT / "scripts" / "intranet_bundle_manifest.py"
VERIFY_SCRIPT = REPO_ROOT / "scripts" / "verify-sandbox-offline.py"
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check-intranet.sh"
INSTALL_AGENT_SCRIPT = REPO_ROOT / "scripts" / "install_agent.py"
INSTALL_SRS_SCRIPT = REPO_ROOT / "scripts" / "install_srs_writing_agent.py"
COMPOSE_FILE = REPO_ROOT / "docker" / "docker-compose.intranet.yaml"
GUIDE_FILE = REPO_ROOT / "docs" / "deployment" / "禁公网内网离线部署作业指导书.md"


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _fake_docker_bin(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    _write_executable(
        bin_dir / "docker",
        """#!/usr/bin/env sh
set -eu
if [ "$1" = "--version" ] || [ "$1" = "-v" ]; then
  echo "Docker version ${FAKE_DOCKER_VERSION-28.0.0}, build fake"
  exit 0
fi
if [ "$1" = "version" ]; then
  if [ "${FAKE_DOCKER_VERSION_EXIT:-0}" -ne 0 ]; then
    exit "${FAKE_DOCKER_VERSION_EXIT}"
  fi
  echo "${FAKE_DOCKER_VERSION-28.0.0}"
  exit 0
fi
if [ "$1" = "compose" ] && [ "${2:-}" = "version" ]; then
  exit 0
fi
if [ "$1" = "compose" ]; then
  shift
  exit 0
fi
if [ "$1" = "info" ]; then
  if [ "${FAKE_DOCKER_INFO_EXIT:-0}" -ne 0 ]; then
    exit "${FAKE_DOCKER_INFO_EXIT}"
  fi
  if [ "${2:-}" = "--format" ]; then
    case "${3:-}" in
      *Architecture*)
        printf '%s\\n' "${FAKE_DOCKER_ARCH-x86_64}"
        exit 0
        ;;
      *ServerVersion*)
        printf '%s\\n' "${FAKE_DOCKER_VERSION-28.0.0}"
        exit 0
        ;;
    esac
  fi
  exit 0
fi
if [ "$1" = "image" ]; then
  shift
  case "$1" in
    inspect)
      shift
      img=""
      fmt=""
      while [ "$#" -gt 0 ]; do
        case "$1" in
          --format) fmt="$2"; shift 2 ;;
          -*) shift ;;
          *) img="$1"; shift ;;
        esac
      done
      if [ -n "$fmt" ] && printf '%s' "$fmt" | grep -q 'Architecture'; then
        case "$img" in
          ideer-sandbox:*)
            if [ -n "${FAKE_SANDBOX_IMAGE_ARCH:-}" ]; then
              printf '%s\\n' "$FAKE_SANDBOX_IMAGE_ARCH"
              exit 0
            fi
            ;;
          ideer-sandbox-network-proxy:*)
            if [ -n "${FAKE_PROXY_IMAGE_ARCH:-}" ]; then
              printf '%s\\n' "$FAKE_PROXY_IMAGE_ARCH"
              exit 0
            fi
            ;;
        esac
      fi
      if [ -z "${FAKE_DOCKER_INSPECTABLE:-}" ]; then
        exit 0
      fi
      printf '%s\n' "$FAKE_DOCKER_INSPECTABLE" | grep -qxF "$img"
      exit $?
      ;;
    rm)
      shift
      echo "rm $*" >> "${FAKE_DOCKER_LOG:-/dev/null}"
      exit 0
      ;;
    *) echo "unexpected docker image: $*" >&2; exit 99 ;;
  esac
fi
if [ "$1" = "images" ]; then
  printf '%s\n' ${FAKE_DOCKER_IMAGES:-"ideer-gateway:test ideer-frontend:test nginx:1.31.2-alpine ideer-sandbox:test ideer-sandbox-network-proxy:test"}
  exit 0
fi
if [ "$1" = "build" ]; then
  printf '%s\n' "build $*" >> "${FAKE_DOCKER_LOG:-/dev/null}"
  exit 0
fi
if [ "$1" = "pull" ]; then
  printf '%s\n' "pull $*" >> "${FAKE_DOCKER_LOG:-/dev/null}"
  exit 0
fi
if [ "$1" = "tag" ]; then
  exit 0
fi
if [ "$1" = "save" ]; then
  out=""
  images=""
  while [ "$#" -gt 0 ]; do
    if [ "$1" = "-o" ]; then
      out="$2"
      shift 2
      continue
    fi
    images="$images $1"
    shift
  done
  [ -n "$out" ] || exit 2
  echo "FAKE-SAVE:${images}"
  printf 'fake image tar\\n' > "$out"
  exit 0
fi
if [ "$1" = "load" ]; then
  exit 0
fi
if [ "$1" = "run" ]; then
  # Ownership-migration helper (issue #83): deploy-intranet.sh chowns the
  # runtime data dir through a throwaway container when the operator is not
  # root. Log and succeed; the migration contract test asserts the call.
  # Flatten embedded newlines (the verifier probe is one multi-line -c arg).
  printf '%s\n' "run $*" | tr '\n' ' ' >> "${FAKE_DOCKER_LOG:-/dev/null}"
  printf '\n' >> "${FAKE_DOCKER_LOG:-/dev/null}"
  case "$*" in
    *"--network=none"*)
      if [ "${FAKE_SANDBOX_VERIFY_EXIT:-0}" -ne 0 ]; then
        echo "simulated offline verification failure" >&2
        exit "${FAKE_SANDBOX_VERIFY_EXIT}"
      fi
      # Simulate scripts/verify-sandbox-offline.py's in-container probe
      # (#260): every import / CLI / x86-64 ELF check passes.
      for name in pandas numpy openpyxl dateutil six pytz tzdata duckdb pptx PIL docx defusedxml lxml pypdf pdfplumber pdf2image yaml; do
        printf 'CHECK import:%s OK\n' "$name"
      done
      for name in soffice pdftoppm pandoc qpdf ocr node; do
        printf 'CHECK cli:%s OK 1.0.0\n' "$name"
        printf 'CHECK elf:%s OK x86-64\n' "$name"
      done
      printf 'SANDBOX_OFFLINE_VERIFY_OK\n'
      ;;
  esac
  exit 0
fi
echo "unexpected docker invocation: $*" >&2
exit 99
""",
    )
    return bin_dir


def _write_fake_python3(bin_dir: Path) -> None:
    """Install a python3 wrapper that delegates to the real interpreter.

    ``-m pip`` is intercepted so packaging tests never reach PyPI or a real
    pip install: ``--version`` succeeds, ``download`` records its arguments and
    writes placeholder wheels into ``--dest``.
    """
    _write_executable(
        bin_dir / "python3",
        f"""#!{sys.executable}
import os
import sys

REAL = {sys.executable!r}
args = sys.argv[1:]
if len(args) >= 3 and args[0] == "-m" and args[1] == "pip":
    log = os.environ.get("FAKE_PIP_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(" ".join(args) + "\\n")
    if args[2:] == ["--version"]:
        print("pip 24.0 from fake")
        sys.exit(0)
    if args[2:3] == ["download"]:
        dest = None
        packages = []
        index = 3
        while index < len(args):
            arg = args[index]
            if arg == "--dest":
                dest = args[index + 1]
                index += 2
                continue
            if arg in ("--platform", "--implementation", "--python-version"):
                index += 2
                continue
            if arg.startswith("-"):
                index += 1
                continue
            packages.append(arg)
            index += 1
        if not dest:
            sys.exit(3)
        os.makedirs(dest, exist_ok=True)
        for package in packages:
            name = package.split("==")[0].replace("-", "_")
            target = os.path.join(dest, f"{{name}}-placeholder-py3-none-any.whl")
            with open(target, "w", encoding="utf-8") as handle:
                handle.write("placeholder wheel\\n")
        sys.exit(0)
    if args[2:3] == ["install"]:
        sys.exit(int(os.environ.get("FAKE_PIP_INSTALL_EXIT", "0")))
os.execv(REAL, [REAL, *args])
""",
    )


def _env_with_fake_docker(tmp_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    bin_dir = _fake_docker_bin(tmp_path)
    _write_fake_python3(bin_dir)
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["HOME"] = str(tmp_path / "home")
    (tmp_path / "home").mkdir()
    return env


def _write_source_tree(root: Path, *, include_frontend_env: bool = True) -> None:
    (root / "backend").mkdir(parents=True)
    (root / "frontend").mkdir(parents=True)
    (root / "docker" / "nginx").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "docs" / "fault-zeroing-agent" / "agent").mkdir(parents=True)
    (root / "skills").mkdir()
    (root / "README.md").write_text("test\n", encoding="utf-8")
    (root / "Makefile").write_text("help:\n\t@true\n", encoding="utf-8")
    (root / "backend" / "placeholder.txt").write_text("backend\n", encoding="utf-8")
    (root / "frontend" / "placeholder.txt").write_text("frontend\n", encoding="utf-8")
    (root / "docker" / "nginx" / "nginx.conf").write_text("events {}\n", encoding="utf-8")
    (root / "docker" / "docker-compose.intranet.yaml").write_text("services: {}\n", encoding="utf-8")
    (root / "docker" / "soul").mkdir(parents=True)
    (root / "docker" / "soul" / "SOUL.intranet.md").write_text("# iDeer intranet soul\n", encoding="utf-8")
    (root / "config.example.yaml").write_text(
        """config_version: 10
log_level: info
token_usage:
  enabled: true
models:
sandbox:
  use: deerflow.sandbox.local.local_sandbox_provider:LocalSandboxProvider
""",
        encoding="utf-8",
    )
    (root / ".env.example").write_text("OPENAI_API_KEY=\n", encoding="utf-8")
    if include_frontend_env:
        (root / "frontend" / ".env.example").write_text(
            "# frontend env\n",
            encoding="utf-8",
        )
    (root / "extensions_config.example.json").write_text(
        '{"mcpServers":{},"skills":{}}\n',
        encoding="utf-8",
    )
    (root / "docs" / "fault-zeroing-agent" / "agent" / "config.yaml").write_text(
        "name: fault-zeroing\n",
        encoding="utf-8",
    )
    (root / "docs" / "fault-zeroing-agent" / "agent" / "SOUL.md").write_text(
        "# Fault Zeroing\n",
        encoding="utf-8",
    )
    (root / "docs" / "srs-writing-agent" / "agent").mkdir(parents=True)
    (root / "docs" / "srs-writing-agent" / "agent" / "config.yaml").write_text(
        "name: srs-writing\n",
        encoding="utf-8",
    )
    (root / "docs" / "srs-writing-agent" / "agent" / "SOUL.md").write_text(
        "# SRS Writing\n",
        encoding="utf-8",
    )
    (root / "resources" / "skills" / "demo").mkdir(parents=True)
    (root / "resources" / "skills" / "demo" / "SKILL.md").write_text(
        "# Demo skill\n",
        encoding="utf-8",
    )
    (root / "workflows").mkdir()
    (root / "workflows" / "fault-zeroing.yaml").write_text(
        "name: fault-zeroing\nversion: 1\n",
        encoding="utf-8",
    )
    (root / "skills" / "custom" / "fault-zeroing" / "templates").mkdir(parents=True)
    (root / "skills" / "custom" / "fault-zeroing" / "templates" / "corrective_actions.schema.json").write_text(
        "{}\n",
        encoding="utf-8",
    )
    _write_executable(
        root / "scripts" / "install_agent.py",
        (REPO_ROOT / "scripts" / "install_agent.py").read_text(encoding="utf-8"),
    )
    _write_executable(
        root / "scripts" / "install_srs_writing_agent.py",
        (REPO_ROOT / "scripts" / "install_srs_writing_agent.py").read_text(encoding="utf-8"),
    )
    _write_executable(
        root / "scripts" / "_sandbox_config.sh",
        (REPO_ROOT / "scripts" / "_sandbox_config.sh").read_text(encoding="utf-8"),
    )
    (root / "vendor" / "officecli").mkdir(parents=True)
    (root / "vendor" / "officecli" / "officecli").write_text("fake binary\n", encoding="utf-8")


def _make_bundle(tmp_path: Path, *, version: str = "test", include_frontend_env: bool = True) -> Path:
    bundle_root = tmp_path / "bundle"
    bundle_root.mkdir(parents=True)
    source_root = tmp_path / "source-input"
    _write_source_tree(source_root, include_frontend_env=include_frontend_env)
    with tarfile.open(bundle_root / f"ideer-source-{version}.tar.gz", "w:gz") as tar:
        for child in source_root.iterdir():
            tar.add(child, arcname=child.name)
    (bundle_root / f"ideer-images-{version}.tar").write_text("fake images\n", encoding="utf-8")
    return bundle_root


def _run_deploy(bundle_root: Path, *args: str, env: dict[str, str], version: str = "test") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(DEPLOY_SCRIPT), "--bundle-root", str(bundle_root), "--version", version, "--skip-check", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_packaged_deploy_script_defaults_to_its_bundle_directory(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    packaged_script = bundle_root / "deploy-intranet.sh"
    packaged_script.write_text(DEPLOY_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    _write_executable(
        bundle_root / "_sandbox_config.sh",
        (REPO_ROOT / "scripts" / "_sandbox_config.sh").read_text(encoding="utf-8"),
    )

    proc = subprocess.run(
        ["bash", "./deploy-intranet.sh", "prepare"],
        cwd=bundle_root,
        env=_env_with_fake_docker(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr

    assert (bundle_root / "runtime" / "config.yaml").is_file()
    assert (bundle_root / "env.intranet").is_file()


def test_bundled_resource_seed_runs_inside_gateway_container(tmp_path: Path):
    script = DEPLOY_SCRIPT.read_text(encoding="utf-8")

    assert "seed_custom_skill_owners.py" not in script
    assert "--skills-dir" not in script
    assert 'docker compose -p ideer -f "$COMPOSE_FILE" --env-file "$ENV_FILE" exec -T gateway' in script
    assert '--db "$runtime_home/data/ideer.db"' not in script
    assert "docker cp " not in script
    # Staging must use a per-run unique directory inside the gateway, never
    # fixed /tmp paths: root-owned leftovers from old `docker cp` runs in a
    # sticky /tmp make fixed-path overwrites fail with Permission denied on
    # non-recreate upgrades.
    assert "mktemp -d /tmp/ideer-seed.XXXXXX" in script
    assert 'stage_file_in_gateway "$SOURCE_DIR/scripts/seed_bundled_resources.py" "$seed_dir/seed_bundled_resources.py"' in script
    assert 'stage_file_in_gateway "$SOURCE_DIR/bundled-resources.json" "$seed_dir/bundled-resources.json"' in script
    assert "--manifest '\"$seed_dir\"'/bundled-resources.json --source-root /app --owner" in script or "--manifest '\"$seed_dir\"'/bundled-resources.json" in script
    assert '--conflict-policy \'"$BUNDLED_CONFLICT"' in script
    assert '"/tmp/seed_bundled_resources.py"' not in script
    assert '"/tmp/bundled-resources.json"' not in script


def test_bundled_conflict_option_is_validated_and_parsed(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)

    proc = _run_deploy(bundle_root, "--bundled-conflict", "force", "prepare", env=env)
    assert proc.returncode != 0
    assert "must be keep or override" in proc.stderr

    proc = _run_deploy(bundle_root, "--bundled-conflict", "override", "prepare", env=env)
    assert proc.returncode == 0, proc.stderr

    script = DEPLOY_SCRIPT.read_text(encoding="utf-8")
    assert 'BUNDLED_CONFLICT="${IDEER_BUNDLED_CONFLICT:-keep}"' in script


def test_deploy_fails_closed_when_any_bundled_resource_seed_fails() -> None:
    script = DEPLOY_SCRIPT.read_text(encoding="utf-8")

    assert "if ! install_admin_bundled_resources; then" in script
    assert 'die "public resource initialization failed"' in script
    assert 'warn "canonical bundled resource seeding failed"' in script
    assert "Idempotent; failures are warnings, not fatal." not in script


def test_up_fails_when_frontend_route_is_unhealthy(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    bin_dir = Path(env["PATH"].split(":", 1)[0])
    _write_executable(
        bin_dir / "curl",
        """#!/usr/bin/env sh
set -eu
url=""
print_code=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    -w) print_code=1; shift 2 ;;
    -o|-X|-H|--data) shift 2 ;;
    -*) shift ;;
    *) url="$1"; shift ;;
  esac
done
case "$url" in
  */health|*/health/ready|*/api/v1/auth/setup-status)
    [ "$print_code" -eq 1 ] && printf '200'
    exit 0
    ;;
  */)
    [ "$print_code" -eq 1 ] && printf '502'
    exit 22
    ;;
esac
exit 22
""",
    )
    _write_executable(
        bin_dir / "sleep",
        """#!/usr/bin/env sh
exit 0
""",
    )

    proc = _run_deploy(bundle_root, "--no-load", "up", env=env)

    assert proc.returncode != 0
    assert "frontend health check failed" in proc.stderr


def test_prepare_seeds_valid_runtime_config_and_stable_auth_files(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)

    proc = _run_deploy(bundle_root, "prepare", env=_env_with_fake_docker(tmp_path))

    assert proc.returncode == 0, proc.stderr

    runtime_dir = bundle_root / "runtime"
    cfg = yaml.safe_load((runtime_dir / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["models"] == []
    assert (runtime_dir / "frontend.env").is_file()
    assert (runtime_dir / "data" / ".better-auth-secret").is_file()
    assert (runtime_dir / "data" / ".internal-auth-token").is_file()

    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert f"IDEER_FRONTEND_ENV_FILE={runtime_dir}/frontend.env" in env_text
    assert "BETTER_AUTH_SECRET=" in env_text
    assert "IDEER_INTERNAL_AUTH_TOKEN=" in env_text


def test_prepare_seeds_extensions_config_under_runtime_owned_home(tmp_path: Path):
    """The extensions config must live under IDEER_HOME (runtime/data), not as
    a single file next to /app/backend in the container: the image owns that
    directory as 10001:10001 0755, so a non-10001 runtime UID cannot create
    the lock/temp files the Gateway writes beside the config."""
    bundle_root = _make_bundle(tmp_path)

    proc = _run_deploy(bundle_root, "prepare", env=_env_with_fake_docker(tmp_path))

    assert proc.returncode == 0, proc.stderr
    runtime_dir = bundle_root / "runtime"
    seeded = runtime_dir / "data" / "extensions-config" / "extensions_config.json"
    assert seeded.is_file()
    assert json.loads(seeded.read_text(encoding="utf-8")) == {"mcpServers": {}, "skills": {}}
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert f"IDEER_EXTENSIONS_CONFIG_PATH={seeded}" in env_text
    assert f"IDEER_EXTENSIONS_CONFIG_PATH={runtime_dir}/extensions_config.json" not in env_text


def test_prepare_migrates_legacy_extensions_config_into_runtime_home(tmp_path: Path):
    """Upgrading a deployment seeded with the old $RUNTIME_DIR/extensions_config.json
    location must preserve the operator's file and repoint env.intranet."""
    bundle_root = _make_bundle(tmp_path)
    runtime_dir = bundle_root / "runtime"
    runtime_dir.mkdir(parents=True)
    legacy = runtime_dir / "extensions_config.json"
    legacy.write_text('{"mcpServers":{"site":{"type":"http","url":"http://example.invalid/mcp"}},"skills":{}}\n', encoding="utf-8")
    (bundle_root / "env.intranet").write_text(
        f"IDEER_EXTENSIONS_CONFIG_PATH={legacy}\n",
        encoding="utf-8",
    )

    proc = _run_deploy(bundle_root, "prepare", env=_env_with_fake_docker(tmp_path))

    assert proc.returncode == 0, proc.stderr
    migrated = runtime_dir / "data" / "extensions-config" / "extensions_config.json"
    assert migrated.is_file()
    assert migrated.read_text(encoding="utf-8") == legacy.read_text(encoding="utf-8"), "legacy extensions config edits must survive the migration"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert f"IDEER_EXTENSIONS_CONFIG_PATH={migrated}" in env_text
    assert f"IDEER_EXTENSIONS_CONFIG_PATH={legacy}" not in env_text


def test_prepare_seeds_bind_host_so_the_intranet_entry_reaches_other_hosts(tmp_path: Path):
    """An intranet bundle exists to serve other hosts.

    The intranet compose publishes nginx as `${BIND_HOST:-127.0.0.1}` — the
    loopback default is deliberate, so a deployment that never sets BIND_HOST
    answers on 127.0.0.1 only and the page opens on the server but nowhere
    else on the intranet. A fresh seed therefore has to carry the value.
    """

    bundle_root = _make_bundle(tmp_path)

    proc = _run_deploy(bundle_root, "prepare", env=_env_with_fake_docker(tmp_path))

    assert proc.returncode == 0, proc.stderr

    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "BIND_HOST=0.0.0.0" in env_text


def test_prepare_warns_without_backfilling_bind_host_into_an_existing_env_file(tmp_path: Path):
    """Upgrades must not silently widen the published entry.

    Backfilling BIND_HOST=0.0.0.0 would move an existing loopback-only
    deployment onto every host interface during an upgrade, so an operator's
    env.intranet is only reported, never edited.
    """

    bundle_root = _make_bundle(tmp_path)
    env_file = bundle_root / "env.intranet"
    env_file.write_text("PORT=2026\n", encoding="utf-8")

    proc = _run_deploy(bundle_root, "prepare", env=_env_with_fake_docker(tmp_path))

    assert proc.returncode == 0, proc.stderr

    assert "has no BIND_HOST" in proc.stderr
    assert "BIND_HOST=" not in env_file.read_text(encoding="utf-8"), "prepare backfilled BIND_HOST and widened the published entry on upgrade"


def test_prepare_keeps_and_does_not_warn_about_an_operator_bind_host(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    env_file = bundle_root / "env.intranet"
    env_file.write_text("PORT=2026\nBIND_HOST=192.168.10.20\n", encoding="utf-8")

    proc = _run_deploy(bundle_root, "prepare", env=_env_with_fake_docker(tmp_path))

    assert proc.returncode == 0, proc.stderr

    assert "has no BIND_HOST" not in proc.stderr
    assert "BIND_HOST=192.168.10.20" in env_file.read_text(encoding="utf-8")


def test_prepare_seeds_the_intranet_identity_soul_and_keeps_site_edits(tmp_path: Path):
    """The lead agent reads ``{DEER_FLOW_HOME}/SOUL.md``, which in an intranet
    deployment is ``runtime/data/SOUL.md``. Nothing seeded it, so the <soul>
    slot stayed empty and the assistant had no brief on being iDeer offline.
    """

    bundle_root = _make_bundle(tmp_path)
    soul = bundle_root / "runtime" / "data" / "SOUL.md"
    env = _env_with_fake_docker(tmp_path)

    first = _run_deploy(bundle_root, "prepare", env=env)

    assert first.returncode == 0, first.stderr
    assert "iDeer" in soul.read_text(encoding="utf-8")

    soul.write_text("site-edited soul\n", encoding="utf-8")
    second = _run_deploy(bundle_root, "prepare", env=env)

    assert second.returncode == 0, second.stderr
    assert soul.read_text(encoding="utf-8") == "site-edited soul\n", "prepare overwrote a site-edited SOUL.md"


def test_intranet_soul_template_describes_the_product_and_its_offline_bounds():
    soul = (REPO_ROOT / "docker" / "soul" / "SOUL.intranet.md").read_text(encoding="utf-8")

    assert "iDeer" in soul
    assert "DeerFlow" in soul, "the brief must name the upstream harness it derives from instead of claiming it as its identity"
    assert "内网" in soul
    assert "<available_skills>" in soul, "capability claims must defer to the run's skill list so they cannot drift"


def test_prepare_pins_non_root_runtime_identity_into_env(tmp_path: Path):
    """Issue #83: prepare resolves the runtime identity and pins it into env.intranet.

    The compose `user:` interpolates IDEER_UID/IDEER_GID on every command
    (including status/logs/stop, which never re-resolve), so the identity must
    be persisted at seed time — defaulting to the image identity 10001 — and
    an explicitly exported IDEER_UID must override and stick.
    """

    def _identity(bundle: Path) -> tuple[str, str]:
        text = (bundle / "env.intranet").read_text(encoding="utf-8")
        uid = [line for line in text.splitlines() if line.startswith("IDEER_UID=")][0]
        gid = [line for line in text.splitlines() if line.startswith("IDEER_GID=")][0]
        return uid, gid

    bundle_root = _make_bundle(tmp_path / "default")
    proc = _run_deploy(bundle_root, "prepare", env=_env_with_fake_docker(tmp_path / "default"))
    assert proc.returncode == 0, proc.stderr

    operator_uid = os.getuid()
    expected_default = ("IDEER_UID=10001", "IDEER_GID=10001") if operator_uid == 0 else (f"IDEER_UID={operator_uid}", f"IDEER_GID={os.getgid()}")
    assert _identity(bundle_root) == expected_default, "prepare must pin the resolved runtime identity into env.intranet: the invoking user's identity is adopted for a fresh non-root data dir, 10001 otherwise (root owner)"

    env = _env_with_fake_docker(tmp_path / "override")
    env["IDEER_UID"] = "1234"
    docker_log = tmp_path / "override" / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)
    bundle_root = _make_bundle(tmp_path / "override")
    proc = _run_deploy(bundle_root, "prepare", env=env)
    assert proc.returncode == 0, proc.stderr

    assert _identity(bundle_root) == ("IDEER_UID=1234", "IDEER_GID=1234"), "an explicitly exported IDEER_UID must override the default and pin IDEER_GID to match"
    # The pinned identity differs from the data-dir owner (the test operator),
    # so prepare must migrate the ownership through the helper container.
    assert "chown -R 1234:1234" in docker_log.read_text(encoding="utf-8"), "prepare must migrate the runtime data dir to the pinned runtime identity"


def test_prepare_no_longer_installs_bundled_agents(tmp_path: Path):
    """prepare only seeds runtime config; bundled agents are installed post-up as
    the super admin's public resources (they need the runtime DB)."""
    bundle_root = _make_bundle(tmp_path)

    proc = _run_deploy(bundle_root, "prepare", env=_env_with_fake_docker(tmp_path))

    assert proc.returncode == 0, proc.stderr

    runtime_dir = bundle_root / "runtime"
    assert not (runtime_dir / "data" / "agents").exists()


def test_prepare_never_installs_agents_into_per_user_directories(tmp_path: Path):
    """prepare never touches per-user agent directories."""
    bundle_root = _make_bundle(tmp_path)
    user_dir = bundle_root / "runtime" / "data" / "users" / "alice"
    user_dir.mkdir(parents=True)

    proc = _run_deploy(bundle_root, "prepare", env=_env_with_fake_docker(tmp_path))

    assert proc.returncode == 0, proc.stderr

    runtime_dir = bundle_root / "runtime"
    assert not (runtime_dir / "data" / "agents").exists()
    assert not (user_dir / "agents" / "fault-zeroing").exists()


def test_status_logs_and_stop_do_not_install_agents(tmp_path: Path):
    for command in ("status", "logs", "stop"):
        bundle_root = _make_bundle(tmp_path / command)
        proc = _run_deploy(bundle_root, command, env=_env_with_fake_docker(tmp_path / f"{command}-env"))

        assert proc.returncode == 0, proc.stderr

        assert not (bundle_root / "runtime" / "data" / "agents" / "fault-zeroing").exists()


def test_deploy_script_wires_admin_bootstrap_and_bundled_resource_steps():
    """The up/restart flow seeds the complete manifest after admin bootstrap."""
    script = DEPLOY_SCRIPT.read_text(encoding="utf-8")

    assert "initialize_super_admin" in script
    assert "/api/v1/auth/initialize" in script
    assert "IDEER_ADMIN_EMAIL:-super_admin@test.com" in script
    assert "IDEER_ADMIN_PASSWORD:-super_admin@test.com" not in script
    assert "install_admin_bundled_resources" in script
    assert "seed_bundled_resources.py" in script
    assert "bundled-resources.json" in script
    assert "--conflict-policy" in script
    assert "seed_custom_skill_owners.py" not in script
    assert "install_agent.py" not in script
    assert "install_srs_writing_agent.py" not in script
    assert "cleanup_legacy_shared_agent" not in script
    assert "find_super_admin_id" in script
    assert "install_bundled_agents" not in script
    assert "prepare_bundle 0" not in script


def _usage_text(script: str) -> str:
    """Return the usage() heredoc body (the first heredoc after usage() {)."""
    usage_start = script.index("usage() {")
    start = script.index("cat <<'EOF'", usage_start)
    end = script.index("\nEOF\n", start)
    return script[start:end]


def test_deploy_script_ships_no_plaintext_default_admin_password():
    """08-H3: usage and script body must not carry a plaintext default admin
    password; without IDEER_ADMIN_PASSWORD the password is generated randomly."""
    script = DEPLOY_SCRIPT.read_text(encoding="utf-8")
    usage = _usage_text(script)

    assert "default: super_admin@test.com" not in usage
    assert "super_admin@test.com /" not in usage
    assert "super_admin@test.com / super_admin@test.com" not in script
    assert "IDEER_ADMIN_PASSWORD:-super_admin@test.com" not in script
    # the admin password falls back to a generated random secret
    assert "IDEER_ADMIN_PASSWORD:-" in script
    assert "generate_secret" in script


def _install_fake_curl(env: dict[str, str], tmp_path: Path, status_code: str) -> Path:
    """Add a fake curl to the fake-docker bin dir.  Health checks succeed; the
    /initialize POST body is appended to a log file and `status_code` is
    reported as the HTTP status.  Supports ``--data @-`` (body from stdin),
    which is how deploy-intranet.sh keeps the payload out of argv (08-M11)."""
    bin_dir = Path(env["PATH"].split(":", 1)[0])
    log_path = tmp_path / "curl-calls.log"
    env["FAKE_CURL_LOG"] = str(log_path)
    env["FAKE_CURL_STATUS"] = status_code
    _write_executable(
        bin_dir / "curl",
        r"""#!/usr/bin/env sh
set -eu
body=""
method="GET"
print_code=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    -o) shift 2 ;;
    -w) print_code=1; shift 2 ;;
    -X) method="$2"; shift 2 ;;
    -H) shift 2 ;;
    --data) body="$2"; shift 2 ;;
    -*) shift ;;
    *) shift ;;
  esac
done
if [ "$body" = "@-" ]; then
  body="$(cat)"
fi
if [ -n "$body" ]; then
  printf '%s\n' "$body" >> "${FAKE_CURL_LOG:?}"
fi
if [ "$print_code" -eq 1 ]; then
  if [ "$method" = "POST" ]; then
    printf '%s' "${FAKE_CURL_STATUS:-201}"
  else
    printf '200'
  fi
fi
exit 0
""",
    )
    return log_path


def _posted_initialize_bodies(log_path: Path) -> list[dict]:
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_up_generates_random_admin_password_shown_once(tmp_path: Path):
    """08-H3: a fresh deployment creates the super admin with a random password,
    displayed exactly once and persisted only to a chmod-600 runtime file."""
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    log_path = _install_fake_curl(env, tmp_path, status_code="201")

    proc = _run_deploy(bundle_root, "--no-load", "up", env=env)

    # Bundled-resource seeding cannot run against the fake docker daemon and
    # aborts after admin initialization; assert the initialize contract itself.
    assert "initializing super admin account (super_admin@test.com)..." in proc.stdout
    assert "super admin account created" in proc.stdout
    posted = _posted_initialize_bodies(log_path)
    assert len(posted) == 1
    assert posted[0]["email"] == "super_admin@test.com"
    password = posted[0]["password"]
    assert password != "super_admin@test.com"
    assert re.fullmatch(r"[0-9a-f]{64}", password), password

    password_file = bundle_root / "runtime" / "data" / ".super-admin-password"
    assert password_file.is_file()
    assert password_file.read_text(encoding="utf-8").strip() == password
    assert password_file.stat().st_mode & 0o777 == 0o600

    # one-time display: the generated password appears exactly once on stdout,
    # so the routine per-run log lines never carry it
    assert proc.stdout.count(password) == 1


def test_up_does_not_persist_or_display_password_when_admin_exists(tmp_path: Path):
    """08-H3: re-runs against an initialized system (HTTP 409) must not display
    a password nor create a password file that does not match the real one."""
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    _install_fake_curl(env, tmp_path, status_code="409")

    proc = _run_deploy(bundle_root, "--no-load", "up", env=env)

    assert "super admin already exists; skipping" in proc.stdout
    assert "generated super admin password" not in proc.stdout
    assert not (bundle_root / "runtime" / "data" / ".super-admin-password").exists()


def test_up_uses_explicit_admin_password_without_persisting_or_displaying(tmp_path: Path):
    """An operator-supplied IDEER_ADMIN_PASSWORD is used as-is: no password file
    is written and the value never shows up in the deployment output."""
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    env["IDEER_ADMIN_PASSWORD"] = "operator-supplied-strong-pass"
    log_path = _install_fake_curl(env, tmp_path, status_code="201")

    proc = _run_deploy(bundle_root, "--no-load", "up", env=env)

    assert "super admin account created" in proc.stdout
    posted = _posted_initialize_bodies(log_path)
    assert len(posted) == 1
    assert posted[0]["password"] == "operator-supplied-strong-pass"
    assert not (bundle_root / "runtime" / "data" / ".super-admin-password").exists()
    assert "operator-supplied-strong-pass" not in proc.stdout


def test_up_uses_admin_password_from_env_intranet_without_persisting_or_displaying(tmp_path: Path):
    """An IDEER_ADMIN_PASSWORD line written into env.intranet (deployment-site
    configuration, e.g. prepared on a fresh machine before the first `up`)
    counts as an operator-supplied password: it initializes the super admin,
    is never re-persisted elsewhere, and never appears in the output."""
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    prepare = _run_deploy(bundle_root, "--no-load", "prepare", env=env)
    assert prepare.returncode == 0, prepare.stderr

    env_file = bundle_root / "env.intranet"
    with env_file.open("a", encoding="utf-8") as handle:
        handle.write("IDEER_ADMIN_PASSWORD=file-provided-strong-pass\n")
    log_path = _install_fake_curl(env, tmp_path, status_code="201")

    proc = _run_deploy(bundle_root, "--no-load", "up", env=env)

    assert "super admin account created" in proc.stdout
    posted = _posted_initialize_bodies(log_path)
    assert len(posted) == 1
    assert posted[0]["password"] == "file-provided-strong-pass"
    assert not (bundle_root / "runtime" / "data" / ".super-admin-password").exists()
    assert "file-provided-strong-pass" not in proc.stdout


def test_up_shell_environment_password_overrides_env_intranet_file(tmp_path: Path):
    """The shell environment keeps precedence over the env.intranet value."""
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    prepare = _run_deploy(bundle_root, "--no-load", "prepare", env=env)
    assert prepare.returncode == 0, prepare.stderr

    env_file = bundle_root / "env.intranet"
    with env_file.open("a", encoding="utf-8") as handle:
        handle.write("IDEER_ADMIN_PASSWORD=file-provided-strong-pass\n")
    env["IDEER_ADMIN_PASSWORD"] = "shell-environment-wins"
    log_path = _install_fake_curl(env, tmp_path, status_code="201")

    _run_deploy(bundle_root, "--no-load", "up", env=env)

    posted = _posted_initialize_bodies(log_path)
    assert len(posted) == 1
    assert posted[0]["password"] == "shell-environment-wins"
    assert "file-provided-strong-pass" not in log_path.read_text(encoding="utf-8")


def test_up_empty_env_intranet_password_falls_back_to_random(tmp_path: Path):
    """An empty IDEER_ADMIN_PASSWORD= line means "no override": the random
    generation path (one-time display + chmod-600 runtime file) still applies."""
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    prepare = _run_deploy(bundle_root, "--no-load", "prepare", env=env)
    assert prepare.returncode == 0, prepare.stderr

    env_file = bundle_root / "env.intranet"
    with env_file.open("a", encoding="utf-8") as handle:
        handle.write("IDEER_ADMIN_PASSWORD=\n")
    log_path = _install_fake_curl(env, tmp_path, status_code="201")

    _run_deploy(bundle_root, "--no-load", "up", env=env)

    posted = _posted_initialize_bodies(log_path)
    assert len(posted) == 1
    password = posted[0]["password"]
    assert re.fullmatch(r"[0-9a-f]{64}", password), password
    password_file = bundle_root / "runtime" / "data" / ".super-admin-password"
    assert password_file.is_file()
    assert password_file.read_text(encoding="utf-8").strip() == password


def test_up_initialize_body_survives_quotes_and_backslashes_in_password(tmp_path: Path):
    """08-M11: the initialize payload must stay valid JSON for any password.

    The body was previously interpolated raw into the JSON document, so an
    operator password containing a double quote or backslash produced an
    invalid request body and an opaque gateway error.  It must round-trip
    exactly, and travel via stdin (``--data @-``) rather than argv so it does
    not appear in the process list.
    """
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    password = 'he said "hi"\\bye'
    env["IDEER_ADMIN_PASSWORD"] = password
    log_path = _install_fake_curl(env, tmp_path, status_code="201")

    proc = _run_deploy(bundle_root, "--no-load", "up", env=env)

    assert "super admin account created" in proc.stdout, proc.stderr
    posted = _posted_initialize_bodies(log_path)
    assert len(posted) == 1
    assert posted[0] == {"email": "super_admin@test.com", "password": password}


def test_up_reads_env_values_without_executing_the_env_file(tmp_path: Path):
    """08-M2: env.intranet is Docker dotenv syntax and must never be sourced.

    The file carries secrets and lives in an operator-writable bundle
    directory. The deploy script must extract the few keys it needs
    line-by-line (the way deploy.sh reads UV_EXTRAS) instead of `. "$ENV_FILE"`:
    a command-substitution payload must not execute, an unbound variable
    reference must not abort the script under `set -u`, and real assignments
    (PORT) must still drive the health checks and admin initialization.
    """
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    bin_dir = Path(env["PATH"].split(":", 1)[0])
    url_log = tmp_path / "curl-urls.log"
    env["FAKE_URL_LOG"] = str(url_log)
    env["IDEER_ADMIN_EMAIL"] = "super_admin@test.com"
    env["IDEER_ADMIN_PASSWORD"] = "operator-supplied-strong-pass"
    _write_executable(
        bin_dir / "curl",
        r"""#!/usr/bin/env sh
set -eu
url=""
body=""
print_code=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    -o) shift 2 ;;
    -w) print_code=1; shift 2 ;;
    -X|-H) shift 2 ;;
    --data) body="$2"; shift 2 ;;
    -*) shift ;;
    *) url="$1"; shift ;;
  esac
done
if [ -n "$url" ]; then
  printf '%s\n' "$url" >> "${FAKE_URL_LOG:?}"
fi
if [ -n "$print_code" ] && [ "$print_code" -eq 1 ]; then
  printf '%s' "201"
fi
exit 0
""",
    )

    marker = tmp_path / "payload-ran"
    (bundle_root / "env.intranet").write_text(
        f"PORT=2999\nIDEER_PAYLOAD=$(touch {marker})\nIDEER_UNBOUND=$IDEER_UNDEFINED_VARIABLE_UNDER_SET_U\n",
        encoding="utf-8",
    )

    proc = _run_deploy(bundle_root, "--no-load", "up", env=env)

    # The pipeline consumed the real assignments: verify_services health-checked
    # and the admin initialize POST both targeted the env-file PORT.
    assert "initializing super admin account (super_admin@test.com)..." in proc.stdout, proc.stderr
    urls = url_log.read_text(encoding="utf-8").splitlines()
    assert "http://127.0.0.1:2999/health" in urls, urls
    assert "http://127.0.0.1:2999/api/v1/auth/setup-status" in urls, urls
    assert "http://127.0.0.1:2999/api/v1/auth/initialize" in urls, urls
    # ...while the payload lines stayed inert data:
    assert not marker.exists(), "the env file was sourced: the command-substitution payload executed"
    assert "unbound variable" not in proc.stderr, "the env file was sourced: `set -u` aborted on its unbound reference"


def test_failed_extraction_does_not_mint_the_version_marker(tmp_path: Path):
    """08-M3: a failed source extraction must fail loudly, not mint the marker.

    up/restart call prepare_bundle inside ``if !``, which suppresses errexit
    for the whole call tree, so a failed ``tar`` used to be swallowed and the
    ``.bundle-version`` marker was still written — later invocations then
    skipped re-extraction (marker matches) and kept deploying the broken or
    empty source tree until an operator removed source/ by hand.
    """
    bundle_root = _make_bundle(tmp_path)
    (bundle_root / "ideer-source-test.tar.gz").write_bytes(b"not-a-gzip-archive")
    env = _env_with_fake_docker(tmp_path)

    proc = _run_deploy(bundle_root, "--no-load", "up", env=env)

    assert proc.returncode != 0
    marker = bundle_root / "source" / ".bundle-version"
    assert not marker.exists(), "extract_source wrote the version marker although the source tar failed; the lying marker makes later runs skip re-extracting the broken tree (08-M3)"
    assert "failed to extract source archive" in proc.stderr, proc.stderr


def test_prepare_reuses_persisted_auth_secrets_when_env_file_is_recreated(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)

    first = _run_deploy(bundle_root, "prepare", env=env)
    assert first.returncode == 0, first.stderr
    runtime_dir = bundle_root / "runtime"
    better_secret = (runtime_dir / "data" / ".better-auth-secret").read_text(encoding="utf-8").strip()
    internal_token = (runtime_dir / "data" / ".internal-auth-token").read_text(encoding="utf-8").strip()
    (bundle_root / "env.intranet").unlink()

    second = _run_deploy(bundle_root, "prepare", env=env)

    assert second.returncode == 0, second.stderr
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert f"BETTER_AUTH_SECRET={better_secret}" in env_text
    assert f"IDEER_INTERNAL_AUTH_TOKEN={internal_token}" in env_text


def test_prepare_backfills_auth_secrets_into_existing_env_file(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    (bundle_root / "env.intranet").write_text(
        """PORT=3001
IDEER_GATEWAY_IMAGE=ideer-gateway:old
IDEER_FRONTEND_IMAGE=ideer-frontend:old
NGINX_IMAGE=nginx:alpine
""",
        encoding="utf-8",
    )

    first = _run_deploy(bundle_root, "prepare", env=env)
    second = _run_deploy(bundle_root, "prepare", env=env)

    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    runtime_dir = bundle_root / "runtime"
    better_secret = (runtime_dir / "data" / ".better-auth-secret").read_text(encoding="utf-8").strip()
    internal_token = (runtime_dir / "data" / ".internal-auth-token").read_text(encoding="utf-8").strip()
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "PORT=3001" in env_text
    assert "IDEER_GATEWAY_IMAGE=ideer-gateway:test" in env_text
    assert "IDEER_FRONTEND_IMAGE=ideer-frontend:test" in env_text
    assert "NGINX_IMAGE=nginx:1.31.2-alpine" in env_text
    assert f"BETTER_AUTH_SECRET={better_secret}" in env_text
    assert f"IDEER_INTERNAL_AUTH_TOKEN={internal_token}" in env_text
    assert env_text.count("BETTER_AUTH_SECRET=") == 1
    assert env_text.count("IDEER_INTERNAL_AUTH_TOKEN=") == 1


def test_prepare_preserves_custom_nginx_image_and_incremental_skips_nginx_upgrade(tmp_path: Path):
    custom_root = tmp_path / "custom"
    bundle_custom = _make_bundle(custom_root)
    env = _env_with_fake_docker(custom_root)
    (bundle_custom / "env.intranet").write_text(
        "PORT=3001\nNGINX_IMAGE=harbor.internal.com/nginx:1.29\n",
        encoding="utf-8",
    )
    proc = _run_deploy(bundle_custom, "prepare", env=env)
    assert proc.returncode == 0, proc.stderr
    assert "NGINX_IMAGE=harbor.internal.com/nginx:1.29" in (bundle_custom / "env.intranet").read_text(encoding="utf-8")

    inc_root = tmp_path / "incremental"
    bundle_inc = _make_bundle(inc_root)
    env_inc = _env_with_fake_docker(inc_root)
    (bundle_inc / "source").mkdir(parents=True, exist_ok=True)
    (bundle_inc / "bundle-manifest.json").write_text(
        json.dumps({"bundle_type": "incremental", "changed_images": ["gateway"]}),
        encoding="utf-8",
    )
    (bundle_inc / "env.intranet").write_text(
        "PORT=3001\nIDEER_GATEWAY_IMAGE=ideer-gateway:old\nNGINX_IMAGE=nginx:alpine\n",
        encoding="utf-8",
    )
    inc_script = f"""
set -euo pipefail
ENV_FILE='{bundle_inc}/env.intranet'
BUNDLE_MANIFEST='{bundle_inc}/bundle-manifest.json'
VERSION=test
DRY_RUN=0
log() {{ :; }}
run_cmd() {{ "$@"; }}
append_env_if_missing() {{ printf '%s=%s\\n' "$1" "$2" >> "$ENV_FILE"; }}
eval "$(sed -n '/^refresh_image_tags()/,/^}}/p' '{DEPLOY_SCRIPT}')"
refresh_image_tags
"""
    proc_inc = subprocess.run(["bash", "-c", inc_script], env=env_inc, capture_output=True, text=True, check=False)
    assert proc_inc.returncode == 0, proc_inc.stderr
    assert "NGINX_IMAGE=nginx:alpine" in (bundle_inc / "env.intranet").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("env_intranet", "runtime_dotenv", "shell_value", "expected"),
    [
        ("", "", None, "nginx"),
        ("", "AUTH_TRUSTED_PROXIES=10.0.0.0/8,edge-proxy\n", None, "10.0.0.0/8,edge-proxy"),
        ("AUTH_TRUSTED_PROXIES=192.168.0.0/16\n", "AUTH_TRUSTED_PROXIES=10.0.0.0/8\n", None, "192.168.0.0/16"),
        ("AUTH_TRUSTED_PROXIES=192.168.0.0/16\n", "AUTH_TRUSTED_PROXIES=10.0.0.0/8\n", "172.16.0.1", "172.16.0.1"),
    ],
    ids=["default-nginx", "runtime-dotenv-wins-over-default", "env-intranet-wins-over-runtime-dotenv", "shell-wins-over-all"],
)
def test_deploy_intranet_compose_bridges_auth_trusted_proxies_from_runtime_dotenv(tmp_path: Path, env_intranet: str, runtime_dotenv: str, shell_value: str | None, expected: str):
    """deploy-intranet.sh must bridge runtime/.env AUTH_TRUSTED_PROXIES so Compose does not clobber it."""
    from support.compose import DOCKER

    if DOCKER is None:
        pytest.skip("docker compose unavailable")

    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    env.pop("AUTH_TRUSTED_PROXIES", None)
    prep = _run_deploy(bundle_root, "prepare", env=env)
    assert prep.returncode == 0, prep.stderr

    runtime_env_path = bundle_root / "runtime" / ".env"
    runtime_env_path.write_text(runtime_dotenv, encoding="utf-8")
    if env_intranet:
        with (bundle_root / "env.intranet").open("a", encoding="utf-8") as handle:
            handle.write("\n" + env_intranet)

    rendered = tmp_path / "rendered.json"
    probe_env = {k: v for k, v in env.items() if k != "AUTH_TRUSTED_PROXIES"}
    if shell_value is not None:
        probe_env["AUTH_TRUSTED_PROXIES"] = shell_value

    script_body = f"""
set -euo pipefail
BUNDLE_ROOT='{bundle_root}'
ENV_FILE='{bundle_root}/env.intranet'
SOURCE_DIR='{bundle_root}/source'
RUNTIME_DIR='{bundle_root}/runtime'
COMPOSE_FILE='{REPO_ROOT}/docker/docker-compose.intranet.yaml'
VERSION=test
DRY_RUN=0
log() {{ :; }}
run_cmd() {{ "$@"; }}
detect_sandbox_mode() {{ echo local; }}
docker() {{ command '{DOCKER}' "$@"; }}
env_value() {{
    local key="$1" default="${{2:-}}" val=""
    [ -f "$ENV_FILE" ] && val="$(grep -E "^${{key}}=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
    [ -n "$val" ] && printf '%s' "$val" || printf '%s' "$default"
}}
eval "$(sed -n '/^load_auth_trusted_proxies_from_runtime_env()/,/^}}/p' '{DEPLOY_SCRIPT}')"
eval "$(sed -n '/^compose_cmd()/,/^}}/p' '{DEPLOY_SCRIPT}')"
compose_cmd config --format json > '{rendered}'
"""
    proc = subprocess.run(["bash", "-c", script_body], env=probe_env, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(rendered.read_text(encoding="utf-8"))
    assert doc["services"]["gateway"]["environment"]["AUTH_TRUSTED_PROXIES"] == expected


def test_prepare_reports_missing_seed_source_with_actionable_error(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path, include_frontend_env=False)

    proc = _run_deploy(bundle_root, "prepare", env=_env_with_fake_docker(tmp_path))

    assert proc.returncode != 0
    assert "missing seed source:" in proc.stderr
    assert "frontend/.env.example" in proc.stderr


def test_package_script_documents_runtime_contract_and_excludes_local_artifacts():
    script = PACKAGE_SCRIPT.read_text(encoding="utf-8")

    assert "--exclude='frontend/.env'" in script
    assert "--exclude='frontend/test-results'" in script
    assert "--exclude='frontend/playwright-report'" in script
    assert "--exclude='frontend/tsconfig.tsbuildinfo'" in script
    assert "--exclude='backend/.ruff_cache'" in script
    assert "deploy-intranet.sh" in script
    assert ".env.intranet" in script


def test_package_source_archive_includes_runtime_seed_templates(tmp_path: Path):
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)

    proc = subprocess.run(
        [
            "bash",
            str(PACKAGE_SCRIPT),
            "--version",
            "test",
            "--output-dir",
            str(output_dir),
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr

    with tarfile.open(output_dir / "ideer-source-test.tar.gz", "r:gz") as tar:
        names = set(tar.getnames())

    assert ".env.example" in names
    assert "config.example.yaml" in names
    assert "extensions_config.example.json" in names
    assert "frontend/.env.example" in names
    assert "frontend/.env" not in names
    assert "docker/ragflow/.env" not in names
    assert "docker/ragflow/.env.example" in names
    assert "resources/workflows/fault-zeroing.yaml" in names
    assert "bundled-resources.json" in names
    assert "scripts/seed_bundled_resources.py" in names
    assert "resources/skills/fault-zeroing/templates/corrective_actions.schema.json" in names
    assert not (output_dir / "docker-compose.intranet.yaml").exists()
    assert not (output_dir / "env.intranet.example").exists()

    manifest = (output_dir / "MANIFEST.txt").read_text(encoding="utf-8")
    sha256sums = (output_dir / "SHA256SUMS").read_text(encoding="utf-8")
    assert "- docker-compose.intranet.yaml" not in manifest
    assert "env.intranet.example" not in manifest
    assert "docker-compose.intranet.yaml" not in sha256sums
    assert "env.intranet.example" not in sha256sums


def test_package_script_fails_when_skills_manifest_skill_missing(tmp_path: Path):
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)

    proc = subprocess.run(
        [
            "bash",
            str(PACKAGE_SCRIPT),
            "--version",
            "test",
            "--output-dir",
            str(output_dir),
            "--skills-manifest",
            "fault-zeroing,definitely-missing-skill",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode != 0
    assert "skills-manifest lists missing custom skill" in proc.stderr
    assert "definitely-missing-skill" in proc.stderr


def test_package_manifest_records_custom_skills_and_exclusion(tmp_path: Path):
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)

    proc = subprocess.run(
        [
            "bash",
            str(PACKAGE_SCRIPT),
            "--version",
            "test",
            "--output-dir",
            str(output_dir),
            "--skills-manifest",
            "fault-zeroing",
            "--exclude-skills",
            "fault-zeroing",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr

    assert "both in --skills-manifest and --exclude-skills" in proc.stdout

    manifest = (output_dir / "MANIFEST.txt").read_text(encoding="utf-8")
    assert "Custom Skills (resources/skills bundled in the source archive):" in manifest
    assert "Excluded: fault-zeroing" in manifest
    assert "  - fault-zeroing" not in manifest

    with tarfile.open(output_dir / "ideer-source-test.tar.gz", "r:gz") as tar:
        names = set(tar.getnames())
    assert "resources/skills/fault-zeroing/SKILL.md" not in names


def test_intranet_compose_uses_runtime_env_contract_and_internal_token():
    compose = COMPOSE_FILE.read_text(encoding="utf-8")

    assert "${IDEER_FRONTEND_ENV_FILE:?IDEER_FRONTEND_ENV_FILE must be set}" in compose
    assert "${IDEER_ENV_FILE:?IDEER_ENV_FILE must be set}" in compose
    assert "IDEER_INTERNAL_AUTH_TOKEN=${IDEER_INTERNAL_AUTH_TOKEN}" in compose


def test_intranet_gateway_startup_does_not_sync_dependencies():
    compose = COMPOSE_FILE.read_text(encoding="utf-8")

    assert "uv run --no-sync uvicorn app.gateway.app:app" in compose


def test_intranet_runbook_points_frontend_env_to_runtime_file():
    guide = GUIDE_FILE.read_text(encoding="utf-8")

    assert "runtime/frontend.env" in guide
    assert "脚本所在目录" in guide
    assert "find runtime -maxdepth 4 -type f | sort" in guide
    assert "ls runtime/data" not in guide
    assert "source/docker/docker-compose.intranet.yaml" in guide
    assert "docker-compose.intranet.yaml\n" not in guide
    assert "env.intranet.example" not in guide
    assert "frontend` 启动失败：确认 `frontend/.env` 存在" not in guide
    assert "登录后无法进入主页" in guide
    assert "frontend is healthy: http://127.0.0.1:2026/" in guide
    assert "curl -fsS http://127.0.0.1:2026/" in guide


def test_check_script_uses_bundle_version_images_and_runtime_env_contract(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    (bundle_root / "config.intranet.yaml").write_text(
        "models: []\n",
        encoding="utf-8",
    )
    (bundle_root / "env.intranet").write_text(
        "PORT=2026\nIDEER_GATEWAY_IMAGE=ideer-gateway:test\n",
        encoding="utf-8",
    )

    proc = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        cwd=bundle_root,
        env=_env_with_fake_docker(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr

    out = proc.stdout
    assert "ideer-gateway:test" in out
    assert "ideer-frontend:test" in out
    assert "nginx:1.31.2-alpine" in out
    assert "ideer-gateway:latest" not in out
    assert "env.intranet" in out
    assert "docker/.env.intranet" not in out
    assert "Port 2026" in out
    assert "PASSED" in out


def test_check_script_warns_when_env_file_is_missing(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    (bundle_root / "config.intranet.yaml").write_text(
        "models: []\n",
        encoding="utf-8",
    )

    proc = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        cwd=bundle_root,
        env=_env_with_fake_docker(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr

    assert "env.intranet" in proc.stdout
    assert "prepare" in proc.stdout


def test_guide_documents_bundled_agent_and_workflow_hooks():
    guide = GUIDE_FILE.read_text(encoding="utf-8")

    assert "installing bundled resources for super admin" in guide
    assert "agents_api" in guide
    assert "officecli" in guide
    assert "bundled-resources.json" in guide
    assert "seed" in guide
    assert "super_admin@test.com" in guide
    assert "公开" in guide
    assert "超级管理员的公开资源" in guide


def _signature_annotations(tree: ast.AST):
    for node in tree.body:
        # Module-level variable annotations are evaluated at import time;
        # function-local ones are not (PEP 526).
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            yield node.annotation
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
                if arg.annotation is not None:
                    yield arg.annotation
            if node.returns is not None:
                yield node.returns


def test_installer_scripts_remain_python36_parseable() -> None:
    """Bundled-agent installers run with the HOST python3, which on older
    intranet servers (e.g. CentOS 7) is 3.6. They must not use 3.7+ syntax:
    walrus, the future-annotations import, PEP 604 unions, or builtin generic
    annotations, nor the 3.7+ subprocess.run(capture_output=) parameter."""
    for script in (INSTALL_AGENT_SCRIPT, INSTALL_SRS_SCRIPT):
        source = script.read_text(encoding="utf-8")
        ast.parse(source, filename=str(script), feature_version=(3, 6))
        assert "from __future__ import annotations" not in source
        assert ":=" not in source
        tree = ast.parse(source, filename=str(script))
        for annotation in _signature_annotations(tree):
            assert not isinstance(annotation, ast.BinOp), f"{script}: PEP 604 union in annotation"
            if isinstance(annotation, ast.Subscript):
                assert not isinstance(annotation.value, ast.Name) or annotation.value.id not in (
                    "list",
                    "dict",
                    "tuple",
                    "set",
                ), f"{script}: builtin generic annotation"

    srs_source = INSTALL_SRS_SCRIPT.read_text(encoding="utf-8")
    assert "capture_output" not in srs_source
    assert "stdout=subprocess.PIPE" in srs_source


def test_upgrade_refreshes_env_image_tags_and_reextracts_source(tmp_path: Path):
    """Re-running prepare with a new bundle version must switch env.intranet to
    the new image tags and replace the extracted source tree (C0)."""
    bundle_root = _make_bundle(tmp_path, version="v1")
    env = _env_with_fake_docker(tmp_path)

    first = _run_deploy(bundle_root, "prepare", env=env, version="v1")
    assert first.returncode == 0, first.stderr
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_GATEWAY_IMAGE=ideer-gateway:v1" in env_text
    assert "IDEER_FRONTEND_IMAGE=ideer-frontend:v1" in env_text
    assert (bundle_root / "source" / ".bundle-version").read_text(encoding="utf-8").strip() == "v1"

    source_input = tmp_path / "source-input"
    (source_input / "frontend" / "version-marker.txt").write_text("v2\n", encoding="utf-8")
    with tarfile.open(bundle_root / "ideer-source-v2.tar.gz", "w:gz") as tar:
        for child in source_input.iterdir():
            tar.add(child, arcname=child.name)
    (bundle_root / "ideer-images-v2.tar").write_text("fake images v2\n", encoding="utf-8")

    second = _run_deploy(bundle_root, "prepare", env=env, version="v2")
    assert second.returncode == 0, second.stderr
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_GATEWAY_IMAGE=ideer-gateway:v2" in env_text
    assert "IDEER_FRONTEND_IMAGE=ideer-frontend:v2" in env_text
    assert (bundle_root / "source" / ".bundle-version").read_text(encoding="utf-8").strip() == "v2"
    assert (bundle_root / "source" / "frontend" / "version-marker.txt").read_text(encoding="utf-8").strip() == "v2"


def test_upgrade_preserves_custom_image_values(tmp_path: Path):
    """Image tags that do not look like a bundle image (custom registry) must
    survive prepare untouched."""
    bundle_root = _make_bundle(tmp_path)
    (bundle_root / "env.intranet").write_text(
        "IDEER_GATEWAY_IMAGE=harbor.internal.com/ideer/gateway:custom\n",
        encoding="utf-8",
    )

    proc = _run_deploy(bundle_root, "prepare", env=_env_with_fake_docker(tmp_path))

    assert proc.returncode == 0, proc.stderr

    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_GATEWAY_IMAGE=harbor.internal.com/ideer/gateway:custom" in env_text
    assert "ideer-gateway:test" not in env_text


def _prune_env(tmp_path: Path, env: dict[str, str], versions: list[str]) -> dict[str, str]:
    images = []
    for v in versions:
        images += [f"ideer-gateway:{v}", f"ideer-frontend:{v}"]
    images += ["nginx:1.31.2-alpine", "ideer-sandbox:v1", "ideer-sandbox:v2"]
    env["FAKE_DOCKER_IMAGES"] = "\n".join(images)
    env["FAKE_DOCKER_LOG"] = str(tmp_path / "docker-calls.log")
    (tmp_path / "docker-calls.log").write_text("", encoding="utf-8")
    return env


def test_prune_old_removes_only_stale_gateway_and_frontend_tags(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path, version="v4")
    env = _prune_env(tmp_path, _env_with_fake_docker(tmp_path), ["v1", "v2", "v3", "v4"])

    proc = _run_deploy(bundle_root, "prune-old", env=env, version="v4")

    assert proc.returncode == 0, proc.stderr

    out = proc.stdout
    assert "removing old image: ideer-gateway:v1" in out
    assert "removing old image: ideer-frontend:v1" in out
    assert "removing old image: ideer-gateway:v2" not in out
    assert "removing old image: ideer-frontend:v2" not in out
    assert "removing old image: ideer-sandbox" not in out
    assert "removing old image: nginx" not in out
    assert "image pruning complete" in out

    calls = (tmp_path / "docker-calls.log").read_text(encoding="utf-8")
    assert "rm ideer-gateway:v1" in calls
    assert "rm ideer-frontend:v1" in calls
    assert "ideer-gateway:v2" not in calls
    assert "ideer-sandbox" not in calls
    assert "nginx" not in calls


def test_prune_old_dry_run_previews_without_removing(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path, version="v4")
    env = _prune_env(tmp_path, _env_with_fake_docker(tmp_path), ["v1", "v2", "v3", "v4"])

    prepared = _run_deploy(bundle_root, "prepare", env=env, version="v4")
    assert prepared.returncode == 0, prepared.stderr
    log = (tmp_path / "docker-calls.log").read_text(encoding="utf-8")

    dry = _run_deploy(bundle_root, "--dry-run", "prune-old", env=env, version="v4")

    assert dry.returncode == 0, dry.stderr
    assert "[dry-run] docker image rm ideer-gateway:v1" in dry.stdout
    assert (tmp_path / "docker-calls.log").read_text(encoding="utf-8") == log


def test_prune_old_rejects_invalid_keep_versions(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)

    proc = _run_deploy(bundle_root, "--keep-versions", "abc", "prune-old", env=env)

    assert proc.returncode != 0
    assert "--keep-versions must be a non-negative integer" in proc.stderr


def test_prune_old_keep_zero_removes_all_but_current(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path, version="v4")
    env = _prune_env(tmp_path, _env_with_fake_docker(tmp_path), ["v1", "v2", "v3", "v4"])

    proc = _run_deploy(bundle_root, "--keep-versions", "0", "prune-old", env=env, version="v4")

    assert proc.returncode == 0, proc.stderr

    out = proc.stdout
    assert "removing old image: ideer-gateway:v1" in out
    assert "removing old image: ideer-gateway:v3" in out
    assert "removing old image: ideer-gateway:v4" not in out


def test_load_reuses_local_sandbox_tag_for_incremental_bundle(tmp_path: Path):
    """When the versioned sandbox tag is absent (incremental bundle), deploy
    must retag a locally present ideer-sandbox:* and warn."""
    bundle_root = _make_bundle(tmp_path, version="v2")
    env = _env_with_fake_docker(tmp_path)
    env["FAKE_DOCKER_IMAGES"] = "\n".join(["ideer-gateway:v2", "ideer-frontend:v2", "nginx:1.31.2-alpine", "ideer-sandbox:v1"])
    env["FAKE_DOCKER_INSPECTABLE"] = "ideer-gateway:v2\nideer-frontend:v2\nnginx:1.31.2-alpine\nideer-sandbox:v1"

    proc = _run_deploy(bundle_root, "load", env=env, version="v2")

    assert proc.returncode == 0, proc.stderr

    assert "retagging local ideer-sandbox:v1" in proc.stdout
    assert "reusing local ideer-sandbox:v1" in proc.stderr


def test_package_incremental_bundle_saves_only_gateway_and_frontend(tmp_path: Path):
    output_dir = tmp_path / "bundle"
    base_dir = tmp_path / "base"
    base_dir.mkdir()
    (base_dir / "wheels").mkdir()
    (base_dir / "bundle-manifest.json").write_text(
        '{"version":"v1","components":{"gateway":"old","frontend":"old"},"source_files":{},"source_roots":[]}',
        encoding="utf-8",
    )
    env = _env_with_fake_docker(tmp_path)

    proc = subprocess.run(
        [
            "bash",
            str(PACKAGE_SCRIPT),
            "--version",
            "v2",
            "--output-dir",
            str(output_dir),
            "--incremental",
            "--incremental-from",
            str(base_dir),
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr

    save_line = [line for line in proc.stdout.splitlines() if line.startswith("FAKE-SAVE:")]
    assert save_line, proc.stdout
    saved = save_line[0]
    assert "ideer-gateway:v2" in saved
    assert "ideer-frontend:v2" in saved
    assert "nginx:1.31.2-alpine" not in saved
    assert "ideer-sandbox" not in saved

    manifest = (output_dir / "MANIFEST.txt").read_text(encoding="utf-8")
    assert "Bundle type: incremental" in manifest
    assert "Incremental from: v1" in manifest
    assert "not included" in manifest
    assert "Incremental bundles are for upgrading an existing deployment only" in manifest

    manifest_data = json.loads((output_dir / "bundle-manifest.json").read_text(encoding="utf-8"))
    assert "docker/ragflow/.env" not in manifest_data["source_files"]


def test_manifest_helper_excludes_local_env_files(tmp_path: Path):
    """Incremental manifests never record a machine-local ".env" file wherever
    it lives (docker/ragflow/.env may hold real credentials on a build machine);
    tracked *.env.example seed templates stay bundled."""
    root = tmp_path / "root"
    (root / "docker" / "ragflow").mkdir(parents=True)
    (root / "frontend").mkdir(parents=True)
    (root / "docker" / "ragflow" / ".env").write_text("MYSQL_ROOT_PASSWORD=secret\n", encoding="utf-8")
    (root / "docker" / ".env").write_text("COMPOSE_PROJECT_NAME=ideer\n", encoding="utf-8")
    (root / "frontend" / ".env").write_text("VITE_API_BASE=http://localhost\n", encoding="utf-8")
    (root / "frontend" / ".env.example").write_text("# template\n", encoding="utf-8")
    (root / "docker" / "ragflow" / ".env.example").write_text("# template\n", encoding="utf-8")
    (root / "docker" / "keep.txt").write_text("keep\n", encoding="utf-8")

    output = tmp_path / "manifest.json"
    proc = subprocess.run(
        ["python3", str(MANIFEST_SCRIPT), "snapshot", "--root", str(root), "--output", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr

    source_files = json.loads(output.read_text(encoding="utf-8"))["source_files"]
    assert "docker/ragflow/.env" not in source_files
    assert "docker/.env" not in source_files
    assert "frontend/.env" not in source_files
    assert "docker/ragflow/.env.example" in source_files
    assert "frontend/.env.example" in source_files
    assert "docker/keep.txt" in source_files


def test_package_full_bundle_manifest_marks_bundle_type_full(tmp_path: Path):
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)

    proc = subprocess.run(
        [
            "bash",
            str(PACKAGE_SCRIPT),
            "--version",
            "test",
            "--output-dir",
            str(output_dir),
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr

    manifest = (output_dir / "MANIFEST.txt").read_text(encoding="utf-8")
    assert "Bundle type: full" in manifest
    assert "Bundle type: incremental" not in manifest
    assert "Incremental bundles are for upgrading an existing deployment only" not in manifest


def test_manifest_helper_builds_source_delta_and_deletion_list(tmp_path: Path):
    base = tmp_path / "base"
    current = tmp_path / "current"
    base.mkdir()
    current.mkdir()
    (base / "keep.txt").write_text("same\n", encoding="utf-8")
    (base / "change.txt").write_text("old\n", encoding="utf-8")
    (base / "delete.txt").write_text("gone\n", encoding="utf-8")
    (current / "keep.txt").write_text("same\n", encoding="utf-8")
    (current / "change.txt").write_text("new\n", encoding="utf-8")
    (current / "add.txt").write_text("new file\n", encoding="utf-8")

    base_manifest = tmp_path / "base.json"
    current_manifest = tmp_path / "current.json"
    delta = tmp_path / "delta.tar.gz"
    deleted = tmp_path / "deleted.txt"
    for root, output in ((base, base_manifest), (current, current_manifest)):
        proc = subprocess.run(
            ["python3", str(MANIFEST_SCRIPT), "snapshot", "--root", str(root), "--output", str(output)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr

    proc = subprocess.run(
        [
            "python3",
            str(MANIFEST_SCRIPT),
            "delta",
            "--root",
            str(current),
            "--base",
            str(base_manifest),
            "--manifest",
            str(current_manifest),
            "--archive",
            str(delta),
            "--deleted",
            str(deleted),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr

    assert deleted.read_text(encoding="utf-8").splitlines() == ["delete.txt"]
    with tarfile.open(delta, "r:gz") as tar:
        assert set(tar.getnames()) == {"add.txt", "change.txt"}


def test_manifest_helper_applies_delta_and_verifies_result(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "old.txt").write_text("old\n", encoding="utf-8")
    base_manifest = tmp_path / "base.json"
    current_manifest = tmp_path / "current.json"
    delta = tmp_path / "delta.tar.gz"
    deleted = tmp_path / "deleted.txt"
    subprocess.run(["python3", str(MANIFEST_SCRIPT), "snapshot", "--root", str(root), "--output", str(base_manifest)], check=True)
    (root / "new.txt").write_text("new\n", encoding="utf-8")
    (root / "old.txt").unlink()
    subprocess.run(
        ["python3", str(MANIFEST_SCRIPT), "delta", "--root", str(root), "--base", str(base_manifest), "--manifest", str(current_manifest), "--archive", str(delta), "--deleted", str(deleted)],
        check=True,
    )
    (root / "old.txt").write_text("old\n", encoding="utf-8")
    (root / "new.txt").unlink()
    proc = subprocess.run(["python3", str(MANIFEST_SCRIPT), "apply", "--root", str(root), "--archive", str(delta), "--deleted", str(deleted), "--manifest", str(current_manifest)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr

    assert not (root / "old.txt").exists()
    assert (root / "new.txt").read_text(encoding="utf-8") == "new\n"


def test_manifest_helper_keeps_root_unchanged_when_verification_fails(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "old.txt").write_text("old\n", encoding="utf-8")
    archive = tmp_path / "delta.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        changed = tmp_path / "changed.txt"
        changed.write_text("changed\n", encoding="utf-8")
        tar.add(changed, arcname="old.txt")
    deleted = tmp_path / "deleted.txt"
    deleted.write_text("", encoding="utf-8")
    manifest = tmp_path / "bad.json"
    manifest.write_text('{"source_files":{"old.txt":"sha256:invalid"}}\n', encoding="utf-8")
    proc = subprocess.run(["python3", str(MANIFEST_SCRIPT), "apply", "--root", str(root), "--archive", str(archive), "--deleted", str(deleted), "--manifest", str(manifest)], capture_output=True, text=True)
    assert proc.returncode != 0
    assert (root / "old.txt").read_text(encoding="utf-8") == "old\n"


def test_compose_invocation_appends_dood_overlay_only_for_aio_sandbox_mode(tmp_path: Path):
    """The base intranet compose carries no Docker socket; the opt-in DooD overlay must be appended only when the runtime config selects the AIO provider (issue 08-H2)."""
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    bin_dir = Path(env["PATH"].split(":", 1)[0])
    compose_log = tmp_path / "compose-invocations.log"
    _write_executable(
        bin_dir / "docker",
        f"""#!/usr/bin/env sh
set -eu
if [ "$1" = "--version" ] || [ "$1" = "-v" ]; then
  echo "Docker version 28.0.0, build fake"
  exit 0
fi
if [ "$1" = "version" ]; then
  echo "28.0.0"
  exit 0
fi
if [ "$1" = "compose" ] && [ "${{2:-}}" = "version" ]; then
  exit 0
fi
if [ "$1" = "compose" ]; then
  shift
  printf '%s\\n' "$*" >> "{compose_log}"
  exit 0
fi
if [ "$1" = "info" ]; then
  if [ "${{2:-}}" = "--format" ]; then
    case "${{3:-}}" in
      *Architecture*) echo "x86_64"; exit 0 ;;
      *ServerVersion*) echo "28.0.0"; exit 0 ;;
    esac
  fi
  exit 0
fi
if [ "$1" = "image" ]; then
  shift
  case "$1" in
    inspect) exit 1 ;;
    *) exit 0 ;;
  esac
fi
echo "unexpected docker invocation: $*" >&2
exit 99
""",
    )

    # Default seeded runtime config uses the local sandbox provider.
    proc = _run_deploy(bundle_root, "status", env=env)
    assert proc.returncode == 0, proc.stderr

    local_invocations = compose_log.read_text(encoding="utf-8")
    assert "docker-compose.intranet.yaml" in local_invocations
    assert "docker-compose.dood.yaml" not in local_invocations

    # Opt into the AIO sandbox provider in the runtime config.
    config = bundle_root / "runtime" / "config.yaml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "deerflow.sandbox.local.local_sandbox_provider:LocalSandboxProvider",
            "deerflow.community.aio_sandbox:AioSandboxProvider",
        ),
        encoding="utf-8",
    )
    compose_log.unlink()
    proc = _run_deploy(bundle_root, "status", env=env)
    assert proc.returncode == 0, proc.stderr

    aio_invocations = compose_log.read_text(encoding="utf-8")
    assert "docker-compose.intranet.yaml" in aio_invocations
    assert "docker-compose.dood.yaml" in aio_invocations
    assert "sandbox mode: aio" in proc.stdout


def test_package_exclude_skills_warning_fires_for_preinstall_conflict(tmp_path: Path, monkeypatch):
    """08-L1: the preinstall/--exclude-skills conflict warning must be reachable.

    EXCLUDED_SKILLS was only split from --exclude-skills during the pack phase
    (step 6/7), so the conflict warning in the preinstall validation always
    tested an empty array and never fired.
    """
    skill = "officecli"
    bundled = (REPO_ROOT / "bundled-skills.txt").read_text(encoding="utf-8")
    assert re.search(rf"^\s*{re.escape(skill)}\b", bundled, re.MULTILINE), "fixture skill must be on the preinstall list"
    assert (REPO_ROOT / "resources" / "skills" / skill).is_dir()

    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)

    proc = subprocess.run(
        [
            "bash",
            str(PACKAGE_SCRIPT),
            "--version",
            "test",
            "--output-dir",
            str(output_dir),
            "--exclude-skills",
            skill,
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr

    assert f"warning: skill '{skill}' is both preinstall-listed and --exclude-skills; exclusion wins" in proc.stdout
    with tarfile.open(output_dir / "ideer-source-test.tar.gz", "r:gz") as tar:
        names = set(tar.getnames())
    assert f"resources/skills/{skill}" not in names, "the excluded skill must not enter the source archive"


# ── Custom sandbox image + pinned offline wheels (item 7 / T3-T1) ──────

SANDBOX_DOCKERFILE = REPO_ROOT / "docker" / "sandbox" / "Dockerfile"
DEFAULT_SANDBOX_BASE_IMAGE = "enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox:1.11.0"
PINNED_RUNTIME_DEPS = (
    "pandas==2.3.3",
    "numpy==2.2.6",
    "openpyxl==3.1.5",
    "python-dateutil==2.9.0.post0",
    "six==1.17.0",
    "pytz==2026.6",
    "tzdata==2026.2",
    "duckdb==1.5.2",
    "python-pptx==1.0.2",
    "pillow==12.3.0",
    # #260 (P0-12): offline skill runtime deps for all 62 bundled skills.
    "python-docx==1.2.0",
    "defusedxml==0.7.1",
    "lxml==6.2.1",
    "pypdf==7.4.2",
    "pdfplumber==0.11.10",
    "pdf2image==1.17.1",
    "pyyaml==6.0.5",
)
EXPECTED_WHEEL_RECIPE = "linux/amd64|3.12|" + ",".join(PINNED_RUNTIME_DEPS)
SANDBOX_OCR_NPM_VERSION = "1.15.6"
SANDBOX_OFFLINE_IMPORTS = (
    "pandas",
    "numpy",
    "openpyxl",
    "dateutil",
    "six",
    "pytz",
    "tzdata",
    "duckdb",
    "pptx",
    "PIL",
    "docx",
    "defusedxml",
    "lxml",
    "pypdf",
    "pdfplumber",
    "pdf2image",
    "yaml",
)
SANDBOX_OFFLINE_CLIS = ("soffice", "pdftoppm", "pandoc", "qpdf", "ocr", "node")


def _run_package(output_dir: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "bash",
            str(PACKAGE_SCRIPT),
            "--version",
            "test",
            "--output-dir",
            str(output_dir),
            *args,
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_sandbox_dockerfile_pins_runtime_dependencies_and_keeps_upstream_entrypoint() -> None:
    dockerfile = SANDBOX_DOCKERFILE.read_text(encoding="utf-8")
    active_lines = [line.strip() for line in dockerfile.splitlines() if line.strip() and not line.strip().startswith("#")]

    assert f"ARG SANDBOX_BASE_IMAGE={DEFAULT_SANDBOX_BASE_IMAGE}" in dockerfile
    assert "FROM ${SANDBOX_BASE_IMAGE}" in dockerfile
    assert "USER root" in dockerfile
    assert "--no-cache-dir" in dockerfile
    assert "--only-binary=:all:" in dockerfile
    assert "python -m pip install" in dockerfile
    for pin in PINNED_RUNTIME_DEPS:
        assert pin in dockerfile, f"Dockerfile is missing pinned dependency {pin}"
    assert "import pandas, numpy, openpyxl" in dockerfile
    assert "pandas.__version__, numpy.__version__, openpyxl.__version__" in dockerfile
    # #260 (P0-12): every offline skill runtime dep / CLI is baked into the
    # image and proven by a build-time check, not installed at runtime.
    for name in SANDBOX_OFFLINE_IMPORTS:
        assert any(f"import {name}" in line or f", {name}" in line for line in dockerfile.splitlines()), f"Dockerfile import check missing {name}"
    assert "libreoffice-writer" in dockerfile
    assert "libreoffice-calc" in dockerfile
    assert "libreoffice-impress" in dockerfile
    assert "poppler-utils" in dockerfile
    assert "pandoc" in dockerfile
    assert "qpdf" in dockerfile
    assert f"ARG OCR_NPM_VERSION={SANDBOX_OCR_NPM_VERSION}" in dockerfile
    assert "ENV OCR_NO_UPDATE=1" in dockerfile
    assert "npm install -g" in dockerfile
    assert "@alibaba-group/open-code-review@${OCR_NPM_VERSION}" in dockerfile
    for cli in SANDBOX_OFFLINE_CLIS:
        assert cli in dockerfile, f"Dockerfile CLI check missing {cli}"
    assert "soffice --version" in dockerfile
    assert "pdftoppm -v" in dockerfile
    assert "pandoc --version" in dockerfile
    assert "qpdf --version" in dockerfile
    assert "ocr --version" in dockerfile
    assert "node --version" in dockerfile
    assert not any(line.startswith(("ENTRYPOINT", "CMD")) for line in active_lines), "custom sandbox image must keep the upstream AIO startup command"


def test_bundled_skills_offline_preset_keeps_all_62_skills() -> None:
    # #260 acceptance: full bundling, zero skills dropped from the preset.
    skills: list[str] = []
    for line in (REPO_ROOT / "bundled-skills.txt").read_text(encoding="utf-8").splitlines():
        name = line.split("#", 1)[0].strip()
        if name:
            skills.append(name)
    assert len(skills) == 62, f"expected 62 offline bundled skills, got {len(skills)}: {skills}"
    assert len(set(skills)) == 62, "bundled-skills.txt must not repeat a skill"
    for required in (
        "wps-gongwen",
        "anthropic-docx",
        "anthropic-pdf",
        "anthropic-pptx",
        "anthropic-xlsx",
        "open-code-review",
        "open-code-review-delegate",
        "skill-creator",
        "data-analysis",
        "data-report",
    ):
        assert required in skills, f"offline preset dropped {required}"


def test_package_full_bundle_builds_pinned_sandbox_image(tmp_path: Path) -> None:
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    docker_log = tmp_path / "docker-calls.log"
    pip_log = tmp_path / "pip-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)
    env["FAKE_PIP_LOG"] = str(pip_log)

    proc = _run_package(output_dir, env)

    assert proc.returncode == 0, proc.stderr

    docker_calls = docker_log.read_text(encoding="utf-8").splitlines()
    sandbox_builds = [line for line in docker_calls if line.startswith("build ") and "SANDBOX_BASE_IMAGE=" in line]
    assert len(sandbox_builds) == 1, docker_calls
    build = sandbox_builds[0]
    assert "--platform linux/amd64" in build
    assert f"--build-arg SANDBOX_BASE_IMAGE={DEFAULT_SANDBOX_BASE_IMAGE}" in build
    assert f"--build-arg OCR_NPM_VERSION={SANDBOX_OCR_NPM_VERSION}" in build
    assert "--build-arg NPM_REGISTRY=" in build
    assert "--build-arg APT_MIRROR=" in build
    assert f"-f {SANDBOX_DOCKERFILE}" in build
    assert "-t ideer-sandbox:test" in build
    assert f" {SANDBOX_DOCKERFILE.parent}" in build
    assert not any(DEFAULT_SANDBOX_BASE_IMAGE in line and line.startswith("pull ") for line in docker_calls), "sandbox must be built from the base image, not pulled and retagged"
    # #260: the packager proves the built image offline (--network=none)
    # instead of trusting the Dockerfile alone.
    # The shared fake docker logs "run $*", so the run appears as "run run ...".
    verify_calls = [line for line in docker_calls if "run --rm --network=none" in line and "ideer-sandbox:test" in line]
    assert len(verify_calls) == 1, docker_calls
    assert "--entrypoint python3" in verify_calls[0]

    save_lines = [line for line in proc.stdout.splitlines() if line.startswith("FAKE-SAVE:")]
    assert save_lines, proc.stdout
    assert "ideer-sandbox:test" in save_lines[0]

    manifest_data = json.loads((output_dir / "bundle-manifest.json").read_text(encoding="utf-8"))
    assert manifest_data["sandbox_base_image"] == DEFAULT_SANDBOX_BASE_IMAGE
    assert "docker/sandbox/Dockerfile" in manifest_data["sandbox_recipe"]
    assert DEFAULT_SANDBOX_BASE_IMAGE in manifest_data["sandbox_recipe"]
    assert SANDBOX_OCR_NPM_VERSION in manifest_data["sandbox_recipe"]
    assert manifest_data["wheel_recipe"] == EXPECTED_WHEEL_RECIPE
    for pin in PINNED_RUNTIME_DEPS:
        assert pin in manifest_data["wheel_recipe"]
        assert pin in manifest_data["sandbox_recipe"]

    pip_calls = pip_log.read_text(encoding="utf-8")
    download_lines = [line for line in pip_calls.splitlines() if " download " in line]
    assert len(download_lines) == 1, pip_calls
    for pin in PINNED_RUNTIME_DEPS:
        assert pin in download_lines[0]
    wheels = sorted(path.name for path in (output_dir / "wheels").iterdir())
    assert len(wheels) == len(PINNED_RUNTIME_DEPS)

    manifest_text = (output_dir / "MANIFEST.txt").read_text(encoding="utf-8")
    assert DEFAULT_SANDBOX_BASE_IMAGE in manifest_text
    assert "docker/sandbox/Dockerfile" in manifest_text
    assert "data-analysis/ppt-generation/data-report" in manifest_text


def test_package_sandbox_image_option_overrides_base_image(tmp_path: Path) -> None:
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)
    custom_base = "registry.internal.example/vefaas/all-in-one-sandbox:9.9.9"

    proc = _run_package(output_dir, env, "--sandbox-image", custom_base)

    assert proc.returncode == 0, proc.stderr

    build = next(line for line in docker_log.read_text(encoding="utf-8").splitlines() if line.startswith("build ") and "SANDBOX_BASE_IMAGE=" in line)
    assert f"--build-arg SANDBOX_BASE_IMAGE={custom_base}" in build
    manifest_data = json.loads((output_dir / "bundle-manifest.json").read_text(encoding="utf-8"))
    assert manifest_data["sandbox_base_image"] == custom_base
    assert custom_base in manifest_data["sandbox_recipe"]


def test_package_no_sandbox_skips_custom_sandbox_build_and_save(tmp_path: Path) -> None:
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)

    proc = _run_package(output_dir, env, "--no-sandbox")

    assert proc.returncode == 0, proc.stderr

    docker_calls = docker_log.read_text(encoding="utf-8").splitlines()
    assert not any("SANDBOX_BASE_IMAGE=" in line or str(SANDBOX_DOCKERFILE) in line for line in docker_calls), docker_calls
    save_lines = [line for line in proc.stdout.splitlines() if line.startswith("FAKE-SAVE:")]
    assert save_lines, proc.stdout
    assert "ideer-sandbox:test" not in save_lines[0]
    manifest_data = json.loads((output_dir / "bundle-manifest.json").read_text(encoding="utf-8"))
    assert manifest_data["sandbox_base_image"] is None
    assert manifest_data["sandbox_recipe"] is None


def _write_incremental_base(tmp_path: Path, *, wheel_recipe: str | None) -> Path:
    base_dir = tmp_path / "base"
    (base_dir / "wheels").mkdir(parents=True)
    (base_dir / "wheels" / "baseline-placeholder-py3-none-any.whl").write_text("placeholder\n", encoding="utf-8")
    manifest: dict[str, object] = {
        "version": "v1",
        "platform": "linux/amd64",
        "components": {"gateway": "old", "frontend": "old"},
        "source_files": {},
        "source_roots": [],
    }
    if wheel_recipe is not None:
        manifest["wheel_recipe"] = wheel_recipe
    (base_dir / "bundle-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return base_dir


def test_package_incremental_bundle_recollects_wheels_when_recipe_changes(tmp_path: Path) -> None:
    base_dir = _write_incremental_base(tmp_path, wheel_recipe="linux/amd64|3.12|duckdb,openpyxl,python-pptx,pillow")
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    docker_log = tmp_path / "docker-calls.log"
    pip_log = tmp_path / "pip-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)
    env["FAKE_PIP_LOG"] = str(pip_log)

    proc = _run_package(output_dir, env, "--incremental", "--incremental-from", str(base_dir))

    assert proc.returncode == 0, proc.stderr

    assert "collecting skill runtime wheels" in proc.stdout
    assert "reusing baseline skill wheels" not in proc.stdout
    download_lines = [line for line in pip_log.read_text(encoding="utf-8").splitlines() if " download " in line]
    assert len(download_lines) == 1, pip_log.read_text(encoding="utf-8")
    for pin in PINNED_RUNTIME_DEPS:
        assert pin in download_lines[0]
    assert len(list((output_dir / "wheels").iterdir())) == len(PINNED_RUNTIME_DEPS)

    manifest_data = json.loads((output_dir / "bundle-manifest.json").read_text(encoding="utf-8"))
    assert manifest_data["wheel_recipe"] == EXPECTED_WHEEL_RECIPE
    assert manifest_data["sandbox_base_image"] is None
    assert manifest_data["sandbox_recipe"] is None
    docker_calls = docker_log.read_text(encoding="utf-8").splitlines()
    assert not any("SANDBOX_BASE_IMAGE=" in line for line in docker_calls), "incremental bundles must not build the sandbox image"


def test_package_incremental_bundle_reuses_wheels_when_recipe_matches(tmp_path: Path) -> None:
    base_dir = _write_incremental_base(tmp_path, wheel_recipe=EXPECTED_WHEEL_RECIPE)
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    docker_log = tmp_path / "docker-calls.log"
    pip_log = tmp_path / "pip-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)
    env["FAKE_PIP_LOG"] = str(pip_log)

    proc = _run_package(output_dir, env, "--incremental", "--incremental-from", str(base_dir))

    assert proc.returncode == 0, proc.stderr

    assert "reusing baseline skill wheels" in proc.stdout
    assert not pip_log.exists(), "matching wheel recipe must not call pip"
    manifest_data = json.loads((output_dir / "bundle-manifest.json").read_text(encoding="utf-8"))
    assert manifest_data["wheel_recipe"] == EXPECTED_WHEEL_RECIPE
    docker_calls = docker_log.read_text(encoding="utf-8").splitlines()
    assert not any("SANDBOX_BASE_IMAGE=" in line for line in docker_calls)


# ── Deployment-side sandbox switch + host wheel pins (item 7 / T3-T2) ──

AIO_SANDBOX_PROVIDER = "deerflow.community.aio_sandbox:AioSandboxProvider"
EXPECTED_HOST_WHEEL_PINS = (
    "duckdb==1.5.2",
    "openpyxl==3.1.5",
    "python-pptx==1.0.2",
    "pillow==12.3.0",
    "pandas==2.3.3",
    "numpy==2.2.6",
    "python-dateutil==2.9.0.post0",
    "six==1.17.0",
    "pytz==2026.6",
    "tzdata==2026.2",
    "python-docx==1.2.0",
    "defusedxml==0.7.1",
    "lxml==6.2.1",
    "pypdf==7.4.2",
    "pdfplumber==0.11.10",
    "pdf2image==1.17.1",
    "pyyaml==6.0.5",
)


def _write_sandbox_runtime(
    bundle_root: Path,
    *,
    sandbox_use: str = AIO_SANDBOX_PROVIDER,
    sandbox_image: str = "ideer-sandbox:latest",
    env_image: str | None = None,
) -> None:
    runtime_dir = bundle_root / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    (runtime_dir / "config.yaml").write_text(
        f"config_version: 10\nlog_level: info\nmodels: []\nsandbox:\n  use: {sandbox_use}\n  image: {sandbox_image}\n",
        encoding="utf-8",
    )
    (runtime_dir / ".env").write_text("", encoding="utf-8")
    (runtime_dir / "frontend.env").write_text("", encoding="utf-8")
    extensions_dir = runtime_dir / "data" / "extensions-config"
    extensions_dir.mkdir(parents=True, exist_ok=True)
    (extensions_dir / "extensions_config.json").write_text('{"mcpServers":{},"skills":{}}\n', encoding="utf-8")
    (runtime_dir / "data" / "SOUL.md").write_text("existing soul\n", encoding="utf-8")
    if env_image is not None:
        (bundle_root / "env.intranet").write_text(f"IDEER_SANDBOX_IMAGE={env_image}\n", encoding="utf-8")


def _write_bundle_wheels(bundle_root: Path) -> Path:
    wheels = bundle_root / "wheels"
    wheels.mkdir()
    (wheels / "placeholder-py3-none-any.whl").write_text("wheel\n", encoding="utf-8")
    return wheels


def _sandbox_env(tmp_path: Path, inspectable: list[str]) -> dict[str, str]:
    env = _env_with_fake_docker(tmp_path)
    env["FAKE_DOCKER_INSPECTABLE"] = "\n".join(inspectable)
    return env


def _env_without_python3(tmp_path: Path) -> dict[str, str]:
    """PATH containing the fake docker and host tools, but no python3."""
    bin_dir = _fake_docker_bin(tmp_path)
    for base in (Path("/usr/bin"), Path("/bin"), Path("/usr/local/bin")):
        if not base.is_dir():
            continue
        for entry in base.iterdir():
            name = entry.name
            if name.startswith("python") or name.startswith("pip"):
                continue
            target = bin_dir / name
            if target.exists() or target.is_symlink():
                continue
            try:
                target.symlink_to(entry)
            except OSError:
                continue
    env = os.environ.copy()
    env["PATH"] = str(bin_dir)
    env["HOME"] = str(tmp_path / "home")
    (tmp_path / "home").mkdir()
    return env


def test_prepare_switches_template_sandbox_image_to_bundled_tag(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    _write_sandbox_runtime(bundle_root, sandbox_image="ideer-sandbox:latest")
    env = _sandbox_env(tmp_path, ["ideer-sandbox:test"])

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode == 0, proc.stderr

    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["image"] == "ideer-sandbox:test"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_SANDBOX_IMAGE=ideer-sandbox:test" in env_text


def test_prepare_switches_existing_bundled_sandbox_tag_on_upgrade(tmp_path: Path):
    """Regression gate: an existing deployment whose config points at
    ideer-sandbox:<old> must switch to the new bundle tag even when the old
    tag is still present locally, and env.intranet's IDEER_SANDBOX_IMAGE must
    be updated in place (idempotent, no duplicate lines)."""
    bundle_root = _make_bundle(tmp_path, version="v2")
    _write_sandbox_runtime(
        bundle_root,
        sandbox_image="ideer-sandbox:v1",
        env_image="ideer-sandbox:v1",
    )
    env = _sandbox_env(tmp_path, ["ideer-sandbox:v1", "ideer-sandbox:v2"])

    first = _run_deploy(bundle_root, "prepare", env=env, version="v2")

    assert first.returncode == 0, first.stderr
    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["image"] == "ideer-sandbox:v2"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_SANDBOX_IMAGE=ideer-sandbox:v2" in env_text
    assert "IDEER_SANDBOX_IMAGE=ideer-sandbox:v1" not in env_text
    assert env_text.count("IDEER_SANDBOX_IMAGE=") == 1

    second = _run_deploy(bundle_root, "prepare", env=env, version="v2")

    assert second.returncode == 0, second.stderr
    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["image"] == "ideer-sandbox:v2"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert env_text.count("IDEER_SANDBOX_IMAGE=") == 1
    assert "IDEER_SANDBOX_IMAGE=ideer-sandbox:v2" in env_text


def test_prepare_preserves_custom_local_sandbox_image(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    custom = "harbor.internal.com/team/sandbox:custom"
    _write_sandbox_runtime(bundle_root, sandbox_image=custom)
    env = _sandbox_env(tmp_path, [custom, "ideer-sandbox:test"])

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode == 0, proc.stderr

    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["image"] == custom
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_SANDBOX_IMAGE=" not in env_text


def test_prepare_switches_missing_placeholder_sandbox_image(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    _write_sandbox_runtime(bundle_root, sandbox_image="cr.volces.com/team/sandbox:placeholder")
    env = _sandbox_env(tmp_path, ["ideer-sandbox:test"])

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode == 0, proc.stderr

    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["image"] == "ideer-sandbox:test"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_SANDBOX_IMAGE=ideer-sandbox:test" in env_text


def test_prepare_leaves_non_aio_sandbox_provider_untouched(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    _write_sandbox_runtime(
        bundle_root,
        sandbox_use="deerflow.sandbox.local:LocalSandboxProvider",
        sandbox_image="ideer-sandbox:v1",
    )
    env = _sandbox_env(tmp_path, ["ideer-sandbox:v1", "ideer-sandbox:test"])

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode == 0, proc.stderr

    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["use"] == "deerflow.sandbox.local:LocalSandboxProvider"
    assert cfg["sandbox"]["image"] == "ideer-sandbox:v1"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_SANDBOX_IMAGE=" not in env_text


def test_prepare_dry_run_does_not_rewrite_sandbox_config_or_env(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path, version="v2")
    _write_sandbox_runtime(
        bundle_root,
        sandbox_image="ideer-sandbox:v1",
        env_image="ideer-sandbox:v1",
    )
    config_path = bundle_root / "runtime" / "config.yaml"
    env_path = bundle_root / "env.intranet"
    config_before = config_path.read_text(encoding="utf-8")
    env_before = env_path.read_text(encoding="utf-8")
    env = _sandbox_env(tmp_path, ["ideer-sandbox:v1", "ideer-sandbox:v2"])

    proc = _run_deploy(bundle_root, "--dry-run", "prepare", env=env, version="v2")

    assert proc.returncode == 0, proc.stderr

    assert "[dry-run]" in proc.stdout
    assert config_path.read_text(encoding="utf-8") == config_before
    assert env_path.read_text(encoding="utf-8") == env_before


def test_prepare_installs_pinned_skill_wheels_for_host_python(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    wheels = _write_bundle_wheels(bundle_root)
    env = _env_with_fake_docker(tmp_path)
    pip_log = tmp_path / "pip-install.log"
    env["FAKE_PIP_LOG"] = str(pip_log)

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode == 0, proc.stderr

    assert "installing skill runtime dependencies from offline wheels" in proc.stdout
    assert pip_log.is_file(), proc.stdout
    install_lines = [line for line in pip_log.read_text(encoding="utf-8").splitlines() if " pip install " in line]
    assert len(install_lines) == 1, pip_log.read_text(encoding="utf-8")
    tokens = install_lines[0].split()
    assert tokens[:6] == ["-m", "pip", "install", "--no-index", "--find-links", str(wheels)]
    assert tuple(tokens[6:]) == EXPECTED_HOST_WHEEL_PINS
    assert set(EXPECTED_HOST_WHEEL_PINS) == set(PINNED_RUNTIME_DEPS)
    assert "--break-system-packages" not in tokens


def test_prepare_skips_wheel_install_when_bundle_has_no_wheels(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    pip_log = tmp_path / "pip-install.log"
    env["FAKE_PIP_LOG"] = str(pip_log)

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode == 0, proc.stderr

    assert "no wheels/ in bundle; skipping skill runtime dependency install" in proc.stdout
    assert not pip_log.exists()


def test_prepare_warns_without_python3_for_wheel_install(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    _write_bundle_wheels(bundle_root)
    secrets_dir = bundle_root / "runtime" / "data"
    secrets_dir.mkdir(parents=True)
    (secrets_dir / ".better-auth-secret").write_text("secret\n", encoding="utf-8")
    (secrets_dir / ".internal-auth-token").write_text("token\n", encoding="utf-8")
    env = _env_without_python3(tmp_path)

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode == 0, proc.stderr

    assert "python3 not found; cannot install skill runtime wheels" in proc.stderr


def test_prepare_warns_when_skill_wheel_install_fails(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    _write_bundle_wheels(bundle_root)
    env = _env_with_fake_docker(tmp_path)
    env["FAKE_PIP_LOG"] = str(tmp_path / "pip-install.log")
    env["FAKE_PIP_INSTALL_EXIT"] = "1"

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode == 0, proc.stderr

    assert "skill runtime wheel install failed" in proc.stderr
    assert "data-analysis/ppt-generation/data-report" in proc.stderr


def test_prepare_dry_run_does_not_install_skill_wheels(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    _write_sandbox_runtime(bundle_root, sandbox_image="ideer-sandbox:latest", env_image="ideer-sandbox:latest")
    _write_bundle_wheels(bundle_root)
    env = _sandbox_env(tmp_path, ["ideer-sandbox:test"])
    pip_log = tmp_path / "pip-install.log"
    env["FAKE_PIP_LOG"] = str(pip_log)

    proc = _run_deploy(bundle_root, "--dry-run", "prepare", env=env)

    assert proc.returncode == 0, proc.stderr

    assert "[dry-run] python3 -m pip install --no-index --find-links" in proc.stdout
    assert not pip_log.exists()


def test_prepare_patches_loop_detection_bash_override_idempotently_on_upgrade(tmp_path: Path):
    """Existing intranet deployments upgrading via prepare/up must receive the
    calibrated bash 45/65 tool_freq_overrides when absent, while keeping all
    other existing config values intact and remaining idempotent across reruns."""
    bundle_root = _make_bundle(tmp_path)
    runtime_dir = bundle_root / "runtime"
    runtime_dir.mkdir(parents=True)
    config_file = runtime_dir / "config.yaml"
    config_file.write_text(
        "models:\n"
        "  - name: custom-intranet-llm\n"
        "    use: langchain_openai:ChatOpenAI\n"
        "    model: qwen3-32b\n"
        "loop_detection:\n"
        "  enabled: true\n"
        "  warn_threshold: 4\n"
        "  hard_limit: 6\n"
        "  window_size: 20\n"
        "  max_tracked_threads: 100\n"
        "  tool_freq_warn: 30\n"
        "  tool_freq_hard_limit: 50\n"
        "# trailing section comment\n"
        "safety_finish_reason:\n"
        "  enabled: true\n",
        encoding="utf-8",
    )
    env = _env_with_fake_docker(tmp_path)

    first = _run_deploy(bundle_root, "prepare", env=env)
    assert first.returncode == 0, first.stderr

    patched_text = config_file.read_text(encoding="utf-8")
    parsed = yaml.safe_load(patched_text)
    assert parsed["models"][0]["name"] == "custom-intranet-llm"
    assert parsed["loop_detection"]["warn_threshold"] == 4
    assert parsed["loop_detection"]["hard_limit"] == 6
    assert parsed["loop_detection"]["tool_freq_warn"] == 30
    assert parsed["loop_detection"]["tool_freq_hard_limit"] == 50
    assert parsed["loop_detection"]["tool_freq_overrides"] == {"bash": {"warn": 45, "hard_limit": 65}}
    assert parsed["safety_finish_reason"] == {"enabled": True}
    assert "# trailing section comment" in patched_text

    # Re-running prepare must be strictly idempotent (no duplicate block).
    second = _run_deploy(bundle_root, "prepare", env=env)
    assert second.returncode == 0, second.stderr
    assert config_file.read_text(encoding="utf-8") == patched_text


@pytest.mark.parametrize(
    ("existing_overrides_yaml", "expected_overrides"),
    [
        (
            "  tool_freq_overrides:\n    bash:\n      warn: 70\n      hard_limit: 90\n",
            {"bash": {"warn": 70, "hard_limit": 90}},
        ),
        (
            "  tool_freq_overrides: {}\n",
            {},
        ),
    ],
)
def test_prepare_preserves_operator_loop_detection_overrides_on_upgrade(
    tmp_path: Path,
    existing_overrides_yaml: str,
    expected_overrides: dict,
):
    """When an existing runtime/config.yaml already declares tool_freq_overrides,
    prepare must leave the operator's setting untouched."""
    bundle_root = _make_bundle(tmp_path)
    runtime_dir = bundle_root / "runtime"
    runtime_dir.mkdir(parents=True)
    config_file = runtime_dir / "config.yaml"
    original = f"models: []\nloop_detection:\n  enabled: true\n  tool_freq_warn: 30\n  tool_freq_hard_limit: 50\n{existing_overrides_yaml}safety_finish_reason:\n  enabled: true\n"
    config_file.write_text(original, encoding="utf-8")
    env = _env_with_fake_docker(tmp_path)

    proc = _run_deploy(bundle_root, "prepare", env=env)
    assert proc.returncode == 0, proc.stderr

    assert config_file.read_text(encoding="utf-8") == original
    assert yaml.safe_load(original)["loop_detection"]["tool_freq_overrides"] == expected_overrides


def test_prepare_dry_run_does_not_patch_loop_detection_override(tmp_path: Path):
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)
    # Seed a realistic prior install first, then replace config.yaml with a
    # legacy config lacking tool_freq_overrides so --dry-run tests the upgrade path.
    seed = _run_deploy(bundle_root, "prepare", env=env)
    assert seed.returncode == 0, seed.stderr

    config_file = bundle_root / "runtime" / "config.yaml"
    original = "models: []\nloop_detection:\n  enabled: true\n  tool_freq_warn: 30\n  tool_freq_hard_limit: 50\n"
    config_file.write_text(original, encoding="utf-8")

    proc = _run_deploy(bundle_root, "--dry-run", "prepare", env=env)
    assert proc.returncode == 0, proc.stderr

    assert "[dry-run]" in proc.stdout and "tool_freq_overrides" in proc.stdout
    assert config_file.read_text(encoding="utf-8") == original


def test_readme_intranet_documents_loop_detection_bash_override_upgrade_patch():
    readme = (REPO_ROOT / "scripts" / "README-intranet.md").read_text(encoding="utf-8")

    assert "tool_freq_overrides" in readme
    assert "45" in readme and "65" in readme


# ── Issue #253: P0-2 startup order, P0-3 health probes, cross-DB seeding ────


@pytest.mark.parametrize("command", ["up", "restart"])
def test_up_and_restart_load_images_before_sandbox_patch_and_ownership_migration(
    tmp_path: Path,
    command: str,
) -> None:
    """P0-2: on a fresh host with no pre-loaded images, `up` and `restart` must
    run `docker load` strictly before non-root ownership migration (which needs
    a helper image) and before `patch_sandbox_image` (which inspects the
    versioned sandbox tag to rewrite `ideer-sandbox:latest`)."""
    bundle_root = _make_bundle(tmp_path, version="v2")
    source_input = tmp_path / "source-input"
    (source_input / "config.intranet.yaml").write_text(
        f"config_version: 10\nlog_level: info\nmodels:\nsandbox:\n  use: {AIO_SANDBOX_PROVIDER}\n  image: ideer-sandbox:latest\n",
        encoding="utf-8",
    )
    with tarfile.open(bundle_root / "ideer-source-v2.tar.gz", "w:gz") as tar:
        for child in source_input.iterdir():
            tar.add(child, arcname=child.name)

    env = _env_with_fake_docker(tmp_path)
    bin_dir = Path(env["PATH"].split(":", 1)[0])
    docker_log = tmp_path / "docker-calls.log"
    loaded_file = tmp_path / "loaded-images.txt"
    loaded_file.write_text("", encoding="utf-8")
    docker_log.write_text("", encoding="utf-8")
    env["IDEER_UID"] = "1234"
    _install_fake_curl(env, tmp_path, status_code="201")
    _write_executable(
        bin_dir / "docker",
        f"""#!/usr/bin/env sh
set -eu
LOADED="{loaded_file}"
LOG="{docker_log}"
if [ "$1" = "--version" ] || [ "$1" = "-v" ]; then
  echo "Docker version 29.0.0, build fake"
  exit 0
fi
if [ "$1" = "compose" ] && [ "${{2:-}}" = "version" ]; then
  exit 0
fi
if [ "$1" = "compose" ]; then
  shift
  printf 'compose %s\\n' "$*" >> "$LOG"
  exit 0
fi
if [ "$1" = "info" ]; then
  exit 0
fi
if [ "$1" = "load" ]; then
  printf 'load %s\\n' "$*" >> "$LOG"
  printf 'ideer-gateway:v2\\nideer-frontend:v2\\nideer-sandbox:v2\\nnginx:alpine\\n' > "$LOADED"
  exit 0
fi
if [ "$1" = "image" ] && [ "${{2:-}}" = "inspect" ]; then
  shift 2
  img=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --format) shift 2 ;;
      -*) shift ;;
      *) img="$1"; shift ;;
    esac
  done
  printf 'inspect %s\\n' "$img" >> "$LOG"
  grep -qxF "$img" "$LOADED"
  exit $?
fi
if [ "$1" = "run" ]; then
  printf 'run %s\\n' "$*" >> "$LOG"
  exit 0
fi
if [ "$1" = "container" ] && [ "${{2:-}}" = "inspect" ]; then
  exit 0
fi
echo "unexpected docker invocation: $*" >&2
exit 99
""",
    )

    proc = _run_deploy(bundle_root, command, env=env, version="v2")

    calls = docker_log.read_text(encoding="utf-8").splitlines()
    load_idx = next((i for i, line in enumerate(calls) if line.startswith("load ")), None)
    chown_idx = next((i for i, line in enumerate(calls) if line.startswith("run ") and "chown -R 1234:1234" in line), None)
    sandbox_inspect_idx = next((i for i, line in enumerate(calls) if line == "inspect ideer-sandbox:v2"), None)

    assert load_idx is not None, f"expected docker load to run; stderr={proc.stderr!r}; calls={calls}"
    assert chown_idx is not None, f"expected non-root chown migration to run; stderr={proc.stderr!r}; calls={calls}"
    assert sandbox_inspect_idx is not None, f"expected sandbox image inspect to run; stderr={proc.stderr!r}; calls={calls}"
    assert load_idx < chown_idx, f"docker load must run before ownership migration: {calls}"
    assert load_idx < sandbox_inspect_idx, f"docker load must run before sandbox image patching: {calls}"

    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["image"] == "ideer-sandbox:v2"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_SANDBOX_IMAGE=ideer-sandbox:v2" in env_text


def _start_probe_server(
    bind_host: str,
    routes: dict[str, int],
    *,
    redirect_127_loopback: bool = True,
) -> tuple[int, list[tuple[str, str, str]], callable]:
    """Start a real HTTP server that mirrors Nginx's loopback 301 canonicalizer.

    Records every request as ``(method, path, host_header)`` so tests assert
    real HTTP behavior rather than fake ``curl`` stubs.
    """
    requests_seen: list[tuple[str, str, str]] = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def _handle(self) -> None:
            host = self.headers.get("Host", "")
            requests_seen.append((self.command, self.path, host))
            if redirect_127_loopback and self.command in ("GET", "HEAD") and (host == "127.0.0.1" or host.startswith("127.0.0.1:")):
                port = self.server.server_address[1]
                self.send_response(301)
                self.send_header("Location", f"http://localhost:{port}{self.path}")
                self.end_headers()
                return
            if self.command == "POST":
                length = int(self.headers.get("Content-Length", "0"))
                if length:
                    self.rfile.read(length)
            code = routes.get(f"{self.command} {self.path}", routes.get(self.path, 404))
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def do_GET(self) -> None:  # noqa: N802
            self._handle()

        def do_HEAD(self) -> None:  # noqa: N802
            self._handle()

        def do_POST(self) -> None:  # noqa: N802
            self._handle()

    server = http.server.ThreadingHTTPServer((bind_host, 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def _stop() -> None:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    return port, requests_seen, _stop


def _fast_sleep_env(env: dict[str, str]) -> dict[str, str]:
    bin_dir = Path(env["PATH"].split(":", 1)[0])
    _write_executable(bin_dir / "sleep", "#!/usr/bin/env sh\nexit 0\n")
    return env


def test_up_rejects_loopback_301_redirect_when_gateway_returns_502(tmp_path: Path) -> None:
    """P0-3: curl -fsS treats HTTP 301 as exit 0. When Nginx redirects loopback
    127.0.0.1 requests to localhost while Gateway is down (502), probing must
    fail instead of declaring health and hitting 502 on /initialize."""
    port, seen, stop = _start_probe_server(
        "127.0.0.1",
        {
            "/health": 502,
            "/health/ready": 502,
            "/api/v1/auth/setup-status": 502,
            "/": 502,
            "POST /api/v1/auth/initialize": 502,
        },
        redirect_127_loopback=True,
    )
    try:
        bundle_root = _make_bundle(tmp_path)
        (bundle_root / "env.intranet").write_text(f"PORT={port}\nBIND_HOST=127.0.0.1\n", encoding="utf-8")
        env = _fast_sleep_env(_env_with_fake_docker(tmp_path))

        proc = _run_deploy(bundle_root, "--no-load", "up", env=env)
    finally:
        stop()

    assert proc.returncode != 0, proc.stdout
    assert "health check failed" in proc.stderr
    assert not any(method == "POST" and path == "/api/v1/auth/initialize" for method, path, _ in seen), seen


def test_up_fails_when_gateway_liveness_ok_but_readiness_returns_503(tmp_path: Path) -> None:
    """P0-3: liveness /health can return 200 before DB/checkpointer are ready.
    Startup must wait on /health/ready before initializing the super admin."""
    port, seen, stop = _start_probe_server(
        "127.0.0.1",
        {
            "/health": 200,
            "/health/ready": 503,
            "/api/v1/auth/setup-status": 200,
            "/": 200,
            "POST /api/v1/auth/initialize": 201,
        },
        redirect_127_loopback=True,
    )
    try:
        bundle_root = _make_bundle(tmp_path)
        (bundle_root / "env.intranet").write_text(f"PORT={port}\nBIND_HOST=127.0.0.1\n", encoding="utf-8")
        env = _fast_sleep_env(_env_with_fake_docker(tmp_path))

        proc = _run_deploy(bundle_root, "--no-load", "up", env=env)
    finally:
        stop()

    assert proc.returncode != 0, proc.stdout
    assert "gateway readiness health check failed" in proc.stderr
    assert not any(method == "POST" and path == "/api/v1/auth/initialize" for method, path, _ in seen), seen


def test_up_probes_through_loopback_canonicalizer_and_initializes_admin_when_ready(tmp_path: Path) -> None:
    """P0-3: with Nginx's loopback 301 rule active, healthy Gateway + Frontend
    must pass all readiness probes and proceed to super-admin initialization."""
    port, seen, stop = _start_probe_server(
        "127.0.0.1",
        {
            "/health": 200,
            "/health/ready": 200,
            "/api/v1/auth/setup-status": 200,
            "/": 200,
            "POST /api/v1/auth/initialize": 201,
        },
        redirect_127_loopback=True,
    )
    try:
        bundle_root = _make_bundle(tmp_path)
        (bundle_root / "env.intranet").write_text(f"PORT={port}\nBIND_HOST=127.0.0.1\n", encoding="utf-8")
        env = _fast_sleep_env(_env_with_fake_docker(tmp_path))

        proc = _run_deploy(bundle_root, "--no-load", "up", env=env)
    finally:
        stop()

    assert "gateway is healthy" in proc.stdout, proc.stderr
    assert "gateway readiness is healthy" in proc.stdout, proc.stderr
    assert "auth setup-status is healthy" in proc.stdout, proc.stderr
    assert "frontend is healthy" in proc.stdout, proc.stderr
    assert "super admin account created" in proc.stdout, proc.stderr
    assert any(method == "POST" and path == "/api/v1/auth/initialize" for method, path, _ in seen), seen


def test_up_honors_custom_non_loopback_bind_host_for_probes_and_admin_init(tmp_path: Path) -> None:
    """P0-3: when BIND_HOST binds Nginx to a non-127.0.0.1 address, health
    probes and super-admin initialization must target that BIND_HOST instead of
    hardcoded 127.0.0.1."""
    port, seen, stop = _start_probe_server(
        "127.0.0.2",
        {
            "/health": 200,
            "/health/ready": 200,
            "/api/v1/auth/setup-status": 200,
            "/": 200,
            "POST /api/v1/auth/initialize": 201,
        },
        redirect_127_loopback=False,
    )
    try:
        bundle_root = _make_bundle(tmp_path)
        (bundle_root / "env.intranet").write_text(f"PORT={port}\nBIND_HOST=127.0.0.2\n", encoding="utf-8")
        env = _fast_sleep_env(_env_with_fake_docker(tmp_path))

        proc = _run_deploy(bundle_root, "--no-load", "up", env=env)
    finally:
        stop()

    assert "gateway is healthy: http://127.0.0.2:" in proc.stdout, proc.stderr
    assert "gateway readiness is healthy: http://127.0.0.2:" in proc.stdout, proc.stderr
    assert "frontend is healthy: http://127.0.0.2:" in proc.stdout, proc.stderr
    assert "super admin account created" in proc.stdout, proc.stderr
    assert any(method == "POST" and path == "/api/v1/auth/initialize" and host == f"127.0.0.2:{port}" for method, path, host in seen), seen


def test_http_ok_python_fallback_rejects_301_and_accepts_200(tmp_path: Path) -> None:
    """Even without curl installed, http_ok must reject 301 redirects and only
    accept 2xx responses."""
    port, _seen, stop = _start_probe_server(
        "127.0.0.1",
        {"/health": 200, "/redirect": 301},
        redirect_127_loopback=False,
    )
    try:
        script = DEPLOY_SCRIPT.read_text(encoding="utf-8")
        start = script.index("http_ok() {")
        end = script.index("\nwait_for_http() {", start)
        http_ok_fn = script[start:end]

        bin_dir = tmp_path / "nocurl-bin"
        bin_dir.mkdir()
        _write_executable(
            bin_dir / "python3",
            f"#!/bin/sh\nexec '{sys.executable}' \"$@\"\n",
        )
        env = {"PATH": str(bin_dir)}
        bash_bin = shutil.which("bash") or "/bin/bash"
        redirect_proc = subprocess.run(
            [bash_bin, "-c", f'set -euo pipefail\n{http_ok_fn}\nhttp_ok "http://127.0.0.1:{port}/redirect"'],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        ok_proc = subprocess.run(
            [bash_bin, "-c", f'set -euo pipefail\n{http_ok_fn}\nhttp_ok "http://127.0.0.1:{port}/health"'],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        stop()

    assert redirect_proc.returncode == 1, f"expected HTTP 301 to be rejected with rc=1, got rc={redirect_proc.returncode}, stderr={redirect_proc.stderr!r}"
    assert ok_proc.returncode == 0, ok_proc.stderr


def _load_seed_bundled_resources_module():
    import importlib.util

    script_path = REPO_ROOT / "scripts" / "seed_bundled_resources.py"
    spec = importlib.util.spec_from_file_location("seed_bundled_resources_script", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_find_super_admin_id_runs_inside_gateway_not_host_sqlite() -> None:
    """Super-admin lookup must work on both SQLite and PostgreSQL without
    opening runtime DB files from the host or preserving host 0600 modes."""
    script = DEPLOY_SCRIPT.read_text(encoding="utf-8")
    start = script.index("make_gateway_seed_dir() {")
    end = script.index("\n# Seed the complete bundled manifest", start)
    lookup_fn = script[start:end]

    assert "sqlite3.connect" not in lookup_fn, "find_super_admin_id must not open SQLite directly from the host"
    assert "deerflow.db" not in lookup_fn
    assert "disabled=0" not in lookup_fn
    assert "--print-super-admin-id" in lookup_fn
    assert "stage_file_in_gateway" in script
    assert "umask 022 && cat >" in script
    # Lookup must stage into a per-run unique directory, not a fixed /tmp
    # path that a root-owned leftover in sticky /tmp would block.
    assert "mktemp -d /tmp/ideer-seed.XXXXXX" in lookup_fn or "make_gateway_seed_dir" in lookup_fn
    assert '"/tmp/seed_bundled_resources.py"' not in lookup_fn
    assert '"/tmp/bundled-resources.json"' not in lookup_fn


def test_seed_bundled_resources_active_super_admin_query_compiles_for_sqlite_and_postgres() -> None:
    """The ORM query must compile to boolean-safe SQL on both dialects (never
    PostgreSQL-breaking `disabled = 0`)."""
    from sqlalchemy.dialects import postgresql, sqlite

    mod = _load_seed_bundled_resources_module()
    query = mod.build_active_super_admin_query()

    pg_sql = str(query.compile(dialect=postgresql.dialect())).lower()
    sq_sql = str(query.compile(dialect=sqlite.dialect())).lower()

    assert "users_ext" in pg_sql and "disabled is not true" in pg_sql, pg_sql
    assert "disabled = 0" not in pg_sql, pg_sql
    assert "users_ext" in sq_sql and "disabled is not 1" in sq_sql, sq_sql


@pytest.mark.asyncio
async def test_seed_bundled_resources_print_super_admin_id_real_sqlite_and_postgres_config(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--print-super-admin-id resolves the active super admin from a real
    SQLite database AND works through the PostgreSQL engine path without
    touching any local SQLite file."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    import deerflow.config as deerflow_config
    import deerflow.persistence.engine as engine_mod
    from app.agentplatform.rbac_models import UserModel, UserRole
    from deerflow.persistence.base import Base

    mod = _load_seed_bundled_resources_module()

    # 1. Real SQLite DB with disabled admin, active admin, and regular user.
    db_file = tmp_path / "deerflow.db"
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        f"config_version: 10\nmodels: []\nsandbox:\n  use: deerflow.sandbox.local.local_sandbox_provider:LocalSandboxProvider\ndatabase:\n  backend: sqlite\n  sqlite_dir: {tmp_path}\n",
        encoding="utf-8",
    )
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    async with sf() as session:
        session.add_all(
            [
                UserModel(id="admin-disabled", username="disabled@test.com", role=UserRole.SUPER_ADMIN, disabled=True),
                UserModel(id="admin-active", username="active@test.com", role=UserRole.SUPER_ADMIN, disabled=False),
                UserModel(id="regular-user", username="user@test.com", role=UserRole.USER, disabled=False),
            ]
        )
        await session.commit()
    await engine.dispose()

    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(cfg_file))
    deerflow_config.reset_app_config() if hasattr(deerflow_config, "reset_app_config") else None

    args = mod.parse_args(["--print-super-admin-id"])
    rc = await mod._seed(args)
    out = capsys.readouterr().out.strip()
    assert rc == 0
    assert out == "admin-active"

    # 2. PostgreSQL DatabaseConfig path (no SQLite file exists or is touched).
    captured_backend: list[str] = []

    class _FakeResult:
        def scalar_one_or_none(self) -> str:
            return "pg-admin-uuid"

    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def execute(self, stmt):
            assert "disabled is not true" in str(stmt.compile(dialect=__import__("sqlalchemy.dialects.postgresql", fromlist=["dialect"]).dialect())).lower()
            return _FakeResult()

    async def _fake_init_engine(db_cfg):
        captured_backend.append(db_cfg.backend)

    async def _fake_close_engine():
        return None

    class _FakeDbCfg:
        backend = "postgres"

    class _FakeAppCfg:
        database = _FakeDbCfg()

    monkeypatch.setattr(deerflow_config, "get_app_config", lambda: _FakeAppCfg())
    monkeypatch.setattr(engine_mod, "init_engine_from_config", _fake_init_engine)
    monkeypatch.setattr(engine_mod, "get_session_factory", lambda: lambda: _FakeSession())
    monkeypatch.setattr(engine_mod, "close_engine", _fake_close_engine)

    rc_pg = await mod._seed(mod.parse_args(["--print-super-admin-id"]))
    out_pg = capsys.readouterr().out.strip()
    assert rc_pg == 0
    assert out_pg == "pg-admin-uuid"
    assert captured_backend == ["postgres"]


def test_install_admin_bundled_resources_succeeds_under_restrictive_umask_077(tmp_path: Path) -> None:
    """Under host umask 077 and 0600 host source files, staging into the
    non-root gateway container must produce 0644 files owned by the container
    process and never read a host SQLite DB. Root-owned leftovers at the old
    fixed /tmp paths (pre-PR `docker cp` in a sticky /tmp) must not block
    staging: the seeder must go into a per-run unique directory instead."""
    bundle_root = _make_bundle(tmp_path)
    runtime_dir = bundle_root / "runtime"
    runtime_dir.mkdir(parents=True)
    source_dir = bundle_root / "source"
    (source_dir / "scripts").mkdir(parents=True)
    seeder = source_dir / "scripts" / "seed_bundled_resources.py"
    manifest = source_dir / "bundled-resources.json"
    seeder.write_text("# seeder\n", encoding="utf-8")
    manifest.write_text('{"resources":[]}\n', encoding="utf-8")
    seeder.chmod(0o600)
    manifest.chmod(0o600)

    (runtime_dir / "config.yaml").write_text("config_version: 10\nmodels: []\n", encoding="utf-8")
    (bundle_root / "env.intranet").write_text(
        f"PORT=2026\nIDEER_HOME={runtime_dir}/data\nIDEER_CONFIG_PATH={runtime_dir}/config.yaml\n",
        encoding="utf-8",
    )

    container_tmp = tmp_path / "container-tmp"
    container_tmp.mkdir()
    # Root-owned leftovers from a pre-PR `docker cp` deployment, still in
    # sticky /tmp: overwriting these fixed paths as UID 10001 would fail.
    # The fake docker below rejects any `cat >` onto an existing mapped file.
    (container_tmp / "seed_bundled_resources.py").write_text("root-owned leftover from pre-PR docker cp\n", encoding="utf-8")
    (container_tmp / "bundled-resources.json").write_text("root-owned leftover from pre-PR docker cp\n", encoding="utf-8")
    exec_log = tmp_path / "exec.log"

    env = _env_with_fake_docker(tmp_path)
    bin_dir = Path(env["PATH"].split(":", 1)[0])
    _write_executable(
        bin_dir / "docker",
        f"""#!/usr/bin/env sh
set -eu
CTMP="{container_tmp}"
LOG="{exec_log}"
map_tmp() {{
  printf '%s%s' "$CTMP" "${{1#/tmp}}"
}}
if [ "$1" = "--version" ] || [ "$1" = "-v" ]; then
  echo "Docker version 29.0.0, build fake"
  exit 0
fi
if [ "$1" = "compose" ] && [ "${{2:-}}" = "version" ]; then
  exit 0
fi
if [ "$1" = "container" ] && [ "${{2:-}}" = "inspect" ]; then
  exit 0
fi
if [ "$1" = "info" ]; then
  exit 0
fi
if [ "$1" = "cp" ]; then
  echo "ERROR: docker cp must not be used to stage bundled seeder files under umask 077" >&2
  exit 98
fi
if [ "$1" = "compose" ]; then
  # Find the sh -c payload after `exec -T gateway`
  while [ "$#" -gt 0 ] && [ "$1" != "sh" ]; do
    shift
  done
  cmd="${{3:-}}"
  printf '%s\\n' "$cmd" >> "$LOG"
  case "$cmd" in
    *"mktemp -d /tmp/ideer-seed.XXXXXX"*)
      case "$cmd" in
        "umask 022 && mktemp -d "*) ;;
        *) echo "mktemp without umask 022: $cmd" >&2; exit 1 ;;
      esac
      count_file="$CTMP/.mktemp-count"
      n="$(cat "$count_file" 2>/dev/null || echo 0)"
      n=$((n + 1))
      printf '%s' "$n" > "$count_file"
      mkdir -p "$CTMP/ideer-seed.$n"
      printf '/tmp/ideer-seed.%s\\n' "$n"
      exit 0
      ;;
    "umask 022 && cat > '/tmp/"*)
      dest="$(printf '%s' "$cmd" | sed -E "s|.*cat > '(/tmp/[^']+)'.*|\\1|")"
      mapped="$(map_tmp "$dest")"
      if [ -e "$mapped" ]; then
        echo "sh: can't create $dest: Permission denied" >&2
        exit 1
      fi
      mkdir -p "$(dirname "$mapped")"
      umask 022
      cat > "$mapped"
      printf 'staged %s mode=%s\\n' "$dest" "$(stat -c '%a' "$mapped")" >> "$LOG"
      exit 0
      ;;
    *"--print-super-admin-id"*)
      test -r "$CTMP"/ideer-seed.*/seed_bundled_resources.py
      echo "pg-super-admin-id"
      exit 0
      ;;
    *"--manifest /tmp/ideer-seed."*"/bundled-resources.json"*)
      test -r "$CTMP"/ideer-seed.*/seed_bundled_resources.py
      test -r "$CTMP"/ideer-seed.*/bundled-resources.json
      printf 'seed_cmd=%s\\n' "$cmd" >> "$LOG"
      exit 0
      ;;
    *"rm -rf '/tmp/ideer-seed."*)
      dest="$(printf '%s' "$cmd" | sed -E "s|.*rm -rf '(/tmp/[^']+)'.*|\\1|")"
      rm -rf "$(map_tmp "$dest")"
      exit 0
      ;;
    *"cat > '/tmp/"*)
      echo "stage without umask 022: $cmd" >&2
      exit 1
      ;;
  esac
  exit 0
fi
echo "unexpected docker invocation: $*" >&2
exit 99
""",
    )

    awk_program = " ".join(
        f"/^{name}\\(\\) \\{{/,/^}}/{{print}}"
        for name in (
            "die",
            "log",
            "warn",
            "require_file",
            "env_value",
            "run_cmd",
            "stage_file_in_gateway",
            "make_gateway_seed_dir",
            "cleanup_gateway_seed_dir",
            "lookup_super_admin_id_in_dir",
            "find_super_admin_id",
            "install_admin_bundled_resources",
        )
    )
    proc = subprocess.run(
        [
            "bash",
            "-c",
            f"""set -euo pipefail
umask 077
SCRIPT="{DEPLOY_SCRIPT}"
DRY_RUN=0
VERSION="test"
BUNDLE_ROOT="{bundle_root}"
SOURCE_DIR="{source_dir}"
RUNTIME_DIR="{runtime_dir}"
ENV_FILE="{bundle_root}/env.intranet"
COMPOSE_FILE="{source_dir}/docker/docker-compose.intranet.yaml"
BUNDLED_CONFLICT="keep"
eval "$(awk '{awk_program}' "$SCRIPT")"
install_admin_bundled_resources
""",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, f"stdout={proc.stdout!r}\nstderr={proc.stderr!r}"
    assert "installing bundled resources for super admin pg-super-admin-id (public)..." in proc.stdout
    log_text = exec_log.read_text(encoding="utf-8")
    assert "--owner pg-super-admin-id" in log_text, log_text
    assert "--conflict-policy keep" in log_text, log_text
    # Staging used a per-run unique directory, never the fixed /tmp paths
    # that hold root-owned leftovers, and staged each file exactly once
    # (seeder + manifest) with 0644 modes.
    assert "mktemp -d /tmp/ideer-seed.XXXXXX" in log_text, log_text
    assert "--manifest /tmp/ideer-seed." in log_text, log_text
    assert "/tmp/seed_bundled_resources.py" not in log_text, log_text
    assert "/tmp/bundled-resources.json" not in log_text, log_text
    assert log_text.count("staged /tmp/ideer-seed.") == 2, log_text
    assert log_text.count("mode=644") == 2, log_text
    # Leftovers are untouched and the per-run seed dir is cleaned up.
    assert (container_tmp / "seed_bundled_resources.py").read_text(encoding="utf-8") == ("root-owned leftover from pre-PR docker cp\n")
    assert (container_tmp / "bundled-resources.json").read_text(encoding="utf-8") == ("root-owned leftover from pre-PR docker cp\n")
    assert not list(container_tmp.glob("ideer-seed-*")), list(container_tmp.iterdir())


def test_prepare_creates_container_readable_config_files_under_umask_077(tmp_path: Path) -> None:
    """When the host operator runs prepare with umask 077, non-secret runtime
    configs mounted into the non-root gateway container must still be 0644,
    while auth secrets stay 0600."""
    bundle_root = _make_bundle(tmp_path)
    env = _env_with_fake_docker(tmp_path)

    proc = subprocess.run(
        [
            "bash",
            "-c",
            f"umask 077 && exec bash '{DEPLOY_SCRIPT}' --bundle-root '{bundle_root}' --version test --skip-check prepare",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    assert (bundle_root / "runtime" / "config.yaml").stat().st_mode & 0o777 == 0o644
    assert (bundle_root / "runtime" / "data" / "extensions-config" / "extensions_config.json").stat().st_mode & 0o777 == 0o644
    assert (bundle_root / "runtime" / "data" / ".better-auth-secret").stat().st_mode & 0o777 == 0o600
    assert (bundle_root / "runtime" / "data" / ".internal-auth-token").stat().st_mode & 0o777 == 0o600
    # Bind-mounted source trees (resources/workflows/docs/vendor) are read by
    # the non-root gateway (UID 10001): extraction under host umask 077 must
    # not leave them 0700/0600.
    source_dir = bundle_root / "source"
    for directory in (
        source_dir,
        source_dir / "resources",
        source_dir / "resources" / "skills",
        source_dir / "resources" / "skills" / "demo",
        source_dir / "workflows",
        source_dir / "docs",
        source_dir / "vendor",
    ):
        mode = directory.stat().st_mode & 0o777
        assert mode & 0o005 == 0o005, f"{directory} mode {mode:o} is not traversable/readable by other users"
        assert mode & 0o444 == 0o444, f"{directory} mode {mode:o} is not world-readable"
    for file in (
        source_dir / "resources" / "skills" / "demo" / "SKILL.md",
        source_dir / "workflows" / "fault-zeroing.yaml",
        source_dir / "docs" / "fault-zeroing-agent" / "agent" / "SOUL.md",
        source_dir / "docker" / "nginx" / "nginx.conf",
        source_dir / "vendor" / "officecli" / "officecli",
    ):
        mode = file.stat().st_mode & 0o777
        assert mode & 0o444 == 0o444, f"{file} mode {mode:o} is not world-readable"
    # The incremental path must repair permissions the same way.
    script = DEPLOY_SCRIPT.read_text(encoding="utf-8")
    incremental_branch = script[script.index('if [ "$bundle_type" = "incremental" ]; then') : script.index('    if [ -d "$SOURCE_DIR/backend" ]')]
    assert "make_source_tree_container_readable" in incremental_branch, incremental_branch


# ── Sandbox network proxy bundling + x86-64/Docker >= 28 baseline (#252) ──

SANDBOX_PROXY_DOCKERFILE = REPO_ROOT / "docker" / "sandbox-network-proxy" / "Dockerfile"


def _write_fake_elf(path: Path, *, e_machine: int, elf_class: int = 2, little_endian: bool = True) -> None:
    """Write a minimal valid ELF header with the specified e_machine."""
    import struct

    data_encoding = 1 if little_endian else 2
    endian = "<" if little_endian else ">"
    header = bytearray(64)
    header[0:4] = b"\x7fELF"
    header[4] = elf_class
    header[5] = data_encoding
    header[6] = 1  # EV_CURRENT
    struct.pack_into(endian + "H", header, 16, 3)  # ET_DYN
    struct.pack_into(endian + "H", header, 18, e_machine)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(header))
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _make_minimal_package_repo(tmp_path: Path) -> Path:
    """Create a tiny self-contained repo layout to exercise package-intranet-offline.sh."""
    repo = tmp_path / "mini-repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "package-intranet-offline.sh").write_text(PACKAGE_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    (repo / "scripts" / "package-intranet-offline.sh").chmod(0o755)
    (repo / "scripts" / "deploy-intranet.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    (repo / "scripts" / "check-intranet.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    (repo / "scripts" / "_sandbox_config.sh").write_text((REPO_ROOT / "scripts" / "_sandbox_config.sh").read_text(encoding="utf-8"), encoding="utf-8")
    (repo / "scripts" / "_sandbox_config.sh").chmod(0o755)
    (repo / "scripts" / "intranet_bundle_manifest.py").write_text(MANIFEST_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    if VERIFY_SCRIPT.is_file():
        (repo / "scripts" / "verify-sandbox-offline.py").write_text(VERIFY_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    (repo / "docs" / "deployment").mkdir(parents=True)
    (repo / "docs" / "deployment" / GUIDE_FILE.name).write_text("# guide\n", encoding="utf-8")
    (repo / "docker" / "sandbox").mkdir(parents=True)
    (repo / "docker" / "sandbox" / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    (repo / "docker" / "sandbox-network-proxy").mkdir(parents=True)
    (repo / "docker" / "sandbox-network-proxy" / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    (repo / "backend").mkdir()
    (repo / "frontend").mkdir()
    (repo / "resources" / "skills" / "demo").mkdir(parents=True)
    (repo / "resources" / "skills" / "demo" / "SKILL.md").write_text("# demo\n", encoding="utf-8")
    (repo / "vendor" / "officecli").mkdir(parents=True)
    (repo / "workflows").mkdir()
    (repo / ".env.example").write_text("", encoding="utf-8")
    (repo / "Makefile").write_text("", encoding="utf-8")
    (repo / "README.md").write_text("", encoding="utf-8")
    (repo / "config.example.yaml").write_text("models: []\n", encoding="utf-8")
    (repo / "config.intranet.yaml").write_text("models: []\n", encoding="utf-8")
    (repo / "extensions_config.example.json").write_text("{}\n", encoding="utf-8")
    (repo / "bundled-skills.txt").write_text("demo\n", encoding="utf-8")
    (repo / "bundled-resources.json").write_text('{"resources":[{"type":"skill","slug":"demo"}]}\n', encoding="utf-8")
    return repo


def test_package_full_bundle_builds_and_saves_sandbox_network_proxy(tmp_path: Path) -> None:
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)

    proc = _run_package(output_dir, env)

    assert proc.returncode == 0, proc.stderr

    docker_calls = docker_log.read_text(encoding="utf-8").splitlines()
    proxy_builds = [line for line in docker_calls if line.startswith("build ") and "ideer-sandbox-network-proxy:test" in line]
    assert len(proxy_builds) == 1, docker_calls
    build = proxy_builds[0]
    assert "--platform linux/amd64" in build
    assert f"-f {SANDBOX_PROXY_DOCKERFILE}" in build
    assert build.endswith(f" {REPO_ROOT}")

    save_lines = [line for line in proc.stdout.splitlines() if line.startswith("FAKE-SAVE:")]
    assert save_lines, proc.stdout
    assert "ideer-sandbox-network-proxy:test" in save_lines[0]

    manifest_data = json.loads((output_dir / "bundle-manifest.json").read_text(encoding="utf-8"))
    assert manifest_data["sandbox_network_proxy_image"] == "ideer-sandbox-network-proxy:test"
    assert "docker/sandbox-network-proxy/Dockerfile" in manifest_data["sandbox_network_proxy_recipe"]

    manifest_text = (output_dir / "MANIFEST.txt").read_text(encoding="utf-8")
    assert "ideer-sandbox-network-proxy:test" in manifest_text
    assert "ghcr.io" not in manifest_text


def test_package_no_sandbox_skips_sandbox_network_proxy(tmp_path: Path) -> None:
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)

    proc = _run_package(output_dir, env, "--no-sandbox")

    assert proc.returncode == 0, proc.stderr

    docker_calls = docker_log.read_text(encoding="utf-8").splitlines()
    assert not any("ideer-sandbox-network-proxy" in line for line in docker_calls), docker_calls
    save_lines = [line for line in proc.stdout.splitlines() if line.startswith("FAKE-SAVE:")]
    assert "ideer-sandbox-network-proxy" not in save_lines[0]
    manifest_data = json.loads((output_dir / "bundle-manifest.json").read_text(encoding="utf-8"))
    assert manifest_data["sandbox_network_proxy_image"] is None
    assert manifest_data["sandbox_network_proxy_recipe"] is None


def test_package_incremental_bundle_skips_sandbox_network_proxy(tmp_path: Path) -> None:
    base_dir = _write_incremental_base(tmp_path, wheel_recipe=EXPECTED_WHEEL_RECIPE)
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)

    proc = _run_package(output_dir, env, "--incremental", "--incremental-from", str(base_dir))

    assert proc.returncode == 0, proc.stderr

    docker_calls = docker_log.read_text(encoding="utf-8").splitlines()
    assert not any("ideer-sandbox-network-proxy" in line for line in docker_calls), docker_calls
    save_lines = [line for line in proc.stdout.splitlines() if line.startswith("FAKE-SAVE:")]
    assert "ideer-sandbox-network-proxy" not in save_lines[0]
    manifest_text = (output_dir / "MANIFEST.txt").read_text(encoding="utf-8")
    assert "ideer-sandbox-network-proxy:test" in manifest_text
    assert "not included" in manifest_text


@pytest.mark.parametrize("platform", ["linux/arm64", "linux/arm/v7", "darwin/arm64"])
def test_package_rejects_non_x86_64_platform(tmp_path: Path, platform: str) -> None:
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)

    proc = _run_package(output_dir, env, "--platform", platform)

    assert proc.returncode != 0
    assert "linux/amd64" in proc.stderr and "x86-64" in proc.stderr
    assert not docker_log.exists(), "must fail fast before any docker build/pull/save"


@pytest.mark.parametrize("docker_version", ["24.0.0", "27.5.1", "invalid", ""])
def test_package_rejects_docker_engine_below_28(tmp_path: Path, docker_version: str) -> None:
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    env["FAKE_DOCKER_VERSION"] = docker_version
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)

    proc = _run_package(output_dir, env)

    assert proc.returncode != 0
    assert "Docker Engine 28" in proc.stderr or "Docker Engine >= 28" in proc.stderr
    assert not docker_log.exists(), "must fail fast before any docker build/pull/save"


@pytest.mark.parametrize("docker_arch", ["aarch64", "arm64", "armv7l", ""])
def test_package_rejects_non_x86_64_docker_daemon(tmp_path: Path, docker_arch: str) -> None:
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    env["FAKE_DOCKER_ARCH"] = docker_arch
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)

    proc = _run_package(output_dir, env)

    assert proc.returncode != 0
    assert "x86-64" in proc.stderr
    assert not docker_log.exists(), "must fail fast before any docker build/pull/save"


@pytest.mark.parametrize(
    ("e_machine", "expected_label"),
    [
        (183, "aarch64"),
        (40, "arm"),
    ],
)
def test_package_rejects_non_x86_64_bundled_elf_binary(tmp_path: Path, e_machine: int, expected_label: str) -> None:
    repo = _make_minimal_package_repo(tmp_path)
    _write_fake_elf(repo / "vendor" / "officecli" / "officecli", e_machine=e_machine)
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)

    proc = subprocess.run(
        ["bash", str(repo / "scripts" / "package-intranet-offline.sh"), "--version", "test", "--output-dir", str(output_dir)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode != 0
    assert "vendor/officecli/officecli" in proc.stderr
    assert "x86-64" in proc.stderr
    assert expected_label in proc.stderr.lower()
    assert not docker_log.exists(), "must fail fast before any docker build/pull/save"


def test_package_accepts_x86_64_elf_and_non_elf_script(tmp_path: Path) -> None:
    repo = _make_minimal_package_repo(tmp_path)
    _write_fake_elf(repo / "vendor" / "officecli" / "officecli", e_machine=62)
    helper_sh = repo / "resources" / "skills" / "demo" / "run.sh"
    helper_sh.write_text("#!/usr/bin/env sh\necho ok\n", encoding="utf-8")
    helper_sh.chmod(0o755)
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)

    proc = subprocess.run(
        ["bash", str(repo / "scripts" / "package-intranet-offline.sh"), "--version", "test", "--output-dir", str(output_dir)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr


# ── Deploy proxy-tag propagation + preflight baseline (#252) ──────────


def _write_sandbox_network_runtime(
    bundle_root: Path,
    *,
    sandbox_use: str = AIO_SANDBOX_PROVIDER,
    sandbox_image: str = "ideer-sandbox:latest",
    proxy_image: str | None = "ideer-sandbox-network-proxy:latest",
    env_proxy_image: str | None = None,
) -> None:
    runtime_dir = bundle_root / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    network_lines = "  network:\n    mode: isolated\n    allow_domains: []\n    approval: deny\n"
    if proxy_image is not None:
        network_lines += f"    proxy_image: {proxy_image}\n"
    (runtime_dir / "config.yaml").write_text(
        f"config_version: 63\nlog_level: info\nmodels: []\nsandbox:\n  use: {sandbox_use}\n  image: {sandbox_image}\n{network_lines}",
        encoding="utf-8",
    )
    (runtime_dir / ".env").write_text("", encoding="utf-8")
    (runtime_dir / "frontend.env").write_text("", encoding="utf-8")
    extensions_dir = runtime_dir / "data" / "extensions-config"
    extensions_dir.mkdir(parents=True, exist_ok=True)
    (extensions_dir / "extensions_config.json").write_text('{"mcpServers":{},"skills":{}}\n', encoding="utf-8")
    (runtime_dir / "data").mkdir(exist_ok=True)
    (runtime_dir / "data" / "SOUL.md").write_text("existing soul\n", encoding="utf-8")
    if env_proxy_image is not None:
        (bundle_root / "env.intranet").write_text(
            f"IDEER_SANDBOX_NETWORK_PROXY_IMAGE={env_proxy_image}\n",
            encoding="utf-8",
        )


def test_prepare_switches_template_proxy_image_to_bundled_tag(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path)
    _write_sandbox_network_runtime(bundle_root, proxy_image="ideer-sandbox-network-proxy:latest")
    env = _sandbox_env(tmp_path, ["ideer-sandbox:test", "ideer-sandbox-network-proxy:test"])

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode == 0, proc.stderr
    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["network"]["proxy_image"] == "ideer-sandbox-network-proxy:test"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_SANDBOX_NETWORK_PROXY_IMAGE=ideer-sandbox-network-proxy:test" in env_text


def test_prepare_switches_public_registry_proxy_image_when_missing_locally(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path)
    _write_sandbox_network_runtime(
        bundle_root,
        proxy_image="ghcr.io/bytedance/deer-flow-sandbox-network-proxy:latest",
    )
    env = _sandbox_env(tmp_path, ["ideer-sandbox:test", "ideer-sandbox-network-proxy:test"])

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode == 0, proc.stderr
    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["network"]["proxy_image"] == "ideer-sandbox-network-proxy:test"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_SANDBOX_NETWORK_PROXY_IMAGE=ideer-sandbox-network-proxy:test" in env_text


def test_prepare_inserts_proxy_image_when_missing_from_sandbox_network_block(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path)
    _write_sandbox_network_runtime(bundle_root, proxy_image=None)
    env = _sandbox_env(tmp_path, ["ideer-sandbox:test", "ideer-sandbox-network-proxy:test"])

    first = _run_deploy(bundle_root, "prepare", env=env)
    assert first.returncode == 0, first.stderr
    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["network"]["proxy_image"] == "ideer-sandbox-network-proxy:test"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert env_text.count("IDEER_SANDBOX_NETWORK_PROXY_IMAGE=") == 1
    assert "IDEER_SANDBOX_NETWORK_PROXY_IMAGE=ideer-sandbox-network-proxy:test" in env_text

    second = _run_deploy(bundle_root, "prepare", env=env)
    assert second.returncode == 0, second.stderr
    cfg2 = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg2["sandbox"]["network"]["proxy_image"] == "ideer-sandbox-network-proxy:test"
    env_text2 = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert env_text2.count("IDEER_SANDBOX_NETWORK_PROXY_IMAGE=") == 1


def test_prepare_switches_existing_bundled_proxy_tag_on_upgrade(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path, version="v2")
    _write_sandbox_network_runtime(
        bundle_root,
        proxy_image="ideer-sandbox-network-proxy:v1",
        env_proxy_image="ideer-sandbox-network-proxy:v1",
    )
    env = _sandbox_env(
        tmp_path,
        [
            "ideer-sandbox:v2",
            "ideer-sandbox-network-proxy:v1",
            "ideer-sandbox-network-proxy:v2",
        ],
    )

    first = _run_deploy(bundle_root, "prepare", env=env, version="v2")
    assert first.returncode == 0, first.stderr
    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["network"]["proxy_image"] == "ideer-sandbox-network-proxy:v2"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_SANDBOX_NETWORK_PROXY_IMAGE=ideer-sandbox-network-proxy:v2" in env_text
    assert env_text.count("IDEER_SANDBOX_NETWORK_PROXY_IMAGE=") == 1


def test_prepare_preserves_custom_local_proxy_image(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path)
    custom = "harbor.internal.com/team/netproxy:custom"
    _write_sandbox_network_runtime(bundle_root, proxy_image=custom)
    env = _sandbox_env(tmp_path, [custom, "ideer-sandbox:test", "ideer-sandbox-network-proxy:test"])

    proc = _run_deploy(bundle_root, "prepare", env=env)
    assert proc.returncode == 0, proc.stderr
    cfg = yaml.safe_load((bundle_root / "runtime" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["sandbox"]["network"]["proxy_image"] == custom
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert "IDEER_SANDBOX_NETWORK_PROXY_IMAGE=" not in env_text


def test_prepare_dry_run_does_not_rewrite_proxy_image(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path, version="v2")
    _write_sandbox_network_runtime(
        bundle_root,
        proxy_image="ideer-sandbox-network-proxy:v1",
        env_proxy_image="ideer-sandbox-network-proxy:v1",
    )
    config_path = bundle_root / "runtime" / "config.yaml"
    env_path = bundle_root / "env.intranet"
    config_before = config_path.read_text(encoding="utf-8")
    env_before = env_path.read_text(encoding="utf-8")
    env = _sandbox_env(tmp_path, ["ideer-sandbox-network-proxy:v1", "ideer-sandbox-network-proxy:v2"])

    proc = _run_deploy(bundle_root, "--dry-run", "prepare", env=env, version="v2")
    assert proc.returncode == 0, proc.stderr
    assert "[dry-run]" in proc.stdout
    assert config_path.read_text(encoding="utf-8") == config_before
    assert env_path.read_text(encoding="utf-8") == env_before


def test_load_reuses_local_sandbox_proxy_tag_for_incremental_bundle(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path, version="v2")
    env = _env_with_fake_docker(tmp_path)
    env["FAKE_DOCKER_IMAGES"] = "\n".join(
        [
            "ideer-gateway:v2",
            "ideer-frontend:v2",
            "nginx:alpine",
            "ideer-sandbox:v1",
            "ideer-sandbox-network-proxy:v1",
        ]
    )
    env["FAKE_DOCKER_INSPECTABLE"] = "ideer-gateway:v2\nideer-frontend:v2\nnginx:alpine\nideer-sandbox:v1\nideer-sandbox-network-proxy:v1"

    proc = _run_deploy(bundle_root, "load", env=env, version="v2")

    assert proc.returncode == 0, proc.stderr
    assert "retagging local ideer-sandbox-network-proxy:v1" in proc.stdout
    assert "reusing local ideer-sandbox-network-proxy:v1" in proc.stderr


@pytest.mark.parametrize("docker_version", ["24.0.0", "27.5.1", "invalid", ""])
def test_check_script_fails_fast_on_docker_engine_below_28(tmp_path: Path, docker_version: str) -> None:
    bundle_root = _make_bundle(tmp_path)
    (bundle_root / "config.intranet.yaml").write_text("models: []\n", encoding="utf-8")
    env = _env_with_fake_docker(tmp_path)
    env["FAKE_DOCKER_VERSION"] = docker_version

    proc = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        cwd=bundle_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "Docker Engine" in combined and "28" in combined
    assert "FAILED" in combined


@pytest.mark.parametrize("docker_arch", ["aarch64", "arm64", "armv7l", ""])
def test_check_script_fails_fast_on_non_x86_64_architecture(tmp_path: Path, docker_arch: str) -> None:
    bundle_root = _make_bundle(tmp_path)
    (bundle_root / "config.intranet.yaml").write_text("models: []\n", encoding="utf-8")
    env = _env_with_fake_docker(tmp_path)
    env["FAKE_DOCKER_ARCH"] = docker_arch

    proc = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        cwd=bundle_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "x86-64" in combined
    assert "FAILED" in combined


def test_check_script_inspects_bundled_sandbox_network_proxy_image(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path)
    (bundle_root / "config.intranet.yaml").write_text(
        "models: []\nsandbox:\n  network:\n    mode: isolated\n    proxy_image: ideer-sandbox-network-proxy:test\n",
        encoding="utf-8",
    )
    (bundle_root / "env.intranet").write_text(
        "PORT=2026\nIDEER_GATEWAY_IMAGE=ideer-gateway:test\nIDEER_SANDBOX_IMAGE=ideer-sandbox:test\nIDEER_SANDBOX_NETWORK_PROXY_IMAGE=ideer-sandbox-network-proxy:test\n",
        encoding="utf-8",
    )

    proc = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        cwd=bundle_root,
        env=_env_with_fake_docker(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    assert "ideer-sandbox-network-proxy:test... OK" in proc.stdout


def test_check_script_warns_when_isolated_proxy_image_uses_public_registry(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path)
    (bundle_root / "config.intranet.yaml").write_text(
        "models: []\nsandbox:\n  network:\n    mode: isolated\n    proxy_image: ghcr.io/bytedance/deer-flow-sandbox-network-proxy:latest\n",
        encoding="utf-8",
    )

    proc = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        cwd=bundle_root,
        env=_env_with_fake_docker(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    assert "ghcr.io/bytedance/deer-flow-sandbox-network-proxy:latest" in proc.stdout
    assert "WARNING:" in proc.stdout and "public registry" in proc.stdout


@pytest.mark.parametrize(
    "raw_proxy_line",
    [
        '    proxy_image: "ideer-sandbox-network-proxy:latest"',
        "    proxy_image: 'ideer-sandbox-network-proxy:latest'",
        '    proxy_image: "ghcr.io/bytedance/deer-flow-sandbox-network-proxy:latest" # public default',
        "    proxy_image: docker.io/library/ideer-sandbox-network-proxy:latest",
        '    proxy_image: ""',
        "    proxy_image: ''",
        "    proxy_image: null",
    ],
)
def test_prepare_rewrites_quoted_empty_commented_and_public_proxy_image_variants(
    tmp_path: Path,
    raw_proxy_line: str,
) -> None:
    bundle_root = _make_bundle(tmp_path, version="v2")
    runtime_dir = bundle_root / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    (runtime_dir / "config.yaml").write_text(
        "config_version: 63\nlog_level: info\nmodels: []\nsandbox:\n"
        f"  use: {AIO_SANDBOX_PROVIDER}\n"
        "  image: ideer-sandbox:v2\n"
        "  network:\n"
        "    mode: isolated # intranet default\n"
        "    allow_domains: []\n"
        "    approval: deny\n"
        f"{raw_proxy_line}\n",
        encoding="utf-8",
    )
    (runtime_dir / ".env").write_text("", encoding="utf-8")
    (runtime_dir / "frontend.env").write_text("", encoding="utf-8")
    (runtime_dir / "extensions_config.json").write_text('{"mcpServers":{},"skills":{}}\n', encoding="utf-8")
    (runtime_dir / "data").mkdir(exist_ok=True)
    (runtime_dir / "data" / "SOUL.md").write_text("existing soul\n", encoding="utf-8")
    (bundle_root / "env.intranet").write_text(
        "IDEER_SANDBOX_IMAGE=ideer-sandbox:v2\nIDEER_SANDBOX_NETWORK_PROXY_IMAGE=ideer-sandbox-network-proxy:v1\n",
        encoding="utf-8",
    )
    env = _sandbox_env(tmp_path, ["ideer-sandbox:v2", "ideer-sandbox-network-proxy:v2"])

    proc = _run_deploy(bundle_root, "prepare", env=env, version="v2")

    assert proc.returncode == 0, proc.stderr
    raw_cfg = (runtime_dir / "config.yaml").read_text(encoding="utf-8")
    assert raw_cfg.count("proxy_image:") == 1, raw_cfg
    cfg = yaml.safe_load(raw_cfg)
    assert cfg["sandbox"]["network"]["proxy_image"] == "ideer-sandbox-network-proxy:v2"
    env_text = (bundle_root / "env.intranet").read_text(encoding="utf-8")
    assert env_text.count("IDEER_SANDBOX_NETWORK_PROXY_IMAGE=") == 1
    assert "IDEER_SANDBOX_NETWORK_PROXY_IMAGE=ideer-sandbox-network-proxy:v2" in env_text


def test_prepare_deduplicates_duplicate_proxy_image_keys_in_sandbox_network(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path, version="v2")
    runtime_dir = bundle_root / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    (runtime_dir / "config.yaml").write_text(
        f'config_version: 63\nlog_level: info\nmodels: []\nsandbox:\n  use: {AIO_SANDBOX_PROVIDER}\n  image: ideer-sandbox:v2\n  network:\n    mode: isolated\n    proxy_image: ideer-sandbox-network-proxy:v1\n    proxy_image: ""\n',
        encoding="utf-8",
    )
    (runtime_dir / ".env").write_text("", encoding="utf-8")
    (runtime_dir / "frontend.env").write_text("", encoding="utf-8")
    (runtime_dir / "extensions_config.json").write_text('{"mcpServers":{},"skills":{}}\n', encoding="utf-8")
    (runtime_dir / "data").mkdir(exist_ok=True)
    (runtime_dir / "data" / "SOUL.md").write_text("existing soul\n", encoding="utf-8")
    env = _sandbox_env(tmp_path, ["ideer-sandbox:v2", "ideer-sandbox-network-proxy:v2"])

    proc = _run_deploy(bundle_root, "prepare", env=env, version="v2")

    assert proc.returncode == 0, proc.stderr
    raw_cfg = (runtime_dir / "config.yaml").read_text(encoding="utf-8")
    assert raw_cfg.count("proxy_image:") == 1, raw_cfg
    cfg = yaml.safe_load(raw_cfg)
    assert cfg["sandbox"]["network"]["proxy_image"] == "ideer-sandbox-network-proxy:v2"


def test_prepare_validate_runtime_warns_when_effective_proxy_image_not_loaded_yet(tmp_path: Path) -> None:
    """Pre-load ``prepare`` must not die on a missing local proxy image.

    The image only arrives with ``docker load`` (run by ``up`` after
    ``prepare_bundle``), so a missing local copy here is a warning, not a
    fatal error; the strict check runs after loading instead.
    """
    bundle_root = _make_bundle(tmp_path)
    _write_sandbox_network_runtime(
        bundle_root,
        sandbox_image="ideer-sandbox:test",
        proxy_image="ideer-sandbox-network-proxy:latest",
    )
    env = _sandbox_env(tmp_path, ["ideer-sandbox:test"])

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode == 0, proc.stderr
    assert "ideer-sandbox-network-proxy:latest" in proc.stderr
    assert "warning" in proc.stderr.lower()


def test_up_dry_run_reaches_load_images_before_proxy_image_check(tmp_path: Path) -> None:
    """A fresh deploy whose proxy image is not yet loaded must reach
    ``load_images`` instead of dying in ``prepare_bundle``/pre-check."""
    bundle_root = _make_bundle(tmp_path)
    _write_sandbox_network_runtime(
        bundle_root,
        sandbox_image="ideer-sandbox:latest",
        proxy_image="ideer-sandbox-network-proxy:latest",
        env_proxy_image="ideer-sandbox-network-proxy:latest",
    )
    env = _sandbox_env(tmp_path, ["ideer-sandbox:test"])

    proc = _run_deploy(bundle_root, "--dry-run", "up", env=env)

    assert proc.returncode == 0, proc.stderr
    assert "[dry-run] docker load -i" in proc.stdout
    assert "ideer-sandbox-network-proxy:latest" in proc.stderr


def test_up_with_no_load_fails_fast_on_missing_proxy_image_after_load_step(tmp_path: Path) -> None:
    """Once the load step has run, a genuinely missing proxy image must
    still fail fast before ``compose up`` starts services."""
    bundle_root = _make_bundle(tmp_path)
    _write_sandbox_network_runtime(
        bundle_root,
        sandbox_image="ideer-sandbox:test",
        proxy_image="ideer-sandbox-network-proxy:latest",
    )
    env = _sandbox_env(tmp_path, ["ideer-sandbox:test"])

    proc = _run_deploy(bundle_root, "--no-load", "up", env=env)

    assert proc.returncode != 0
    assert "skipping docker load" in proc.stdout
    assert "starting services..." not in proc.stdout
    assert "ideer-sandbox-network-proxy:latest" in proc.stderr


def test_prepare_validate_runtime_fails_fast_when_effective_proxy_image_empty(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path)
    _write_sandbox_network_runtime(
        bundle_root,
        sandbox_image="ideer-sandbox:test",
        proxy_image='""',
    )
    env = _sandbox_env(tmp_path, ["ideer-sandbox:test"])

    proc = _run_deploy(bundle_root, "prepare", env=env)

    assert proc.returncode != 0
    assert "proxy_image" in proc.stderr


def test_check_script_handles_inline_comments_and_warns_when_effective_proxy_image_not_loaded(tmp_path: Path) -> None:
    """A pre-load pre-check must not fail just because the proxy image has
    not been loaded yet: ``deploy-intranet.sh up`` loads it. The public
    registry warning is preserved."""
    bundle_root = _make_bundle(tmp_path)
    (bundle_root / "config.intranet.yaml").write_text(
        'models: []\nsandbox:\n  network:\n    mode: isolated # intranet default\n    proxy_image: "ghcr.io/bytedance/deer-flow-sandbox-network-proxy:latest" # public\n',
        encoding="utf-8",
    )
    env = _sandbox_env(tmp_path, ["ideer-gateway:test", "ideer-frontend:test", "nginx:alpine"])

    proc = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        cwd=bundle_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    combined = proc.stdout + proc.stderr
    assert "public registry" in combined
    assert "ghcr.io/bytedance/deer-flow-sandbox-network-proxy:latest" in combined
    assert "WARNING" in combined
    assert "PASSED" in combined


def test_check_script_warns_when_local_proxy_image_tag_not_loaded_yet(tmp_path: Path) -> None:
    bundle_root = _make_bundle(tmp_path)
    (bundle_root / "config.intranet.yaml").write_text(
        "models: []\nsandbox:\n  network:\n    mode: isolated\n    proxy_image: ideer-sandbox-network-proxy:latest\n",
        encoding="utf-8",
    )
    env = _sandbox_env(tmp_path, ["ideer-gateway:test", "ideer-frontend:test", "nginx:alpine", "ideer-sandbox:test"])

    proc = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        cwd=bundle_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    combined = proc.stdout + proc.stderr
    assert "ideer-sandbox-network-proxy:latest" in combined
    assert "WARNING" in combined
    assert "PASSED" in combined


def test_check_script_fails_when_isolated_proxy_image_is_empty(tmp_path: Path) -> None:
    """An empty ``proxy_image`` is a configuration error, not a load-order
    issue, so the pre-check still fails on it."""
    bundle_root = _make_bundle(tmp_path)
    (bundle_root / "config.intranet.yaml").write_text(
        'models: []\nsandbox:\n  network:\n    mode: isolated\n    proxy_image: ""\n',
        encoding="utf-8",
    )
    env = _sandbox_env(tmp_path, ["ideer-gateway:test", "ideer-frontend:test", "nginx:alpine"])

    proc = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        cwd=bundle_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "proxy_image" in combined
    assert "FAILED" in combined


def test_package_fails_fast_on_non_x86_64_sandbox_image_arch(tmp_path: Path) -> None:
    repo = _make_minimal_package_repo(tmp_path)
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    env["FAKE_SANDBOX_IMAGE_ARCH"] = "arm64"
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)

    proc = subprocess.run(
        ["bash", str(repo / "scripts" / "package-intranet-offline.sh"), "--version", "test", "--output-dir", str(output_dir)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode != 0
    assert "arm64" in proc.stderr and "linux/amd64" in proc.stderr
    assert not (output_dir / "ideer-images-test.tar").exists()


def test_package_rejects_elfclass32_x86_64_binary(tmp_path: Path) -> None:
    repo = _make_minimal_package_repo(tmp_path)
    _write_fake_elf(repo / "vendor" / "officecli" / "officecli", e_machine=62, elf_class=1)
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)

    proc = subprocess.run(
        ["bash", str(repo / "scripts" / "package-intranet-offline.sh"), "--version", "test", "--output-dir", str(output_dir)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode != 0
    assert "vendor/officecli/officecli" in proc.stderr
    assert "ELF64" in proc.stderr or "32-bit" in proc.stderr
    assert not docker_log.exists()


def test_package_elf_check_skips_excluded_and_non_whitelisted_skills(tmp_path: Path) -> None:
    repo = _make_minimal_package_repo(tmp_path)
    _write_fake_elf(repo / "vendor" / "officecli" / "officecli", e_machine=62)
    _write_fake_elf(repo / "resources" / "skills" / "unlisted-skill" / "bin" / "tool", e_machine=183)
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)

    proc = subprocess.run(
        ["bash", str(repo / "scripts" / "package-intranet-offline.sh"), "--version", "test", "--output-dir", str(output_dir)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr


def test_package_dies_when_sandbox_offline_verification_fails(tmp_path: Path) -> None:
    repo = _make_minimal_package_repo(tmp_path)
    output_dir = tmp_path / "bundle"
    env = _env_with_fake_docker(tmp_path)
    env["FAKE_SANDBOX_VERIFY_EXIT"] = "1"
    docker_log = tmp_path / "docker-calls.log"
    env["FAKE_DOCKER_LOG"] = str(docker_log)

    proc = subprocess.run(
        ["bash", str(repo / "scripts" / "package-intranet-offline.sh"), "--version", "test", "--output-dir", str(output_dir)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode != 0
    assert "sandbox offline verification failed" in proc.stderr
    assert not (output_dir / "ideer-images-test.tar").exists()
