"""align uq_visibility_app_pending index to per-applicant uniqueness

Revision ID: 20261227_fix_vis_pending_idx
Revises: 20261223_rejoin_upstream_v220
Create Date: 2026-12-27 00:00:00.000000

``visibility_models.py`` and ``migrate_visibility_app_pending_index.py`` key
the partial unique index ``uq_visibility_app_pending`` on
``(resource_type, resource_id, applicant_id) WHERE status = 'pending'``,
whereas the historical migration ``f4b3a2c1d0e9`` created it on
``(resource_type, resource_id) WHERE status = 'pending'``.

This forward-only revision brings migrated databases in line with the ORM
model and the standalone repair script on both SQLite 3.25+ and PostgreSQL.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261227_fix_vis_pending_idx"
down_revision: str | None = "20261223_rejoin_upstream_v220"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Rebuild uq_visibility_app_pending keyed per applicant."""
    op.execute("DROP INDEX IF EXISTS uq_visibility_app_pending")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_visibility_app_pending ON visibility_applications(resource_type, resource_id, applicant_id) WHERE status = 'pending'",
    )


def downgrade() -> None:
    """Restore uq_visibility_app_pending keyed per resource."""
    op.execute("DROP INDEX IF EXISTS uq_visibility_app_pending")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_visibility_app_pending ON visibility_applications(resource_type, resource_id) WHERE status = 'pending'",
    )
