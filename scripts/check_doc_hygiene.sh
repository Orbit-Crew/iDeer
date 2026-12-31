#!/usr/bin/env bash
# Unified documentation-hygiene gate: one command that runs the two
# documentation governance entries against the working tree and aggregates
# their results.
#
# Entries:
#   documents    scripts/check_documents.py --repo-root <root>: read-only
#                document contract checker (inventory, metadata, links,
#                authority, routes, and its own protected-fingerprint rule).
#   guidance     scripts/sync_agent_guidance.py --check --repo-root <root>:
#                AGENTS.md / CLAUDE.md mirror consistency.
#
# Exit codes: 0 all entries pass; 1 at least one entry failed; 2 usage error.
# Output: entry output lines carry a [doc-hygiene:<entry>] prefix; the
# DOC_HYGIENE_SUMMARY line is the aggregate verdict (PASS when all green,
# FAIL with the failed entry list otherwise).

set -euo pipefail

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PYTHON_BIN=${PYTHON:-python3}

usage() {
  cat <<'EOF'
Usage: scripts/check_doc_hygiene.sh

Runs the two documentation governance entries against the working tree:
  documents     scripts/check_documents.py
  guidance      scripts/sync_agent_guidance.py --check

Exit codes: 0 all pass, 1 any entry failed, 2 usage error.
EOF
}

FAILED_ENTRIES=()

# Runs one entry, streams its combined output with an entry prefix, records
# failures without aborting so every entry still runs and the summary is
# complete.  PIPESTATUS[0] keeps the real exit code of the wrapped command.
run_entry() {
  local entry=$1
  shift
  echo "DOC_HYGIENE_ENTRY entry=${entry} command=$*"
  local status=0
  "$@" 2>&1 | sed -e "s/^/[doc-hygiene:${entry}] /" || status=${PIPESTATUS[0]}
  if [[ $status -eq 0 ]]; then
    echo "DOC_HYGIENE_RESULT entry=${entry} status=PASS"
  else
    echo "DOC_HYGIENE_RESULT entry=${entry} status=FAIL exit=${status}"
    FAILED_ENTRIES+=("${entry}")
  fi
  return 0
}

case ${1:-} in
  "") ;;
  -h|--help) usage; exit 0 ;;
  *) usage >&2; exit 2 ;;
esac

cd "$ROOT_DIR"

run_entry documents "$PYTHON_BIN" "$ROOT_DIR/scripts/check_documents.py" --repo-root "$ROOT_DIR"
run_entry guidance "$PYTHON_BIN" "$ROOT_DIR/scripts/sync_agent_guidance.py" --check --repo-root "$ROOT_DIR"

if [[ ${#FAILED_ENTRIES[@]} -eq 0 ]]; then
  echo "DOC_HYGIENE_SUMMARY entries=2 failed=0 status=PASS"
  exit 0
fi
echo "DOC_HYGIENE_SUMMARY entries=2 failed=${#FAILED_ENTRIES[@]} status=FAIL failed_entries=${FAILED_ENTRIES[*]}"
exit 1
