#!/usr/bin/env bash
#
# config-upgrade.sh - Upgrade config.yaml to match config.example.yaml
#
# 1. Runs version-specific migrations (value replacements, renames, etc.)
# 2. Merges missing fields from the example into the user config
# 3. Backs up config.yaml to config.yaml.bak before modifying.

set -e

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EXAMPLE="$REPO_ROOT/config.example.yaml"

if command -v cygpath >/dev/null 2>&1; then
    REPO_ROOT_WIN="$(cygpath -w "$REPO_ROOT")"
else
    REPO_ROOT_WIN="$REPO_ROOT"
fi

# Upgrade the config.yaml the Gateway loads. Ask the harness resolver rather
# than copying its order: with both <checkout>/config.yaml and
# backend/config.yaml present, `make dev` reads the checkout copy. The import
# loads .env as the Gateway does; DEER_FLOW_PROJECT_ROOT then defaults to the
# checkout, as in serve.sh. Prints nothing when no config exists yet.
# Pass the payload on stdin instead of `python -c`: on Windows setups where
# python/uv resolve through pyenv-win shim layers, arguments cross a cmd.exe
# reparse boundary that mangles multi-line argv (observed as a bogus
# "IndentationError: unexpected indent" on '|| goto :error'). stdin is safe.
CONFIG="$(cd "$REPO_ROOT/backend" && REPO_ROOT_WIN_PATH="$REPO_ROOT_WIN" uv run python - <<'DEERFLOW_UPGRADE_PY'
import os
import sys

from deerflow.env import load_selected_env_file

# Local compatibility: enterprise tooling still exports the legacy
# IDEER_CONFIG_PATH name. Honor it when it resolves to an existing file and no
# new-style explicit path was supplied; the harness resolver below then wins
# over any implicit fallback, matching the Gateway.
if os.environ.get('IDEER_CONFIG_PATH') and not os.environ.get('DEER_FLOW_CONFIG_PATH'):
    _legacy_config_path = os.environ['IDEER_CONFIG_PATH']
    if os.path.isfile(_legacy_config_path):
        os.environ['DEER_FLOW_CONFIG_PATH'] = _legacy_config_path

# Honor an explicit DEER_FLOW_ENV_FILE selection first: values loaded here
# keep precedence over anything app_config's import-time load discovers,
# matching the Gateway. Only with no selector do we load the checkout .env
# explicitly, so the probe does not depend on dotenv's frame-based discovery
# anchoring inside the harness package. Bonus: loading before the import
# below lets DEER_FLOW_PROJECT_ROOT in the checkout .env win over the
# setdefault, as it does for the Gateway.
if not load_selected_env_file():
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.environ['REPO_ROOT_WIN_PATH'], '.env'))

from deerflow.config.app_config import AppConfig

os.environ.setdefault('DEER_FLOW_PROJECT_ROOT', os.environ['REPO_ROOT_WIN_PATH'])
try:
    sys.stdout.write(str(AppConfig.resolve_config_path()))
except FileNotFoundError as exc:
    # An explicit DEER_FLOW_CONFIG_PATH that does not exist stops the Gateway
    # too; never upgrade a fallback file in its place.
    if os.environ.get('DEER_FLOW_CONFIG_PATH'):
        sys.exit(f'ERROR {exc}')
except ValueError as exc:
    sys.exit(f'ERROR {exc}')
DEERFLOW_UPGRADE_PY
)"

if [ ! -f "$EXAMPLE" ]; then
    echo "✗ config.example.yaml not found at $EXAMPLE"
    exit 1
fi

if [ -z "$CONFIG" ]; then
    echo "No config.yaml found — creating from example..."
    cp "$EXAMPLE" "$REPO_ROOT/config.yaml"
    echo "OK config.yaml created. Please review and set your API keys."
    exit 0
fi

# Use inline Python to do migrations + recursive merge with PyYAML
if command -v cygpath >/dev/null 2>&1; then
    CONFIG_WIN="$(cygpath -w "$CONFIG")"
    EXAMPLE_WIN="$(cygpath -w "$EXAMPLE")"
else
    CONFIG_WIN="$CONFIG"
    EXAMPLE_WIN="$EXAMPLE"
fi

cd "$REPO_ROOT/backend" && CONFIG_WIN_PATH="$CONFIG_WIN" EXAMPLE_WIN_PATH="$EXAMPLE_WIN" uv run python - <<'DEERFLOW_UPGRADE_PY'
import os
import sys, shutil, copy, re, secrets
from pathlib import Path

import yaml

config_path = Path(os.environ['CONFIG_WIN_PATH'])
example_path = Path(os.environ['EXAMPLE_WIN_PATH'])

with open(config_path, encoding='utf-8') as f:
    raw_text = f.read()
    user = yaml.safe_load(raw_text) or {}

with open(example_path, encoding='utf-8') as f:
    example = yaml.safe_load(f) or {}

user_version = user.get('config_version', 0)
example_version = example.get('config_version', 0)

if user_version >= example_version:
    print(f'Config schema version {user_version} is current; checking structural migrations...')
else:
    # 08-L10: print the upgrade banner only when there is a version to upgrade;
    # the two prints used to run together on an already-current config
    # (claiming version X -> X with X equal on both sides).
    print(f'Upgrading config.yaml: version {user_version} -> {example_version}')
print()

# ── Migrations ───────────────────────────────────────────────────────────
# Each migration targets a specific version upgrade.
# 'replacements': list of (old_string, new_string) applied to the raw YAML text.
#   This handles value changes that a dict merge cannot catch.
# 'data_transform': callable applied to the parsed config after text migrations.

RAGFLOW_PROVIDER_KEYS = (
    'base_url',
    'api_key',
    'timeout',
    'page_size',
    'similarity_threshold',
    'vector_similarity_weight',
    'top_k',
    'max_chars_per_chunk',
    'max_total_chars',
)


def migrate_knowledge_provider_settings(data):
    # Move legacy RAGFlow settings to the provider tool and remove them from the generic block.
    knowledge_base = data.get('knowledge_base')
    tools = data.get('tools')
    target = None
    has_configured_knowledge_tool = False
    if isinstance(tools, list):
        has_configured_knowledge_tool = any(
            isinstance(tool, dict) and tool.get('group') == 'knowledge'
            for tool in tools
        )
        target = next(
            (
                tool
                for tool in tools
                if isinstance(tool, dict)
                and tool.get('name') == 'knowledge_search'
                and tool.get('use') == 'deerflow.community.ragflow.tools:knowledge_search_tool'
            ),
            None,
        )

    changes = []
    # Before the capability gate shipped, a tools-only knowledge configuration
    # was valid and enabled by the presence of the provider tool itself. Preserve
    # that provider-neutral behavior when the merge adds the example's
    # ``enabled: false`` gate. Explicit operator values still win.
    if not isinstance(knowledge_base, dict):
        if not has_configured_knowledge_tool:
            return changes
        knowledge_base = data['knowledge_base'] = {'enabled': True}
        changes.append('knowledge_base.enabled set to true (preserved configured knowledge tools)')

    if 'enabled' not in knowledge_base and has_configured_knowledge_tool:
        knowledge_base['enabled'] = True
        changes.append('knowledge_base.enabled set to true (preserved configured knowledge tools)')

    for key in RAGFLOW_PROVIDER_KEYS:
        if key not in knowledge_base:
            continue
        if target is None:
            changes.append(f'knowledge_base.{key} removed (no RAGFlow knowledge_search tool configured)')
        elif key in target:
            changes.append(f'knowledge_base.{key} removed (tools.knowledge_search.{key} preserved)')
        else:
            target[key] = knowledge_base[key]
            changes.append(f'knowledge_base.{key} -> tools.knowledge_search.{key}')
        del knowledge_base[key]
    return changes


MIGRATIONS = {
    1: {
        'description': 'Rename src.* module paths to ideer.*',
        'replacements': [
            ('src.community.', 'ideer.community.'),
            ('src.sandbox.', 'ideer.sandbox.'),
            ('src.models.', 'ideer.models.'),
            ('src.tools.', 'ideer.tools.'),
        ],
    },
    46: {
        'description': 'Preserve configured knowledge providers and move RAGFlow settings to the knowledge_search tool',
        'data_transform': migrate_knowledge_provider_settings,
    },
}


def migrate_pii_token_secret(data):
    # token_secret became mandatory whenever pii_redaction is enabled (v47).
    # A v46 deployment that enabled redaction without a secret would fail
    # startup after the upgrade, so generate a random deployment-scoped
    # secret and persist it here; the .bak backup taken below covers the
    # original file.
    pii = data.get('pii_redaction')
    changes = []
    if not isinstance(pii, dict) or not pii.get('enabled'):
        return changes
    secret = pii.get('token_secret')
    if isinstance(secret, str) and secret.strip():
        return changes
    pii['token_secret'] = secrets.token_urlsafe(32)
    changes.append('pii_redaction.token_secret generated (required for enabled redaction; a random value was persisted to config.yaml)')
    return changes


MIGRATIONS[47] = {
    'description': 'Generate a token_secret for deployments with pii_redaction enabled (now mandatory)',
    'data_transform': migrate_pii_token_secret,
}

# Runtime ownership moved from the legacy ideer harness to DeerFlow.  This
# migration is deliberately independent of ``config_version``: an operator
# may already have a current schema while still carrying old dotted paths.
# Product-only community integrations live in the app layer; map each known
# integration explicitly so custom community extensions remain untouched.
RUNTIME_PATH_MIGRATIONS = [
    ('ideer.models.', 'deerflow.models.'),
    ('ideer.sandbox.', 'deerflow.sandbox.'),
    ('ideer.agents.', 'deerflow.agents.'),
    ('ideer.tools.', 'deerflow.tools.'),
    ('ideer.skills.', 'deerflow.skills.'),
    ('ideer.guardrails.', 'deerflow.guardrails.'),
    ('ideer.community.ddg_search.', 'deerflow.community.ddg_search.'),
    ('ideer.community.jina_ai.', 'deerflow.community.jina_ai.'),
    ('ideer.community.image_search.', 'deerflow.community.image_search.'),
    ('ideer.community.aio_sandbox.', 'deerflow.community.aio_sandbox.'),
    ('ideer.community.doc_reader.', 'app.agentplatform.community.doc_reader.'),
    ('ideer.community.code_interpreter.', 'app.agentplatform.community.code_interpreter.'),
    ('ideer.community.data_analyzer.', 'app.agentplatform.community.data_analyzer.'),
    ('ideer.config.', 'deerflow.config.'),
]

# Memory schema migration is structural rather than a versioned text
# replacement. Keep this here as the operator-facing upgrade path so a
# config already stamped at the latest version still moves from the legacy
# top-level DeerMem fields to the host-shared ``backend_config`` contract.
LEGACY_MEMORY_FIELDS = {
    'storage_path', 'storage_class', 'debounce_seconds', 'max_facts',
    'fact_confidence_threshold', 'max_injection_tokens', 'token_counting',
    'guaranteed_categories', 'guaranteed_token_budget',
    'staleness_review_enabled', 'staleness_age_days', 'staleness_min_candidates',
    'staleness_max_removals_per_cycle', 'staleness_protected_categories',
    'staleness_max_lifetime_multiplier', 'staleness_max_extension_days',
    'consolidation_enabled', 'consolidation_min_facts',
    'consolidation_max_groups_per_cycle', 'consolidation_max_sources',
    'model_name',
}

# Apply migrations in order for versions (user_version, example_version]
migrated = []
for version in range(user_version + 1, example_version + 1):
    migration = MIGRATIONS.get(version)
    if not migration:
        continue
    desc = migration.get('description', f'Migration to v{version}')
    for old, new in migration.get('replacements', []):
        if old in raw_text:
            raw_text = raw_text.replace(old, new)
            migrated.append(f'{old} -> {new}')

for old, new in RUNTIME_PATH_MIGRATIONS:
    if old in raw_text:
        raw_text = raw_text.replace(old, new)
        migrated.append(f'{old} -> {new}')

# Re-parse after text migrations
user = yaml.safe_load(raw_text) or {}

# Apply structured migrations to the parsed config.
for version in range(user_version + 1, example_version + 1):
    migration = MIGRATIONS.get(version)
    transform = migration.get('data_transform') if migration else None
    if transform:
        migrated.extend(transform(user))

if migrated:
    print(f'Applied {len(migrated)} migration(s):')
    for m in migrated:
        print(f'  ~ {m}')
    print()

# ── Structural Memory migration ────────────────────────────────────────
memory = user.get('memory')
memory_migrated = []
if isinstance(memory, dict):
    backend_config = dict(memory.get('backend_config') or {})
    for key in list(memory):
        if key not in LEGACY_MEMORY_FIELDS:
            continue
        value = memory.pop(key)
        if value is None or value == '':
            continue
        if key == 'storage_path' and str(value).endswith('.json'):
            # The old value names a shared file. The new contract requires a
            # directory root; omitting it preserves DeerMem's per-user default.
            memory_migrated.append(f'{key} dropped (legacy file path)')
            continue
        if key == 'model_name':
            model_config = dict(backend_config.get('model') or {})
            model_config.setdefault('model', value)
            backend_config['model'] = model_config
            memory_migrated.append(f'{key} -> memory.backend_config.model.model')
            continue
        backend_config.setdefault(key, value)
        memory_migrated.append(f'{key} -> memory.backend_config.{key}')
    if memory_migrated:
        memory['backend_config'] = backend_config
        user['memory'] = memory
        print('Migrated legacy Memory fields:')
        for item in memory_migrated:
            print(f'  ~ {item}')
        print()

# ── Merge missing fields ─────────────────────────────────────────────────

added = []

def merge(target, source, path=''):
    """Recursively merge source into target, adding missing keys only."""
    for key, value in source.items():
        key_path = f'{path}.{key}' if path else key
        if key not in target:
            target[key] = copy.deepcopy(value)
            added.append(key_path)
        elif isinstance(value, dict) and isinstance(target[key], dict):
            merge(target[key], value, key_path)

merge(user, example)

# Lists are intentionally not recursively merged above. Add the code evidence
# registration by name so existing configs with their own tool lists can use
# the scanners without replacing operator-defined entries.
for required_group in ('code',):
    groups = user.setdefault('tool_groups', [])
    if isinstance(groups, list) and not any(isinstance(item, dict) and item.get('name') == required_group for item in groups):
        template = next((item for item in example.get('tool_groups', []) if isinstance(item, dict) and item.get('name') == required_group), None)
        if template is not None:
            groups.append(copy.deepcopy(template))
            added.append(f'tool_groups[{required_group}]')

for required_tool in ('analyze_code_evidence',):
    tools = user.setdefault('tools', [])
    if isinstance(tools, list) and not any(isinstance(item, dict) and item.get('name') == required_tool for item in tools):
        template = next((item for item in example.get('tools', []) if isinstance(item, dict) and item.get('name') == required_tool), None)
        if template is not None:
            tools.append(copy.deepcopy(template))
            added.append(f'tools[{required_tool}]')

# Always update config_version
user['config_version'] = example_version

if not migrated and not memory_migrated and not added and user_version == example_version:
    print('No changes needed (config and structural migrations are current).')
    sys.exit(0)

# ── Write ─────────────────────────────────────────────────────────────────

backup = config_path.with_suffix('.yaml.bak')
shutil.copy2(config_path, backup)
print(f'Backed up to {backup.name}')

with open(config_path, 'w', encoding='utf-8') as f:
    yaml.dump(user, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

if added:
    print(f'Added {len(added)} new field(s):')
    for a in added:
        print(f'  + {a}')

print()
print(f'OK config.yaml upgraded to version {example_version}.')
print('  Please review the changes and set any new required values.')
DEERFLOW_UPGRADE_PY
