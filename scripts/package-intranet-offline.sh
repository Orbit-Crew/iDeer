#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: scripts/package-intranet-offline.sh [options]

Build iDeer runtime images and assemble an offline deployment bundle.

Options:
  --version <value>       Bundle version tag. Default: YYYYMMDD-<git short hash>
  --output-dir <path>     Output directory. Default: dist/intranet/ideer-<version>
  --platform <value>      Build platform (locked baseline: linux/amd64 only).
  --sandbox-image <value> Base image for the custom ideer-sandbox:<version>
                          image built from docker/sandbox/Dockerfile (default:
                          enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox:1.11.0).
  --no-sandbox            Skip bundling the sandbox and sandbox-network-proxy
                          images (deploy steps will warn unless provided separately)
  --incremental           Build an incremental bundle for upgrading an existing
                          deployment: the images tar contains only
                          ideer-gateway:<version> and ideer-frontend:<version>.
                          nginx:1.31.2-alpine, the sandbox image, and the
                          sandbox network proxy image are NOT included; the
                          target machine reuses the ones it already has.
                          Use a full bundle for fresh installs or to update
                          the nginx/sandbox/proxy images.
  --incremental-from <v>  Record the previous bundle version in the manifest
                          (or pass the previous bundle directory; required
                          for content-delta generation with --incremental)
  --exclude-skills <csv>  Comma-separated skill names under resources/skills to
                          exclude from the source archive
  --skills-manifest <csv> Comma-separated expected skill names under
                          resources/skills; packaging fails if any is missing
                          from the build machine (resources/skills is not fully
                          tracked in git, so a fresh machine may lack skills)
  --all-skills            Bundle every skill directory under resources/skills
                          instead of the default preinstall whitelist
                          (bundled-skills.txt)
  --force                 Remove the output directory if it already exists
  --no-cache              Rebuild Docker images without using cache
  --require-clean         Fail if the git worktree contains uncommitted changes
  --help                  Show this help text
EOF
}

die() {
    printf 'error: %s\n' "$1" >&2
    exit 1
}

log() {
    printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$1"
}

warn() {
    printf '[%s] warning: %s\n' "$(date '+%H:%M:%S')" "$1" >&2
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

VERSION=""
OUTPUT_DIR=""
PLATFORM="linux/amd64"
SANDBOX_IMAGE=""
NO_SANDBOX=0
INCREMENTAL=0
INCREMENTAL_FROM=""
BASE_BUNDLE=""
BASE_MANIFEST_DIGEST=""
FORCE=0
NO_CACHE=0
REQUIRE_CLEAN=0
EXCLUDE_SKILLS=""
SKILLS_MANIFEST=""
ALL_SKILLS=0
EXCLUDED_SKILLS=()

DEFAULT_SANDBOX_IMAGE="enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox:1.11.0"
PREINSTALL_SKILLS_FILE="$REPO_ROOT/bundled-skills.txt"
BUNDLED_RESOURCES_FILE="$REPO_ROOT/bundled-resources.json"

while [ "$#" -gt 0 ]; do
    case "$1" in
        --version)
            [ "$#" -ge 2 ] || die "--version requires a value"
            VERSION="$2"
            shift 2
            ;;
        --output-dir)
            [ "$#" -ge 2 ] || die "--output-dir requires a value"
            OUTPUT_DIR="$2"
            shift 2
            ;;
        --platform)
            [ "$#" -ge 2 ] || die "--platform requires a value"
            PLATFORM="$2"
            shift 2
            ;;
        --sandbox-image)
            [ "$#" -ge 2 ] || die "--sandbox-image requires a value"
            SANDBOX_IMAGE="$2"
            shift 2
            ;;
        --no-sandbox)
            NO_SANDBOX=1
            shift
            ;;
        --incremental)
            INCREMENTAL=1
            shift
            ;;
        --incremental-from)
            [ "$#" -ge 2 ] || die "--incremental-from requires a value"
            INCREMENTAL_FROM="$2"
            BASE_BUNDLE="$2"
            shift 2
            ;;
        --exclude-skills)
            [ "$#" -ge 2 ] || die "--exclude-skills requires a value"
            EXCLUDE_SKILLS="$2"
            shift 2
            ;;
        --skills-manifest)
            [ "$#" -ge 2 ] || die "--skills-manifest requires a value"
            SKILLS_MANIFEST="$2"
            shift 2
            ;;
        --all-skills)
            ALL_SKILLS=1
            shift
            ;;
        --force)
            FORCE=1
            shift
            ;;
        --no-cache)
            NO_CACHE=1
            shift
            ;;
        --require-clean)
            REQUIRE_CLEAN=1
            shift
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            die "unknown argument: $1"
            ;;
    esac
done

# Split --exclude-skills once, before any consumer runs: the preinstall
# conflict warning reads the array during validation, so filling it during
# the pack phase made that warning unreachable (08-L1).
if [ -n "$EXCLUDE_SKILLS" ]; then
    IFS=',' read -r -a EXCLUDED_SKILLS <<< "$EXCLUDE_SKILLS"
fi

if [ "$PLATFORM" != "linux/amd64" ]; then
    die "unsupported --platform '$PLATFORM': offline delivery baseline is locked to linux/amd64 (x86-64). Non-x86-64 platforms are unsupported in this cycle; rerun with --platform linux/amd64 on an x86-64 host."
fi

if [ -z "$VERSION" ]; then
    if git -C "$REPO_ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        VERSION="$(date +%Y%m%d)-$(git -C "$REPO_ROOT" rev-parse --short HEAD)"
    else
        VERSION="$(date +%Y%m%d)-manual"
    fi
fi

if [ -z "$OUTPUT_DIR" ]; then
    OUTPUT_DIR="$REPO_ROOT/dist/intranet/ideer-$VERSION"
fi

if [ "$INCREMENTAL" -eq 1 ]; then
    if [ -d "$BASE_BUNDLE" ]; then
        BASE_BUNDLE="$(cd "$BASE_BUNDLE" && pwd)"
    elif [ -n "$BASE_BUNDLE" ] && [ -d "$REPO_ROOT/dist/intranet/ideer-$BASE_BUNDLE" ]; then
        BASE_BUNDLE="$REPO_ROOT/dist/intranet/ideer-$BASE_BUNDLE"
    else
        die "--incremental requires an existing base bundle directory or version (use --incremental-from <bundle-dir|version>)"
    fi
    BASE_MANIFEST="$BASE_BUNDLE/bundle-manifest.json"
    [ -f "$BASE_MANIFEST" ] || die "base bundle is missing bundle-manifest.json: $BASE_BUNDLE"
    [ "$(readlink -f "$OUTPUT_DIR")" != "$BASE_BUNDLE" ] || die "output directory must differ from the incremental base bundle"
    BASE_VERSION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("version", ""))' "$BASE_MANIFEST")"
    [ -n "$BASE_VERSION" ] && INCREMENTAL_FROM="$BASE_VERSION"
    BASE_MANIFEST_DIGEST="sha256:$(sha256sum "$BASE_MANIFEST" | cut -d' ' -f1)"
    BASE_PLATFORM="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("platform", ""))' "$BASE_MANIFEST")"
    [ -z "$BASE_PLATFORM" ] || [ "$BASE_PLATFORM" = "$PLATFORM" ] || die "incremental base platform '$BASE_PLATFORM' differs from current '$PLATFORM'; use a full bundle"
fi

GIT_AVAILABLE=0
if git -C "$REPO_ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    GIT_AVAILABLE=1
fi

if [ "$REQUIRE_CLEAN" -eq 1 ] && [ "$GIT_AVAILABLE" -eq 1 ]; then
    if [ -n "$(git -C "$REPO_ROOT" status --porcelain)" ]; then
        die "git worktree is not clean; rerun without --require-clean or clean the tree first"
    fi
fi

# Validate explicitly requested custom skills before any Docker build, pull or
# source archive work.  This option is intended to fail fast on a build host
# whose machine-local skill checkout is incomplete.
if [ -n "$SKILLS_MANIFEST" ]; then
    IFS=',' read -r -a EXPECTED_SKILLS <<< "$SKILLS_MANIFEST"
    for skill in "${EXPECTED_SKILLS[@]}"; do
        [ -n "$skill" ] || continue
        if [ ! -d "$REPO_ROOT/resources/skills/$skill" ]; then
            die "skills-manifest lists missing custom skill: resources/skills/$skill (not present on this build machine)"
        fi
    done
fi

if ! command -v docker >/dev/null 2>&1; then
    die "docker is required"
fi

if ! docker compose version >/dev/null 2>&1; then
    die "docker compose v2 is required"
fi

if ! docker info >/dev/null 2>&1; then
    cat >&2 <<'EOF'
error: cannot connect to the Docker daemon.

The current user cannot access /var/run/docker.sock, or the Docker daemon is not running.

Fix options:
  1. Start Docker, then retry:
       sudo systemctl start docker

  2. Grant the current user Docker access, then log out and log back in:
       sudo usermod -aG docker "$USER"

  3. For a one-off build, run this packaging script with sudo:
       sudo -E scripts/package-intranet-offline.sh --version <version> --force

Avoid chmod 666 /var/run/docker.sock on shared machines; it grants broad host-level access.
EOF
    exit 1
fi

DOCKER_SERVER_VERSION="$(docker version --format '{{.Server.Version}}' 2>/dev/null | head -1 | tr -d '[:space:]' || true)"
DOCKER_SERVER_MAJOR="${DOCKER_SERVER_VERSION%%.*}"
if [ -z "$DOCKER_SERVER_VERSION" ] || ! [[ "$DOCKER_SERVER_MAJOR" =~ ^[0-9]+$ ]]; then
    die "could not determine Docker Engine server version (got '${DOCKER_SERVER_VERSION:-empty}'). Offline delivery requires Docker Engine >= 28."
fi
if [ "$DOCKER_SERVER_MAJOR" -lt 28 ]; then
    die "unsupported Docker Engine version '$DOCKER_SERVER_VERSION': offline delivery and isolated sandbox networking require Docker Engine >= 28. Upgrade Docker Engine to 28+ and retry."
fi

DOCKER_SERVER_ARCH="$(docker info --format '{{.Architecture}}' 2>/dev/null | head -1 | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]' || true)"
case "$DOCKER_SERVER_ARCH" in
    x86_64|amd64) ;;
    *)
        die "unsupported Docker daemon architecture '${DOCKER_SERVER_ARCH:-empty}': offline delivery baseline requires x86-64 (amd64). Non-x86-64 hosts are unsupported in this cycle."
        ;;
esac

SOURCE_ROOTS=(.env.example Makefile README.md backend bundled-resources.json bundled-skills.txt config.example.yaml config.intranet.yaml docker docs extensions_config.example.json frontend resources scripts vendor workflows)

if [ -e "$OUTPUT_DIR" ]; then
    if [ "$FORCE" -ne 1 ]; then
        die "output directory already exists: $OUTPUT_DIR (use --force to overwrite)"
    fi
    rm -rf "$OUTPUT_DIR"
fi

mkdir -p "$OUTPUT_DIR"

# ---------------------------------------------------------------------------
# Skill packaging mode (fail fast BEFORE the long image builds).
#
# Default: whitelist mode — bundle exactly the skills listed in
# bundled-skills.txt, which must stay in sync with the "skill" entries in
# bundled-resources.json (the deployment seed manifest). --all-skills opts out.
# ---------------------------------------------------------------------------
PREINSTALL_SKILLS=()
SKILL_TAR_EXCLUDES=()
if [ "$ALL_SKILLS" -eq 1 ]; then
    log "skill mode: bundling ALL skills under resources/skills (--all-skills)"
else
    [ -f "$PREINSTALL_SKILLS_FILE" ] || die "preinstall skills file not found: bundled-skills.txt (pass --all-skills to bundle everything)"
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%%#*}"
        line="$(printf '%s' "$line" | tr -d '[:space:]')"
        [ -n "$line" ] || continue
        PREINSTALL_SKILLS+=("$line")
    done < "$PREINSTALL_SKILLS_FILE"
    [ "${#PREINSTALL_SKILLS[@]}" -gt 0 ] || die "bundled-skills.txt contains no skills"
    for skill in "${PREINSTALL_SKILLS[@]}"; do
        if [ ! -d "$REPO_ROOT/resources/skills/$skill" ]; then
            die "bundled-skills.txt lists missing skill: resources/skills/$skill"
        fi
        if [[ " ${EXCLUDED_SKILLS[*]:-} " == *" $skill "* ]]; then
            log "  warning: skill '$skill' is both preinstall-listed and --exclude-skills; exclusion wins"
        fi
    done
    if ! CONSISTENCY_OUT="$(python3 - "$BUNDLED_RESOURCES_FILE" "${PREINSTALL_SKILLS[@]}" <<'PY'
import json
import sys

manifest_path, listed = sys.argv[1], set(sys.argv[2:])
with open(manifest_path, encoding="utf-8") as fh:
    resources = json.load(fh).get("resources", [])
seeded = {r["slug"] for r in resources if r.get("type") == "skill"}
missing = sorted(listed - seeded)
extra = sorted(seeded - listed)
if missing:
    print(f"in bundled-resources.json but not preinstall-listed: {', '.join(missing)}")
if extra:
    print(f"preinstall-listed but not seeded by bundled-resources.json: {', '.join(extra)}")
if missing or extra:
    sys.exit(1)
PY
)"; then
    printf '%s\n' "$CONSISTENCY_OUT" >&2
    die "bundled-skills.txt and bundled-resources.json disagree (see above); keep both manifests in sync"
    fi
    # Exclude every skill directory that is not on the preinstall list.
    for entry in "$REPO_ROOT"/resources/skills/*/; do
        [ -d "$entry" ] || continue
        name="$(basename "$entry")"
        if [[ " ${PREINSTALL_SKILLS[*]:-} " != *" $name "* ]]; then
            SKILL_TAR_EXCLUDES+=(--exclude="resources/skills/${name}")
        fi
    done
    log "skill mode: whitelist (${#PREINSTALL_SKILLS[@]} skills from bundled-skills.txt), excluding ${#SKILL_TAR_EXCLUDES[@]} non-preinstalled skill dir(s)"
fi

# Fail fast if any bundled ELF binary is not ELF64 little-endian x86-64.
# Runs after skill whitelist/--exclude-skills filtering so unbundled skills
# under resources/skills/ do not cause false packaging failures.
ELF_ALLOWED_SKILLS_CSV=""
if [ "$ALL_SKILLS" -eq 0 ]; then
    ELF_ALLOWED_SKILLS_CSV="$(IFS=,; echo "${PREINSTALL_SKILLS[*]}")"
fi
ELF_EXCLUDED_SKILLS_CSV=""
if [ "${#EXCLUDED_SKILLS[@]}" -gt 0 ]; then
    ELF_EXCLUDED_SKILLS_CSV="$(IFS=,; echo "${EXCLUDED_SKILLS[*]}")"
fi
python3 - "$REPO_ROOT" "$ALL_SKILLS" "$ELF_ALLOWED_SKILLS_CSV" "$ELF_EXCLUDED_SKILLS_CSV" "${SOURCE_ROOTS[@]}" <<'PY' || die "bundled executable ELF architecture check failed (see above)"
import os
import struct
import sys

EM_NAMES = {
    3: "x86 (i386)",
    40: "arm (32-bit)",
    62: "x86-64",
    183: "aarch64 (arm64)",
    243: "riscv",
}
PRUNE_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    ".next",
    ".cache",
    "dist",
    "logs",
    ".deer-flow",
    ".ideer",
    ".pytest_cache",
    ".ruff_cache",
    "test-results",
    "playwright-report",
}

root = sys.argv[1]
all_skills = sys.argv[2] == "1"
allowed_skills = {s for s in sys.argv[3].split(",") if s}
excluded_skills = {s for s in sys.argv[4].split(",") if s}
source_roots = sys.argv[5:]
bad = []

for rel_root in source_roots:
    full_root = os.path.join(root, rel_root)
    if os.path.isfile(full_root):
        candidates = [full_root]
    elif os.path.isdir(full_root):
        candidates = []
        for dirpath, dirnames, filenames in os.walk(full_root):
            rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
            next_dirs = []
            for d in sorted(dirnames):
                if d in PRUNE_DIRS:
                    continue
                if rel_dir == "resources/skills":
                    if d in excluded_skills or (not all_skills and d not in allowed_skills):
                        continue
                next_dirs.append(d)
            dirnames[:] = next_dirs
            for filename in sorted(filenames):
                candidates.append(os.path.join(dirpath, filename))
    else:
        continue

    for path in candidates:
        if os.path.islink(path):
            continue
        try:
            with open(path, "rb") as fh:
                hdr = fh.read(20)
        except OSError:
            continue
        if len(hdr) < 20 or hdr[:4] != b"\x7fELF":
            continue
        elf_class = hdr[4]
        data_encoding = hdr[5]
        if elf_class != 2:
            cls_label = "ELF32 (32-bit)" if elf_class == 1 else f"ELF class {elf_class}"
            bad.append((os.path.relpath(path, root), f"{cls_label} (expected ELF64)"))
            continue
        if data_encoding != 1:
            enc_label = "big-endian" if data_encoding == 2 else f"ELF encoding {data_encoding}"
            bad.append((os.path.relpath(path, root), f"{enc_label} (expected little-endian LSB)"))
            continue
        e_machine = struct.unpack_from("<H", hdr, 18)[0]
        if e_machine != 62:
            label = EM_NAMES.get(e_machine, f"e_machine={e_machine}")
            bad.append((os.path.relpath(path, root), label))

if bad:
    for rel_path, arch_label in bad:
        print(
            f"error: bundled ELF binary '{rel_path}' has architecture {arch_label}; "
            "expected ELF64 little-endian x86-64 (EM_X86_64). Replace it with an x86-64 build before packaging.",
            file=sys.stderr,
        )
    sys.exit(1)
PY

GATEWAY_IMAGE="ideer-gateway:$VERSION"
FRONTEND_IMAGE="ideer-frontend:$VERSION"
NGINX_IMAGE="nginx:1.31.2-alpine"
BUNDLED_SANDBOX_TAG="ideer-sandbox:$VERSION"
BUNDLED_SANDBOX_PROXY_TAG="ideer-sandbox-network-proxy:$VERSION"
SANDBOX_CONTEXT_DIR="$REPO_ROOT/docker/sandbox"
SANDBOX_DOCKERFILE="$SANDBOX_CONTEXT_DIR/Dockerfile"
SANDBOX_OCR_NPM_VERSION="${OCR_NPM_VERSION:-1.15.6}"
SANDBOX_NPM_REGISTRY="${NPM_REGISTRY:-}"
SANDBOX_APT_MIRROR="${APT_MIRROR:-}"
SANDBOX_PROXY_DOCKERFILE="$REPO_ROOT/docker/sandbox-network-proxy/Dockerfile"
SANDBOX_BASE_IMAGE_RECORD=""
SANDBOX_RECIPE=""
SANDBOX_PROXY_IMAGE_RECORD=""
SANDBOX_PROXY_RECIPE=""
INCLUDE_SANDBOX=0
INCLUDE_SANDBOX_PROXY=0
SOURCE_TAR="$OUTPUT_DIR/ideer-source-$VERSION.tar.gz"
IMAGES_TAR="$OUTPUT_DIR/ideer-images-$VERSION.tar"
MANIFEST_FILE="$OUTPUT_DIR/MANIFEST.txt"
SHA_FILE="$OUTPUT_DIR/SHA256SUMS"
GUIDE_FILE="$REPO_ROOT/docs/deployment/禁公网内网离线部署作业指导书.md"
DEPLOY_SCRIPT_FILE="$REPO_ROOT/scripts/deploy-intranet"".sh"
CHECK_SCRIPT_FILE="$REPO_ROOT/scripts/check-intranet"".sh"
GUIDE_BASENAME="$(basename "$GUIDE_FILE")"
DEPLOY_BASENAME="$(basename "$DEPLOY_SCRIPT_FILE")"
CHECK_BASENAME="$(basename "$CHECK_SCRIPT_FILE")"
BUNDLE_MANIFEST_FILE="$OUTPUT_DIR/bundle-manifest.json"
SOURCE_DELETED_FILE="$OUTPUT_DIR/source-deletions.txt"
BUNDLE_TYPE="full"
if [ "$INCREMENTAL" -eq 1 ]; then BUNDLE_TYPE="incremental"; fi
WHEEL_PY_VERSION="${SKILL_WHEELS_PYTHON_VERSION:-3.12}"
# Exact runtime pins for data-analysis/ppt-generation/data-report and the
# #260 (P0-12) offline skill runtime deps for all 62 bundled skills.
# Keep this list in sync with docker/sandbox/Dockerfile and
# resources/skills/data-report/requirements.txt (pandas must stay on 2.x).
SKILL_WHEEL_PINS=(
    pandas==2.3.3
    numpy==2.2.6
    openpyxl==3.1.5
    python-dateutil==2.9.0.post0
    six==1.17.0
    pytz==2026.6
    tzdata==2026.2
    duckdb==1.5.2
    python-pptx==1.0.2
    pillow==12.3.0
    python-docx==1.2.0
    defusedxml==0.7.1
    lxml==6.2.1
    pypdf==7.4.2
    pdfplumber==0.11.10
    pdf2image==1.17.1
    pyyaml==6.0.5
)
SKILL_WHEEL_PINS_CSV="$(IFS=,; echo "${SKILL_WHEEL_PINS[*]}")"
WHEEL_RECIPE="$PLATFORM|$WHEEL_PY_VERSION|$SKILL_WHEEL_PINS_CSV"

log "output: $OUTPUT_DIR"
log "version: $VERSION"
log "platform: $PLATFORM"
echo ""

BUILD_CACHE_ARGS=()
if [ "$NO_CACHE" -eq 1 ]; then
    BUILD_CACHE_ARGS+=(--no-cache)
fi

component_fingerprint() {
    python3 "$REPO_ROOT/scripts/intranet_bundle_manifest.py" fingerprint --root "$REPO_ROOT" "$@"
}

GATEWAY_UV_IMAGE="${UV_IMAGE:-ghcr.io/astral-sh/uv:0.11.1}"
GATEWAY_UV_INDEX_URL="${UV_INDEX_URL:-https://pypi.org/simple}"
GATEWAY_UV_EXTRAS="${UV_EXTRAS:-}"
GATEWAY_APT_MIRROR="${APT_MIRROR:-}"
GATEWAY_NODE_IMAGE="${NODE_IMAGE:-node:22-bookworm-slim}"
GATEWAY_NPM_REGISTRY="${NPM_REGISTRY:-}"
GATEWAY_LARK_CLI_NPM_VERSION="${LARK_CLI_NPM_VERSION:-1.0.65}"

GATEWAY_FINGERPRINT="$(printf '%s\n%s' "$(component_fingerprint backend backend/Dockerfile .dockerignore)" "gateway|$PLATFORM|$GATEWAY_UV_IMAGE|$GATEWAY_UV_INDEX_URL|$GATEWAY_UV_EXTRAS|$GATEWAY_APT_MIRROR|$GATEWAY_NODE_IMAGE|$GATEWAY_NPM_REGISTRY|$GATEWAY_LARK_CLI_NPM_VERSION" | sha256sum | awk '{print "sha256:" $1}')"
FRONTEND_FINGERPRINT="$(printf '%s\n%s' "$(component_fingerprint frontend frontend/Dockerfile .dockerignore)" "frontend|$PLATFORM|${PNPM_STORE_PATH:-/root/.local/share/pnpm/store}|${NPM_REGISTRY:-}" | sha256sum | awk '{print "sha256:" $1}')"
BUILD_GATEWAY=1
BUILD_FRONTEND=1
if [ "$INCREMENTAL" -eq 1 ]; then
    BASE_GATEWAY_FINGERPRINT="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("components", {}).get("gateway", ""))' "$BASE_MANIFEST")"
    BASE_FRONTEND_FINGERPRINT="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("components", {}).get("frontend", ""))' "$BASE_MANIFEST")"
    [ "$GATEWAY_FINGERPRINT" = "$BASE_GATEWAY_FINGERPRINT" ] && BUILD_GATEWAY=0
    [ "$FRONTEND_FINGERPRINT" = "$BASE_FRONTEND_FINGERPRINT" ] && BUILD_FRONTEND=0
fi

log "[1/7] building gateway image..."
if [ "$BUILD_GATEWAY" -eq 1 ]; then docker build \
    "${BUILD_CACHE_ARGS[@]}" \
    --platform "$PLATFORM" \
    --build-arg UV_IMAGE="$GATEWAY_UV_IMAGE" \
    --build-arg UV_INDEX_URL="$GATEWAY_UV_INDEX_URL" \
    --build-arg UV_EXTRAS="$GATEWAY_UV_EXTRAS" \
    --build-arg APT_MIRROR="$GATEWAY_APT_MIRROR" \
    --build-arg NODE_IMAGE="$GATEWAY_NODE_IMAGE" \
    --build-arg NPM_REGISTRY="$GATEWAY_NPM_REGISTRY" \
    --build-arg LARK_CLI_NPM_VERSION="$GATEWAY_LARK_CLI_NPM_VERSION" \
    -f "$REPO_ROOT/backend/Dockerfile" \
    -t "$GATEWAY_IMAGE" \
    "$REPO_ROOT"; else log "  unchanged from base bundle; reusing gateway image"; fi

log "[2/7] building frontend image..."
if [ "$BUILD_FRONTEND" -eq 1 ]; then docker build \
    "${BUILD_CACHE_ARGS[@]}" \
    --platform "$PLATFORM" \
    --build-arg PNPM_STORE_PATH="${PNPM_STORE_PATH:-/root/.local/share/pnpm/store}" \
    --build-arg NPM_REGISTRY="${NPM_REGISTRY:-}" \
    -f "$REPO_ROOT/frontend/Dockerfile" \
    --target prod \
    -t "$FRONTEND_IMAGE" \
    "$REPO_ROOT"; else log "  unchanged from base bundle; reusing frontend image"; fi

log "[3/7] pulling nginx image..."
if [ "$INCREMENTAL" -eq 1 ]; then
    log "  incremental bundle: skipping nginx pull (target machine reuses its local nginx:1.31.2-alpine)"
else
    docker pull "$NGINX_IMAGE"
fi

log "[4/7] building custom sandbox image..."
if [ "$INCREMENTAL" -eq 1 ]; then
    log "  incremental bundle: sandbox image not included (target machine reuses its local ideer-sandbox tag; use a full bundle to ship the custom image with pinned Python deps)"
elif [ "$NO_SANDBOX" -eq 1 ]; then
    log "  sandbox image disabled (--no-sandbox); bundle will not include a sandbox image"
else
    SANDBOX_IMAGE="${SANDBOX_IMAGE:-$DEFAULT_SANDBOX_IMAGE}"
    [ -f "$SANDBOX_DOCKERFILE" ] || die "sandbox Dockerfile not found: $SANDBOX_DOCKERFILE"
    log "  base image: $SANDBOX_IMAGE"
    log "  building $BUNDLED_SANDBOX_TAG from $SANDBOX_DOCKERFILE..."
    docker build \
        "${BUILD_CACHE_ARGS[@]}" \
        --platform "$PLATFORM" \
        --build-arg SANDBOX_BASE_IMAGE="$SANDBOX_IMAGE" \
        --build-arg PIP_INDEX_URL="${PIP_INDEX_URL:-}" \
        --build-arg APT_MIRROR="$SANDBOX_APT_MIRROR" \
        --build-arg NPM_REGISTRY="$SANDBOX_NPM_REGISTRY" \
        --build-arg OCR_NPM_VERSION="$SANDBOX_OCR_NPM_VERSION" \
        -f "$SANDBOX_DOCKERFILE" \
        -t "$BUNDLED_SANDBOX_TAG" \
        "$SANDBOX_CONTEXT_DIR"
    local_arch="$(docker image inspect "$BUNDLED_SANDBOX_TAG" --format '{{.Architecture}}' 2>/dev/null || true)"
    expected_arch="${PLATFORM#linux/}"
    if [ -n "$local_arch" ] && [ -n "$expected_arch" ] && [ "$local_arch" != "$expected_arch" ]; then
        die "sandbox image architecture '$local_arch' does not match --platform '$PLATFORM' (offline delivery requires x86-64/amd64)"
    fi
    # #260: prove the built image actually runs offline before shipping it.
    log "  verifying sandbox image offline (--network=none)..."
    python3 "$REPO_ROOT/scripts/verify-sandbox-offline.py" --image "$BUNDLED_SANDBOX_TAG" \
        || die "sandbox offline verification failed for $BUNDLED_SANDBOX_TAG"
    SANDBOX_BASE_IMAGE_RECORD="$SANDBOX_IMAGE"
    SANDBOX_RECIPE="docker/sandbox/Dockerfile|sha256:$(sha256sum "$SANDBOX_DOCKERFILE" | cut -d' ' -f1)|$PLATFORM|$SANDBOX_IMAGE|$SKILL_WHEEL_PINS_CSV|$SANDBOX_OCR_NPM_VERSION"
    INCLUDE_SANDBOX=1

    [ -f "$SANDBOX_PROXY_DOCKERFILE" ] || die "sandbox network proxy Dockerfile not found: $SANDBOX_PROXY_DOCKERFILE"
    SANDBOX_PROXY_BASE_IMAGE="${SANDBOX_NETWORK_PROXY_BASE_IMAGE:-python:3.12-alpine}"
    log "  building $BUNDLED_SANDBOX_PROXY_TAG from $SANDBOX_PROXY_DOCKERFILE (base: $SANDBOX_PROXY_BASE_IMAGE)..."
    docker build \
        "${BUILD_CACHE_ARGS[@]}" \
        --platform "$PLATFORM" \
        --build-arg BASE_IMAGE="$SANDBOX_PROXY_BASE_IMAGE" \
        -f "$SANDBOX_PROXY_DOCKERFILE" \
        -t "$BUNDLED_SANDBOX_PROXY_TAG" \
        "$REPO_ROOT"
    proxy_arch="$(docker image inspect "$BUNDLED_SANDBOX_PROXY_TAG" --format '{{.Architecture}}' 2>/dev/null || true)"
    if [ -n "$proxy_arch" ] && [ -n "$expected_arch" ] && [ "$proxy_arch" != "$expected_arch" ]; then
        die "sandbox network proxy image architecture '$proxy_arch' does not match --platform '$PLATFORM'"
    fi
    SANDBOX_PROXY_IMAGE_RECORD="$BUNDLED_SANDBOX_PROXY_TAG"
    SANDBOX_PROXY_RECIPE="docker/sandbox-network-proxy/Dockerfile|sha256:$(sha256sum "$SANDBOX_PROXY_DOCKERFILE" | cut -d' ' -f1)|$PLATFORM|$SANDBOX_PROXY_BASE_IMAGE"
    INCLUDE_SANDBOX_PROXY=1
fi

log "[5/7] saving docker images..."
if [ "$INCREMENTAL" -eq 1 ]; then
    IMAGES_TO_SAVE=()
    [ "$BUILD_GATEWAY" -eq 1 ] && IMAGES_TO_SAVE+=("$GATEWAY_IMAGE")
    [ "$BUILD_FRONTEND" -eq 1 ] && IMAGES_TO_SAVE+=("$FRONTEND_IMAGE")
    log "  incremental bundle: saving changed images only (${IMAGES_TO_SAVE[*]:-(none)})"
else
    IMAGES_TO_SAVE=("$GATEWAY_IMAGE" "$FRONTEND_IMAGE" "$NGINX_IMAGE")
    if [ "$INCLUDE_SANDBOX" -eq 1 ]; then
        IMAGES_TO_SAVE+=("$BUNDLED_SANDBOX_TAG")
    fi
    if [ "$INCLUDE_SANDBOX_PROXY" -eq 1 ]; then
        IMAGES_TO_SAVE+=("$BUNDLED_SANDBOX_PROXY_TAG")
    fi
fi
if [ "${#IMAGES_TO_SAVE[@]}" -gt 0 ]; then
    docker save -o "$IMAGES_TAR" "${IMAGES_TO_SAVE[@]}"
else
    rm -f "$IMAGES_TAR"
fi

log "[6/7] packing source archive..."
TAR_EXCLUDES=()
# EXCLUDED_SKILLS was split right after argument parsing (08-L1); reuse it here.
if [ "${#EXCLUDED_SKILLS[@]}" -gt 0 ]; then
    for skill in "${EXCLUDED_SKILLS[@]}"; do
        [ -n "$skill" ] || continue
        TAR_EXCLUDES+=(--exclude="resources/skills/${skill}")
    done
    log "  excluding custom skills: ${EXCLUDED_SKILLS[*]}"
fi

# --skills-manifest: warn when a listed custom skill is excluded explicitly.
# Existence was validated before Docker/image work above. resources/skills is
# mostly git-ignored and machine-local, so a fresh build machine may silently
# produce a bundle without custom skills if this option is omitted.
if [ -n "$SKILLS_MANIFEST" ]; then
    IFS=',' read -r -a EXPECTED_SKILLS <<< "$SKILLS_MANIFEST"
    for skill in "${EXPECTED_SKILLS[@]}"; do
        [ -n "$skill" ] || continue
        if [[ " ${EXCLUDED_SKILLS[*]:-} " == *" $skill "* ]]; then
            log "  warning: skill '$skill' is both in --skills-manifest and --exclude-skills; exclusion wins"
        fi
    done
    log "  verifying custom skills manifest: ${EXPECTED_SKILLS[*]}"
fi

# Actual bundled skills for the MANIFEST record:
#   whitelist mode -> the preinstall list minus explicit --exclude-skills
#   --all-skills   -> every skill directory minus exclusions
BUNDLED_SKILLS=()
if [ "$ALL_SKILLS" -eq 0 ]; then
    for name in "${PREINSTALL_SKILLS[@]}"; do
        if [[ " ${EXCLUDED_SKILLS[*]:-} " == *" $name "* ]]; then
            continue
        fi
        BUNDLED_SKILLS+=("$name")
    done
elif [ -d "$REPO_ROOT/resources/skills" ]; then
    for entry in "$REPO_ROOT"/resources/skills/*/; do
        [ -d "$entry" ] || continue
        name="$(basename "$entry")"
        if [[ " ${EXCLUDED_SKILLS[*]:-} " == *" $name "* ]]; then
            continue
        fi
        BUNDLED_SKILLS+=("$name")
    done
fi
SKILLS_MANIFEST_TEXT=""
if [ "${#BUNDLED_SKILLS[@]}" -gt 0 ]; then
    for skill in "${BUNDLED_SKILLS[@]}"; do
        SKILLS_MANIFEST_TEXT+="  - $skill"$'\n'
    done
else
    SKILLS_MANIFEST_TEXT="  (none)"
fi
EXCLUDED_SKILLS_TEXT=""
if [ "${#EXCLUDED_SKILLS[@]}" -gt 0 ]; then
    EXCLUDED_SKILLS_TEXT="Excluded: ${EXCLUDED_SKILLS[*]}"
fi
if [ "$ALL_SKILLS" -eq 0 ]; then
    NON_PREINSTALL_TEXT="Non-preinstall skills (not in bundled-skills.txt) are excluded from this bundle"
    if [ -n "$EXCLUDED_SKILLS_TEXT" ]; then
        EXCLUDED_SKILLS_TEXT="$EXCLUDED_SKILLS_TEXT; $NON_PREINSTALL_TEXT"
    else
        EXCLUDED_SKILLS_TEXT="$NON_PREINSTALL_TEXT"
    fi
fi
log "  bundled custom skills: ${BUNDLED_SKILLS[*]:-(none)}"
MANIFEST_SKILL_ARGS=()
if [ "$ALL_SKILLS" -eq 1 ]; then MANIFEST_SKILL_ARGS+=(--all-skills); fi
for skill in "${EXCLUDED_SKILLS[@]}"; do [ -n "$skill" ] && MANIFEST_SKILL_ARGS+=(--exclude-skill "$skill"); done
if [ "$INCREMENTAL" -eq 1 ]; then
    SOURCE_INCLUDE_ARGS=()
    for source_root in "${SOURCE_ROOTS[@]}"; do SOURCE_INCLUDE_ARGS+=(--include "$source_root"); done
    python3 "$REPO_ROOT/scripts/intranet_bundle_manifest.py" delta \
        --root "$REPO_ROOT" --base "$BASE_MANIFEST" --manifest "$BUNDLE_MANIFEST_FILE" \
        --archive "$SOURCE_TAR" --deleted "$SOURCE_DELETED_FILE" "${SOURCE_INCLUDE_ARGS[@]}" "${MANIFEST_SKILL_ARGS[@]}"
else
# Any machine-local ".env" (docker/ragflow/.env, frontend/.env, ...) may hold
# real credentials; only tracked *.env.example templates ship in the bundle.
tar \
    -C "$REPO_ROOT" \
    --exclude='.git' \
    --exclude='dist' \
    --exclude='backend/.venv' \
    --exclude='backend/.ideer' \
    --exclude='backend/.deer-flow' \
    --exclude='backend/.pytest_cache' \
    --exclude='backend/.ruff_cache' \
    --exclude='backend/__pycache__' \
    --exclude='**/__pycache__' \
    --exclude='*.pyc' \
    --exclude='frontend/node_modules' \
    --exclude='frontend/.next' \
    --exclude='frontend/.cache' \
    --exclude='frontend/.env' \
    --exclude='docker/ragflow/.env' \
    --exclude='.env' \
    --exclude='frontend/test-results' \
    --exclude='frontend/playwright-report' \
    --exclude='frontend/tsconfig.tsbuildinfo' \
    --exclude='node_modules' \
    --exclude='logs' \
    --exclude='*.log' \
    "${TAR_EXCLUDES[@]}" \
    "${SKILL_TAR_EXCLUDES[@]}" \
    -czf "$SOURCE_TAR" \
    .env.example \
    Makefile \
    README.md \
    backend \
    bundled-resources.json \
    bundled-skills.txt \
    config.example.yaml \
    config.intranet.yaml \
    docker \
    docs \
    extensions_config.example.json \
    frontend \
    resources \
    scripts \
    vendor \
    workflows
    SOURCE_INCLUDE_ARGS=()
    for source_root in "${SOURCE_ROOTS[@]}"; do SOURCE_INCLUDE_ARGS+=(--include "$source_root"); done
    python3 "$REPO_ROOT/scripts/intranet_bundle_manifest.py" snapshot --root "$REPO_ROOT" --output "$BUNDLE_MANIFEST_FILE" "${SOURCE_INCLUDE_ARGS[@]}" "${MANIFEST_SKILL_ARGS[@]}"
fi

python3 - "$BUNDLE_MANIFEST_FILE" "$VERSION" "$BUNDLE_TYPE" "$GATEWAY_FINGERPRINT" "$FRONTEND_FINGERPRINT" "${INCREMENTAL_FROM:-}" "$BUILD_GATEWAY" "$BUILD_FRONTEND" "$PLATFORM" "$BASE_MANIFEST_DIGEST" "$WHEEL_RECIPE" "$SANDBOX_BASE_IMAGE_RECORD" "$SANDBOX_RECIPE" "$SANDBOX_PROXY_IMAGE_RECORD" "$SANDBOX_PROXY_RECIPE" <<'PY'
import json, sys
path, version, bundle_type, gateway, frontend, base, build_gateway, build_frontend, platform, base_digest, wheel_recipe, sandbox_base_image, sandbox_recipe, sandbox_proxy_image, sandbox_proxy_recipe = sys.argv[1:]
data = json.load(open(path, encoding="utf-8"))
data.update({"version": version, "bundle_type": bundle_type,
            "components": {"gateway": gateway, "frontend": frontend},
            "base_version": base or None,
            "base_manifest_digest": base_digest or None,
            "platform": platform,
            "wheel_recipe": wheel_recipe,
            "sandbox_base_image": sandbox_base_image or None,
            "sandbox_recipe": sandbox_recipe or None,
            "sandbox_network_proxy_image": sandbox_proxy_image or None,
            "sandbox_network_proxy_recipe": sandbox_proxy_recipe or None,
            "changed_images": [name for name, enabled in (("gateway", build_gateway), ("frontend", build_frontend)) if enabled == "1"]})
open(path, "w", encoding="utf-8").write(json.dumps(data, indent=2, sort_keys=True) + "\n")
PY

log "[7/7] assembling bundle..."

# Collect offline wheels for skill runtime dependencies so intranet machines can
# install them without network access (used by deploy-intranet.sh).
SKILL_WHEELS_DIR="$OUTPUT_DIR/wheels"
WHEEL_PY_VERSION="${SKILL_WHEELS_PYTHON_VERSION:-3.12}"
BASE_WHEEL_RECIPE=""
if [ "$INCREMENTAL" -eq 1 ]; then BASE_WHEEL_RECIPE="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("wheel_recipe", ""))' "$BASE_MANIFEST")"; fi
WHEEL_PLATFORM_ARGS=(--platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64)
if [ "$INCREMENTAL" -eq 1 ] && [ "$WHEEL_RECIPE" = "$BASE_WHEEL_RECIPE" ] && [ -d "$BASE_BUNDLE/wheels" ]; then
    log "  incremental bundle: reusing baseline skill wheels"
elif python3 -m pip --version >/dev/null 2>&1; then
    mkdir -p "$SKILL_WHEELS_DIR"
    log "  collecting skill runtime wheels for data-analysis/ppt-generation/data-report and offline skill runtime deps ($PLATFORM, py$WHEEL_PY_VERSION)..."
    if python3 -m pip download \
        --dest "$SKILL_WHEELS_DIR" \
        "${WHEEL_PLATFORM_ARGS[@]}" \
        --only-binary=:all: \
        --implementation cp \
        --python-version "$WHEEL_PY_VERSION" \
        "${SKILL_WHEEL_PINS[@]}" > /dev/null 2>&1; then
        SKILL_WHEEL_COUNT="$(ls "$SKILL_WHEELS_DIR" | wc -l)"
        log "  collected $SKILL_WHEEL_COUNT wheel(s) into wheels/"
    else
        rm -rf "$SKILL_WHEELS_DIR"
        warn "failed to collect skill runtime wheels; the bundle will lack offline deps for data-analysis/ppt-generation/data-report"
    fi
else
    warn "python3/pip not found on build machine; skipping skill runtime wheel collection"
fi

cp "$GUIDE_FILE" "$OUTPUT_DIR/$GUIDE_BASENAME"
cp "$DEPLOY_SCRIPT_FILE" "$OUTPUT_DIR/$DEPLOY_BASENAME"
cp "$CHECK_SCRIPT_FILE" "$OUTPUT_DIR/$CHECK_BASENAME"
cp "$REPO_ROOT/scripts/_sandbox_config.sh" "$OUTPUT_DIR/_sandbox_config.sh"
cp "$REPO_ROOT/scripts/intranet_bundle_manifest.py" "$OUTPUT_DIR/intranet_bundle_manifest.py"

# Copy config files if they exist
if [ -f "$REPO_ROOT/config.intranet.yaml" ]; then
    cp "$REPO_ROOT/config.intranet.yaml" "$OUTPUT_DIR/config.intranet.yaml"
fi
if [ -f "$REPO_ROOT/docker/.env.intranet" ]; then
    cp "$REPO_ROOT/docker/.env.intranet" "$OUTPUT_DIR/.env.intranet"
fi

# Collect image digests for the manifest
GATEWAY_DIGEST="$(docker image inspect "$GATEWAY_IMAGE" --format '{{.Id}}' 2>/dev/null | cut -c8-19 || echo 'unknown')"
FRONTEND_DIGEST="$(docker image inspect "$FRONTEND_IMAGE" --format '{{.Id}}' 2>/dev/null | cut -c8-19 || echo 'unknown')"
if [ "$INCREMENTAL" -eq 1 ]; then
    NGINX_DIGEST="not included (incremental)"
    SANDBOX_DIGEST="not included (incremental)"
    SANDBOX_PROXY_DIGEST="not included (incremental)"
    SANDBOX_SOURCE_NOTE=""
    SANDBOX_SOURCE_LINE=""
else
    NGINX_DIGEST="$(docker image inspect "$NGINX_IMAGE" --format '{{.Id}}' 2>/dev/null | cut -c8-19 || echo 'unknown')"
    if [ "$INCLUDE_SANDBOX" -eq 1 ]; then
        SANDBOX_DIGEST="$(docker image inspect "$BUNDLED_SANDBOX_TAG" --format '{{.Id}}' 2>/dev/null | cut -c8-19 || echo 'unknown')"
        SANDBOX_SOURCE_NOTE=" (base image: $SANDBOX_IMAGE; built from docker/sandbox/Dockerfile)"
        SANDBOX_SOURCE_LINE="  - Base image for the sandbox: $SANDBOX_IMAGE (custom ideer-sandbox image built from docker/sandbox/Dockerfile with pinned offline Python deps)"
    else
        SANDBOX_DIGEST="not bundled"
        SANDBOX_SOURCE_NOTE=" (not bundled; deployment must supply a sandbox image or use a local provider)"
        SANDBOX_SOURCE_LINE=""
    fi
    if [ "$INCLUDE_SANDBOX_PROXY" -eq 1 ]; then
        SANDBOX_PROXY_DIGEST="$(docker image inspect "$BUNDLED_SANDBOX_PROXY_TAG" --format '{{.Id}}' 2>/dev/null | cut -c8-19 || echo 'unknown')"
    else
        SANDBOX_PROXY_DIGEST="not bundled"
    fi
fi

INCREMENTAL_FROM_LINE=""
if [ "$INCREMENTAL" -eq 1 ] && [ -n "$INCREMENTAL_FROM" ]; then
    INCREMENTAL_FROM_LINE="Incremental from: $INCREMENTAL_FROM"
fi

MANIFEST_IMAGES="  - $GATEWAY_IMAGE (digest: $GATEWAY_DIGEST)
  - $FRONTEND_IMAGE (digest: $FRONTEND_DIGEST)"
if [ "$INCREMENTAL" -eq 1 ]; then
    MANIFEST_IMAGES+="
  - $NGINX_IMAGE (not included; the target machine reuses its local nginx:1.31.2-alpine)
  - $BUNDLED_SANDBOX_TAG (not included; the target machine reuses its local ideer-sandbox tag; use a full bundle to ship the custom image with pinned Python deps)
  - $BUNDLED_SANDBOX_PROXY_TAG (not included; the target machine reuses its local ideer-sandbox-network-proxy tag; use a full bundle to update it)"
else
    MANIFEST_IMAGES+="
  - $NGINX_IMAGE (digest: $NGINX_DIGEST)
  - $BUNDLED_SANDBOX_TAG (digest: $SANDBOX_DIGEST)$SANDBOX_SOURCE_NOTE
  - $BUNDLED_SANDBOX_PROXY_TAG (digest: $SANDBOX_PROXY_DIGEST)"
fi

INCREMENTAL_NOTES_LINE=""
if [ "$INCREMENTAL" -eq 1 ]; then
    INCREMENTAL_NOTES_LINE="  - Incremental bundles are for upgrading an existing deployment only: the
    images tar carries just the gateway and frontend images. Fresh installs
    must use a full bundle; use a full bundle to update the nginx or sandbox
    images as well (including the custom ideer-sandbox image with pinned
    data-report runtime dependencies)."
fi
IMAGES_FILE_LINE="  - $(basename "$IMAGES_TAR")        (Docker images archive)"
if [ ! -f "$IMAGES_TAR" ]; then IMAGES_FILE_LINE="  - (none; all service images unchanged from the base bundle)"; fi

cat > "$MANIFEST_FILE" <<EOF
iDeer Intranet Offline Bundle
=============================
Version: $VERSION
Bundle type: $BUNDLE_TYPE
Platform: $PLATFORM
Created at: $(date -u +"%Y-%m-%dT%H:%M:%SZ")
Git commit: $(git -C "$REPO_ROOT" rev-parse --short HEAD 2>/dev/null || echo 'unknown')
$INCREMENTAL_FROM_LINE
Docker Images:
$MANIFEST_IMAGES

Files:
${IMAGES_FILE_LINE}
  - $(basename "$SOURCE_TAR")       (Source code archive)
  - $(basename "$BUNDLE_MANIFEST_FILE") (Component and source manifest)
  - source-deletions.txt             (Incremental deletion list, when present)
  - $GUIDE_BASENAME (Deployment guide)
  - $DEPLOY_BASENAME  (Deploy script)
  - $CHECK_BASENAME  (Pre-check script)
  - _sandbox_config.sh (Shared sandbox config parser)
  - intranet_bundle_manifest.py (Delta verification tool)
  - config.intranet.yaml  (Intranet config template)
  - .env.intranet         (Intranet environment template)
  - $(basename "$MANIFEST_FILE")        (This manifest)
  - $(basename "$SHA_FILE")          (SHA256 checksums)

Skill Runtime Wheels:
$([ -d "$SKILL_WHEELS_DIR" ] && printf '  - wheels/ (%s wheel(s), platform %s, python %s; installed offline by deploy-intranet.sh for data-analysis/ppt-generation/data-report and offline skill runtime deps)\n' "$(ls "$SKILL_WHEELS_DIR" | wc -l)" "$PLATFORM" "$WHEEL_PY_VERSION" || echo "  (none collected)")

Custom Skills (resources/skills bundled in the source archive):
$SKILLS_MANIFEST_TEXT$EXCLUDED_SKILLS_TEXT
Deployment Steps:
  1. Copy this entire bundle to the target intranet machine
  2. Run: bash ./check-intranet"".sh     (verify prerequisites)
  3. Run: bash ./deploy-intranet"".sh up (deploy and start services)
  4. Access http://localhost:2026 (or the configured port)

Notes:
  - deploy-intranet"".sh prepare automatically rewrites sandbox.image in
    runtime/config.yaml to $BUNDLED_SANDBOX_TAG and
    sandbox.network.proxy_image to $BUNDLED_SANDBOX_PROXY_TAG when bundled.
    No manual sandbox configuration is required.
  - When the sandbox image is not bundled, either load a sandbox image
    manually and set sandbox.image to a locally present name, or switch
    sandbox.use to a provider that needs no image (local).
$SANDBOX_SOURCE_LINE
$INCREMENTAL_NOTES_LINE
For details, see the deployment guide included in this bundle.
EOF

CHECKSUM_FILES=(
    "$(basename "$SOURCE_TAR")"
    "$GUIDE_BASENAME" \
    "$DEPLOY_BASENAME" \
    "$CHECK_BASENAME" \
    "_sandbox_config.sh" \
    "intranet_bundle_manifest.py" \
    "$(basename "$MANIFEST_FILE")"
    "$(basename "$BUNDLE_MANIFEST_FILE")"
)
[ -f "$IMAGES_TAR" ] && CHECKSUM_FILES+=("$(basename "$IMAGES_TAR")")
[ -f "$SOURCE_DELETED_FILE" ] && CHECKSUM_FILES+=("$(basename "$SOURCE_DELETED_FILE")")
(cd "$OUTPUT_DIR" && sha256sum "${CHECKSUM_FILES[@]}" > "$(basename "$SHA_FILE")")

echo ""
log "=== Bundle Complete ==="
log "images tar:    $IMAGES_TAR"
log "source tar:    $SOURCE_TAR"
log "guide:         $OUTPUT_DIR/$GUIDE_BASENAME"
log "deploy script: $OUTPUT_DIR/$DEPLOY_BASENAME"
log "check script:  $OUTPUT_DIR/$CHECK_BASENAME"
log "manifest:      $MANIFEST_FILE"
log "sha256:        $SHA_FILE"
echo ""
log "Bundle size: $(du -sh "$OUTPUT_DIR" | awk '{print $1}')"
