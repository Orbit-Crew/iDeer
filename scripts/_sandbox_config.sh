#!/usr/bin/env bash
#
# _sandbox_config.sh - Shared sandbox config resolver and parser for shell launchers.
#
# Subcommands:
#   resolve-config <repo_root>             Print first existing config path matching Gateway
#                                          precedence: $DEER_FLOW_CONFIG_PATH -> config.yaml
#                                          -> backend/config.yaml.
#   mode <config_file>                     Print sandbox mode: local | aio | provisioner.
#   prefix <config_file>                   Print sandbox.container_prefix (default: deer-flow-sandbox).
#   has-network <config_file>              Exit 0 if sandbox.network: block exists, else 1.
#   network-field <config_file> <field>    Print effective (last) sandbox.network.<field> value.
#   set-network-proxy-image <cfg> <value>  Upsert and deduplicate sandbox.network.proxy_image.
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

has_network_block() {
    local config_file="${1:-}"
    local bom

    if [ -z "$config_file" ] || [ ! -f "$config_file" ]; then
        return 1
    fi

    bom=$'\xef\xbb\xbf'
    awk -v bom="$bom" '
        NR == 1 && index($0, bom) == 1 {
            $0 = substr($0, length(bom) + 1)
        }
        { sub(/\r$/, "", $0) }
        /^sandbox:[[:space:]]*(#.*)?$/ {
            in_sandbox = 1
            match($0, /^[[:space:]]*/)
            s_indent = RLENGTH
            next
        }
        in_sandbox && /^[[:space:]]*($|#)/ { next }
        in_sandbox {
            match($0, /^[[:space:]]*/)
            if (RLENGTH <= s_indent) {
                in_sandbox = 0
                next
            }
            if ($0 ~ /^[[:space:]]+network:[[:space:]]*(#.*)?$/) {
                found = 1
                exit
            }
        }
        END { exit(found ? 0 : 1) }
    ' "$config_file"
}

read_network_field() {
    local config_file="${1:-}"
    local field_name="${2:-}"
    local bom

    if [ -z "$config_file" ] || [ ! -f "$config_file" ] || [ -z "$field_name" ]; then
        return 0
    fi

    bom=$'\xef\xbb\xbf'
    awk -v bom="$bom" -v key="$field_name" '
        function parse_scalar(raw,    val) {
            val = raw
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
            return val
        }
        NR == 1 && index($0, bom) == 1 {
            $0 = substr($0, length(bom) + 1)
        }
        { sub(/\r$/, "", $0) }
        /^sandbox:[[:space:]]*(#.*)?$/ {
            in_sandbox = 1
            in_network = 0
            match($0, /^[[:space:]]*/)
            s_indent = RLENGTH
            next
        }
        (in_sandbox || in_network) && /^[[:space:]]*($|#)/ { next }
        in_network {
            match($0, /^[[:space:]]*/)
            if (RLENGTH <= n_indent) {
                in_network = 0
                if (RLENGTH <= s_indent) {
                    in_sandbox = 0
                }
            } else {
                pat = "^[[:space:]]+" key ":[[:space:]]*"
                if ($0 ~ pat) {
                    val = $0
                    sub(pat, "", val)
                    result = parse_scalar(val)
                    found = 1
                }
                next
            }
        }
        in_sandbox {
            match($0, /^[[:space:]]*/)
            if (RLENGTH <= s_indent) {
                in_sandbox = 0
                next
            }
            if ($0 ~ /^[[:space:]]+network:[[:space:]]*(#.*)?$/) {
                in_network = 1
                n_indent = RLENGTH
                next
            }
        }
        END {
            if (found) {
                print result
            }
        }
    ' "$config_file"
}

set_network_proxy_image() {
    local config_file="${1:-}"
    local proxy_value="${2:-}"
    local bom tmp_file

    if [ -z "$config_file" ] || [ ! -f "$config_file" ] || [ -z "$proxy_value" ]; then
        return 1
    fi

    bom=$'\xef\xbb\xbf'
    tmp_file="${config_file}.tmp.$$"
    awk -v bom="$bom" -v img="$proxy_value" '
        NR == 1 && index($0, bom) == 1 {
            raw = substr($0, length(bom) + 1)
            prefix = bom
        }
        NR > 1 || index($0, bom) != 1 {
            raw = $0
            prefix = ""
        }
        {
            cr = ""
            if (raw ~ /\r$/) {
                cr = "\r"
                sub(/\r$/, "", raw)
            }
        }
        {
            lines[NR] = raw
            prefixes[NR] = prefix
            crs[NR] = cr
        }
        END {
            in_sandbox = 0
            in_network = 0
            s_indent = -1
            n_indent = -1
            net_line = 0
            child_indent = ""
            key_count = 0

            for (i = 1; i <= NR; i++) {
                line = lines[i]
                if (line ~ /^sandbox:[[:space:]]*(#.*)?$/) {
                    in_sandbox = 1
                    in_network = 0
                    match(line, /^[[:space:]]*/)
                    s_indent = RLENGTH
                    continue
                }
                if ((in_sandbox || in_network) && line ~ /^[[:space:]]*($|#)/) {
                    continue
                }
                if (in_network) {
                    match(line, /^[[:space:]]*/)
                    if (RLENGTH <= n_indent) {
                        in_network = 0
                        if (RLENGTH <= s_indent) {
                            in_sandbox = 0
                        }
                    } else {
                        if (child_indent == "") {
                            child_indent = substr(line, 1, RLENGTH)
                        }
                        if (line ~ /^[[:space:]]+proxy_image:[[:space:]]*/) {
                            key_count++
                            key_lines[key_count] = i
                            key_indents[key_count] = substr(line, 1, RLENGTH)
                        }
                        continue
                    }
                }
                if (in_sandbox) {
                    match(line, /^[[:space:]]*/)
                    if (RLENGTH <= s_indent) {
                        in_sandbox = 0
                        continue
                    }
                    if (line ~ /^[[:space:]]+network:[[:space:]]*(#.*)?$/) {
                        in_network = 1
                        n_indent = RLENGTH
                        net_line = i
                        continue
                    }
                }
            }

            if (net_line == 0) {
                exit 2
            }

            for (i = 1; i <= NR; i++) {
                skip = 0
                replaced = 0
                if (key_count > 0) {
                    if (i == key_lines[1]) {
                        print prefixes[i] key_indents[1] "proxy_image: " img crs[i]
                        replaced = 1
                    } else {
                        for (k = 2; k <= key_count; k++) {
                            if (i == key_lines[k]) {
                                skip = 1
                                break
                            }
                        }
                    }
                }
                if (!skip && !replaced) {
                    print prefixes[i] lines[i] crs[i]
                }
                if (key_count == 0 && i == net_line) {
                    if (child_indent == "") {
                        match(lines[i], /^[[:space:]]*/)
                        child_indent = substr(lines[i], 1, RLENGTH) "  "
                    }
                    print child_indent "proxy_image: " img crs[i]
                }
            }
        }
    ' "$config_file" > "$tmp_file" && mv "$tmp_file" "$config_file"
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
    has-network)
        has_network_block "${2:-}"
        ;;
    network-field)
        read_network_field "${2:-}" "${3:-}"
        ;;
    set-network-proxy-image)
        set_network_proxy_image "${2:-}" "${3:-}"
        ;;
    *)
        echo "Usage: $0 <resolve-config|mode|prefix|has-network|network-field|set-network-proxy-image> [args...]" >&2
        exit 1
        ;;
esac
