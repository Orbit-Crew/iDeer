"""P1-04: RunEventRow carries nullable message_id with composite index."""

from __future__ import annotations

from sqlalchemy import String

from deerflow.persistence.models.run_event import RunEventRow


def test_message_id_column_nullable_string_255():
    col = RunEventRow.__table__.c["message_id"]
    assert isinstance(col.type, String)
    assert col.type.length == 255
    assert col.nullable is True


def test_composite_index_thread_message_id():
    indexes = {idx.name: [c.name for c in idx.columns] for idx in RunEventRow.__table__.indexes}
    assert indexes["ix_run_events_thread_message_id"] == ["thread_id", "message_id"]
