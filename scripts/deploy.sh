#!/usr/bin/env bash
#
# deploy.sh - Build, start, or stop iDeer production services
#
# Commands:
#   deploy.sh                    — build + start
#   deploy.sh build              — build all images (mode-agnostic)
#   deploy.sh start              — start from pre-built images
#   deploy.sh down               — stop and remove containers
#
# Sandbox mode (local / aio / provisioner) is auto-detected from config.yaml.
#
# Examples:
#   deploy.sh                    # build + start
#   deploy.sh build              # build all images
#   deploy.sh start              # start pre-built images
#   deploy.sh down               # stop and remove containers
#
# Must be run from the repo root directory.

set -e

case "${1:-}" in
    build|start|down)
        CMD="$1"
        if [ -n "${2:-}" ]; then
            echo "Unknown argument: $2"
            echo "Usage: deploy.sh [build|start|down]"
            exit 1
        fi
        ;;
    "")
        CMD=""
        ;;
    *)
        echo "Unknown argument: $1"
        echo "Usage: deploy.sh [build|start|down]"
        exit 1
        ;;
esac

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

DOCKER_DIR="$REPO_ROOT/docker"
COMPOSE_CMD=(docker compose -p ideer -f "$DOCKER_DIR/docker-compose.yaml")

# ── Colors ────────────────────────────────────────────────────────────────────

GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

# ── IDEER_HOME ────────────────────────────────────────────────────────────

if [ -z "$IDEER_HOME" ]; then
    export IDEER_HOME="$REPO_ROOT/backend/.deer-flow"
fi
echo -e "${BLUE}IDEER_HOME=$IDEER_HOME${NC}"
mkdir -p "$IDEER_HOME"

# ── IDEER_REPO_ROOT (for skills host path in DooD) ───────────────────────

export IDEER_REPO_ROOT="$REPO_ROOT"

# ── config.yaml ───────────────────────────────────────────────────────────────

if [ -z "$IDEER_CONFIG_PATH" ]; then
    export IDEER_CONFIG_PATH="$REPO_ROOT/config.yaml"
fi

if  [ "$CMD" != "down" ] && [ ! -f "$IDEER_CONFIG_PATH" ]; then
    # Try to seed from repo (config.example.yaml is the canonical template)
    if [ -f "$REPO_ROOT/config.example.yaml" ]; then
        cp "$REPO_ROOT/config.example.yaml" "$IDEER_CONFIG_PATH"
        echo -e "${GREEN}✓ Seeded config.example.yaml → $IDEER_CONFIG_PATH${NC}"
        echo -e "${YELLOW}⚠ config.yaml was seeded from the example template.${NC}"
        echo "  Run 'make setup' to generate a minimal config, or edit $IDEER_CONFIG_PATH manually before use."
    else
        echo -e "${RED}✗ No config.yaml found.${NC}"
        echo "  Run 'make setup' from the repo root (recommended),"
        echo "  or 'make config' for the full template, then set the required model API keys."
        exit 1
    fi
elif [ "$CMD" != "down" ]; then
    # 08-L9: 'down' never checks config.yaml; printing a green check mark here
    # implied a verification that did not happen.
    echo -e "${GREEN}✓ config.yaml: $IDEER_CONFIG_PATH${NC}"
fi

# ── extensions_config.json ───────────────────────────────────────────────────

if [ -z "$IDEER_EXTENSIONS_CONFIG_PATH" ]; then
    export IDEER_EXTENSIONS_CONFIG_PATH="$REPO_ROOT/extensions_config.json"
fi

if [ ! -f "$IDEER_EXTENSIONS_CONFIG_PATH" ]; then
    if [ -f "$REPO_ROOT/extensions_config.json" ]; then
        cp "$REPO_ROOT/extensions_config.json" "$IDEER_EXTENSIONS_CONFIG_PATH"
        echo -e "${GREEN}✓ Seeded extensions_config.json → $IDEER_EXTENSIONS_CONFIG_PATH${NC}"
    else
        # Create a minimal empty config so the gateway doesn't fail on startup
        echo '{"mcpServers":{},"skills":{}}' > "$IDEER_EXTENSIONS_CONFIG_PATH"
        echo -e "${YELLOW}⚠ extensions_config.json not found, created empty config at $IDEER_EXTENSIONS_CONFIG_PATH${NC}"
    fi
else
    echo -e "${GREEN}✓ extensions_config.json: $IDEER_EXTENSIONS_CONFIG_PATH${NC}"
fi

# ── Runtime identity + data-dir ownership migration (08-M5, issue #83) ───────
# gateway/workflow-worker no longer run as root: compose starts them as
# IDEER_UID:IDEER_GID (image default 10001), so the mounted IDEER_HOME and the
# extensions config must be writable by that identity. Resolution order:
#   1. explicit $IDEER_UID / $IDEER_GID from the environment,
#   2. the existing non-root owner of $IDEER_HOME (adopt it — already writable,
#      the common fresh non-root deploy needs no migration at all),
#   3. the image default 10001:10001 — one-time chown of the root-owned
#      leftovers that previous root-based deployments created (08-H2 smoke).
# When the chown cannot run (non-root operator without a usable helper image)
# the deploy fails closed with the manual fix instead of starting a runtime
# that cannot write its own database.

_path_owner() {
    # Print "<uid> <gid>" for a path (GNU stat first, then BSD), or nothing.
    # Always exits 0: callers run under `set -e` and treat empty output as
    # "unknown owner".
    if stat -c '%u %g' "$1" >/dev/null 2>&1; then
        stat -c '%u %g' "$1"
    elif stat -f '%u %g' "$1" >/dev/null 2>&1; then
        stat -f '%u %g' "$1"
    fi
    return 0
}

_migrate_ownership() {
    # chown one path to the runtime identity; fall back to a one-shot chown
    # inside a locally available image when the operator is not root.
    local target="$1" recursive="$2" helper="" candidate
    local owner
    owner="$(_path_owner "$target")"
    [ "$owner" = "$IDEER_UID $IDEER_GID" ] && return 0
    if [ "$(id -u)" = "0" ]; then
        if [ "$recursive" = "recursive" ]; then
            chown -R "$IDEER_UID:$IDEER_GID" "$target"
        else
            chown "$IDEER_UID:$IDEER_GID" "$target"
        fi
        echo -e "${GREEN}✓ Migrated ownership of $target to $IDEER_UID:$IDEER_GID${NC}"
        return 0
    fi
    for candidate in "${IDEER_GATEWAY_IMAGE:-ideer-gateway:latest}" nginx:alpine busybox:latest; do
        if docker image inspect "$candidate" >/dev/null 2>&1; then
            helper="$candidate"
            break
        fi
    done
    if [ -z "$helper" ]; then
        echo -e "${RED}✗ Cannot migrate ownership of $target to $IDEER_UID:$IDEER_GID (not root, no helper image).${NC}" >&2
        echo "  Fix manually, then re-run:" >&2
        echo "    sudo chown $([ "$recursive" = "recursive" ] && echo -R || true) $IDEER_UID:$IDEER_GID \"$target\"" >&2
        echo "  Or pin the current owner as the runtime identity:" >&2
        _current_owner="$(_path_owner "$IDEER_HOME")"
        echo "    IDEER_UID=${_current_owner%% *} IDEER_GID=${_current_owner##* } $0" >&2
        exit 1
    fi
    docker run --rm --user 0 -v "$target:/mnt/ideer-ownership" "$helper" \
        chown $([ "$recursive" = "recursive" ] && echo -R || true) "$IDEER_UID:$IDEER_GID" /mnt/ideer-ownership
    echo -e "${GREEN}✓ Migrated ownership of $target to $IDEER_UID:$IDEER_GID (via $helper)${NC}"
}

if [ "$CMD" != "down" ]; then
    _home_owner="$(_path_owner "$IDEER_HOME")"
    _owner_uid="${_home_owner%% *}"
    _owner_gid="${_home_owner##* }"
    if [ -n "$IDEER_UID" ]; then
        export IDEER_GID="${IDEER_GID:-$IDEER_UID}"
    elif [ -n "$_owner_uid" ] && [ "$_owner_uid" != "0" ]; then
        export IDEER_UID="$_owner_uid"
        export IDEER_GID="${IDEER_GID:-$_owner_gid}"
    fi
    export IDEER_UID="${IDEER_UID:-10001}"
    export IDEER_GID="${IDEER_GID:-10001}"
    echo -e "${BLUE}Runtime identity: IDEER_UID=$IDEER_UID IDEER_GID=$IDEER_GID${NC}"
    _migrate_ownership "$IDEER_HOME" recursive
    _migrate_ownership "$IDEER_EXTENSIONS_CONFIG_PATH" file
    # Keep deploy-only secrets out of the runtime identity: deploy.sh re-reads
    # them on every run (possibly as a different user), and the container must
    # not gain read access to the frontend auth secret through the migration.
    for _secret_file in "$IDEER_HOME/.better-auth-secret" "$IDEER_HOME/.internal-auth-token"; do
        [ -f "$_secret_file" ] || continue
        _secret_owner="$(_path_owner "$_secret_file")"
        if [ -n "$_secret_owner" ] && [ "$_secret_owner" != "$_home_owner" ]; then
            chown "${_home_owner%% *}:${_home_owner##* }" "$_secret_file" 2>/dev/null || true
        fi
    done
    unset _home_owner _owner_uid _owner_gid _secret_file _secret_owner
fi

# Compose interpolates UV_EXTRAS from the environment when building the
# gateway image. Resolve it from the same config detector used by local and
# development entrypoints so production builds include optional integrations.
# A repo-root .env is Docker dotenv syntax; read only the UV_EXTRAS assignment
# instead of sourcing arbitrary shell expressions.
if [ -z "${UV_EXTRAS:-}" ] && [ -f "$REPO_ROOT/.env" ]; then
    _dotenv_uv_extras="$(sed -n 's/^UV_EXTRAS[[:space:]]*=[[:space:]]*//p' "$REPO_ROOT/.env" | head -n 1)"
    if [ -n "$_dotenv_uv_extras" ]; then
        export UV_EXTRAS="$_dotenv_uv_extras"
    fi
fi
if [ -z "${UV_EXTRAS:-}" ] && [ -f "$REPO_ROOT/scripts/detect_uv_extras.py" ]; then
    _detect_python=""
    if command -v python3 >/dev/null 2>&1 && python3 -c 'pass' >/dev/null 2>&1; then
        _detect_python=python3
    elif command -v python >/dev/null 2>&1 && python -c 'pass' >/dev/null 2>&1; then
        _detect_python=python
    fi
    _detected_uv_flags=""
    if [ -n "$_detect_python" ]; then
        _detected_uv_flags="$(DEER_FLOW_CONFIG_PATH="$IDEER_CONFIG_PATH" "$_detect_python" "$REPO_ROOT/scripts/detect_uv_extras.py" 2>/dev/null || true)"
    fi
    _detected_uv_extras=""
    while [ -n "$_detected_uv_flags" ]; do
        case "$_detected_uv_flags" in
            '--extra '*)
                _detected_uv_flags="${_detected_uv_flags#--extra }"
                _extra_name="${_detected_uv_flags%% *}"
                if [ -z "$_detected_uv_extras" ]; then _detected_uv_extras="$_extra_name"; else _detected_uv_extras="$_detected_uv_extras,$_extra_name"; fi
                if [ "$_detected_uv_flags" = "$_extra_name" ]; then _detected_uv_flags=""; else _detected_uv_flags="${_detected_uv_flags#$_extra_name }"; fi
                ;;
            *) break ;;
        esac
    done
    if [ -n "$_detected_uv_extras" ]; then
        export UV_EXTRAS="$_detected_uv_extras"
    fi
fi

# Pass an existing dotenv file explicitly so Compose uses the same values as
# the deploy script. The file is never sourced by the shell.
if [ -f "$REPO_ROOT/.env" ]; then
    COMPOSE_CMD+=(--env-file "$REPO_ROOT/.env")
fi

# ── frontend/.env ─────────────────────────────────────────────────────────────
# docker-compose.yaml declares ../frontend/.env as a REQUIRED env_file for the
# frontend service, so a fresh checkout without it failed compose parsing with
# an opaque error. Mirror docker.sh's ensure-from-example behavior (08-L7).
if [ "$CMD" != "down" ] && [ ! -f "$REPO_ROOT/frontend/.env" ]; then
    if [ -f "$REPO_ROOT/frontend/.env.example" ]; then
        cp "$REPO_ROOT/frontend/.env.example" "$REPO_ROOT/frontend/.env"
        echo -e "${GREEN}✓ Created frontend/.env from frontend/.env.example${NC}"
    else
        echo -e "${RED}✗ frontend/.env not found and no frontend/.env.example to copy from.${NC}"
        echo "  Create $REPO_ROOT/frontend/.env before deploying."
        exit 1
    fi
fi


# ── BETTER_AUTH_SECRET ───────────────────────────────────────────────────────
# Required by Next.js in production. Generated once and persisted so auth
# sessions survive container restarts.

_secret_file="$IDEER_HOME/.better-auth-secret"
if [ -z "$BETTER_AUTH_SECRET" ]; then
    if [ -f "$_secret_file" ]; then
        export BETTER_AUTH_SECRET
        BETTER_AUTH_SECRET="$(cat "$_secret_file")"
        echo -e "${GREEN}✓ BETTER_AUTH_SECRET loaded from $_secret_file${NC}"
    else
        export BETTER_AUTH_SECRET
        if command -v python3 > /dev/null 2>&1 && \
            BETTER_AUTH_SECRET="$(python3 -c 'import sys; sys.version_info >= (3, 6) or sys.exit(1); import secrets; print(secrets.token_hex(32))' 2>/dev/null)"; then
            true
        elif command -v python > /dev/null 2>&1 && \
            BETTER_AUTH_SECRET="$(python -c 'import sys; sys.version_info >= (3, 6) or sys.exit(1); import secrets; print(secrets.token_hex(32))' 2>/dev/null)"; then
            true
        elif command -v openssl > /dev/null 2>&1 && \
            BETTER_AUTH_SECRET="$(openssl rand -hex 32)"; then
            true
        else
            echo -e "${RED}✗ Cannot generate BETTER_AUTH_SECRET: python3, python, and openssl are all unavailable.${NC}" >&2
            echo -e "${RED}  Set BETTER_AUTH_SECRET manually before running make up.${NC}" >&2
            exit 1
        fi
        echo "$BETTER_AUTH_SECRET" > "$_secret_file"
        chmod 600 "$_secret_file"
        echo -e "${GREEN}✓ BETTER_AUTH_SECRET generated → $_secret_file${NC}"
    fi
fi

# ── IDEER_INTERNAL_AUTH_TOKEN ────────────────────────────────────────────
# Shared by all Gateway workers so channel workers can call internal Gateway
# APIs even when the request is handled by a different Uvicorn worker.

_internal_auth_token_file="$IDEER_HOME/.internal-auth-token"
if  [ "$CMD" != "down" ] && [ -z "$IDEER_INTERNAL_AUTH_TOKEN" ]; then
    if [ -f "$_internal_auth_token_file" ]; then
        export IDEER_INTERNAL_AUTH_TOKEN
        IDEER_INTERNAL_AUTH_TOKEN="$(cat "$_internal_auth_token_file")"
        echo -e "${GREEN}✓ IDEER_INTERNAL_AUTH_TOKEN loaded from $_internal_auth_token_file${NC}"
    else
        export IDEER_INTERNAL_AUTH_TOKEN
        if command -v python3 > /dev/null 2>&1 && \
            IDEER_INTERNAL_AUTH_TOKEN="$(python3 -c 'import sys; sys.version_info >= (3, 6) or sys.exit(1); import secrets; print(secrets.token_urlsafe(32))' 2>/dev/null)"; then
            true
        elif command -v python > /dev/null 2>&1 && \
            IDEER_INTERNAL_AUTH_TOKEN="$(python -c 'import sys; sys.version_info >= (3, 6) or sys.exit(1); import secrets; print(secrets.token_urlsafe(32))' 2>/dev/null)"; then
            true
        elif command -v openssl > /dev/null 2>&1 && \
            IDEER_INTERNAL_AUTH_TOKEN="$(openssl rand -hex 32)"; then
            true
        else
            echo -e "${RED}✗ Cannot generate IDEER_INTERNAL_AUTH_TOKEN: python3, python, and openssl are all unavailable.${NC}" >&2
            echo -e "${RED}  Set IDEER_INTERNAL_AUTH_TOKEN manually before running make up.${NC}" >&2
            exit 1
        fi
        echo "$IDEER_INTERNAL_AUTH_TOKEN" > "$_internal_auth_token_file"
        chmod 600 "$_internal_auth_token_file"
        echo -e "${GREEN}✓ IDEER_INTERNAL_AUTH_TOKEN generated → $_internal_auth_token_file${NC}"
    fi
fi

# ── detect_sandbox_mode ───────────────────────────────────────────────────────

detect_sandbox_mode() {
    local sandbox_use=""
    local provisioner_url=""

    [ -f "$IDEER_CONFIG_PATH" ] || { echo "local"; return; }

    sandbox_use=$(awk '
        /^[[:space:]]*sandbox:[[:space:]]*$/ { in_sandbox=1; next }
        in_sandbox && /^[^[:space:]#]/ { in_sandbox=0 }
        in_sandbox && /^[[:space:]]*use:[[:space:]]*/ {
            line=$0; sub(/^[[:space:]]*use:[[:space:]]*/, "", line); print line; exit
        }
    ' "$IDEER_CONFIG_PATH")

    provisioner_url=$(awk '
        /^[[:space:]]*sandbox:[[:space:]]*$/ { in_sandbox=1; next }
        in_sandbox && /^[^[:space:]#]/ { in_sandbox=0 }
        in_sandbox && /^[[:space:]]*provisioner_url:[[:space:]]*/ {
            line=$0; sub(/^[[:space:]]*provisioner_url:[[:space:]]*/, "", line); print line; exit
        }
    ' "$IDEER_CONFIG_PATH")

    if [[ "$sandbox_use" == *"deerflow.community.aio_sandbox:AioSandboxProvider"* ]]; then
        if [ -n "$provisioner_url" ]; then
            echo "provisioner"
        else
            echo "aio"
        fi
    else
        echo "local"
    fi
}

# ── down ──────────────────────────────────────────────────────────────────────

if [ "$CMD" = "down" ]; then
    # Set minimal env var defaults so docker compose can parse the file without
    # warning about unset variables that appear in volume specs.
    export IDEER_HOME="${IDEER_HOME:-$REPO_ROOT/backend/.deer-flow}"
    export IDEER_CONFIG_PATH="${IDEER_CONFIG_PATH:-$IDEER_HOME/config.yaml}"
    export IDEER_EXTENSIONS_CONFIG_PATH="${IDEER_EXTENSIONS_CONFIG_PATH:-$IDEER_HOME/extensions_config.json}"
    export IDEER_REPO_ROOT="${IDEER_REPO_ROOT:-$REPO_ROOT}"
    export BETTER_AUTH_SECRET="${BETTER_AUTH_SECRET:-placeholder}"
    export IDEER_INTERNAL_AUTH_TOKEN="${IDEER_INTERNAL_AUTH_TOKEN:-placeholder}"
    "${COMPOSE_CMD[@]}" down
    exit 0
fi

# ── build ────────────────────────────────────────────────────────────────────
# Build produces mode-agnostic images. No --gateway or sandbox detection needed.

if [ "$CMD" = "build" ]; then
    echo "=========================================="
    echo "  iDeer — Building Images"
    echo "=========================================="
    echo ""

    "${COMPOSE_CMD[@]}" build

    echo ""
    echo "=========================================="
    echo "  ✓ Images built successfully"
    echo "=========================================="
    echo ""
    echo "  Next: deploy.sh start"
    echo ""
    exit 0
fi

# ── Banner ────────────────────────────────────────────────────────────────────

echo "=========================================="
echo "  iDeer Production Deployment"
echo "=========================================="
echo ""

# ── Detect runtime configuration ────────────────────────────────────────────
# Only needed for start / up — determines whether provisioner is launched.

sandbox_mode="$(detect_sandbox_mode)"
echo -e "${BLUE}Sandbox mode: $sandbox_mode${NC}"

echo -e "${BLUE}Runtime: Gateway embedded agent runtime${NC}"

services="frontend gateway nginx"

if [ "$sandbox_mode" = "provisioner" ]; then
    services="$services provisioner"
fi

# ── Docker socket (DooD) ─────────────────────────────────────────────────
# The base compose files never mount the host Docker socket; it joins gateway
# and workflow-worker only through the opt-in docker-compose.dood.yaml overlay
# below. DEER_FLOW_DOCKER_SOCKET is the upstream variable and what that overlay
# interpolates; IDEER_DOCKER_SOCKET is kept as a legacy alias (shell wins, then
# .env) so existing deployments keep their custom socket path.
docker_socket="$DEER_FLOW_DOCKER_SOCKET"
if [ -z "$docker_socket" ]; then
    docker_socket="$IDEER_DOCKER_SOCKET"
fi
if [ -z "$docker_socket" ] && [ -f "$REPO_ROOT/.env" ]; then
    docker_socket="$(sed -n 's/^[[:space:]]*DEER_FLOW_DOCKER_SOCKET[[:space:]]*=[[:space:]]*//p' "$REPO_ROOT/.env" | head -n 1)"
    if [ -z "$docker_socket" ]; then
        docker_socket="$(sed -n 's/^[[:space:]]*IDEER_DOCKER_SOCKET[[:space:]]*=[[:space:]]*//p' "$REPO_ROOT/.env" | head -n 1)"
    fi
    docker_socket="${docker_socket%$'\r'}"
    docker_socket="${docker_socket%\"}"
    docker_socket="${docker_socket#\"}"
    docker_socket="${docker_socket%\'}"
    docker_socket="${docker_socket#\'}"
fi
docker_socket="${docker_socket:-/var/run/docker.sock}"

# Only non-local sandbox modes need the host Docker socket. Mounting the
# socket = root-equivalent host control; see SECURITY.md.
if [ "$sandbox_mode" != "local" ]; then
    if [ ! -S "$docker_socket" ]; then
        # On Windows (Git Bash / MSYS), Docker Desktop mounts the default
        # /var/run/docker.sock into containers even though no host socket
        # file exists.
        if [ "$docker_socket" = "/var/run/docker.sock" ] && [[ "$(uname -s)" =~ ^(MINGW|MSYS|CYGWIN) ]] && docker info >/dev/null 2>&1; then
            :
        else
            echo -e "${RED}⚠ Docker socket not found at $docker_socket${NC}"
            echo "  AioSandboxProvider (DooD) will not work."
            exit 1
        fi
    fi
    if [ "$sandbox_mode" = "aio" ]; then
        # On Windows (Git Bash / MSYS), exporting /var/run/docker.sock causes
        # MSYS to convert it to C:\Program Files\Git\var\run\docker.sock when
        # invoking native docker compose, triggering mkdir errors. Unsetting
        # the default allows Compose to evaluate its own default literal
        # fallback (${DEER_FLOW_DOCKER_SOCKET:-/var/run/docker.sock}).
        if [[ "$(uname -s)" =~ ^(MINGW|MSYS|CYGWIN) ]] && [ "$DEER_FLOW_DOCKER_SOCKET" = "/var/run/docker.sock" ]; then
            unset DEER_FLOW_DOCKER_SOCKET
        fi
        echo -e "${GREEN}✓ Docker socket: $docker_socket${NC}"
        # Non-root runtime (issue #83): the DooD overlay's group_add needs the
        # socket's owning group, otherwise the non-root gateway/worker cannot
        # read the mounted socket.
        if [ -z "$DEER_FLOW_DOCKER_GID" ] && [ -S "$docker_socket" ]; then
            _socket_gid="$(stat -c %g "$docker_socket" 2>/dev/null || true)"
            if [ -n "$_socket_gid" ]; then
                export DEER_FLOW_DOCKER_GID="$_socket_gid"
                echo -e "${BLUE}  Docker socket group $_socket_gid exported as DEER_FLOW_DOCKER_GID for the non-root runtime${NC}"
            fi
            unset _socket_gid
        fi
        echo -e "${YELLOW}  Mounting host Docker socket into gateway and workflow-worker (DooD = host root-equivalent). See SECURITY.md.${NC}"
        COMPOSE_CMD+=(-f "$DOCKER_DIR/docker-compose.dood.yaml")
    else
        echo -e "${GREEN}✓ Docker socket: $docker_socket${NC}"
    fi
fi

echo ""

# ── Start / Up ───────────────────────────────────────────────────────────────

if [ "$CMD" = "start" ]; then
    echo "Starting containers (no rebuild)..."
    echo ""
    # shellcheck disable=SC2086
    if ! "${COMPOSE_CMD[@]}" up -d --wait --wait-timeout 120 --remove-orphans $services; then
        echo -e "${RED}✗ DeerFlow services failed to become ready.${NC}" >&2
        echo '  This deployment requires a Docker Compose version that supports `docker compose up --wait`.' >&2
        "${COMPOSE_CMD[@]}" ps >&2 || true
        "${COMPOSE_CMD[@]}" logs --no-color --tail 100 gateway >&2 || true
        exit 1
    fi
else
    # Default: build + start
    echo "Building images and starting containers..."
    echo ""
    # shellcheck disable=SC2086
    if ! "${COMPOSE_CMD[@]}" up --build -d --wait --wait-timeout 120 --remove-orphans $services; then
        echo -e "${RED}✗ DeerFlow services failed to become ready.${NC}" >&2
        echo '  This deployment requires a Docker Compose version that supports `docker compose up --wait`.' >&2
        "${COMPOSE_CMD[@]}" ps >&2 || true
        "${COMPOSE_CMD[@]}" logs --no-color --tail 100 gateway >&2 || true
        exit 1
    fi
fi

echo ""
echo "=========================================="
echo "  DeerFlow is running!"
echo "=========================================="
echo ""
echo "  🌐 Application: http://localhost:${PORT:-2026}"
echo "  📡 API Gateway: http://localhost:${PORT:-2026}/api/*"
echo "  🤖 Runtime:     Gateway embedded"
echo "  API:            /api/langgraph/* → Gateway"
echo ""
echo "  Manage:"
echo "    make down        — stop and remove containers"
echo "    make docker-logs — view logs"
echo ""
