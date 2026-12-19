"""The domain-error to HTTP-status mapping shared by the /api/resources routers.

T3 adds ``ResourceRuntimeError -> 400``: deterministic rejections of invalid
resource content (a malformed agent config, credential fields, a suspended or
tampered runtime state) are client-visible 400s instead of opaque 500s. The
anchors below pin the neighbouring statuses so the new clause cannot shadow
or be shadowed by an existing translation.

``PublishedResourceReadError`` subclasses ``ResourceRuntimeError`` but marks a
failure to read an already-stored published resource — a server-side storage
problem, not a client content mistake — so it maps to 500. The anchor below
must be matched before the base 400 clause, pinning the subclass ordering.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.agentplatform.knowledge.provider import KnowledgeProviderUnavailable
from app.agentplatform.resource_runtime import PublishedResourceReadError, ResourceRuntimeError, StorageConflict, StorageValidationError
from app.agentplatform.resource_service import (
    ResourceApprovalRequired,
    ResourceConflict,
    ResourceNotFound,
    ResourcePermissionDenied,
)
from app.gateway.knowledge_seam import translate_resource_errors


def _raising_handler(exc: Exception):
    @translate_resource_errors
    async def handler() -> None:
        raise exc

    return handler


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exc", "expected_status"),
    [
        (ResourceRuntimeError("Agent config is invalid: bad yaml"), 400),
        (ResourceRuntimeError("Agent definition contains credential fields"), 400),
        (PublishedResourceReadError("Published agent source is unreadable"), 500),
        (StorageValidationError("Skill package exceeds size limit"), 400),
        (ValueError("bad input"), 400),
        (ResourceNotFound("resource missing"), 404),
        (ResourcePermissionDenied("denied"), 403),
        (ResourceConflict("conflict"), 409),
        (ResourceApprovalRequired("approval needed"), 409),
        (StorageConflict("stored conflict"), 409),
        (KnowledgeProviderUnavailable("provider down"), 503),
    ],
)
async def test_domain_errors_map_to_http_statuses(exc: Exception, expected_status: int) -> None:
    with pytest.raises(HTTPException) as caught:
        await _raising_handler(exc)()
    assert caught.value.status_code == expected_status
    assert str(exc) in str(caught.value.detail)
