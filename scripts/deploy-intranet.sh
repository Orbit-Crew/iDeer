#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: deploy-intranet.sh [options] [command]

Commands:
  prepare   Extract source tar and seed runtime config files
  load      Load offline Docker images
  up        Load images, prepare, then start services (default)
  start     Alias of up
  restart   Load images, prepare, then restart services
  stop      Stop services
  down      Alias of stop
  status    Show docker compose status
  logs      Follow service logs
  prune-old Remove old ideer-gateway:* / ideer-frontend:* image tags, keeping
            the current version plus --keep-versions recent versions

Options:
  --version <value>   Use a specific bundle version
  --bundle-root <dir> Use a specific bundle directory
  --bundled-conflict <keep|override>
                    How to handle bundled resources modified after install
                    on upgrade: keep (default) preserves user changes and
                    skips the bundled update, override publishes the bundled
                    content as a new version
  --keep-versions <n> Number of recent versions to keep when pruning old
                      images (default: 2, 0 = keep only the current version)
  --prune-old         After a successful up/restart, remove old
                      ideer-gateway:* / ideer-frontend:* image tags
  --no-load           Skip docker load when running up/start/restart
  --skip-check        Skip the pre-deployment environment check
  --dry-run           Show what would be done without executing
  --help              Show this help text

Environment:
  IDEER_BUNDLE_ROOT, IDEER_VERSION, IDEER_NO_LOAD
  IDEER_ADMIN_EMAIL, IDEER_ADMIN_PASSWORD override the auto-created super admin
    credentials (email defaults to super_admin@test.com; the password is taken
    from the IDEER_ADMIN_PASSWORD environment variable, then from an
    IDEER_ADMIN_PASSWORD line in env.intranet — run `prepare`, edit the file,
    then `up` to deploy with a password you chose; when both are unset, a
    random password is generated, shown once during initialization, and saved
    to runtime/data/.super-admin-password)
  IDEER_UID, IDEER_GID pin the non-root container runtime identity (default:
    the runtime data dir's non-root owner, else 10001). The resolved identity
    is persisted to env.intranet and the data dir ownership is migrated once.
  IDEER_DOCKER_GID (DEER_FLOW_DOCKER_GID) overrides the host Docker group id
    injected into aio (DooD) containers; auto-detected from the socket by default.
  IDEER_BUNDLED_CONFLICT=keep|override same as --bundled-conflict
EOF
}

die() {
    printf 'error: %s\n' "$1" >&2
    exit 1
}

log() {
    printf '%s\n' "$1"
}

warn() {
    printf 'warning: %s\n' "$1" >&2
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ "$(basename "$SCRIPT_DIR")" = "scripts" ]; then
    DEFAULT_BUNDLE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
else
    DEFAULT_BUNDLE_ROOT="$SCRIPT_DIR"
fi
BUNDLE_ROOT="${IDEER_BUNDLE_ROOT:-$DEFAULT_BUNDLE_ROOT}"
VERSION="${IDEER_VERSION:-}"
NO_LOAD="${IDEER_NO_LOAD:-0}"
COMMAND="up"
SKIP_CHECK=0
DRY_RUN=0
PRUNE_OLD=0
KEEP_VERSIONS=2
BUNDLED_CONFLICT="${IDEER_BUNDLED_CONFLICT:-keep}"

while [ "$#" -gt 0 ]; do
    case "$1" in
        --version)
            [ "$#" -ge 2 ] || die "--version requires a value"
            VERSION="$2"
            shift 2
            ;;
        --bundle-root)
            [ "$#" -ge 2 ] || die "--bundle-root requires a value"
            BUNDLE_ROOT="$2"
            shift 2
            ;;
        --bundled-conflict)
            [ "$#" -ge 2 ] || die "--bundled-conflict requires a value"
            BUNDLED_CONFLICT="$2"
            shift 2
            ;;
        --no-load)
            NO_LOAD=1
            shift
            ;;
        --prune-old)
            PRUNE_OLD=1
            shift
            ;;
        --keep-versions)
            [ "$#" -ge 2 ] || die "--keep-versions requires a value"
            KEEP_VERSIONS="$2"
            shift 2
            ;;
        --skip-check)
            SKIP_CHECK=1
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        up|start|prepare|load|restart|stop|down|status|logs|prune-old)
            COMMAND="$1"
            shift
            if [ "$COMMAND" = "logs" ] && [ "$#" -gt 0 ]; then
                LOG_SERVICE="$1"
                shift
            else
                LOG_SERVICE=""
            fi
            ;;
        *)
            die "unknown argument: $1"
            ;;
    esac
done

BUNDLE_ROOT="$(cd "$BUNDLE_ROOT" && pwd)"

case "$BUNDLED_CONFLICT" in
    keep|override) ;;
    *) die "--bundled-conflict must be keep or override" ;;
esac

case "$KEEP_VERSIONS" in
    ''|*[!0-9]*) die "--keep-versions must be a non-negative integer (got '$KEEP_VERSIONS')" ;;
esac

# ---------------------------------------------------------------------------
# Pre-deployment check
# ---------------------------------------------------------------------------
run_pre_check() {
    if [ "$SKIP_CHECK" -eq 1 ]; then
        log "skipping pre-deployment check (--skip-check)"
        return 0
    fi

    local check_script="$SCRIPT_DIR/check-intranet"".sh"
    if [ ! -x "$check_script" ]; then
        warn "pre-check script not found or not executable: $check_script"
        warn "skipping pre-deployment check"
        return 0
    fi

    log "running pre-deployment check..."
    if ! bash "$check_script"; then
        die "pre-deployment check failed. Fix the issues above and retry, or use --skip-check to bypass."
    fi
    echo ""
}

# ---------------------------------------------------------------------------
# Dry-run wrapper
# ---------------------------------------------------------------------------
run_cmd() {
    if [ "$DRY_RUN" -eq 1 ]; then
        log "[dry-run] $*"
        return 0
    fi
    "$@"
}

if ! command -v docker >/dev/null 2>&1; then
    die "docker is required"
fi

if ! docker compose version >/dev/null 2>&1; then
    die "docker compose v2 is required"
fi

require_file() {
    [ -f "$1" ] || die "missing file: $1"
}

generate_secret() {
    if command -v python3 >/dev/null 2>&1; then
        python3 -c 'import secrets; print(secrets.token_hex(32))'
        return 0
    fi

    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 32
        return 0
    fi

    die "python3 or openssl is required to generate secrets"
}

find_bundle_file() {
    local pattern="$1"
    local exact="$2"
    local matches=()
    local dir
    for dir in "$BUNDLE_ROOT" "$BUNDLE_ROOT/.." "$BUNDLE_ROOT/../.."; do
        if [ -n "$exact" ] && [ -f "$dir/$exact" ]; then
            printf '%s\n' "$dir/$exact"
            return 0
        fi
        shopt -s nullglob
        matches=("$dir"/$pattern)
        shopt -u nullglob
        if [ "${#matches[@]}" -eq 1 ]; then
            printf '%s\n' "${matches[0]}"
            return 0
        fi
    done
    return 1
}

if [ -n "$VERSION" ]; then
    if [ -f "$BUNDLE_ROOT/bundle-manifest.json" ] && python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1], encoding="utf-8")).get("bundle_type") == "incremental" else 1)' "$BUNDLE_ROOT/bundle-manifest.json" 2>/dev/null; then
        IMAGES_TAR="$(find_bundle_file "ideer-images-$VERSION.tar" "ideer-images-$VERSION.tar" 2>/dev/null || true)"
    else
        IMAGES_TAR="$(find_bundle_file "ideer-images-$VERSION.tar" "ideer-images-$VERSION.tar")" || die "could not find ideer-images-$VERSION.tar"
    fi
    SOURCE_TAR="$(
        find_bundle_file "ideer-source-$VERSION.tar.gz" "ideer-source-$VERSION.tar.gz"
    )" || die "could not find ideer-source-$VERSION.tar.gz"
else
    IMAGES_TAR="$(find_bundle_file 'ideer-images-*.tar' '' 2>/dev/null || true)"
    [ -n "$IMAGES_TAR" ] || [ -f "$BUNDLE_ROOT/bundle-manifest.json" ] || die "could not find a unique ideer-images-*.tar"
    SOURCE_TAR="$(find_bundle_file 'ideer-source-*.tar.gz' '')" || die "could not find a unique ideer-source-*.tar.gz"
    if [ -n "$IMAGES_TAR" ]; then
        VERSION="$(basename "$IMAGES_TAR" | sed -E 's/^ideer-images-(.*)\.tar$/\1/')"
    else
        VERSION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("version", ""))' "$BUNDLE_ROOT/bundle-manifest.json")"
        [ -n "$VERSION" ] || die "incremental bundle manifest has no version"
    fi
fi

SOURCE_DIR="$BUNDLE_ROOT/source"
RUNTIME_DIR="$BUNDLE_ROOT/runtime"
ENV_FILE="$BUNDLE_ROOT/env.intranet"
COMPOSE_FILE="$SOURCE_DIR/docker/docker-compose.intranet.yaml"
IMAGES_BASENAME="$(basename "$IMAGES_TAR")"
SOURCE_BASENAME="$(basename "$SOURCE_TAR")"
BUNDLE_MANIFEST="$BUNDLE_ROOT/bundle-manifest.json"
SOURCE_DELETED="$BUNDLE_ROOT/source-deletions.txt"
BUNDLE_MANIFEST_TOOL="$BUNDLE_ROOT/intranet_bundle_manifest.py"
[ -f "$BUNDLE_MANIFEST_TOOL" ] || BUNDLE_MANIFEST_TOOL="$SOURCE_DIR/scripts/intranet_bundle_manifest.py"

# Read a single KEY=value assignment out of the intranet env file without
# sourcing it (08-M2). The file carries secrets and lives in an
# operator-writable bundle directory, so arbitrary shell expressions in it
# must never be executed (a `FOO=$(rm -rf ...)` line would run at source
# time, and an unbound variable reference would abort the script under
# `set -u`). Mirrors the line-based extraction deploy.sh uses for UV_EXTRAS;
# compose keeps consuming the file through `--env-file` (dotenv syntax).
env_value() {
    local key="$1"
    local default="${2:-}"
    local line=""
    [ -f "$ENV_FILE" ] || { printf '%s' "$default"; return 0; }
    line="$(grep -E "^${key}=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
    printf '%s' "${line:-$default}"
}

validate_bundle_platform() {
    [ -f "$BUNDLE_MANIFEST" ] || return 0
    local bundle_platform docker_arch expected
    bundle_platform="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("platform", ""))' "$BUNDLE_MANIFEST" 2>/dev/null || true)"
    [ -n "$bundle_platform" ] || return 0
    docker_arch="$(docker info --format '{{.Architecture}}' 2>/dev/null || true)"
    [ -n "$docker_arch" ] || return 0
    case "$docker_arch" in x86_64) expected="linux/amd64" ;; aarch64) expected="linux/arm64" ;; *) expected="linux/$docker_arch" ;; esac
    [ "$bundle_platform" = "$expected" ] || die "bundle platform '$bundle_platform' does not match target Docker architecture '$docker_arch'"
}

validate_bundle_platform

# Bind-mounted source trees (resources/, workflows/, docs/, vendor/) are
# read by the non-root gateway/workflow-worker (UID 10001) via read-only
# bind mounts. Extraction or incremental deltas performed under a
# restrictive host umask (such as 077) would otherwise leave them 0700/0600
# and break gateway startup and bundled-resource seeding. Force
# world-readable, traversable modes on those trees after every extraction.
make_source_tree_container_readable() {
    [ "${DRY_RUN:-0}" -eq 0 ] || return 0
    local dir
    for dir in resources workflows docs vendor; do
        if [ -d "$SOURCE_DIR/$dir" ]; then
            chmod -R a+rX "$SOURCE_DIR/$dir" || die "failed to make extracted source tree readable: $SOURCE_DIR/$dir"
        fi
    done
}

extract_source() {
    local marker="$SOURCE_DIR/.bundle-version"
    local bundle_type="full"
    if [ -f "$BUNDLE_MANIFEST" ]; then
        bundle_type="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("bundle_type", "full"))' "$BUNDLE_MANIFEST")"
    fi
    if [ "$bundle_type" = "incremental" ]; then
        [ -d "$SOURCE_DIR" ] || die "incremental bundle requires an existing source tree"
        [ -f "$SOURCE_DIR/.bundle-manifest.json" ] || die "incremental bundle requires source/.bundle-manifest.json; deploy a full bundle first"
        python3 "$BUNDLE_MANIFEST_TOOL" verify --root "$SOURCE_DIR" --manifest "$SOURCE_DIR/.bundle-manifest.json" \
            || die "existing source tree does not match its recorded baseline; use a full bundle"
        python3 - "$BUNDLE_MANIFEST" "$SOURCE_DIR/.bundle-manifest.json" <<'PY' || die "incremental bundle base identity does not match the deployed source; use the correct base bundle"
import hashlib, json, sys
bundle = json.load(open(sys.argv[1], encoding="utf-8"))
source_path = sys.argv[2]
source = json.load(open(source_path, encoding="utf-8"))
if bundle.get("base_version") != source.get("version"):
    raise SystemExit("base version mismatch")
expected = bundle.get("base_manifest_digest")
if expected:
    actual = "sha256:" + hashlib.sha256(open(source_path, "rb").read()).hexdigest()
    if expected != actual:
        raise SystemExit("base manifest digest mismatch")
PY
        if [ "$DRY_RUN" -eq 1 ]; then
            log "[dry-run] apply incremental source delta: $SOURCE_TAR"
            return 0
        fi
        [ -f "$SOURCE_DELETED" ] || : > "$SOURCE_DELETED"
        python3 "$BUNDLE_MANIFEST_TOOL" apply --root "$SOURCE_DIR" --archive "$SOURCE_TAR" \
            --deleted "$SOURCE_DELETED" --manifest "$BUNDLE_MANIFEST" \
            || die "incremental source update failed; use a full bundle"
        cp "$BUNDLE_MANIFEST" "$SOURCE_DIR/.bundle-manifest.json"
        make_source_tree_container_readable
        printf '%s\n' "$VERSION" > "$marker"
        return 0
    fi
    if [ -d "$SOURCE_DIR/backend" ] && [ -d "$SOURCE_DIR/frontend" ] && [ -d "$SOURCE_DIR/docker" ]; then
        if [ -f "$marker" ] && [ "$(cat "$marker")" = "$VERSION" ]; then
            # A tree extracted by an older deploy under umask 077 may still
            # carry 0700/0600 bind-mounted trees; repair before reusing it.
            make_source_tree_container_readable
            return 0
        fi
        log "source tree is from bundle version $(cat "$marker" 2>/dev/null || echo unknown); extracting $VERSION"
    fi

    log "extracting source tar..."
    run_cmd rm -rf "$SOURCE_DIR"
    # up/restart invoke prepare_bundle inside `if !`, which suppresses errexit
    # for this whole call tree (08-M3): a plain `run_cmd tar` failure would be
    # swallowed and the marker below would still be written, making later
    # invocations skip re-extracting the broken tree. Fail explicitly instead,
    # and mint the version marker only after the archive fully extracted.
    # Extract under umask 022 so bind-mounted trees stay readable by the
    # non-root gateway even when the host operator runs with umask 077.
    if [ "$DRY_RUN" -eq 1 ]; then
        log "[dry-run] (umask 022; mkdir -p $SOURCE_DIR; tar -xzf $SOURCE_TAR -C $SOURCE_DIR)"
        log "[dry-run] write $marker = $VERSION"
    else
        ( umask 022; mkdir -p "$SOURCE_DIR"; tar -xzf "$SOURCE_TAR" -C "$SOURCE_DIR" ) \
            || die "failed to extract source archive: $SOURCE_TAR"
        make_source_tree_container_readable
        printf '%s\n' "$VERSION" > "$marker"
    fi
    if [ -f "$BUNDLE_MANIFEST" ]; then
        run_cmd cp "$BUNDLE_MANIFEST" "$SOURCE_DIR/.bundle-manifest.json"
    fi
}

seed_file() {
    local target="$1"
    local source="$2"
    if [ ! -f "$target" ]; then
        [ -f "$source" ] || die "missing seed source: $source"
        run_cmd cp "$source" "$target"
    fi
}

seed_config() {
    local target="$RUNTIME_DIR/config.yaml"
    local source="$SOURCE_DIR/config.intranet.yaml"
    # Fall back to config.example.yaml if config.intranet.yaml is not in the bundle
    if [ ! -f "$source" ]; then
        source="$SOURCE_DIR/config.example.yaml"
    fi
    if [ -f "$target" ]; then
        return 0
    fi
    [ -f "$source" ] || die "missing seed source: $source"
    if [ "$DRY_RUN" -eq 1 ]; then
        log "[dry-run] generate $target from $source (with models: [])"
        return 0
    fi
    # Replace the whole models block (including trailing example entries and
    # their comments) with an empty list; otherwise the seeded config keeps
    # dangling "- name:" items that make the YAML invalid.
    awk '
        function blank_or_comment(l) {
            return l ~ /^[[:space:]]*$/ || l ~ /^[[:space:]]*#/
        }
        /^[[:space:]]*models:[[:space:]]*$/ {
            print "models: []"
            in_models = 1
            next
        }
        in_models {
            if (blank_or_comment($0) || $0 ~ /^[[:space:]]/ || $0 ~ /^[[:space:]]*-/) {
                next
            }
            in_models = 0
        }
        { print }
    ' "$source" > "$target"
    chmod 644 "$target"
}

# Ensure agents_api.enabled is true so the custom-agent management API
# (including the bundled fault-zeroing agent) is accessible after deploy.
# config.example.yaml ships with agents_api.enabled: false; this patches
# it to true.  Idempotent: no-ops if already true or if agents_api block
# is absent.
patch_agents_api_enabled() {
    local config="$RUNTIME_DIR/config.yaml"
    [ -f "$config" ] || return 0

    if grep -A1 '^agents_api:' "$config" | grep -q 'enabled: false'; then
        log "enabling agents_api in $config ..."
        run_cmd sed -i '/^agents_api:/{n;s/enabled: false/enabled: true/;}' "$config"
    fi
}

# The config template ships an officecli sandbox mount whose host_path is a
# placeholder (e.g. /opt/deer-flow/vendor/officecli/officecli).  When the seeded
# runtime config points at a path that does not exist, rewrite it to the bundle's
# own vendor/officecli binary so the sandbox can inject it offline.  Idempotent:
# a user-customized host_path that actually exists is left untouched.
patch_officecli_mount() {
    local config="$RUNTIME_DIR/config.yaml"
    local bundled_bin="$SOURCE_DIR/vendor/officecli/officecli"
    [ -f "$config" ] || return 0
    [ -f "$bundled_bin" ] || return 0

    local current
    current="$(grep -B1 'container_path: /usr/local/bin/officecli' "$config" | grep 'host_path:' | sed -E "s/.*host_path:[[:space:]]*['\"]?([^[:space:]'\"]*).*/\1/" | head -1 || true)"
    [ -n "$current" ] || return 0
    [ -e "$current" ] && return 0

    log "patching officecli mount host_path: $current -> $bundled_bin"
    run_cmd sed -i "s|host_path: ${current}|host_path: ${bundled_bin}|" "$config"
}

# Ensure existing intranet deployments upgrading in place receive the
# calibrated bash per-tool frequency override (warn: 45, hard_limit: 65,
# strictly below the ~82-turn lead-agent recursion_limit=1000 ceiling) when
# their runtime/config.yaml has a loop_detection block without an active
# tool_freq_overrides entry.  Idempotent: no-ops if loop_detection is absent
# or if tool_freq_overrides is already configured (preserving operator values).
patch_loop_detection_bash_override() {
    local config="$RUNTIME_DIR/config.yaml"
    [ -f "$config" ] || return 0

    local needs_patch
    needs_patch="$(awk '
        /^loop_detection:[[:space:]]*(#.*)?$/ { in_ld = 1; found_ld = 1; next }
        in_ld && /^[^[:space:]#]/ { in_ld = 0 }
        in_ld && /^[[:space:]]+tool_freq_overrides:/ { has_overrides = 1 }
        END { print (found_ld && !has_overrides) ? "1" : "0" }
    ' "$config")"
    [ "$needs_patch" = "1" ] || return 0

    if [ "$DRY_RUN" -eq 1 ]; then
        log "[dry-run] patch loop_detection.tool_freq_overrides.bash (warn: 45, hard_limit: 65) in $config"
        return 0
    fi

    log "patching loop_detection.tool_freq_overrides.bash (45/65) in $config ..."
    local tmp_file="${config}.tmp.$$"
    awk '
        function emit_override(pad) {
            print pad "tool_freq_overrides:"
            print pad "  bash:"
            print pad "    warn: 45"
            print pad "    hard_limit: 65"
        }
        { lines[NR] = $0 }
        END {
            in_ld = 0
            insert_after = 0
            indent = "  "
            for (i = 1; i <= NR; i++) {
                line = lines[i]
                if (line ~ /^loop_detection:[[:space:]]*(#.*)?$/) {
                    in_ld = 1
                    insert_after = i
                    continue
                }
                if (in_ld && line ~ /^[^[:space:]#]/) {
                    in_ld = 0
                }
                if (in_ld && line ~ /^[[:space:]]+[^[:space:]#]/) {
                    insert_after = i
                    match(line, /^[[:space:]]+/)
                    if (RLENGTH > 0) {
                        indent = substr(line, 1, RLENGTH)
                    }
                }
            }
            for (i = 1; i <= NR; i++) {
                print lines[i]
                if (i == insert_after) {
                    emit_override(indent)
                }
            }
        }
    ' "$config" > "$tmp_file" && chmod 644 "$tmp_file" && mv "$tmp_file" "$config"
}

# When the sandbox image is bundled with the bundle (ideer-sandbox:<version>)
# and the seeded runtime config still references a placeholder or an older
# bundled tag, rewrite sandbox.image to the bundled tag so the AIO sandbox can
# start offline with the current bundle's image.
#  - An older bundled tag (ideer-sandbox:<old>) is always switched to the
#    current ideer-sandbox:<version> when the current tag exists locally,
#    even if the old tag is still present after an upgrade; env.intranet's
#    IDEER_SANDBOX_IMAGE is updated in place (idempotent).
#  - An external registry placeholder (harbor.internal.com / cr.volces.com)
#    is switched only when it is NOT present locally, so a user-supplied
#    custom sandbox image that is already loaded is left untouched.
patch_sandbox_image() {
    local config="$RUNTIME_DIR/config.yaml"
    local image="ideer-sandbox:$VERSION"
    [ -f "$config" ] || return 0

    docker image inspect "$image" >/dev/null 2>&1 || return 0

    local provider current
    provider="$(awk '/^sandbox:/{f=1;next} f&&/^[^[:space:]]/{exit} f&&/^[[:space:]]*use:/{sub(/^[[:space:]]*use:[[:space:]]*/,"");print;exit}' "$config" 2>/dev/null || true)"
    [ "$provider" = "deerflow.community.aio_sandbox:AioSandboxProvider" ] || return 0

    current="$(awk '/^sandbox:/{f=1;next} f&&/^[^[:space:]]/{exit} f&&/^[[:space:]]*image:/{sub(/^[[:space:]]*image:[[:space:]]*/,"");gsub(/"/,"");print;exit}' "$config" 2>/dev/null || true)"
    [ -n "$current" ] || return 0
    [ "$current" = "$image" ] && return 0

    if echo "$current" | grep -qE '^ideer-sandbox:'; then
        # Stock upgrades keep the old tag locally; switch anyway so the new
        # bundle's baked-in runtime dependencies are actually used.
        log "patching sandbox image: $current -> $image"
        run_cmd sed -i "s|image: ${current}|image: ${image}|" "$config"
        set_env_value "IDEER_SANDBOX_IMAGE" "$image"
        return 0
    fi

    if echo "$current" | grep -qE 'harbor\.internal\.com|cr\.volces\.com'; then
        if docker image inspect "$current" >/dev/null 2>&1; then
            return 0
        fi
        log "patching sandbox image: $current -> $image"
        run_cmd sed -i "s|image: ${current}|image: ${image}|" "$config"
        append_env_if_missing "IDEER_SANDBOX_IMAGE" "$image"
    fi
}

# Mirror patch_sandbox_image for sandbox.network.proxy_image so isolated
# intranet sandboxes never fall back to ghcr.io/bytedance/deer-flow-sandbox-network-proxy:latest.
sandbox_config_helper() {
    if [ -f "$SCRIPT_DIR/_sandbox_config.sh" ]; then
        printf '%s\n' "$SCRIPT_DIR/_sandbox_config.sh"
    elif [ -f "$SOURCE_DIR/scripts/_sandbox_config.sh" ]; then
        printf '%s\n' "$SOURCE_DIR/scripts/_sandbox_config.sh"
    fi
}

patch_sandbox_network_proxy_image() {
    local config="$RUNTIME_DIR/config.yaml"
    local proxy_image="ideer-sandbox-network-proxy:$VERSION"
    local helper
    [ -f "$config" ] || return 0

    docker image inspect "$proxy_image" >/dev/null 2>&1 || return 0

    helper="$(sandbox_config_helper)"
    [ -n "$helper" ] || die "missing sandbox config helper: _sandbox_config.sh"

    local provider
    provider="$(awk '/^sandbox:/{f=1;next} f&&/^[^[:space:]]/{exit} f&&/^[[:space:]]*use:/{sub(/^[[:space:]]*use:[[:space:]]*/,"");print;exit}' "$config" 2>/dev/null || true)"
    [ "$provider" = "deerflow.community.aio_sandbox:AioSandboxProvider" ] || return 0

    bash "$helper" has-network "$config" || return 0

    local current
    current="$(bash "$helper" network-field "$config" proxy_image 2>/dev/null || true)"

    if [ -z "$current" ]; then
        if [ "$DRY_RUN" -eq 1 ]; then
            log "[dry-run] set sandbox.network.proxy_image: $proxy_image in $config"
            return 0
        fi
        log "setting sandbox.network.proxy_image: $proxy_image"
        bash "$helper" set-network-proxy-image "$config" "$proxy_image"
        set_env_value "IDEER_SANDBOX_NETWORK_PROXY_IMAGE" "$proxy_image"
        return 0
    fi

    [ "$current" = "$proxy_image" ] && return 0

    if echo "$current" | grep -qE '^ideer-sandbox-network-proxy:'; then
        if [ "$DRY_RUN" -eq 1 ]; then
            log "[dry-run] patch sandbox.network.proxy_image: $current -> $proxy_image in $config"
            return 0
        fi
        log "patching sandbox network proxy image: $current -> $proxy_image"
        bash "$helper" set-network-proxy-image "$config" "$proxy_image"
        set_env_value "IDEER_SANDBOX_NETWORK_PROXY_IMAGE" "$proxy_image"
        return 0
    fi

    if echo "$current" | grep -qE '^(ghcr\.io/|docker\.io/)|harbor\.internal\.com|cr\.volces\.com'; then
        if docker image inspect "$current" >/dev/null 2>&1; then
            return 0
        fi
        if [ "$DRY_RUN" -eq 1 ]; then
            log "[dry-run] patch sandbox.network.proxy_image: $current -> $proxy_image in $config"
            return 0
        fi
        log "patching sandbox network proxy image: $current -> $proxy_image"
        bash "$helper" set-network-proxy-image "$config" "$proxy_image"
        set_env_value "IDEER_SANDBOX_NETWORK_PROXY_IMAGE" "$proxy_image"
    fi
}

load_or_create_secret_file() {
    local secret_file="$1"
    local secret
    if [ -f "$secret_file" ]; then
        secret="$(tr -d '\r\n' < "$secret_file")"
        if [ -n "$secret" ]; then
            printf '%s\n' "$secret"
            return 0
        fi
    fi

    if [ "$DRY_RUN" -eq 1 ]; then
        printf '%s\n' "<dry-run-placeholder-secret>"
        return 0
    fi

    secret="$(generate_secret)"
    printf '%s\n' "$secret" > "$secret_file"
    chmod 600 "$secret_file"
    printf '%s\n' "$secret"
}

validate_runtime() {
    require_file "$ENV_FILE"

    local config_path
    config_path="$(env_value IDEER_CONFIG_PATH "$RUNTIME_DIR/config.yaml")"
    local backend_env_path
    backend_env_path="$(env_value IDEER_ENV_FILE "$RUNTIME_DIR/.env")"
    local frontend_env_path
    frontend_env_path="$(env_value IDEER_FRONTEND_ENV_FILE "$RUNTIME_DIR/frontend.env")"
    local extensions_config_path
    extensions_config_path="$(env_value IDEER_EXTENSIONS_CONFIG_PATH "$RUNTIME_DIR/data/extensions-config/extensions_config.json")"

    require_file "$config_path"
    require_file "$backend_env_path"
    require_file "$frontend_env_path"
    require_file "$extensions_config_path"

    awk -v path="$config_path" '
        function fail() {
            print path ": models must be a list" > "/dev/stderr"
            exit 1
        }
        /^models:[[:space:]]*$/ {
            in_models = 1
            found = 1
            next
        }
        /^models:[[:space:]]*\[/ {
            found = 1
            in_models = 0
            next
        }
        /^models:[[:space:]]*null[[:space:]]*$/ {
            found = 1
            fail()
        }
        in_models {
            if ($0 ~ /^[[:space:]]*($|#)/) {
                next
            }
            if ($0 ~ /^[[:space:]]*-/) {
                in_models = 0
                next
            }
            fail()
        }
        END {
            if (in_models) {
                fail()
            }
        }
    ' "$config_path"

    # Soft check: when the AIO sandbox provider is configured, warn if its
    # image is not present in the local Docker daemon (sandboxed tools will
    # fail at runtime). Not fatal: the operator may load the image later or
    # switch sandbox.use to a provider that needs no image.
    local sandbox_provider sandbox_image
    sandbox_provider="$(awk '/^sandbox:/{f=1;next} f&&/^[^[:space:]]/{exit} f&&/^[[:space:]]*use:/{sub(/^[[:space:]]*use:[[:space:]]*/,"");print;exit}' "$config_path" 2>/dev/null || true)"
    if [ "$sandbox_provider" = "deerflow.community.aio_sandbox:AioSandboxProvider" ]; then
        sandbox_image="$(awk '/^sandbox:/{f=1;next} f&&/^[^[:space:]]/{exit} f&&/^[[:space:]]*image:/{sub(/^[[:space:]]*image:[[:space:]]*/,"");gsub(/"/,"");print;exit}' "$config_path" 2>/dev/null || true)"
        if [ -n "$sandbox_image" ] && [ "$sandbox_image" != "null" ] && ! docker image inspect "$sandbox_image" >/dev/null 2>&1; then
            warn "sandbox.image '${sandbox_image}' is not present in the local Docker daemon; sandboxed tools (bash, file writes) will fail until the image is loaded or sandbox.use is changed"
        fi
        local helper net_mode net_proxy_image
        helper="$(sandbox_config_helper)"
        if [ -n "$helper" ] && bash "$helper" has-network "$config_path"; then
            net_mode="$(bash "$helper" network-field "$config_path" mode 2>/dev/null || true)"
            if [ "$net_mode" = "isolated" ] || [ "$net_mode" = "allowlist" ]; then
                net_proxy_image="$(bash "$helper" network-field "$config_path" proxy_image 2>/dev/null || true)"
                if [ -z "$net_proxy_image" ]; then
                    die "sandbox.network.proxy_image is empty while sandbox.network.mode='$net_mode'; load a full bundle containing ideer-sandbox-network-proxy:<version> or set sandbox.network.proxy_image to a locally loaded image tag"
                fi
                # Soft check only: validate_runtime runs via prepare_bundle,
                # before load_images (and for prepare/stop/status, which never
                # load). A fresh host legitimately lacks the image until
                # `docker load` runs, so warn like sandbox.image above and
                # let require_sandbox_network_proxy_image_loaded enforce
                # fail-fast after load_images in up/start/restart.
                if ! docker image inspect "$net_proxy_image" >/dev/null 2>&1; then
                    warn "sandbox.network.proxy_image '${net_proxy_image}' is not present in the local Docker daemon (sandbox.network.mode='$net_mode'); it will be loaded from the bundle by 'up'/'restart' or must be loaded before starting"
                fi
            fi
        fi
    fi
}

# Fail-fast proxy-image check for up/start/restart, run only after
# load_images has had a chance to load the bundle. Re-patches the config to
# the bundled tag first (the pre-load patch in seed_runtime no-ops on a
# fresh host, where ideer-sandbox-network-proxy:$VERSION is not yet local),
# then dies when the effective proxy_image is still empty or not loaded.
require_sandbox_network_proxy_image_loaded() {
    [ "$DRY_RUN" -eq 1 ] && return 0
    patch_sandbox_network_proxy_image

    local config_path
    config_path="$(env_value IDEER_CONFIG_PATH "$RUNTIME_DIR/config.yaml")"
    [ -f "$config_path" ] || return 0

    local sandbox_provider
    sandbox_provider="$(awk '/^sandbox:/{f=1;next} f&&/^[^[:space:]]/{exit} f&&/^[[:space:]]*use:/{sub(/^[[:space:]]*use:[[:space:]]*/,"");print;exit}' "$config_path" 2>/dev/null || true)"
    [ "$sandbox_provider" = "deerflow.community.aio_sandbox:AioSandboxProvider" ] || return 0

    local helper net_mode net_proxy_image
    helper="$(sandbox_config_helper)"
    if [ -n "$helper" ] && bash "$helper" has-network "$config_path"; then
        net_mode="$(bash "$helper" network-field "$config_path" mode 2>/dev/null || true)"
        if [ "$net_mode" = "isolated" ] || [ "$net_mode" = "allowlist" ]; then
            net_proxy_image="$(bash "$helper" network-field "$config_path" proxy_image 2>/dev/null || true)"
            if [ -z "$net_proxy_image" ]; then
                die "sandbox.network.proxy_image is empty while sandbox.network.mode='$net_mode'; load a full bundle containing ideer-sandbox-network-proxy:<version> or set sandbox.network.proxy_image to a locally loaded image tag"
            fi
            if ! docker image inspect "$net_proxy_image" >/dev/null 2>&1; then
                die "sandbox.network.proxy_image '${net_proxy_image}' is not present in the local Docker daemon (sandbox.network.mode='$net_mode'); load a full bundle containing ideer-sandbox-network-proxy:<version> before starting"
            fi
        fi
    fi
}

append_env_if_missing() {
    local key="$1"
    local value="$2"

    if grep -q "^${key}=" "$ENV_FILE"; then
        return 0
    fi

    log "appending missing $key to $ENV_FILE"
    if [ "$DRY_RUN" -eq 1 ]; then
        return 0
    fi
    if [ -s "$ENV_FILE" ] && [ -n "$(tail -c 1 "$ENV_FILE")" ]; then
        printf '\n' >> "$ENV_FILE"
    fi
    printf '%s=%s\n' "$key" "$value" >> "$ENV_FILE"
}

# Upsert one KEY=value line in the intranet env file. Unlike
# append_env_if_missing this also updates an existing value, so an explicitly
# exported override (e.g. IDEER_UID) becomes the persisted deployment identity
# instead of silently reverting on the next run.
set_env_value() {
    local key="$1"
    local value="$2"

    if ! grep -q "^${key}=" "$ENV_FILE" 2>/dev/null; then
        append_env_if_missing "$key" "$value"
        return 0
    fi
    [ "$(env_value "$key" "")" = "$value" ] && return 0
    log "updating $key=$value in $ENV_FILE"
    if [ "$DRY_RUN" -eq 1 ]; then
        return 0
    fi
    sed -i "s|^${key}=.*|${key}=${value}|" "$ENV_FILE"
}

# On upgrade, env.intranet already exists with image tags from the previous
# bundle version.  Refresh them to the current bundle version so restart
# actually switches images; a value that does not look like a bundle image
# (e.g. a custom registry image) is left untouched.
refresh_image_tags() {
    [ -f "$ENV_FILE" ] || return 0
    local entry key value current
    local changed_images="" bundle_type="full" component=""
    if [ -f "$BUNDLE_MANIFEST" ]; then
        bundle_type="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("bundle_type", "full"))' "$BUNDLE_MANIFEST" 2>/dev/null || echo full)"
        changed_images="$(python3 -c 'import json,sys; print("\n".join(json.load(open(sys.argv[1], encoding="utf-8")).get("changed_images", [])))' "$BUNDLE_MANIFEST" 2>/dev/null || true)"
    fi
    for entry in \
        "IDEER_GATEWAY_IMAGE=ideer-gateway:$VERSION" \
        "IDEER_FRONTEND_IMAGE=ideer-frontend:$VERSION"; do
        key="${entry%%=*}"
        value="${entry#*=}"
        current="$(grep -E "^${key}=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
        if [ -z "$current" ]; then
            append_env_if_missing "$key" "$value"
        elif [ "$current" != "$value" ] && [[ "$current" == ideer-gateway:* || "$current" == ideer-frontend:* ]]; then
            component="gateway"
            [ "$key" = "IDEER_FRONTEND_IMAGE" ] && component="frontend"
            if [ "$bundle_type" = "incremental" ] && ! printf '%s\n' "$changed_images" | grep -qx "$component"; then
                continue
            fi
            log "refreshing $key: $current -> $value"
            run_cmd sed -i "s|^${key}=.*|${key}=${value}|" "$ENV_FILE"
        fi
    done

    # Full bundles ship the pinned nginx:1.31.2-alpine image instead of the
    # floating nginx:alpine tag (#7615). Migrate legacy default entries on full
    # upgrades while preserving any custom registry/tag and skipping incremental
    # bundles (which do not ship nginx).
    if [ "$bundle_type" != "incremental" ]; then
        local pinned_nginx="nginx:1.31.2-alpine"
        current="$(grep -E '^NGINX_IMAGE=' "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
        if [ -z "$current" ]; then
            append_env_if_missing "NGINX_IMAGE" "$pinned_nginx"
        elif [ "$current" = "nginx:alpine" ]; then
            log "refreshing NGINX_IMAGE: $current -> $pinned_nginx"
            run_cmd sed -i "s|^NGINX_IMAGE=.*|NGINX_IMAGE=${pinned_nginx}|" "$ENV_FILE"
        fi
    fi
}

# ── Runtime identity + data-dir ownership migration (08-M5, issue #83) ───────
# The gateway/workflow-worker containers run non-root: the intranet compose
# starts them as IDEER_UID:IDEER_GID (image default 10001), so the runtime
# data dir (IDEER_HOME) and the extensions config must be writable by that
# identity. Resolution order:
#   1. an explicit $IDEER_UID / $IDEER_GID from the environment (upserted into
#      env.intranet so the override sticks across commands and operators),
#   2. an IDEER_UID already pinned in env.intranet (every command — status,
#      logs, stop — interpolates the same identity without re-resolving),
#   3. the existing non-root owner of the data dir (adopt it — no migration),
#   4. the image default 10001:10001, which chowns the root-owned leftovers
#      of pre-#83 deployments once.
resolve_runtime_identity() {
    local stored_uid stored_gid owner owner_uid owner_gid
    stored_uid="$(env_value IDEER_UID "")"
    stored_gid="$(env_value IDEER_GID "")"
    if [ -n "${IDEER_UID:-}" ]; then
        IDEER_GID="${IDEER_GID:-$IDEER_UID}"
    elif [ -n "$stored_uid" ]; then
        IDEER_UID="$stored_uid"
        IDEER_GID="${IDEER_GID:-$stored_gid}"
    else
        owner="$(stat -c '%u %g' "$RUNTIME_DIR/data" 2>/dev/null || true)"
        owner_uid="${owner%% *}"
        owner_gid="${owner##* }"
        if [ -n "$owner_uid" ] && [ "$owner_uid" != "0" ]; then
            IDEER_UID="$owner_uid"
            IDEER_GID="${IDEER_GID:-$owner_gid}"
        fi
    fi
    IDEER_UID="${IDEER_UID:-10001}"
    IDEER_GID="${IDEER_GID:-10001}"
    export IDEER_UID IDEER_GID
    set_env_value "IDEER_UID" "$IDEER_UID"
    set_env_value "IDEER_GID" "$IDEER_GID"
    log "runtime identity: IDEER_UID=$IDEER_UID IDEER_GID=$IDEER_GID"
}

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

migrate_data_dir_ownership() {
    # chown one path to the runtime identity; fall back to a one-shot chown
    # inside a locally available image when the operator is not root.
    local target="$1" recursive="$2" helper="" candidate
    local owner
    owner="$(_path_owner "$target")"
    [ "$owner" = "$IDEER_UID $IDEER_GID" ] && return 0
    if [ "$(id -u)" = "0" ]; then
        if [ "$DRY_RUN" -eq 1 ]; then
            log "[dry-run] chown $([ "$recursive" = "recursive" ] && echo -R)" "$IDEER_UID:$IDEER_GID" "$target"
            return 0
        fi
        if [ "$recursive" = "recursive" ]; then
            chown -R "$IDEER_UID:$IDEER_GID" "$target"
        else
            chown "$IDEER_UID:$IDEER_GID" "$target"
        fi
        log "migrated ownership of $target to $IDEER_UID:$IDEER_GID"
        return 0
    fi
    for candidate in "${IDEER_GATEWAY_IMAGE:-ideer-gateway:$VERSION}" nginx:1.31.2-alpine busybox:latest; do
        if docker image inspect "$candidate" >/dev/null 2>&1; then
            helper="$candidate"
            break
        fi
    done
    if [ -z "$helper" ]; then
        die "cannot migrate ownership of $target to $IDEER_UID:$IDEER_GID (not root, no helper image); run: sudo $([ "$recursive" = "recursive" ] && echo -R || true) $IDEER_UID:$IDEER_GID \"$target\""
    fi
    if [ "$DRY_RUN" -eq 1 ]; then
        log "[dry-run] docker run --rm --user 0 -v $target:/mnt/ideer-ownership $helper chown $([ "$recursive" = "recursive" ] && echo -R || true) $IDEER_UID:$IDEER_GID /mnt/ideer-ownership"
        return 0
    fi
    docker run --rm --user 0 -v "$target:/mnt/ideer-ownership" "$helper" \
        chown $([ "$recursive" = "recursive" ] && echo -R || true) "$IDEER_UID:$IDEER_GID" /mnt/ideer-ownership
    log "migrated ownership of $target to $IDEER_UID:$IDEER_GID (via $helper)"
}

# Restore deploy-only secrets to their pre-migration owner after the recursive
# migration: deploy-intranet.sh re-reads them on every run (possibly as a
# different operator), and the non-root container must not gain read access to
# the auth secrets through the migration. Takes the pre-migration
# "<uid> <gid>" of the data dir — reading it after the migration would return
# the runtime identity and make the restore a no-op.
restore_secret_ownership() {
    local pre_migration_owner="${1:-}" secret_file secret_owner
    [ -n "$pre_migration_owner" ] || return 0
    for secret_file in "$RUNTIME_DIR/data/.better-auth-secret" "$RUNTIME_DIR/data/.internal-auth-token" "$RUNTIME_DIR/data/.super-admin-password"; do
        [ -f "$secret_file" ] || continue
        secret_owner="$(_path_owner "$secret_file")"
        if [ -n "$secret_owner" ] && [ "$secret_owner" != "$pre_migration_owner" ] && [ "$DRY_RUN" -eq 0 ]; then
            chown "${pre_migration_owner%% *}:${pre_migration_owner##* }" "$secret_file" 2>/dev/null || true
        fi
    done
}

seed_runtime() {
    run_cmd mkdir -p "$RUNTIME_DIR/data"

    seed_config
    patch_agents_api_enabled
    patch_officecli_mount
    patch_loop_detection_bash_override
    seed_file "$RUNTIME_DIR/.env" "$SOURCE_DIR/.env.example"
    seed_file "$RUNTIME_DIR/frontend.env" "$SOURCE_DIR/frontend/.env.example"
    # Default-agent identity and capability brief for this deployment. The
    # lead agent reads {DEER_FLOW_HOME}/SOUL.md; copy-only seeding keeps a
    # site's own edits across upgrades instead of reverting them.
    seed_file "$RUNTIME_DIR/data/SOUL.md" "$SOURCE_DIR/docker/soul/SOUL.intranet.md"
    # The extensions config lives under the runtime-owned data dir so the
    # Gateway (any IDEER_UID, not only 10001) can write the lock/temp files
    # beside it; the compose home mount exposes it at
    # /app/backend/.deer-flow/extensions-config/extensions_config.json.
    run_cmd mkdir -p "$RUNTIME_DIR/data/extensions-config"
    # Upgrade: preserve a pre-move $RUNTIME_DIR/extensions_config.json.
    if [ ! -f "$RUNTIME_DIR/data/extensions-config/extensions_config.json" ] && [ -f "$RUNTIME_DIR/extensions_config.json" ]; then
        run_cmd cp "$RUNTIME_DIR/extensions_config.json" "$RUNTIME_DIR/data/extensions-config/extensions_config.json"
    fi
    if [ ! -f "$RUNTIME_DIR/data/extensions-config/extensions_config.json" ]; then
        if [ -f "$SOURCE_DIR/extensions_config.example.json" ]; then
            run_cmd cp "$SOURCE_DIR/extensions_config.example.json" "$RUNTIME_DIR/data/extensions-config/extensions_config.json"
            run_cmd chmod 644 "$RUNTIME_DIR/data/extensions-config/extensions_config.json"
        else
            if [ "$DRY_RUN" -eq 1 ]; then
                log "[dry-run] create $RUNTIME_DIR/data/extensions-config/extensions_config.json"
            else
                printf '{"mcpServers":{},"skills":{}}\n' > "$RUNTIME_DIR/data/extensions-config/extensions_config.json"
                chmod 644 "$RUNTIME_DIR/data/extensions-config/extensions_config.json"
            fi
        fi
    fi

    BETTER_AUTH_SECRET_VALUE="$(load_or_create_secret_file "$RUNTIME_DIR/data/.better-auth-secret")"
    IDEER_INTERNAL_AUTH_TOKEN_VALUE="$(load_or_create_secret_file "$RUNTIME_DIR/data/.internal-auth-token")"

    if [ ! -f "$ENV_FILE" ]; then
        if [ "$DRY_RUN" -eq 1 ]; then
            log "[dry-run] create $ENV_FILE"
        else
            cat > "$ENV_FILE" <<EOF
PORT=2026
# Published nginx entry (the deployment's entire external surface). An
# intranet bundle exists to serve other hosts, so it must not inherit the
# compose loopback default. Pin a concrete LAN address instead of 0.0.0.0
# when the host also carries an interface that must stay unreachable.
BIND_HOST=0.0.0.0
IDEER_REPO_ROOT=$SOURCE_DIR
IDEER_HOME=$RUNTIME_DIR/data
IDEER_CONFIG_PATH=$RUNTIME_DIR/config.yaml
IDEER_EXTENSIONS_CONFIG_PATH=$RUNTIME_DIR/data/extensions-config/extensions_config.json
IDEER_ENV_FILE=$RUNTIME_DIR/.env
IDEER_FRONTEND_ENV_FILE=$RUNTIME_DIR/frontend.env
# Host Docker socket for the opt-in DooD overlay (docker-compose.dood.yaml),
# which deploy-intranet.sh appends only when the runtime config selects the
# AIO sandbox provider. The base intranet compose mounts no socket.
DEER_FLOW_DOCKER_SOCKET=/var/run/docker.sock
BETTER_AUTH_SECRET=$BETTER_AUTH_SECRET_VALUE
IDEER_INTERNAL_AUTH_TOKEN=$IDEER_INTERNAL_AUTH_TOKEN_VALUE
IDEER_GATEWAY_IMAGE=ideer-gateway:$VERSION
IDEER_FRONTEND_IMAGE=ideer-frontend:$VERSION
NGINX_IMAGE=nginx:1.31.2-alpine
IDEER_NETWORK_MODE=offline
# AUTH_TRUSTED_PROXIES=nginx (defaults to nginx; override here or in runtime/.env)
EOF
        fi
    fi

    # Existing deployments keep their operator-edited env file: an upgrade must
    # not widen the published entry from loopback to every interface behind the
    # operator's back, so a missing BIND_HOST is reported, never backfilled.
    if [ -f "$ENV_FILE" ] && ! grep -q '^BIND_HOST=' "$ENV_FILE"; then
        warn "$ENV_FILE has no BIND_HOST: nginx publishes on 127.0.0.1 only, so other hosts cannot reach the entry. Append BIND_HOST=<lan-ip> (or BIND_HOST=0.0.0.0) and rerun this command to serve the intranet."
    fi

    # Upgrade: repoint an env file still carrying the pre-move extensions
    # config location at the runtime-owned home. Custom paths are left alone;
    # the compose home mount is what the containers actually read.
    if [ -f "$ENV_FILE" ] && [ "$(env_value IDEER_EXTENSIONS_CONFIG_PATH "")" = "$RUNTIME_DIR/extensions_config.json" ]; then
        set_env_value "IDEER_EXTENSIONS_CONFIG_PATH" "$RUNTIME_DIR/data/extensions-config/extensions_config.json"
    fi

    append_env_if_missing "BETTER_AUTH_SECRET" "$BETTER_AUTH_SECRET_VALUE"
    append_env_if_missing "IDEER_INTERNAL_AUTH_TOKEN" "$IDEER_INTERNAL_AUTH_TOKEN_VALUE"
    append_env_if_missing "IDEER_NETWORK_MODE" "offline"

    # Resolve the non-root runtime identity only after env.intranet exists:
    # the stored IDEER_UID/IDEER_GID are authoritative across commands, and
    # set_env_value would otherwise create the file ahead of the heredoc above
    # and skip seeding the rest of the deployment variables.
    resolve_runtime_identity
    _data_owner_before="$(_path_owner "$RUNTIME_DIR/data")"
    migrate_data_dir_ownership "$RUNTIME_DIR/data" recursive
    restore_secret_ownership "$_data_owner_before"
    unset _data_owner_before

    refresh_image_tags

    patch_sandbox_image
    patch_sandbox_network_proxy_image
}

# Incremental bundles do not ship the sandbox image (it is a stable retag of
# the upstream sandbox, so it never needs re-transferring between versions).
# When the versioned sandbox tag is missing after load, reuse a local
# ideer-sandbox:* tag so sandbox config patching still works.
ensure_sandbox_tag() {
    local image="ideer-sandbox:$VERSION"
    if docker image inspect "$image" >/dev/null 2>&1; then
        return 0
    fi
    local existing
    existing="$(docker images --format '{{.Repository}}:{{.Tag}}' | grep '^ideer-sandbox:' | grep -v '<none>' | head -1 || true)"
    [ -n "$existing" ] || return 0
    log "sandbox image $image not in this bundle; retagging local $existing"
    run_cmd docker tag "$existing" "$image"
    warn "reusing local $existing for $image; use a full bundle to update the sandbox image"
}

ensure_sandbox_proxy_tag() {
    local image="ideer-sandbox-network-proxy:$VERSION"
    if docker image inspect "$image" >/dev/null 2>&1; then
        return 0
    fi
    local existing
    existing="$(docker images --format '{{.Repository}}:{{.Tag}}' | grep '^ideer-sandbox-network-proxy:' | grep -v '<none>' | head -1 || true)"
    [ -n "$existing" ] || return 0
    log "sandbox network proxy image $image not in this bundle; retagging local $existing"
    run_cmd docker tag "$existing" "$image"
    warn "reusing local $existing for $image; use a full bundle to update the sandbox network proxy image"
}

load_images() {
    if [ "$NO_LOAD" -eq 1 ]; then
        log "skipping docker load"
        return 0
    fi

    if [ ! -f "$IMAGES_TAR" ]; then
        log "no changed Docker images in this incremental bundle; reusing local images"
        ensure_sandbox_tag
        ensure_sandbox_proxy_tag
        return 0
    fi
    log "loading docker images..."
    run_cmd docker load -i "$IMAGES_TAR"
    ensure_sandbox_tag
    ensure_sandbox_proxy_tag
}

# Remove ideer-gateway:* / ideer-frontend:* image tags older than the current
# version plus --keep-versions recent versions, so repeated upgrades do not
# grow the Docker daemon without bound.  The current version is always kept;
# nginx:1.31.2-alpine and ideer-sandbox:* are never touched (the sandbox tag shares
# its image with every version, so removing old tags frees no space).
prune_old_images() {
    local current_version=""
    local img
    img="$(env_value IDEER_GATEWAY_IMAGE)"
    case "$img" in
        ideer-gateway:*) current_version="${img#ideer-gateway:}" ;;
    esac
    [ -n "$current_version" ] || {
        warn "cannot resolve the current bundle version from $ENV_FILE; keeping all images"
        return 0
    }

    local -a versions=()
    mapfile -t versions < <(docker images --format '{{.Repository}}:{{.Tag}}' | sed -n 's/^ideer-gateway://p' | sort -V || true)
    [ "${#versions[@]}" -gt 0 ] || {
        log "no ideer-gateway images found; nothing to prune"
        return 0
    }

    local -a keep_versions=()
    local i v
    keep_versions+=("$current_version")
    local added=0
    for ((i = ${#versions[@]} - 1; i >= 0; i--)); do
        v="${versions[$i]}"
        [ "$v" = "$current_version" ] && continue
        [ "$added" -ge "$KEEP_VERSIONS" ] && break
        keep_versions+=("$v")
        added=$((added + 1))
    done

    if [ "${#versions[@]}" -le 1 ]; then
        log "only the current version ($current_version) is present; nothing to prune"
        return 0
    fi

    local removed=0 repo
    for v in "${versions[@]}"; do
        if [[ " ${keep_versions[*]} " == *" $v "* ]]; then
            continue
        fi
        for repo in ideer-gateway ideer-frontend; do
            if docker image inspect "$repo:$v" >/dev/null 2>&1; then
                log "removing old image: $repo:$v"
                if ! run_cmd docker image rm "$repo:$v"; then
                    warn "failed to remove $repo:$v (may still be in use by a container)"
                fi
                removed=1
            fi
        done
    done
    if [ "$removed" -eq 1 ]; then
        log "image pruning complete; kept $(printf '%s, ' "${keep_versions[@]}" | sed 's/, $//')"
    else
        log "no old images to prune"
    fi
}

# Mirror scripts/deploy.sh detect_sandbox_mode: the runtime config decides
# whether the opt-in DooD overlay is appended to compose invocations.
detect_sandbox_mode() {
    local config_path
    config_path="$(env_value IDEER_CONFIG_PATH "$RUNTIME_DIR/config.yaml")"
    local sandbox_use=""
    local provisioner_url=""

    [ -f "$config_path" ] || { echo "local"; return; }

    sandbox_use=$(awk '
        /^[[:space:]]*sandbox:[[:space:]]*$/ { in_sandbox=1; next }
        in_sandbox && /^[^[:space:]#]/ { in_sandbox=0 }
        in_sandbox && /^[[:space:]]*use:[[:space:]]*/ {
            line=$0; sub(/^[[:space:]]*use:[[:space:]]*/, "", line); print line; exit
        }
    ' "$config_path")

    provisioner_url=$(awk '
        /^[[:space:]]*sandbox:[[:space:]]*$/ { in_sandbox=1; next }
        in_sandbox && /^[^[:space:]#]/ { in_sandbox=0 }
        in_sandbox && /^[[:space:]]*provisioner_url:[[:space:]]*/ {
            line=$0; sub(/^[[:space:]]*provisioner_url:[[:space:]]*/, "", line); print line; exit
        }
    ' "$config_path")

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

# Bridge AUTH_TRUSTED_PROXIES from runtime/.env when neither the shell nor
# env.intranet sets it, because docker-compose.intranet.yaml declares
# `AUTH_TRUSTED_PROXIES=${AUTH_TRUSTED_PROXIES:-nginx}` under `environment:`
# (which otherwise outranks `env_file:` and would replace the operator's value).
# Priority: shell > env.intranet > runtime/.env > default (nginx).
load_auth_trusted_proxies_from_runtime_env() {
    [ -z "${AUTH_TRUSTED_PROXIES+x}" ] || return 0
    if [ -f "$ENV_FILE" ] && [ -n "$(grep -E '^AUTH_TRUSTED_PROXIES=' "$ENV_FILE" | tail -1 | cut -d= -f2- || true)" ]; then
        return 0
    fi
    local runtime_env_file line value
    runtime_env_file="$(env_value IDEER_ENV_FILE "$RUNTIME_DIR/.env")"
    [ -f "$runtime_env_file" ] || return 0
    line="$(grep -E '^[[:space:]]*AUTH_TRUSTED_PROXIES=' "$runtime_env_file" | tail -n 1 || true)"
    [ -n "$line" ] || return 0
    value="${line#*=}"
    value="${value%$'\r'}"
    value="${value%\"}"
    value="${value#\"}"
    value="${value%\'}"
    value="${value#\'}"
    [ -n "$value" ] && export "AUTH_TRUSTED_PROXIES=${value}" || true
}

compose_cmd() {
    load_auth_trusted_proxies_from_runtime_env
    local compose_files=(-f "$COMPOSE_FILE")
    if [ "$(detect_sandbox_mode)" = "aio" ]; then
        # Opt-in DooD overlay: the only path that exposes the host Docker
        # socket (root-equivalent host control). config.intranet.yaml defaults
        # to aio, so intranet deployments keep sandbox capability without the
        # base compose carrying an unconditional socket mount.
        compose_files+=(-f "$SOURCE_DIR/docker/docker-compose.dood.yaml")
        # Non-root runtime (issue #83): the overlay's group_add needs the
        # socket's owning group, otherwise the non-root gateway/worker cannot
        # read the mounted socket.
        local docker_socket socket_gid
        docker_socket="$(env_value DEER_FLOW_DOCKER_SOCKET /var/run/docker.sock)"
        if [ -z "${DEER_FLOW_DOCKER_GID:-}" ] && [ -S "$docker_socket" ]; then
            socket_gid="$(stat -c %g "$docker_socket" 2>/dev/null || true)"
            if [ -n "$socket_gid" ]; then
                export DEER_FLOW_DOCKER_GID="$socket_gid"
                log "docker socket group $socket_gid exported as DEER_FLOW_DOCKER_GID for the non-root runtime"
            fi
        fi
        log "sandbox mode: aio — mounting host Docker socket via docker-compose.dood.yaml (DooD = host root-equivalent)"
    fi
    run_cmd docker compose -p ideer "${compose_files[@]}" --env-file "$ENV_FILE" "$@"
}

compose_update_args() {
    if [ ! -f "$BUNDLE_MANIFEST" ]; then
        printf '%s\n' "--remove-orphans" "--force-recreate"
        return 0
    fi
    local services=()
    local changed
    changed="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); print("\n".join(d.get("changed_files", []) + d.get("deleted_files", [])))' "$BUNDLE_MANIFEST" 2>/dev/null || true)"
    if printf '%s\n' "$changed" | grep -Eq '(^|/)(docker/|docker-compose|\.dockerignore$)' || [ "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("bundle_type") != "incremental")' "$BUNDLE_MANIFEST")" = "True" ]; then
        printf '%s\n' "--remove-orphans" "--force-recreate"
        return 0
    fi
    if printf '%s\n' "$changed" | grep -q '^frontend/' || python3 -c 'import json,sys; sys.exit(0 if "frontend" in json.load(open(sys.argv[1], encoding="utf-8")).get("changed_images", []) else 1)' "$BUNDLE_MANIFEST"; then services+=(frontend); fi
    if printf '%s\n' "$changed" | grep -vE '^(frontend/|$)' | grep -q . || python3 -c 'import json,sys; sys.exit(0 if "gateway" in json.load(open(sys.argv[1], encoding="utf-8")).get("changed_images", []) else 1)' "$BUNDLE_MANIFEST"; then services+=(gateway workflow-worker); fi
    if [ "${#services[@]}" -eq 0 ]; then
        printf '%s\n' "--remove-orphans" "--no-recreate"
        return 0
    fi
    printf '%s\n' "--remove-orphans" "--force-recreate" "${services[@]}"
}

# POST a JSON body and print the HTTP status code.  Uses curl when available
# and falls back to python3 so machines without curl can still bootstrap.
json_escape() {
    # Escape a string for inclusion in a JSON document (08-M11): the super
    # admin initialize payload was previously interpolated raw, so a password
    # containing a double quote or backslash produced an invalid request body
    # and an opaque gateway error.
    local value="$1"
    value="${value//\\/\\\\}"
    value="${value//\"/\\\"}"
    printf '%s' "$value"
}

http_post_json() {
    local url="$1"
    local json="$2"
    if command -v curl >/dev/null 2>&1; then
        # The body flows through stdin (--data @-): passing it as a curl
        # argument exposed the super admin password in the process list (ps)
        # for the duration of the request (08-M11).
        printf '%s' "$json" | curl -sS -o /dev/null -w '%{http_code}' -X POST "$url" \
            -H 'Content-Type: application/json' --data @-
        return 0
    fi
    if command -v python3 >/dev/null 2>&1; then
        python3 -c '
import json, sys, urllib.request
url, payload = sys.argv[1], sys.stdin.buffer.read()
req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
try:
    with urllib.request.urlopen(req, timeout=15) as resp:
        print(resp.status)
except urllib.error.HTTPError as exc:
    print(exc.code)
' "$url" <<<"$json"
        return 0
    fi
    die "curl or python3 is required to initialize the super admin"
}

# Create the first super admin account once the gateway is healthy.  The
# /initialize endpoint refuses with 409 when an admin already exists, so this
# is idempotent across re-runs.  The email defaults to super_admin@test.com;
# without IDEER_ADMIN_PASSWORD a random password is generated, shown once on
# creation, and persisted (chmod 600) to $RUNTIME_DIR/data/.super-admin-password
# so re-runs reuse the same credential.  IDEER_ADMIN_EMAIL / IDEER_ADMIN_PASSWORD
# override both.
initialize_super_admin() {
    local email="${IDEER_ADMIN_EMAIL:-super_admin@test.com}"
    local password="${IDEER_ADMIN_PASSWORD:-}"
    local password_file="$RUNTIME_DIR/data/.super-admin-password"
    local generated=0

    if [ -z "$password" ]; then
        # env.intranet is operator-editable deployment configuration: an
        # IDEER_ADMIN_PASSWORD line there counts as an explicit password with
        # the same contract as the shell variable — used as-is, never
        # persisted elsewhere, never displayed — so an operator who prepared
        # the file on a fresh machine does not depend on the one-time
        # console display to know the credential.
        password="$(env_value IDEER_ADMIN_PASSWORD)"
    fi

    if [ -z "$password" ]; then
        if [ -f "$password_file" ]; then
            password="$(tr -d '\r\n' < "$password_file")"
        fi
        if [ -z "$password" ]; then
            password="$(generate_secret)"
            generated=1
        fi
    fi

    local port probe_host
    port="$(env_value PORT 2026)"
    probe_host="$(resolve_probe_host)"

    log "initializing super admin account ($email)..."
    local status
    status="$(http_post_json \
        "http://${probe_host}:${port}/api/v1/auth/initialize" \
        "{\"email\":\"$(json_escape "$email")\",\"password\":\"$(json_escape "$password")\"}")" || die "failed to reach the gateway for admin initialization"
    case "$status" in
        201)
            log "super admin account created"
            if [ "$generated" -eq 1 ]; then
                if printf '%s\n' "$password" > "$password_file"; then
                    chmod 600 "$password_file"
                    log "generated super admin password (one-time display, also saved to $password_file): $password"
                else
                    log "generated super admin password (one-time display, could not write $password_file): $password"
                fi
            fi
            ;;
        409) log "super admin already exists; skipping" ;;
        *)
            die "admin initialization failed (HTTP $status)"
            ;;
    esac
}

# Stream a host file into the running gateway container via stdin so the
# staged file is owned by the container's non-root runtime UID with mode 0644,
# avoiding permission failures when the host operates under a restrictive
# umask (such as 077) where `docker cp` would preserve root-only 0600 modes.
# Callers must stage into a per-run directory from make_gateway_seed_dir:
# fixed /tmp paths collide with root-owned leftovers from old `docker cp`
# runs, which a non-root UID cannot overwrite or unlink in sticky /tmp.
stage_file_in_gateway() {
    local src="$1"
    local dest="$2"
    if [ "$DRY_RUN" -eq 1 ]; then
        log "[dry-run] docker compose -p ideer -f $COMPOSE_FILE --env-file $ENV_FILE exec -T gateway sh -c \"umask 022 && cat > '$dest'\" < $src"
        return 0
    fi
    docker compose -p ideer -f "$COMPOSE_FILE" --env-file "$ENV_FILE" exec -T gateway \
        sh -c "umask 022 && cat > '$dest'" < "$src"
}

# Create a fresh, runtime-UID-owned staging directory inside the gateway
# container and print its path. Using a per-run unique directory (instead of
# fixed /tmp/seed_bundled_resources.py and /tmp/bundled-resources.json) means
# root-owned leftovers from pre-PR `docker cp` deployments in sticky /tmp can
# never block an incremental or --no-recreate upgrade.
make_gateway_seed_dir() {
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '%s\n' "/tmp/ideer-seed.dry-run"
        return 0
    fi
    local seed_dir
    seed_dir="$(docker compose -p ideer -f "$COMPOSE_FILE" --env-file "$ENV_FILE" exec -T gateway \
        sh -c 'umask 022 && mktemp -d /tmp/ideer-seed.XXXXXX' \
        | tr -d '\r' | awk 'NF{last=$0} END{if (last!="") print last}')" || return 1
    case "$seed_dir" in
        /tmp/ideer-seed.*) printf '%s\n' "$seed_dir" ;;
        *) return 1 ;;
    esac
}

# Remove a staging directory created by make_gateway_seed_dir. Only paths
# matching the mktemp template are removed; anything else is ignored so a
# malformed exec result can never turn into an arbitrary `rm -rf`.
cleanup_gateway_seed_dir() {
    local seed_dir="$1"
    case "$seed_dir" in
        /tmp/ideer-seed.*) ;;
        *) return 0 ;;
    esac
    [ "$DRY_RUN" -eq 1 ] && return 0
    docker compose -p ideer -f "$COMPOSE_FILE" --env-file "$ENV_FILE" exec -T gateway \
        sh -c "rm -rf '$seed_dir'" >/dev/null 2>&1 || true
}

# Run --print-super-admin-id against the seeder already staged at
# "$1/seed_bundled_resources.py". Prints the id when one exists and returns
# the exec pipeline's status. Caller owns staging and cleanup of "$1".
lookup_super_admin_id_in_dir() {
    local seed_dir="$1"
    local admin_id
    local lookup_rc=0
    if [ "$DRY_RUN" -eq 1 ]; then
        log "[dry-run] docker compose -p ideer -f $COMPOSE_FILE --env-file $ENV_FILE exec -T gateway sh -c 'cd /app/backend && PYTHONPATH=. uv run --no-sync python $seed_dir/seed_bundled_resources.py --print-super-admin-id'"
        return 0
    fi
    admin_id="$(docker compose -p ideer -f "$COMPOSE_FILE" --env-file "$ENV_FILE" exec -T gateway \
        sh -c 'cd /app/backend && PYTHONPATH=. uv run --no-sync python '"$seed_dir"'/seed_bundled_resources.py --print-super-admin-id' \
        | tr -d '\r' | awk 'NF{last=$0} END{if (last!="") print last}')" || lookup_rc=$?
    if [ -n "$admin_id" ]; then
        printf '%s\n' "$admin_id"
    fi
    return "$lookup_rc"
}

# Resolve the active super admin user id through the running gateway container
# using SQLAlchemy ORM so lookup works identically on SQLite and PostgreSQL
# and never opens SQLite files from the host (avoiding WAL/SHM ownership drift).
# Prints nothing when no active super admin exists yet.
find_super_admin_id() {
    [ -f "$SOURCE_DIR/scripts/seed_bundled_resources.py" ] || return 0
    docker container inspect ideer-gateway >/dev/null 2>&1 || return 0
    local seed_dir
    seed_dir="$(make_gateway_seed_dir)" || return 1
    if ! stage_file_in_gateway "$SOURCE_DIR/scripts/seed_bundled_resources.py" "$seed_dir/seed_bundled_resources.py"; then
        cleanup_gateway_seed_dir "$seed_dir"
        return 1
    fi
    local admin_id
    local lookup_rc=0
    admin_id="$(lookup_super_admin_id_in_dir "$seed_dir")" || lookup_rc=$?
    cleanup_gateway_seed_dir "$seed_dir"
    if [ -n "$admin_id" ]; then
        printf '%s\n' "$admin_id"
    fi
    return "$lookup_rc"
}

# Seed the complete bundled manifest as public canonical resources. Runs after
# the gateway is healthy and the admin exists because the resource owner is a
# foreign key in the runtime database.
install_admin_bundled_resources() {
    local resource_install_failed=0
    command -v python3 >/dev/null 2>&1 || {
        warn "python3 not found; skipping bundled resource install"
        return 1
    }

    require_file "$ENV_FILE"

    # The env file is the source of truth for the data dir: only trust the
    # IDEER_HOME it explicitly declares.  A pre-existing env file (e.g. from a
    # first boot before IDEER_HOME was added) must not inherit an unrelated
    # IDEER_HOME from the surrounding shell, which would relocate the agents.
    local runtime_home="$RUNTIME_DIR/data"
    if grep -qE '^IDEER_HOME=' "$ENV_FILE"; then
        runtime_home="$(env_value IDEER_HOME "$runtime_home")"
    fi
    local config_path
    config_path="$(env_value IDEER_CONFIG_PATH "$RUNTIME_DIR/config.yaml")"
    require_file "$config_path"

    if [ ! -f "$SOURCE_DIR/scripts/seed_bundled_resources.py" ] \
        || [ ! -f "$SOURCE_DIR/bundled-resources.json" ]; then
        warn "canonical bundled resource seeder or manifest is missing"
        return 1
    fi
    if ! docker container inspect ideer-gateway >/dev/null 2>&1; then
        warn "gateway container not running; cannot seed canonical bundled resources"
        return 1
    fi

    # Stage into one per-run unique directory, reused for the admin lookup
    # and the seeding run, so the seeder is staged exactly once and any
    # root-owned fixed-/tmp leftovers cannot block the upgrade.
    local seed_dir
    seed_dir="$(make_gateway_seed_dir)" || {
        warn "failed to create staging directory in gateway container"
        return 1
    }
    if ! stage_file_in_gateway "$SOURCE_DIR/scripts/seed_bundled_resources.py" "$seed_dir/seed_bundled_resources.py"; then
        cleanup_gateway_seed_dir "$seed_dir"
        warn "failed to stage bundled resource seeder in gateway container"
        return 1
    fi

    local admin_id
    admin_id="$(lookup_super_admin_id_in_dir "$seed_dir")" || {
        cleanup_gateway_seed_dir "$seed_dir"
        warn "failed to query active super admin from runtime DB"
        return 1
    }
    if [ -z "$admin_id" ]; then
        cleanup_gateway_seed_dir "$seed_dir"
        warn "no active super admin found in runtime DB; bundled resources cannot be initialized"
        return 1
    fi
    log "installing bundled resources for super admin $admin_id (public)..."

    if ! stage_file_in_gateway "$SOURCE_DIR/bundled-resources.json" "$seed_dir/bundled-resources.json" \
        || ! run_cmd docker compose -p ideer -f "$COMPOSE_FILE" --env-file "$ENV_FILE" exec -T gateway \
            sh -c 'cd /app/backend && PYTHONPATH=. uv run --no-sync python '"$seed_dir"'/seed_bundled_resources.py --manifest '"$seed_dir"'/bundled-resources.json --source-root /app --owner '"$admin_id"' --conflict-policy '"$BUNDLED_CONFLICT"; then
        warn "canonical bundled resource seeding failed"
        resource_install_failed=1
    fi
    cleanup_gateway_seed_dir "$seed_dir"

    return "$resource_install_failed"
}

resolve_probe_host() {
    local bind_host
    bind_host="$(env_value BIND_HOST "127.0.0.1")"
    case "$bind_host" in
        ""|"0.0.0.0"|"127.0.0.1"|"localhost")
            printf '%s' "127.0.0.1"
            ;;
        "::"|"[::]"|"::1"|"[::1]")
            printf '%s' "[::1]"
            ;;
        \[*\])
            printf '%s' "$bind_host"
            ;;
        *:*)
            printf '[%s]' "$bind_host"
            ;;
        *)
            printf '%s' "$bind_host"
            ;;
    esac
}

loopback_host_header() {
    local host="$1"
    local port="$2"
    case "$host" in
        "127.0.0.1"|"[::1]")
            printf 'localhost:%s' "$port"
            ;;
    esac
}

http_ok() {
    local url="$1"
    local host_header="${2:-}"
    if command -v curl >/dev/null 2>&1; then
        local code
        if [ -n "$host_header" ]; then
            code="$(curl -fsS -o /dev/null -w '%{http_code}' -H "Host: ${host_header}" "$url" 2>/dev/null)" || return 1
        else
            code="$(curl -fsS -o /dev/null -w '%{http_code}' "$url" 2>/dev/null)" || return 1
        fi
        case "$code" in
            2[0-9][0-9]) return 0 ;;
            *) return 1 ;;
        esac
    fi

    if command -v python3 >/dev/null 2>&1; then
        python3 -c '
import sys, urllib.request
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
url, host_header = sys.argv[1], sys.argv[2]
headers = {"Host": host_header} if host_header else {}
req = urllib.request.Request(url, headers=headers)
opener = urllib.request.build_opener(_NoRedirect())
try:
    with opener.open(req, timeout=5) as resp:
        sys.exit(0 if 200 <= resp.status < 300 else 1)
except Exception:
    sys.exit(1)
' "$url" "$host_header" >/dev/null 2>&1
        return $?
    fi

    if command -v python >/dev/null 2>&1; then
        python -c '
import sys, urllib.request
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
url, host_header = sys.argv[1], sys.argv[2]
headers = {"Host": host_header} if host_header else {}
req = urllib.request.Request(url, headers=headers)
opener = urllib.request.build_opener(_NoRedirect())
try:
    with opener.open(req, timeout=5) as resp:
        sys.exit(0 if 200 <= resp.status < 300 else 1)
except Exception:
    sys.exit(1)
' "$url" "$host_header" >/dev/null 2>&1
        return $?
    fi

    if command -v wget >/dev/null 2>&1; then
        if [ -n "$host_header" ]; then
            wget --max-redirect=0 -q -O /dev/null --header="Host: ${host_header}" "$url" >/dev/null 2>&1
        else
            wget --max-redirect=0 -q -O /dev/null "$url" >/dev/null 2>&1
        fi
        return $?
    fi

    die "curl, wget, python3, or python is required for HTTP health checks"
}

wait_for_http() {
    local url="$1"
    local label="$2"
    local host_header="${3:-}"
    local attempt

    for attempt in $(seq 1 30); do
        if http_ok "$url" "$host_header"; then
            log "$label is healthy: $url"
            return 0
        fi
        sleep 2
    done

    die "$label health check failed: $url. Run './deploy-intranet.sh logs gateway', './deploy-intranet.sh logs workflow-worker', and './deploy-intranet.sh logs frontend' for details."
}

verify_services() {
    local port probe_host host_header
    port="$(env_value PORT 2026)"
    probe_host="$(resolve_probe_host)"
    host_header="$(loopback_host_header "$probe_host" "$port")"
    wait_for_http "http://${probe_host}:${port}/health" "gateway" "$host_header"
    wait_for_http "http://${probe_host}:${port}/health/ready" "gateway readiness" "$host_header"
    wait_for_http "http://${probe_host}:${port}/api/v1/auth/setup-status" "auth setup-status" "$host_header"
    wait_for_http "http://${probe_host}:${port}/" "frontend" "$host_header"
}

print_rollback_instructions() {
    cat >&2 <<'EOF'

=== Rollback Instructions ===
If the deployment failed, you can recover using these steps:

1. Stop the services:
   ./deploy-intranet.sh stop

2. Check service logs for errors:
   ./deploy-intranet.sh logs gateway
   ./deploy-intranet.sh logs workflow-worker
   ./deploy-intranet.sh logs frontend
   ./deploy-intranet.sh logs nginx

3. If images are corrupted, re-load them:
   ./deploy-intranet.sh load

4. If config is corrupted, remove the runtime directory and re-prepare:
   rm -rf runtime/
   ./deploy-intranet.sh prepare

5. Full reset (stop, clean, re-deploy):
   ./deploy-intranet.sh stop
   rm -rf runtime/ source/ env.intranet
   ./deploy-intranet.sh up

6. If Docker containers are stuck:
   docker compose -p ideer down --remove-orphans
   docker system prune -f
EOF
}

# Install offline Python wheels for skill runtime dependencies (data-analysis,
# ppt-generation, data-report) into the host python used by
# LocalSandboxProvider / host-executed skill scripts. The default AIO sandbox
# path runs skill scripts inside ideer-sandbox:<version>, whose pinned Python
# dependencies are baked into the custom image at build time and do not use
# these host packages. Exact pins match SKILL_WHEEL_PINS in
# package-intranet-offline.sh so a host that already has pandas 3.x is
# downgraded (pandas 3.x regresses data-report analysis). Missing wheels/ or
# pip is non-fatal: the affected skills fail with a clear message instead of
# attempting network installs.
install_skill_wheels() {
    local wheels_dir="$BUNDLE_ROOT/wheels"
    [ -d "$wheels_dir" ] || {
        log "no wheels/ in bundle; skipping skill runtime dependency install"
        return 0
    }
    if ! command -v python3 >/dev/null 2>&1; then
        warn "python3 not found; cannot install skill runtime wheels"
        return 0
    fi
    log "installing skill runtime dependencies from offline wheels..."
    if ! run_cmd python3 -m pip install --no-index --find-links "$wheels_dir" \
        duckdb==1.5.2 openpyxl==3.1.5 python-pptx==1.0.2 pillow==12.3.0 \
        pandas==2.3.3 numpy==2.2.6 python-dateutil==2.9.0.post0 six==1.17.0 \
        pytz==2026.6 tzdata==2026.2 \
        python-docx==1.2.0 defusedxml==0.7.1 lxml==6.2.1 pypdf==7.4.2 \
        pdfplumber==0.11.10 pdf2image==1.17.1 pyyaml==6.0.5; then
        warn "skill runtime wheel install failed; data-analysis/ppt-generation/data-report may be unavailable on the host local path"
        warn "verify bundled wheels match this machine's architecture and python3 version (>=3.10 for numpy==2.2.6)"
    fi
}

prepare_bundle() {
    extract_source
    seed_runtime
    install_skill_wheels
    validate_runtime
}

# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

# Run pre-check for commands that modify state
case "$COMMAND" in
    up|start|restart|prepare)
        run_pre_check
        ;;
esac

if [ "$DRY_RUN" -eq 1 ]; then
    log "=== DRY RUN MODE ==="
    log "No changes will be made. Commands that would run are shown below."
    echo ""
fi

case "$COMMAND" in
    prepare)
        prepare_bundle
        log "prepared source: $SOURCE_DIR"
        log "prepared runtime: $RUNTIME_DIR"
        log "env file: $ENV_FILE"
        ;;
    load)
        load_images
        ;;
    prune-old)
        prepare_bundle
        prune_old_images
        ;;
    up|start)
        load_images
        if ! prepare_bundle; then
            print_rollback_instructions
            die "prepare step failed"
        fi
        require_sandbox_network_proxy_image_loaded
        log "starting services..."
        if ! compose_cmd up -d $(compose_update_args); then
            print_rollback_instructions
            die "failed to start services"
        fi
        if [ "$DRY_RUN" -eq 0 ]; then
            verify_services
            initialize_super_admin
            if ! install_admin_bundled_resources; then
                die "public resource initialization failed"
            fi
        fi
        if [ "$PRUNE_OLD" -eq 1 ]; then
            prune_old_images
        fi
        log "deployment complete"
        ;;
    restart)
        load_images
        if ! prepare_bundle; then
            print_rollback_instructions
            die "prepare step failed"
        fi
        require_sandbox_network_proxy_image_loaded
        log "restarting services..."
        if ! compose_cmd up -d $(compose_update_args); then
            print_rollback_instructions
            die "failed to restart services"
        fi
        if [ "$DRY_RUN" -eq 0 ]; then
            verify_services
            initialize_super_admin
            if ! install_admin_bundled_resources; then
                die "public resource initialization failed"
            fi
        fi
        if [ "$PRUNE_OLD" -eq 1 ]; then
            prune_old_images
        fi
        log "restart complete"
        ;;
    stop|down)
        prepare_bundle
        if [ -f "$COMPOSE_FILE" ]; then
            compose_cmd down
        else
            die "compose file not found: $COMPOSE_FILE"
        fi
        ;;
    status)
        prepare_bundle
        if [ -f "$COMPOSE_FILE" ]; then
            compose_cmd ps
        else
            die "compose file not found: $COMPOSE_FILE"
        fi
        ;;
    logs)
        prepare_bundle
        if [ -f "$COMPOSE_FILE" ]; then
            if [ -n "${LOG_SERVICE:-}" ]; then
                compose_cmd logs -f "$LOG_SERVICE"
            else
                compose_cmd logs -f
            fi
        else
            die "compose file not found: $COMPOSE_FILE"
        fi
        ;;
esac
