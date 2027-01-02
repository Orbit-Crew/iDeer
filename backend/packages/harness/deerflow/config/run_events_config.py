"""Run event storage configuration.

Controls where run events (messages + execution traces) are persisted.

Backends:
- memory: In-memory storage, data lost on restart. Suitable for
  development and testing.
- db: SQL database via SQLAlchemy ORM. Provides full query capability.
  Suitable for production deployments.
- jsonl: Append-only JSONL files. Lightweight alternative for
  single-node deployments that need persistence without a database.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from deerflow.config._boolean_guards import reject_boolean


class RunEventsConfig(BaseModel):
    backend: Literal["memory", "db", "jsonl"] = Field(
        default="db",
        description=(
            "Storage backend for run events. 'db' (default) for production SQL persistence (falls back to 'memory' when database.backend='memory'), 'memory' for in-memory development, 'jsonl' for lightweight single-node persistence."
        ),
    )
    max_trace_content: int = Field(
        default=10240,
        ge=1,
        description="Maximum trace content size in bytes before truncation (db backend only).",
    )

    @field_validator("max_trace_content", mode="before")
    @classmethod
    def _reject_boolean_max_trace_content(cls, value: object, info: ValidationInfo) -> object:
        return reject_boolean(value, info, kind="an integer")

    track_token_usage: bool = Field(
        default=True,
        description="Whether RunJournal should accumulate token counts to RunRow.",
    )

    def resolve_backend(self, database_backend: str | None = None) -> Literal["memory", "db", "jsonl"]:
        """Return the effective backend, falling back from 'db' to 'memory' when database.backend == 'memory'."""
        if self.backend == "db" and database_backend == "memory":
            return "memory"
        return self.backend


def resolve_run_events_backend(
    config: RunEventsConfig | None,
    *,
    database_backend: str | None = None,
) -> Literal["memory", "db", "jsonl"]:
    """Resolve effective run_events backend given an optional config and database backend."""
    if config is None:
        return "memory"
    return config.resolve_backend(database_backend)
