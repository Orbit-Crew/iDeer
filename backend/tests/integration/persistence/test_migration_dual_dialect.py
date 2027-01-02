"""Dual-dialect (SQLite + PostgreSQL 16) migration contract tests (Issue #259).

Covers the unified Alembic chain across BOTH version trees (harness runtime
and AgentPlatform control-plane, 104+ revisions):

- Single head (``alembic heads == 1``) with both version directories loaded
- Full ``upgrade head -> idempotent upgrade head -> downgrade -> re-upgrade``
  unwinding both post-unification branches back to ``(CONTROL_PLANE_HEAD,
  RUNTIME_HEAD)`` on both SQLite and PostgreSQL 16
- Full ``upgrade -> downgrade base -> re-upgrade`` for both pre-unification
  branch segments (runtime ``0048_extension_execution_leases`` and control-plane
  ``fix_idx_001``) on both dialects
- Schema isomorphism between fresh ``Base.metadata.create_all`` and migrating
  from empty to head (tables, columns, nullability, dialect-normalized
  ``server_default``, column types, indexes incl. uniqueness and partial
  ``WHERE`` predicates, unique constraints, and foreign keys incl.
  ``ondelete``) on both SQLite and PostgreSQL 16
- All 5 legacy database adoption states converging cleanly to head on both
  SQLite and PostgreSQL 16
- Async SQLite WAL / foreign_keys / synchronous / busy_timeout PRAGMA checks

When ``DEERFLOW_REQUIRE_POSTGRES_TESTS=1`` is set (CI ``migration-postgres``
job), a missing ``DEERFLOW_TEST_POSTGRES_URL`` fails hard instead of skipping.
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.ext.asyncio import create_async_engine

from deerflow.persistence.migrations._chain_meta import (
    CONTROL_PLANE_HEAD,
    DEERFLOW_VERSION_TABLE,
    MERGE_REVISION,
    RUNTIME_HEAD,
    VERSION_TABLE,
)
from deerflow.persistence.migrations._helpers import _normalize_default, _normalize_type, _type_equivalent
from deerflow.persistence.postgres_schema import build_asyncpg_connect_args
from tests._migration_test_support import MIGRATIONS_DIR, unified_alembic_config

CURRENT_HEAD = "20270102_run_change_clock_seq"
CONTROL_PLANE_VERSIONS_DIR = Path(__file__).resolve().parents[3] / "app" / "agentplatform" / "persistence" / "migrations" / "versions"
HARNESS_VERSIONS_DIR = MIGRATIONS_DIR / "versions"
ALEMBIC_INI = MIGRATIONS_DIR / "alembic.ini"


@dataclass(frozen=True)
class DialectTarget:
    dialect: str
    async_url: str
    sync_url: str
    pg_schema: str | None
    make_config: Callable[[], Config]


def _full_orm_metadata():
    """Register runtime and enterprise ORM models and return ``Base.metadata``."""
    import app.gateway.app  # noqa: F401  -- registers enterprise models
    import deerflow.persistence.models  # noqa: F401  -- registers runtime models
    from deerflow.persistence.base import Base

    return Base.metadata


def _sync_pg_url(async_url: str) -> str:
    if async_url.startswith("postgresql+asyncpg://"):
        return "postgresql+psycopg://" + async_url[len("postgresql+asyncpg://") :]
    if async_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + async_url[len("postgresql://") :]
    if async_url.startswith("postgres://"):
        return "postgresql+psycopg://" + async_url[len("postgres://") :]
    return async_url


def _make_pg_engine(target: DialectTarget):
    connect_args = build_asyncpg_connect_args(target.pg_schema) if target.pg_schema else {}
    return create_async_engine(target.async_url, connect_args=connect_args)


def _make_sync_engine(target: DialectTarget):
    connect_args = {"options": f"-csearch_path={target.pg_schema}"} if target.pg_schema else {}
    return create_engine(target.sync_url, connect_args=connect_args)


def _version_rows(target: DialectTarget) -> dict[str, list[str]]:
    eng = _make_sync_engine(target)
    try:
        with eng.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            rows: dict[str, list[str]] = {}
            for tbl in (VERSION_TABLE, DEERFLOW_VERSION_TABLE):
                if tbl in tables:
                    rows[tbl] = [str(r[0]) for r in conn.execute(text(f"SELECT version_num FROM {tbl}")).fetchall()]
            return rows
    finally:
        eng.dispose()


def _table_names(target: DialectTarget) -> set[str]:
    eng = _make_sync_engine(target)
    try:
        with eng.connect() as conn:
            return set(inspect(conn).get_table_names())
    finally:
        eng.dispose()


def _normalize_where_predicate(expr: object) -> str | None:
    """Normalize a partial-index ``WHERE`` predicate across SQLite and PG16."""
    if expr is None:
        return None
    text_expr = str(expr).strip()
    if not text_expr:
        return None
    # Strip PostgreSQL type casts (e.g. ``'pending'::character varying``).
    text_expr = re.sub(r"::[a-zA-Z0-9_ ]+", "", text_expr)
    text_expr = re.sub(r"\s+", " ", text_expr)

    def _strip_outer_parens(s: str) -> str:
        while s.startswith("(") and s.endswith(")"):
            depth = 0
            balanced = True
            for ch in s[:-1]:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                if depth == 0:
                    balanced = False
                    break
            if balanced:
                s = s[1:-1].strip()
            else:
                break
        return s

    text_expr = _strip_outer_parens(text_expr)
    # PostgreSQL wraps column identifiers in parens before ``=``, e.g. ``(status)= 'pending'``.
    text_expr = re.sub(r"\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)", r"\1", text_expr)
    text_expr = re.sub(r"\s*=\s*", " = ", text_expr)
    text_expr = re.sub(r"\s+", " ", text_expr).strip()
    return text_expr.lower()


def _normalize_index_spec(idx: dict) -> tuple[tuple[str, ...], bool, str | None]:
    opts = idx.get("dialect_options") or {}
    where = opts.get("postgresql_where")
    if where is None:
        where = opts.get("sqlite_where")
    return (
        tuple(idx.get("column_names") or ()),
        bool(idx.get("unique")),
        _normalize_where_predicate(where),
    )


def _types_match(actual: object, desired: object, dialect: sa.engine.Dialect) -> bool:
    """Compare reflected types while keeping naive vs tz-aware timestamps distinct."""
    if _type_equivalent(actual, desired, dialect):
        return True
    if dialect.name == "postgresql":
        pair = frozenset({_normalize_type(actual, dialect), _normalize_type(desired, dialect)})
        if pair == frozenset({"FLOAT", "DOUBLE PRECISION"}):
            return True
    return False


def _reflect_schema_sync(sync_conn) -> dict[str, dict]:
    insp = sa.inspect(sync_conn)
    out: dict[str, dict] = {}
    for table in insp.get_table_names():
        if table == VERSION_TABLE:
            continue
        columns = {c["name"]: c for c in insp.get_columns(table)}
        indexes = {i["name"]: _normalize_index_spec(i) for i in insp.get_indexes(table)}
        unique_constraints = sorted(
            {tuple(sorted(u.get("column_names") or ())) for u in insp.get_unique_constraints(table)},
        )
        foreign_keys = sorted(
            {
                (
                    tuple(fk.get("constrained_columns") or ()),
                    fk.get("referred_table"),
                    tuple(fk.get("referred_columns") or ()),
                    ((fk.get("options") or {}).get("ondelete") or "").upper() or None,
                )
                for fk in insp.get_foreign_keys(table)
            },
        )
        out[table] = {
            "columns": columns,
            "indexes": indexes,
            "unique_constraints": unique_constraints,
            "foreign_keys": foreign_keys,
        }
    return out


def _open_dialect_target(dialect: str, tmp_path: Path) -> tuple[DialectTarget, Callable[[], None]]:
    if dialect == "sqlite":
        db_path = tmp_path / f"dual_{uuid.uuid4().hex[:8]}.db"
        async_url = f"sqlite+aiosqlite:///{db_path}"
        sync_url = f"sqlite:///{db_path}"
        target = DialectTarget(
            dialect="sqlite",
            async_url=async_url,
            sync_url=sync_url,
            pg_schema=None,
            make_config=lambda: unified_alembic_config(async_url),
        )
        return target, lambda: None

    pg_url = os.getenv("DEERFLOW_TEST_POSTGRES_URL")
    if not pg_url:
        if os.getenv("DEERFLOW_REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("DEERFLOW_TEST_POSTGRES_URL is required when DEERFLOW_REQUIRE_POSTGRES_TESTS=1")
        pytest.skip("set DEERFLOW_TEST_POSTGRES_URL to run live PostgreSQL 16 migration tests")

    schema = f"mig_dual_{uuid.uuid4().hex[:12]}"
    sync_url = _sync_pg_url(pg_url)
    admin_eng = create_engine(sync_url)
    with admin_eng.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))

    def _cfg() -> Config:
        cfg = unified_alembic_config(pg_url)
        cfg.set_main_option("deerflow_pg_schema", schema)
        return cfg

    def _cleanup() -> None:
        try:
            with admin_eng.begin() as conn:
                conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        finally:
            admin_eng.dispose()

    return (
        DialectTarget(
            dialect="postgres",
            async_url=pg_url,
            sync_url=sync_url,
            pg_schema=schema,
            make_config=_cfg,
        ),
        _cleanup,
    )


def _revision_file_count(directory: Path) -> int:
    return sum(1 for p in directory.glob("*.py") if not p.name.startswith("_"))


def test_single_alembic_head_covers_both_trees() -> None:
    """``alembic.ini`` must expose both trees (all 104+ revisions) with exactly one head."""
    cfg = Config(str(ALEMBIC_INI))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1, f"Expected exactly 1 alembic head, got {len(heads)}: {heads}"
    assert heads == [CURRENT_HEAD]

    harness_count = _revision_file_count(HARNESS_VERSIONS_DIR)
    control_plane_count = _revision_file_count(CONTROL_PLANE_VERSIONS_DIR)
    all_revisions = list(script.walk_revisions())
    assert harness_count > 0 and control_plane_count > 0
    assert len(all_revisions) == harness_count + control_plane_count, f"ScriptDirectory saw {len(all_revisions)} revisions, expected {harness_count} (harness) + {control_plane_count} (control-plane)"
    assert len(all_revisions) >= 104


@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
def test_upgrade_downgrade_reupgrade_roundtrip(dialect: str, tmp_path: Path) -> None:
    """Verify upgrade -> idempotent upgrade -> downgrade both branches -> re-upgrade."""
    target, cleanup = _open_dialect_target(dialect, tmp_path)
    try:
        cfg = target.make_config()

        command.upgrade(cfg, "head")
        assert _version_rows(target).get(VERSION_TABLE) == [CURRENT_HEAD]

        # Idempotent re-upgrade
        command.upgrade(cfg, "head")
        assert _version_rows(target).get(VERSION_TABLE) == [CURRENT_HEAD]

        # Downgrade across both post-unification branches back to the pre-merge heads.
        command.downgrade(cfg, RUNTIME_HEAD)
        downgraded = set(_version_rows(target).get(VERSION_TABLE, []))
        assert downgraded == {CONTROL_PLANE_HEAD, RUNTIME_HEAD}, f"Unexpected post-downgrade versions on {dialect}: {downgraded}"

        # Re-upgrade back to head and confirm full ORM table set is present.
        command.upgrade(cfg, "head")
        assert _version_rows(target).get(VERSION_TABLE) == [CURRENT_HEAD]
        expected_tables = set(_full_orm_metadata().tables.keys())
        actual_tables = _table_names(target)
        assert expected_tables.issubset(actual_tables), f"Missing tables after re-upgrade on {dialect}: {sorted(expected_tables - actual_tables)}"
    finally:
        cleanup()


@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
@pytest.mark.parametrize(
    "branch_head",
    [
        "0048_extension_execution_leases",
        "fix_idx_001",
    ],
)
def test_branch_full_downgrade_to_base_and_reupgrade(dialect: str, branch_head: str, tmp_path: Path) -> None:
    """Pre-unification runtime and control-plane segments round-trip cleanly to base."""
    target, cleanup = _open_dialect_target(dialect, tmp_path)
    try:
        cfg = target.make_config()
        command.upgrade(cfg, branch_head)
        assert _version_rows(target).get(VERSION_TABLE) == [branch_head]

        command.downgrade(cfg, "base")
        assert _version_rows(target).get(VERSION_TABLE, []) == []

        command.upgrade(cfg, branch_head)
        assert _version_rows(target).get(VERSION_TABLE) == [branch_head]
    finally:
        cleanup()


@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
def test_create_all_isomorphic_to_upgrade_head(dialect: str, tmp_path: Path) -> None:
    """Fresh ``Base.metadata.create_all`` matches ``alembic upgrade head`` on both dialects."""
    fresh_target, cleanup_fresh = _open_dialect_target(dialect, tmp_path)
    upgraded_target, cleanup_upgraded = _open_dialect_target(dialect, tmp_path)
    try:
        metadata = _full_orm_metadata()

        async def _run_comparison() -> None:
            fresh_eng = _make_pg_engine(fresh_target) if dialect == "postgres" else create_async_engine(fresh_target.async_url)
            upgraded_eng = _make_pg_engine(upgraded_target) if dialect == "postgres" else create_async_engine(upgraded_target.async_url)
            try:
                async with fresh_eng.begin() as conn:
                    await conn.run_sync(metadata.create_all)
                await asyncio.to_thread(command.upgrade, upgraded_target.make_config(), "head")

                async with fresh_eng.connect() as conn:
                    fresh_tables = await conn.run_sync(_reflect_schema_sync)
                    sa_dialect = conn.dialect
                async with upgraded_eng.connect() as conn:
                    upgraded_tables = await conn.run_sync(_reflect_schema_sync)

                assert set(fresh_tables) == set(upgraded_tables), f"{dialect} table drift: only_create_all={sorted(set(fresh_tables) - set(upgraded_tables))} only_alembic={sorted(set(upgraded_tables) - set(fresh_tables))}"
                drifts: list[str] = []
                for table_name in sorted(fresh_tables):
                    f_tbl = fresh_tables[table_name]
                    u_tbl = upgraded_tables[table_name]
                    f_cols = f_tbl["columns"]
                    u_cols = u_tbl["columns"]
                    if set(f_cols) != set(u_cols):
                        drifts.append(f"{table_name} col drift: only_create_all={sorted(set(f_cols) - set(u_cols))} only_alembic={sorted(set(u_cols) - set(f_cols))}")
                    for col_name in sorted(set(f_cols) & set(u_cols)):
                        fc, uc = f_cols[col_name], u_cols[col_name]
                        if fc["nullable"] != uc["nullable"]:
                            drifts.append(f"{table_name}.{col_name}: nullable create_all={fc['nullable']} alembic={uc['nullable']}")
                        fd = _normalize_default(fc.get("default"), sa_dialect)
                        ud = _normalize_default(uc.get("default"), sa_dialect)
                        if fd != ud:
                            drifts.append(f"{table_name}.{col_name}: default create_all={fc.get('default')!r} ({fd!r}) alembic={uc.get('default')!r} ({ud!r})")
                        if not _types_match(fc.get("type"), uc.get("type"), sa_dialect):
                            drifts.append(f"{table_name}.{col_name}: type create_all={_normalize_type(fc.get('type'), sa_dialect)!r} ({fc.get('type')!r}) alembic={_normalize_type(uc.get('type'), sa_dialect)!r} ({uc.get('type')!r})")
                    if f_tbl["indexes"] != u_tbl["indexes"]:
                        only_f = {k: v for k, v in f_tbl["indexes"].items() if u_tbl["indexes"].get(k) != v}
                        only_u = {k: v for k, v in u_tbl["indexes"].items() if f_tbl["indexes"].get(k) != v}
                        drifts.append(f"{table_name} index drift: create_all={only_f} alembic={only_u}")
                    if f_tbl["unique_constraints"] != u_tbl["unique_constraints"]:
                        drifts.append(f"{table_name} unique constraint drift: create_all={f_tbl['unique_constraints']} alembic={u_tbl['unique_constraints']}")
                    if f_tbl["foreign_keys"] != u_tbl["foreign_keys"]:
                        sf = set(f_tbl["foreign_keys"])
                        su = set(u_tbl["foreign_keys"])
                        drifts.append(f"{table_name} foreign key drift: only_create_all={sorted(sf - su)} only_alembic={sorted(su - sf)}")
                assert not drifts, f"{dialect} schema drift between create_all and upgrade head ({len(drifts)}):\n  " + "\n  ".join(drifts)
            finally:
                await fresh_eng.dispose()
                await upgraded_eng.dispose()

        asyncio.run(_run_comparison())
    finally:
        cleanup_fresh()
        cleanup_upgraded()


@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
@pytest.mark.parametrize(
    "legacy_state",
    [
        "create_all_current",
        "runtime_only",
        "runtime_head_with_control_plane_ddl",
        "control_plane_only",
        "hybrid_dual_recorded",
    ],
)
def test_legacy_five_state_adoption_upgrades_to_head(dialect: str, legacy_state: str, tmp_path: Path) -> None:
    """All 5 pre-unification legacy database states converge cleanly to head."""
    target, cleanup = _open_dialect_target(dialect, tmp_path)
    try:
        cfg = target.make_config()
        metadata = _full_orm_metadata()
        sync_eng = _make_sync_engine(target)
        try:
            if legacy_state == "create_all_current":
                metadata.create_all(sync_eng)
            elif legacy_state == "runtime_only":
                command.upgrade(cfg, RUNTIME_HEAD)
                with sync_eng.begin() as conn:
                    conn.execute(text(f"DROP TABLE {VERSION_TABLE}"))
                    conn.execute(text(f"CREATE TABLE {DEERFLOW_VERSION_TABLE} (version_num VARCHAR(255) NOT NULL)"))
                    conn.execute(text(f"INSERT INTO {DEERFLOW_VERSION_TABLE} (version_num) VALUES ('{RUNTIME_HEAD}')"))
            elif legacy_state == "runtime_head_with_control_plane_ddl":
                # Authentic pre-unification state: both branches applied up to MERGE_REVISION
                # (no-op merge DDL), no alembic_version row, runtime head in deerflow_alembic_version.
                command.upgrade(cfg, MERGE_REVISION)
                with sync_eng.begin() as conn:
                    conn.execute(text(f"DROP TABLE {VERSION_TABLE}"))
                    conn.execute(text(f"CREATE TABLE {DEERFLOW_VERSION_TABLE} (version_num VARCHAR(255) NOT NULL)"))
                    conn.execute(text(f"INSERT INTO {DEERFLOW_VERSION_TABLE} (version_num) VALUES ('{RUNTIME_HEAD}')"))
            elif legacy_state == "control_plane_only":
                command.upgrade(cfg, CONTROL_PLANE_HEAD)
            elif legacy_state == "hybrid_dual_recorded":
                # Authentic dual-recorded pre-unification state: both branches applied up to
                # MERGE_REVISION, control-plane head in alembic_version, runtime head in
                # deerflow_alembic_version.
                command.upgrade(cfg, MERGE_REVISION)
                with sync_eng.begin() as conn:
                    conn.execute(text(f"DELETE FROM {VERSION_TABLE}"))
                    conn.execute(text(f"INSERT INTO {VERSION_TABLE} (version_num) VALUES ('{CONTROL_PLANE_HEAD}')"))
                    conn.execute(text(f"CREATE TABLE {DEERFLOW_VERSION_TABLE} (version_num VARCHAR(255) NOT NULL)"))
                    conn.execute(text(f"INSERT INTO {DEERFLOW_VERSION_TABLE} (version_num) VALUES ('{RUNTIME_HEAD}')"))
        finally:
            sync_eng.dispose()

        command.upgrade(cfg, "head")

        versions = _version_rows(target)
        assert versions.get(VERSION_TABLE) == [CURRENT_HEAD], f"{dialect}/{legacy_state}: {versions}"
        assert DEERFLOW_VERSION_TABLE not in versions, f"{dialect}/{legacy_state}: legacy table was not retired"
        expected_tables = set(metadata.tables.keys())
        actual_tables = _table_names(target)
        assert expected_tables.issubset(actual_tables), f"{dialect}/{legacy_state}: missing tables {sorted(expected_tables - actual_tables)}"
    finally:
        cleanup()


@pytest.mark.asyncio
async def test_async_sqlite_wal_and_fk_pragmas_enforced(tmp_path: Path) -> None:
    """Async SQLite engine enforces WAL, synchronous=NORMAL, foreign_keys=ON, busy_timeout=30000."""
    from deerflow.persistence import engine as engine_mod

    db_path = tmp_path / "wal_check.db"
    url = f"sqlite+aiosqlite:///{db_path}"
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._session_factory
    engine_mod._engine = None
    engine_mod._session_factory = None
    try:
        await engine_mod.init_engine("sqlite", url=url, sqlite_dir=str(tmp_path))
        async with engine_mod.get_session_factory()() as session:
            assert (await session.execute(text("PRAGMA journal_mode"))).scalar() == "wal"
            assert (await session.execute(text("PRAGMA foreign_keys"))).scalar() == 1
            assert (await session.execute(text("PRAGMA synchronous"))).scalar() == 1
            assert (await session.execute(text("PRAGMA busy_timeout"))).scalar() == 30000
    finally:
        await engine_mod.close_engine()
        engine_mod._engine = saved_engine
        engine_mod._session_factory = saved_factory
