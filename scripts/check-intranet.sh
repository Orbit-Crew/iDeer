#!/usr/bin/env bash
# iDeer Intranet Deployment Pre-check
# Validates that all prerequisites for intranet deployment are met.
# Run from the bundle root, next to ideer-images-*.tar / env.intranet.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SANDBOX_CONFIG_HELPER="$SCRIPT_DIR/_sandbox_config.sh"
if [ ! -f "$SANDBOX_CONFIG_HELPER" ] && [ -f "source/scripts/_sandbox_config.sh" ]; then
    SANDBOX_CONFIG_HELPER="source/scripts/_sandbox_config.sh"
fi

ERRORS=0
WARNINGS=0

echo "=== iDeer Intranet Deployment Pre-check ==="
echo ""

# 1. Check Docker is available and meets x86-64 + Docker Engine >= 28 baseline
echo -n "[1/8] Docker... "
if command -v docker &>/dev/null; then
    DOCKER_VER_RAW="$(docker version --format '{{.Server.Version}}' 2>/dev/null | head -1 | tr -d '[:space:]' || true)"
    DOCKER_MAJOR="${DOCKER_VER_RAW%%.*}"
    DOCKER_ARCH_RAW="$(docker info --format '{{.Architecture}}' 2>/dev/null | head -1 | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]' || true)"
    if [ -z "$DOCKER_VER_RAW" ] || ! [[ "$DOCKER_MAJOR" =~ ^[0-9]+$ ]]; then
        echo "UNSUPPORTED (could not read Docker Engine server version; got '${DOCKER_VER_RAW:-empty}'; requires Docker Engine >= 28)"
        ((ERRORS += 1))
    elif [ "$DOCKER_MAJOR" -lt 28 ]; then
        echo "UNSUPPORTED (Docker Engine $DOCKER_VER_RAW < 28; upgrade to Docker Engine >= 28 for isolated sandbox networking)"
        ((ERRORS += 1))
    elif [ "$DOCKER_ARCH_RAW" != "x86_64" ] && [ "$DOCKER_ARCH_RAW" != "amd64" ]; then
        echo "UNSUPPORTED (Docker architecture '${DOCKER_ARCH_RAW:-empty}'; requires x86-64/amd64)"
        ((ERRORS += 1))
    else
        echo "OK ($(docker --version | head -1), server $DOCKER_VER_RAW, $DOCKER_ARCH_RAW)"
    fi
else
    echo "MISSING"; ((ERRORS += 1))
fi

# 2. Check Docker Compose is available
echo -n "[2/8] Docker Compose... "
if docker compose version &>/dev/null 2>&1; then
    echo "OK"
else
    echo "MISSING"; ((ERRORS += 1))
fi

# 3. Check required Docker images are loaded
#    Version comes from the bundle tar name (ideer-images-<VERSION>.tar),
#    matching how deploy-intranet.sh derives $VERSION — which requires the
#    glob to resolve to exactly one tar, so ambiguity is an error here too.
IMAGES_TARS="$(find . -maxdepth 1 -name 'ideer-images-*.tar' 2>/dev/null || true)"
IMAGES_TAR_COUNT="$(printf '%s' "$IMAGES_TARS" | grep -c . || true)"
IMAGES_TAR="$(printf '%s' "$IMAGES_TARS" | head -1 || true)"
if [ "$IMAGES_TAR_COUNT" -gt 1 ]; then
    echo "AMBIGUOUS: found $IMAGES_TAR_COUNT ideer-images-*.tar files; deploy-intranet.sh requires exactly one" >&2
    ((ERRORS += 1))
fi
if [ -n "$IMAGES_TAR" ]; then
    VERSION="$(basename "$IMAGES_TAR" | sed -E 's/^ideer-images-(.*)\.tar$/\1/')"
else
    if [ -f "bundle-manifest.json" ]; then
        VERSION="$(python3 -c 'import json; print(json.load(open("bundle-manifest.json", encoding="utf-8")).get("version", "latest"))' 2>/dev/null || echo latest)"
    else
        VERSION="latest"
    fi
fi
echo "[3/8] Docker images (version $VERSION)..."
REQUIRED_IMAGES=("ideer-frontend:$VERSION" "ideer-gateway:$VERSION" "nginx:1.31.2-alpine")
if [ -f "bundle-manifest.json" ] && python3 -c 'import json; import sys; sys.exit(0 if json.load(open("bundle-manifest.json", encoding="utf-8")).get("bundle_type") == "incremental" else 1)' 2>/dev/null; then
    REQUIRED_IMAGES=("nginx:1.31.2-alpine")
    while IFS= read -r component; do
        case "$component" in
            gateway|frontend) REQUIRED_IMAGES+=("ideer-$component:$VERSION") ;;
        esac
    done < <(python3 -c 'import json,sys; print("\n".join(json.load(open("bundle-manifest.json", encoding="utf-8")).get("changed_images", [])))' 2>/dev/null || true)
    echo "  incremental bundle: checking only changed service images"
fi
# When prepare already generated env.intranet and bundled a sandbox image,
# verify the sandbox image is loaded too (WARNING level, so bundles without
# a sandbox image or local-provider setups are not treated as errors).
CHECKED_PROXY_IMAGE=""
if [ -f "env.intranet" ]; then
    SANDBOX_IMAGE="$(grep -E '^IDEER_SANDBOX_IMAGE=' env.intranet | tail -1 | cut -d= -f2 || true)"
    if [ -n "$SANDBOX_IMAGE" ]; then
        REQUIRED_IMAGES+=("$SANDBOX_IMAGE")
    fi
    SANDBOX_PROXY_IMAGE="$(grep -E '^IDEER_SANDBOX_NETWORK_PROXY_IMAGE=' env.intranet | tail -1 | cut -d= -f2 || true)"
    if [ -n "$SANDBOX_PROXY_IMAGE" ]; then
        REQUIRED_IMAGES+=("$SANDBOX_PROXY_IMAGE")
        CHECKED_PROXY_IMAGE="$SANDBOX_PROXY_IMAGE"
    fi
fi
for img in "${REQUIRED_IMAGES[@]}"; do
    echo -n "  - $img... "
    if docker image inspect "$img" &>/dev/null; then
        echo "OK"
    else
        echo "MISSING"; ((WARNINGS += 1))
    fi
done

# 4. Check config.intranet.yaml exists
echo -n "[4/8] config.intranet.yaml... "
if [ -f "config.intranet.yaml" ]; then
    echo "OK"
else
    echo "MISSING (copy config.intranet.yaml from the repository and customize)"; ((ERRORS += 1))
fi
ACTIVE_CONFIG=""
if [ -f "runtime/config.yaml" ]; then
    ACTIVE_CONFIG="runtime/config.yaml"
elif [ -f "config.intranet.yaml" ]; then
    ACTIVE_CONFIG="config.intranet.yaml"
fi
if [ -n "$ACTIVE_CONFIG" ]; then
    if [ ! -f "$SANDBOX_CONFIG_HELPER" ]; then
        echo "  - ERROR: missing sandbox config helper _sandbox_config.sh"
        ((ERRORS += 1))
    elif bash "$SANDBOX_CONFIG_HELPER" has-network "$ACTIVE_CONFIG"; then
        NET_MODE="$(bash "$SANDBOX_CONFIG_HELPER" network-field "$ACTIVE_CONFIG" mode 2>/dev/null || true)"
        if [ "$NET_MODE" = "isolated" ] || [ "$NET_MODE" = "allowlist" ]; then
            NET_PROXY_IMAGE="$(bash "$SANDBOX_CONFIG_HELPER" network-field "$ACTIVE_CONFIG" proxy_image 2>/dev/null || true)"
            if [ -z "$NET_PROXY_IMAGE" ]; then
                echo "  - ERROR: $ACTIVE_CONFIG enables sandbox.network.mode=$NET_MODE without proxy_image; offline runs require the bundled local ideer-sandbox-network-proxy:<version> image"
                ((ERRORS += 1))
            else
                if echo "$NET_PROXY_IMAGE" | grep -qE '^ghcr\.io/|^docker\.io/'; then
                    echo "  - WARNING: $ACTIVE_CONFIG sets sandbox.network.proxy_image=$NET_PROXY_IMAGE (public registry); air-gapped hosts must use the bundled local tag"
                    ((WARNINGS += 1))
                fi
                if ! docker image inspect "$NET_PROXY_IMAGE" &>/dev/null; then
                    # Warning, not an error: this pre-check runs before
                    # `deploy-intranet.sh up`, whose load_images step brings
                    # the image in from the bundle. An empty proxy_image
                    # above stays an error; a merely not-yet-loaded one
                    # must not block a fresh install (deploy-intranet.sh
                    # enforces it fail-fast after loading).
                    echo "  - WARNING: effective sandbox.network.proxy_image '$NET_PROXY_IMAGE' is not loaded in the local Docker daemon (sandbox.network.mode=$NET_MODE); 'deploy-intranet.sh up' loads it from the bundle, or load a full bundle containing ideer-sandbox-network-proxy:<version> first"
                    ((WARNINGS += 1))
                elif [ "$NET_PROXY_IMAGE" != "$CHECKED_PROXY_IMAGE" ]; then
                    echo "  - effective sandbox.network.proxy_image ($NET_PROXY_IMAGE)... OK"
                fi
            fi
        fi
    fi
fi

# 5. Check env.intranet exists (generated by ./deploy-intranet.sh prepare)
echo -n "[5/8] env.intranet... "
if [ -f "env.intranet" ]; then
    echo "OK"
else
    echo "MISSING (run ./deploy-intranet.sh prepare to generate it)"; ((WARNINGS += 1))
fi

# 6. Check LLM endpoint is reachable (if configured)
echo -n "[6/8] LLM endpoint... "
if [ -n "${IDEER_LLM_ENDPOINT:-}" ]; then
    if curl -s --connect-timeout 3 "${IDEER_LLM_ENDPOINT}/models" >/dev/null 2>&1 || \
       curl -s --connect-timeout 3 "${IDEER_LLM_ENDPOINT}/v1/models" >/dev/null 2>&1; then
        echo "OK ($IDEER_LLM_ENDPOINT)"
    else
        echo "UNREACHABLE ($IDEER_LLM_ENDPOINT)"; ((WARNINGS += 1))
    fi
else
    echo "SKIPPED (set IDEER_LLM_ENDPOINT to check)"
fi

# 7. Check the deployment port is available (PORT from env.intranet, default 2026)
echo "[7/8] Port availability..."
PORT="${PORT:-2026}"
if [ -f "env.intranet" ]; then
    ENV_PORT="$(grep -E '^PORT=' env.intranet | tail -1 | cut -d= -f2 || true)"
    [ -n "$ENV_PORT" ] && PORT="$ENV_PORT"
fi
echo -n "  - Port $PORT (PORT)... "
if ss -tlnp 2>/dev/null | grep -q ":${PORT} " || netstat -tlnp 2>/dev/null | grep -q ":${PORT} "; then
    echo "IN USE"; ((WARNINGS += 1))
else
    echo "OK"
fi

# 8. Check disk space
echo -n "[8/8] Disk space... "
AVAILABLE_GB=$(df -BG . | tail -1 | awk '{print $4}' | sed 's/G//')
if [ "$AVAILABLE_GB" -ge 10 ]; then
    echo "OK (${AVAILABLE_GB}GB available)"
else
    echo "LOW (${AVAILABLE_GB}GB available, recommend 10GB+)"; ((WARNINGS += 1))
fi

echo ""
echo "=== Results ==="
echo "Errors: $ERRORS"
echo "Warnings: $WARNINGS"

if [ "$ERRORS" -gt 0 ]; then
    echo "FAILED: Please fix the errors above before deploying."
    exit 1
else
    echo "PASSED: Ready for intranet deployment."
    exit 0
fi
