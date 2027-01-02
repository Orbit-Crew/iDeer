"""Tests for P1-02 pool defaults and checkpointer pool passthrough."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from deerflow.config.database_config import DatabaseConfig
from deerflow.persistence.engine import init_engine
from deerflow.runtime.checkpointer.async_provider import _build_postgres_pool


def test_defaults_pool_size_and_checkpointer_pool():
    config = DatabaseConfig()
    assert config.pool_size == 20
    assert config.checkpointer_pool_min_size == 4
    assert config.checkpointer_pool_max_size == 24


def test_explicit_pool_size_wins_over_default():
    assert DatabaseConfig(pool_size=7).pool_size == 7
    assert DatabaseConfig.model_validate({"pool_size": 3}).pool_size == 3


def test_explicit_checkpointer_pool_max_wins_over_default():
    config = DatabaseConfig(checkpointer_pool_max_size=32, checkpointer_pool_min_size=2)
    assert config.checkpointer_pool_max_size == 32
    assert config.checkpointer_pool_min_size == 2


def test_checkpointer_pool_min_greater_than_max_rejected():
    with pytest.raises(ValidationError):
        DatabaseConfig(checkpointer_pool_min_size=25, checkpointer_pool_max_size=24)


def test_checkpointer_pool_bool_rejected():
    with pytest.raises(ValidationError):
        DatabaseConfig(checkpointer_pool_max_size=True)  # type: ignore[arg-type]


def test_init_engine_default_pool_size_is_20():
    import inspect

    assert inspect.signature(init_engine).parameters["pool_size"].default == 20


def test_build_postgres_pool_defaults_min_4_max_24():
    fake_pool_cls = MagicMock()
    fake_psycopg = MagicMock()
    fake_psycopg_pool = MagicMock()
    fake_psycopg_pool.AsyncConnectionPool = fake_pool_cls
    with patch.dict(
        "sys.modules",
        {
            "psycopg": fake_psycopg,
            "psycopg.rows": fake_psycopg.rows,
            "psycopg_pool": fake_psycopg_pool,
        },
    ):
        _build_postgres_pool("postgresql://localhost/db")
    _, kwargs = fake_pool_cls.call_args
    assert kwargs["min_size"] == 4
    assert kwargs["max_size"] == 24


def test_build_postgres_pool_passes_explicit_sizes():
    fake_pool_cls = MagicMock()
    fake_psycopg = MagicMock()
    fake_psycopg_pool = MagicMock()
    fake_psycopg_pool.AsyncConnectionPool = fake_pool_cls
    with patch.dict(
        "sys.modules",
        {
            "psycopg": fake_psycopg,
            "psycopg.rows": fake_psycopg.rows,
            "psycopg_pool": fake_psycopg_pool,
        },
    ):
        _build_postgres_pool("postgresql://localhost/db", min_size=2, max_size=32)
    _, kwargs = fake_pool_cls.call_args
    assert kwargs["min_size"] == 2
    assert kwargs["max_size"] == 32
