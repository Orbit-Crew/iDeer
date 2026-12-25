#!/usr/bin/env bash
#
# cleanup-containers.sh - Clean up iDeer sandbox containers
#
# This script cleans up both Docker and Apple Container runtime containers
# to ensure compatibility across different container runtimes.
#

set -e

usage() {
    echo "Usage: $0 [prefix] [--label key=value ...]"
    echo ""
    echo "Options:"
    echo "  --label key=value   Restrict cleanup to containers carrying this label (repeatable)."
    echo "  -h, --help          Show this help message."
}

validate_prefix() {
    local prefix="$1"
    if [ -z "$prefix" ]; then
        echo "Error: prefix must not be empty" >&2
        exit 1
    fi
}

validate_label() {
    local label="$1"
    local key="${label%%=*}"
    local val="${label#*=}"
    if [ -z "$label" ] || [[ "$label" != *=* ]] || [ -z "$key" ] || [ -z "$val" ]; then
        echo "Error: invalid --label value '${label}'; expected non-empty key=value" >&2
        exit 1
    fi
}

PREFIX="ideer-sandbox"
PREFIX_SET=false
LABELS=()

while [ "$#" -gt 0 ]; do
    case "$1" in
        --label)
            if [ "$#" -lt 2 ]; then
                echo "Error: --label requires a key=value argument" >&2
                exit 1
            fi
            validate_label "$2"
            LABELS+=("$2")
            shift 2
            ;;
        --label=*)
            label_val="${1#--label=}"
            validate_label "$label_val"
            LABELS+=("$label_val")
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        --)
            shift
            while [ "$#" -gt 0 ]; do
                if [ "$PREFIX_SET" = true ]; then
                    echo "Error: unexpected extra positional argument: $1" >&2
                    usage >&2
                    exit 1
                fi
                validate_prefix "$1"
                PREFIX="$1"
                PREFIX_SET=true
                shift
            done
            ;;
        -*)
            echo "Error: unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
        *)
            if [ "$PREFIX_SET" = true ]; then
                echo "Error: unexpected extra positional argument: $1" >&2
                usage >&2
                exit 1
            fi
            validate_prefix "$1"
            PREFIX="$1"
            PREFIX_SET=true
            shift
            ;;
    esac
done

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

if [ "${#LABELS[@]}" -gt 0 ]; then
    echo "Cleaning up sandbox containers with prefix: ${PREFIX} (labels: ${LABELS[*]})"
else
    echo "Cleaning up sandbox containers with prefix: ${PREFIX}"
fi

# Function to clean up Docker containers
cleanup_docker() {
    if command -v docker &> /dev/null; then
        echo -n "Checking Docker containers... "
        # Docker's name filter matches substrings, so anchor it with ^ and
        # check the returned names client-side as well: a container like
        # not-deer-flow-sandbox or <other>-<prefix>-x is never stopped, even
        # when the CLI ignores the filter (08-L4).
        local -a filter_args=(--filter "name=^${PREFIX}-")
        local label
        for label in "${LABELS[@]}"; do
            filter_args+=(--filter "label=${label}")
        done
        DOCKER_LIST=$(docker ps "${filter_args[@]}" --format '{{.ID}} {{.Names}} {{.Status}}' 2>/dev/null || true)
        docker_ids=()
        docker_rows=()
        while read -r cid name status; do
            case "$name" in
                "$PREFIX"-*) docker_ids+=("$cid"); docker_rows+=("$cid $name $status") ;;
            esac
        done <<< "$DOCKER_LIST"

        if [ "${#docker_ids[@]}" -gt 0 ]; then
            echo ""
            echo "Found Docker containers to clean up:"
            printf '  %s\n' "${docker_rows[@]}"
            echo "Stopping Docker containers..."
            docker stop "${docker_ids[@]}" >/dev/null 2>&1 || true
            echo -e "${GREEN}✓ Docker containers stopped${NC}"
        else
            echo -e "${GREEN}none found${NC}"
        fi
    else
        echo "Docker not found, skipping..."
    fi
}

# Function to clean up Apple Container containers
cleanup_apple_container() {
    if command -v container &> /dev/null; then
        echo -n "Checking Apple Container containers... "

        # List all containers and filter by name
        CONTAINER_LIST=$(container list --format json 2>/dev/null || echo "[]")

        if [ "$CONTAINER_LIST" != "[]" ] && [ -n "$CONTAINER_LIST" ]; then
            # Extract container IDs that match our prefix (and any --label filters).
            # PREFIX and LABELS flow in as argv, never interpolated into the
            # Python source: any quote in them would be a syntax error the
            # except silently swallowed (08-L4). The anchored "<prefix>-"
            # check mirrors the Docker side; the Apple container CLI offers no
            # name filter. Bad entries are skipped so they never hide later
            # valid containers.
            CONTAINER_IDS=$(echo "$CONTAINER_LIST" | python3 -c '
import json
import sys
try:
    prefix = sys.argv[1] + "-"
    required_labels = [item.split("=", 1) for item in sys.argv[2:]]
    containers = json.load(sys.stdin)
    if isinstance(containers, list):
        for c in containers:
            if isinstance(c, dict):
                cfg = c.get("configuration") or {}
                if not isinstance(cfg, dict):
                    continue
                # Apple Container uses the "id" field which contains the container name
                cid = cfg.get("id", "")
                if not (isinstance(cid, str) and cid.startswith(prefix)):
                    continue
                if required_labels:
                    labels = cfg.get("labels")
                    if not isinstance(labels, dict):
                        continue
                    if not all(k in labels and str(labels.get(k, "")) == v for k, v in required_labels):
                        continue
                print(cid)
except Exception:
    pass
' "$PREFIX" "${LABELS[@]}" 2>/dev/null || echo "")

            if [ -n "$CONTAINER_IDS" ]; then
                echo ""
                echo "Found Apple Container containers to clean up:"
                echo "$CONTAINER_IDS" | while read -r cid; do
                    echo "  - $cid"
                done

                echo "Stopping Apple Container containers..."
                echo "$CONTAINER_IDS" | while read -r cid; do
                    container stop "$cid" 2>/dev/null || true
                done
                echo -e "${GREEN}✓ Apple Container containers stopped${NC}"
            else
                echo -e "${GREEN}none found${NC}"
            fi
        else
            echo -e "${GREEN}none found${NC}"
        fi
    else
        echo "Apple Container not found, skipping..."
    fi
}

# Clean up both runtimes
cleanup_docker
cleanup_apple_container

echo -e "${GREEN}✓ Container cleanup complete${NC}"
