"""Unit tests for PostgreSQL native sequence migration of ``run_change_clock``.

Verifies:
1. ``RunRepository._next_change_seq`` uses ``SELECT nextval('run_change_clock_seq')``
   on PostgreSQL without touching/locking ``run_change_clock``.
2. SQLite keeps the ``run_change_clock(id=1)`` table upsert + atomic increment.
3. Alembic migration ``20270102_run_change_clock_seq`` creates the sequence on
   PostgreSQL, syncs the high-water mark for both ``value=0`` (empty/zero) and
   ``value=N>0`` with the right ``is_called`` flag, is a no-op on SQLite, and
   writes the sequence watermark back to ``run_change_clock(id=1)`` on downgrade.
4. Fresh empty-DB bootstrap on PostgreSQL provisions ``run_change_clock_seq``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from deerflow.persistence.base import Base
from deerflow.persistence.run.model import RunChangeClockRow, RunRow
from deerflow.persistence.run.sql import RunRepository


class _FakePostgresSession:
    """Minimal async session double bound to the PostgreSQL dialect."""

    def __init__(self, next_values: list[int | None]):
        self.dialect = postgresql.dialect()
        self.bind = self
        self._next_values = list(next_values)
        self.execute_calls: list[str] = []
        self.scalar_calls: list[str] = []

    async def execute(self, stmt, params=None):  # noqa: ARG002
        self.execute_calls.append(str(stmt))
        raise AssertionError(f"PostgreSQL _next_change_seq must not execute table DML/locks: {stmt}")

    async def scalar(self, stmt, params=None):  # noqa: ARG002
        self.scalar_calls.append(str(stmt))
        return self._next_values.pop(0)


@pytest.mark.asyncio
async def test_postgres_next_change_seq_uses_native_sequence_without_table_lock():
    session = _FakePostgresSession([1, 2, 43])

    first = await RunRepository._next_change_seq(session)  # type: ignore[arg-type]
    second = await RunRepository._next_change_seq(session)  # type: ignore[arg-type]
    third = await RunRepository._next_change_seq(session)  # type: ignore[arg-type]

    assert [first, second, third] == [1, 2, 43]
    assert session.execute_calls == []
    assert len(session.scalar_calls) == 3
    for sql in session.scalar_calls:
        normalized = " ".join(sql.lower().split())
        assert "nextval('run_change_clock_seq')" in normalized
        assert "public." not in normalized, "sequence name must stay unqualified to honor search_path / postgres_schema"
        assert "insert" not in normalized
        assert "update" not in normalized


@pytest.mark.asyncio
async def test_postgres_next_change_seq_raises_when_sequence_returns_none():
    session = _FakePostgresSession([None])

    with pytest.raises(RuntimeError, match="run-change clock did not return a position"):
        await RunRepository._next_change_seq(session)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_sqlite_next_change_seq_keeps_run_change_clock_table_increment(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'clock.db'}")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=[RunRow.__table__, RunChangeClockRow.__table__]))

        sf = async_sessionmaker(engine, expire_on_commit=False)
        allocated: list[int] = []
        for _ in range(3):
            async with sf() as session:
                allocated.append(await RunRepository._next_change_seq(session))
                await session.commit()

        assert allocated == [1, 2, 3]
        async with sf() as session:
            persisted = await session.scalar(text("SELECT value FROM run_change_clock WHERE id = 1"))
            assert persisted == 3
    finally:
        await engine.dispose()


def _load_migration():
    import importlib

    return importlib.import_module("deerflow.persistence.migrations.versions.20270102_run_change_clock_seq")


def test_migration_revision_chains_onto_single_head():
    from alembic.script import ScriptDirectory

    from deerflow.persistence import bootstrap
    from deerflow.persistence.migrations._chain_meta import version_locations

    migration = _load_migration()
    assert migration.revision == "20270102_run_change_clock_seq"
    assert len(migration.revision) <= 32
    assert migration.down_revision == "20261227_fix_vis_pending_idx"

    script = ScriptDirectory(
        str(bootstrap._MIGRATIONS_DIR),
        version_locations=version_locations(bootstrap._MIGRATIONS_DIR).split(),
    )
    assert script.get_heads() == ["20270102_run_change_clock_seq"]


def test_migration_is_noop_on_sqlite(monkeypatch: pytest.MonkeyPatch):
    from sqlalchemy.dialects import sqlite

    migration = _load_migration()
    executed: list[str] = []

    class _FakeSqliteBind:
        dialect = sqlite.dialect()

        def scalar(self, stmt):  # noqa: ARG002
            raise AssertionError("SQLite migration must not query Postgres catalogs")

    class _FakeOp:
        def get_bind(self):
            return _FakeSqliteBind()

        def execute(self, sql):
            executed.append(str(sql))

    monkeypatch.setattr(migration, "op", _FakeOp())

    migration.upgrade()
    migration.downgrade()

    assert executed == []


@pytest.mark.parametrize(
    ("existing_value", "expected_val", "expected_is_called"),
    [
        (None, 1, False),
        (0, 1, False),
        (1, 1, True),
        (42, 42, True),
    ],
)
def test_migration_upgrade_syncs_sequence_watermark_for_zero_empty_and_nonzero(
    monkeypatch: pytest.MonkeyPatch,
    existing_value: int | None,
    expected_val: int,
    expected_is_called: bool,
):
    import sqlite3

    migration = _load_migration()
    executed: list[str] = []

    class _FakePgBind:
        dialect = postgresql.dialect()

    class _FakeOp:
        def get_bind(self):
            return _FakePgBind()

        def execute(self, sql):
            executed.append(str(sql))

    monkeypatch.setattr(migration, "op", _FakeOp())
    migration.upgrade()

    assert len(executed) == 2
    create_sql = " ".join(executed[0].lower().split())
    assert create_sql == "create sequence if not exists run_change_clock_seq"

    setval_sql = executed[1]
    assert "setval" in setval_sql.lower()
    assert "public." not in setval_sql.lower()

    # Evaluate the exact emitted setval SQL against a real relational table.
    captured_setval: list[tuple[str, int, bool]] = []

    def _record_setval(seq_name: str, value: int, is_called: int) -> int:
        captured_setval.append((seq_name, int(value), bool(is_called)))
        return int(value)

    conn = sqlite3.connect(":memory:")
    try:
        conn.create_function("GREATEST", 2, max)
        conn.create_function("setval", 3, _record_setval)
        conn.execute("CREATE TABLE run_change_clock (id INTEGER PRIMARY KEY, value BIGINT NOT NULL)")
        if existing_value is not None:
            conn.execute("INSERT INTO run_change_clock (id, value) VALUES (1, ?)", (existing_value,))
        conn.execute(setval_sql)
    finally:
        conn.close()

    assert captured_setval == [("run_change_clock_seq", expected_val, expected_is_called)]


@pytest.mark.parametrize(
    ("seq_last_value", "seq_is_called", "existing_clock_value", "expected_written_value"),
    [
        (1, False, None, 0),
        (77, True, None, 77),
        (77, True, 10, 77),
        (1, False, 55, 55),
    ],
)
def test_migration_downgrade_writes_back_watermark_then_drops_sequence(
    monkeypatch: pytest.MonkeyPatch,
    seq_last_value: int,
    seq_is_called: bool,
    existing_clock_value: int | None,
    expected_written_value: int,
):
    import sqlite3

    migration = _load_migration()
    executed: list[str] = []
    scalar_queries: list[str] = []

    class _FakePgBind:
        dialect = postgresql.dialect()

        def scalar(self, stmt):
            scalar_queries.append(str(stmt))
            return "run_change_clock_seq"

    class _FakeOp:
        def get_bind(self):
            return _FakePgBind()

        def execute(self, sql):
            executed.append(str(sql))

    monkeypatch.setattr(migration, "op", _FakeOp())
    migration.downgrade()

    assert scalar_queries and "to_regclass('run_change_clock_seq')" in scalar_queries[0]
    assert len(executed) == 2
    writeback_sql = executed[0]
    drop_sql = " ".join(executed[1].lower().split())
    assert drop_sql == "drop sequence if exists run_change_clock_seq"

    # Evaluate the exact emitted write-back SQL against real relational tables.
    conn = sqlite3.connect(":memory:")
    try:
        conn.create_function("GREATEST", 2, max)
        conn.execute("CREATE TABLE run_change_clock (id INTEGER PRIMARY KEY, value BIGINT NOT NULL)")
        conn.execute("CREATE TABLE run_change_clock_seq (last_value BIGINT NOT NULL, is_called BOOLEAN NOT NULL)")
        if existing_clock_value is not None:
            conn.execute("INSERT INTO run_change_clock (id, value) VALUES (1, ?)", (existing_clock_value,))
        conn.execute(
            "INSERT INTO run_change_clock_seq (last_value, is_called) VALUES (?, ?)",
            (seq_last_value, int(seq_is_called)),
        )
        conn.execute(writeback_sql)
        persisted = conn.execute("SELECT value FROM run_change_clock WHERE id = 1").fetchone()
    finally:
        conn.close()

    assert persisted == (expected_written_value,)


def test_migration_downgrade_is_idempotent_when_sequence_already_dropped(monkeypatch: pytest.MonkeyPatch):
    migration = _load_migration()
    executed: list[str] = []

    class _FakePgBind:
        dialect = postgresql.dialect()

        def scalar(self, stmt):  # noqa: ARG002
            return None

    class _FakeOp:
        def get_bind(self):
            return _FakePgBind()

        def execute(self, sql):
            executed.append(str(sql))

    monkeypatch.setattr(migration, "op", _FakeOp())
    migration.downgrade()

    assert [" ".join(sql.lower().split()) for sql in executed] == [
        "drop sequence if exists run_change_clock_seq",
    ]


def test_bootstrap_create_all_provisions_sequence_on_postgres_only(monkeypatch: pytest.MonkeyPatch):
    import sqlalchemy as sa
    from sqlalchemy.dialects import sqlite

    from deerflow.persistence import bootstrap

    monkeypatch.setattr(Base.metadata, "create_all", lambda _conn: None)
    monkeypatch.setattr(sa.MetaData, "create_all", lambda _self, _conn: None)

    class _FakeSyncConn:
        def __init__(self, dialect):
            self.dialect = dialect
            self.executed: list[str] = []

        def execute(self, stmt):
            self.executed.append(" ".join(str(stmt).lower().split()))

    pg_conn = _FakeSyncConn(postgresql.dialect())
    bootstrap._run_create_all_sync(pg_conn)
    assert pg_conn.executed == ["create sequence if not exists run_change_clock_seq"]

    sqlite_conn = _FakeSyncConn(sqlite.dialect())
    bootstrap._run_create_all_sync(sqlite_conn)
    assert sqlite_conn.executed == []
