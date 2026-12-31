"""Managed model error codes must survive the HTTP exception envelope.

``managed_models`` raises ``422`` dict details with ``invalid_model`` and
``model_key_or_capabilities``; the frontend reads ``detail.code``. Both codes
must keep ``detail`` a dict on the ``include_auth_details=False`` and
``True`` paths, without leaking credentials, and legacy ``401``/``409``
string output must be unchanged.
"""

import json

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.gateway.app import _http_exception_payload, register_exception_handlers

# Production-shaped details from managed_models.py:34,91 (latter via ManagedModelInputError).
MANAGED_MODEL_DETAILS = {
    "invalid_model": {"code": "invalid_model", "message": "Invalid model configuration; check provider, model ID and capability fields"},
    "model_key_or_capabilities": {"code": "model_key_or_capabilities", "message": "This provider requires an API key; enter a key or disable the model"},
}


@pytest.mark.parametrize("code", sorted(MANAGED_MODEL_DETAILS))
@pytest.mark.parametrize("include_auth_details", [False, True])
def test_managed_model_error_code_keeps_structured_detail(code, include_auth_details):
    detail = MANAGED_MODEL_DETAILS[code]

    payload = _http_exception_payload(HTTPException(status_code=422, detail=detail), include_auth_details=include_auth_details)

    assert isinstance(payload["detail"], dict)
    assert payload["detail"] == detail
    assert payload["detail"]["code"] == code
    assert payload["error"]["message"] == detail["message"]
    assert payload["success"] is False
    assert payload["data"] is None


@pytest.mark.parametrize("code", sorted(MANAGED_MODEL_DETAILS))
def test_managed_model_error_code_payload_does_not_leak_secrets(code):
    payload = _http_exception_payload(HTTPException(status_code=422, detail=MANAGED_MODEL_DETAILS[code]))

    serialized = json.dumps(payload)
    assert "api_key" not in serialized
    assert "sk-" not in serialized
    assert "base_url" not in serialized
    assert "draft" not in serialized.lower()


@pytest.mark.parametrize(
    ("status_code", "detail"),
    [
        (401, "Incorrect email or password"),
        (409, "Model changed or already exists; reload before saving"),
        (409, "This model name is reserved by config.yaml"),
    ],
)
def test_string_error_details_keep_legacy_envelope(status_code, detail):
    payload = _http_exception_payload(HTTPException(status_code=status_code, detail=detail))

    assert payload == {
        "success": False,
        "data": None,
        "error": {"code": "INTERNAL_ERROR", "message": detail},
        "detail": detail,
    }


@pytest.fixture()
def managed_model_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    for code, detail in MANAGED_MODEL_DETAILS.items():

        @app.get(f"/managed-model-error/{code}")
        async def _raise(code=code, detail=detail):
            raise HTTPException(status_code=422, detail=detail)

    return app


@pytest.mark.asyncio
@pytest.mark.parametrize("code", sorted(MANAGED_MODEL_DETAILS))
async def test_http_exception_handler_preserves_managed_model_error_code(managed_model_app, code):
    transport = ASGITransport(app=managed_model_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(f"/managed-model-error/{code}")

    assert response.status_code == 422
    payload = response.json()
    assert isinstance(payload["detail"], dict)
    assert payload["detail"] == MANAGED_MODEL_DETAILS[code]
    assert payload["detail"]["code"] == code
    assert "api_key" not in response.text
    assert "sk-" not in response.text
