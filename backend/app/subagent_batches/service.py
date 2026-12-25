"""Gateway composition of the harness durable subagent batch service.

Binds the A1 canonical Run fail-closed tool scope around each batch item's
actual execution (item 47): durable items run in background tasks created
outside the canonical Run context and carry no Run knowledge scope in their
persisted ``execution_spec``, so every item — including old pending rows — must
fail closed (empty ``KnowledgeScope``, no ``knowledge_search``). Binding here
covers both the Gateway poller and direct ``run_once`` calls while leaving the
harness service free of app-layer imports.
"""

from __future__ import annotations

from typing import Any

from app.agentplatform.tool_adapter import bind_canonical_run_subagent_scope
from deerflow.subagents.batch_service import SubagentBatchService as _HarnessSubagentBatchService


class SubagentBatchService(_HarnessSubagentBatchService):
    """Harness batch service with the canonical Run fail-closed scope bound."""

    async def _execute_item(self, item: dict[str, Any], *, lease_owner: str) -> None:
        with bind_canonical_run_subagent_scope():
            await super()._execute_item(item, lease_owner=lease_owner)
