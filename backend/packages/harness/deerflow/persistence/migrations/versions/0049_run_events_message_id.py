"""Add run_events.message_id and composite index for indexed message lookup.

Revision ID: 0049_run_events_message_id
Revises: 20261227_fix_vis_pending_idx
Create Date: 2026-12-28 00:00:00.000000

Nullable so legacy rows keep ``message_id IS NULL`` and fall back to the
existing LIKE scan in ``get_message_seqs``; new writes populate it from
``message_identity(content)`` (P1-05). No backfill: NULL rows stay readable.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from deerflow.persistence.migrations._helpers import safe_add_column, safe_drop_column

revision: str = "0049_run_events_message_id"
down_revision: str | Sequence[str] | None = "20261227_fix_vis_pending_idx"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "ix_run_events_thread_message_id"
_TABLE = "run_events"


def upgrade() -> None:
    safe_add_column(_TABLE, sa.Column("message_id", sa.String(length=255), nullable=True))
    if _INDEX not in {idx["name"] for idx in sa.inspect(op.get_bind()).get_indexes(_TABLE)}:
        op.create_index(_INDEX, _TABLE, ["thread_id", "message_id"], unique=False)


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
    safe_drop_column(_TABLE, "message_id")
