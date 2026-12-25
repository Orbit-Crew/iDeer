"""rejoin the upstream v2.2.0 runtime line with the local unified chain

Revision ID: 20261223_rejoin_upstream_v220
Revises: 20261027_connectors, 0048_extension_execution_leases
Create Date: 2026-12-23

The deer-flow v2.2.0 sync extended the upstream runtime chain linearly past
``0025_repair_run_change_seq`` (``0026_mcp_task_lease_tokens`` ..
``0048_extension_execution_leases``). Locally the unified chain had already
advanced past the ``20261001_rejoin_upstream_line`` re-join through the
AgentPlatform control-plane revisions (desktop login, receipt outbox, task
history, connectors, knowledge graph/wiki pages, skill script
authorizations/trigger preferences) up to ``20261027_connectors``. After the
merge the script directory therefore branched again at
``0025_repair_run_change_seq`` and exposed two heads:
``20261027_connectors`` (local tail) and
``0048_extension_execution_leases`` (upstream tail).

This revision is the v2.2.0 convergence re-join: it merges both heads back
into a single forward-only head (the follow-up to
``20260908_unify_migration_chains`` and ``20261001_rejoin_upstream_line`` for
the third round of chain divergence). It carries no DDL — the two parent
lines touch disjoint schema families (the upstream tail adds runtime-family
MCP lease tokens / notification deliveries / parked attempts / scheduler
agent tasks / login throttle / run idempotency / channel thread bindings /
user disabled / scheduled group notices / IM notice preferences / channel
leases / runtime IM notices / channel runtime configs / completed run
evidence / skill mutations / MCP OAuth tokens / extension execution leases
schema; the local tail adds the AgentPlatform control-plane desktop login /
receipt outbox / task history / connectors / knowledge graph & wiki / skill
script authorization & trigger preference schema), and every step on both
lines is idempotent or inspector-guarded, so databases stamped anywhere on
either line converge through the missing ancestors to this one head. Existing
databases are never restamped below their recorded revision (forward-only
discipline); alembic simply applies whichever ancestors each database is
still missing.
"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "20261223_rejoin_upstream_v220"
down_revision: str | Sequence[str] | None = (
    "20261027_connectors",
    "0048_extension_execution_leases",
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Join the two post-sync heads; no DDL (disjoint schema families)."""


def downgrade() -> None:
    """Split back into the pre-convergence heads (never executed in practice)."""
