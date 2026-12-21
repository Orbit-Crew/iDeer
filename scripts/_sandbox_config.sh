#!/usr/bin/env bash
#
# _sandbox_config.sh - Shared sandbox config resolver and parser for shell launchers.
#
# Subcommands:
#   resolve-config <repo_root>   Print first existing config path matching Gateway
#                                precedence: $DEER_FLOW_CONFIG_PATH -> config.yaml
#                                -> backend/config.yaml.
#   mode <config_file>           Print sandbox mode: local | aio | provisioner.
#   prefix <config_file>         Print sandbox.container_prefix (default: deer-flow-sandbox).
#
# Handles UTF-8 BOM on line 1, CRLF endings, quoted scalars, inline comments
# (including bare `# comment` with empty value), and YAML null/~ values.

set -euo pipefail

resolve_config() {
    local repo_root="$1"

    if [ -n "${DEER_FLOW_CONFIG_PATH:-}" ] && [ -f "$DEER_FLOW_CONFIG_PATH" ]; then
        printf '%s\n' "$DEER_FLOW_CONFIG_PATH"
    elif [ -f "$repo_root/config.yaml" ]; then
        printf '%s\n' "$repo_root/config.yaml"
    elif [ -f "$repo_root/backend/config.yaml" ]; then
        printf '%s\n' "$repo_root/backend/config.yaml"
    fi
}

read_sandbox_field() {
    local config_file="$1"
    local field_name="$2"
    local bom

    if [ -z "$config_file" ] || [ ! -f "$config_file" ]; then
        return 0
    fi

    bom=$'\xef\xbb\xbf'
    awk -v bom="$bom" -v key="$field_name" '
        NR == 1 && index($0, bom) == 1 {
            $0 = substr($0, length(bom) + 1)
        }
        {
            sub(/\r$/, "", $0)
        }
        /^[[:space:]]*sandbox:[[:space:]]*(#.*)?$/ {
            in_sandbox = 1
            next
        }
        in_sandbox && /^[^[:space:]#]/ {
            in_sandbox = 0
        }
        in_sandbox {
            pat = "^[[:space:]]+" key ":[[:space:]]*"
            if ($0 ~ pat) {
                val = $0
                sub(pat, "", val)
                sub(/^[[:space:]]+/, "", val)
                if (val ~ /^"/) {
                    sub(/^"/, "", val)
                    if (match(val, /"/)) {
                        val = substr(val, 1, RSTART - 1)
                    }
                } else if (val ~ /^'\''/) {
                    sub(/^'\''/, "", val)
                    if (match(val, /'\''/)) {
                        val = substr(val, 1, RSTART - 1)
                    }
                } else {
                    sub(/(^|[[:space:]]+)#.*$/, "", val)
                    sub(/[[:space:]]+$/, "", val)
                }
                if (val == "null" || val == "~") {
                    val = ""
                }
                print val
                exit
            }
        }
    ' "$config_file"
}

detect_mode() {
    local config_file="${1:-}"
    local sandbox_use
    local provisioner_url

    if [ -z "$config_file" ] || [ ! -f "$config_file" ]; then
        echo "local"
        return 0
    fi

    sandbox_use="$(read_sandbox_field "$config_file" "use")"
    provisioner_url="$(read_sandbox_field "$config_file" "provisioner_url")"

    if [[ "$sandbox_use" == *"deerflow.sandbox.local:LocalSandboxProvider"* ]]; then
        echo "local"
    elif [[ "$sandbox_use" == *"deerflow.community.aio_sandbox:AioSandboxProvider"* ]]; then
        if [ -n "$provisioner_url" ]; then
            echo "provisioner"
        else
            echo "aio"
        fi
    else
        echo "local"
    fi
}

detect_prefix() {
    local config_file="${1:-}"
    local prefix=""

    if [ -n "$config_file" ] && [ -f "$config_file" ]; then
        prefix="$(read_sandbox_field "$config_file" "container_prefix")"
    fi

    if [ -n "$prefix" ]; then
        printf '%s\n' "$prefix"
    else
        echo "deer-flow-sandbox"
    fi
}

case "${1:-}" in
    resolve-config)
        resolve_config "${2:-}"
        ;;
    mode)
        detect_mode "${2:-}"
        ;;
    prefix)
        detect_prefix "${2:-}"
        ;;
    *)
        echo "Usage: $0 <resolve-config|mode|prefix> [path]" >&2
        exit 1
        ;;
esac
