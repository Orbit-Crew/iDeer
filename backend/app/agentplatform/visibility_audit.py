"""Audit row builders for visibility application lifecycle transitions.

Manual review/withdraw audit rows are written post-commit by the Gateway
adapter (``app.gateway.audit``).  Auto-withdraw paths triggered inside the
resource lifecycle (archive, suspend, reduction, ownership transfer, deletion
governance, user deletion) run in the caller's transaction, so they add the
same ``visibility_application_withdrawn`` audit row to that session and commit
atomically with the withdrawal.
"""

from __future__ import annotations

import json
import uuid

from app.agentplatform.audit_model import AuditLog


def build_visibility_withdrawal_audit_row(
    *,
    actor_id: str,
    application_id: str,
    resource_type: str,
    resource_id: str | None,
    canonical_resource_id: str | None = None,
    trigger: str | None = None,
) -> AuditLog:
    """Build the ``visibility_application_withdrawn`` row for one application.

    Mirrors the detail contract of ``record_visibility_withdrawal_audit`` so
    manual and automatic withdrawals share one audit shape; ``trigger`` names
    the lifecycle transition that caused an automatic withdrawal.
    """

    target_resource_id = canonical_resource_id or resource_id
    detail: dict[str, object] = {
        "application_id": application_id,
        "resource_type": resource_type,
        "resource_id": target_resource_id,
        "status": "withdrawn",
    }
    if trigger is not None:
        detail["trigger"] = trigger
    return AuditLog(
        id=uuid.uuid4().hex,
        actor_id=actor_id,
        action="visibility_application_withdrawn",
        resource_type=resource_type,
        resource_id=target_resource_id,
        detail=json.dumps(detail, ensure_ascii=False),
    )
