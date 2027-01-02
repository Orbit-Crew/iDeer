"""Move PostgreSQL run-change clock allocation to a native sequence.

Revision ID: 20270102_run_change_clock_seq
Revises: 20261227_fix_vis_pending_idx
Create Date: 2027-01-02

Under PostgreSQL multi-worker concurrency, updating the singleton row
``run_change_clock(id=1)`` on every run status transition serializes writers
behind a single exclusive row lock. This revision introduces an unqualified
PostgreSQL sequence ``run_change_clock_seq`` (resolving via the connection's
``search_path``, so custom ``postgres_schema`` deployments stay isolated) and
seeds its high-water mark from ``run_change_clock(id=1)`` with ``is_called``
set to ``true`` whenever a positive value already exists so the next
``nextval()`` never regresses the incremental feed cursor.

SQLite keeps the ``run_change_clock`` table untouched; this revision is a
no-op on SQLite.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20270102_run_change_clock_seq"
down_revision: str | Sequence[str] | None = "20261227_fix_vis_pending_idx"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute(sa.text("CREATE SEQUENCE IF NOT EXISTS run_change_clock_seq"))
    op.execute(sa.text("SELECT setval('run_change_clock_seq', GREATEST(COALESCE((SELECT value FROM run_change_clock WHERE id = 1), 0), 1), COALESCE((SELECT value FROM run_change_clock WHERE id = 1), 0) > 0)"))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    if bind.scalar(sa.text("SELECT to_regclass('run_change_clock_seq')")) is not None:
        op.execute(
            sa.text(
                "INSERT INTO run_change_clock (id, value) SELECT 1, CASE WHEN is_called THEN last_value ELSE 0 END FROM run_change_clock_seq WHERE TRUE ON CONFLICT (id) DO UPDATE SET value = GREATEST(run_change_clock.value, EXCLUDED.value)"
            )
        )
    op.execute(sa.text("DROP SEQUENCE IF EXISTS run_change_clock_seq"))
