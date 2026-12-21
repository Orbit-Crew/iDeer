"""Regression tests for mounting the channel connections router on the real Gateway app.

Router-level tests include ``channel_connections.router`` on a bare app, so
they cannot catch the router missing from ``create_app()``. These tests
exercise the real Gateway composition and authentication stack instead.
"""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

pytestmark = pytest.mark.no_auto_user

_CHANNEL_CONNECTION_ROUTES = {
    "/api/channels/providers",
    "/api/channels/connections",
    "/api/channels/connections/{connection_id}",
    "/api/channels/{provider}/connect",
    "/api/channels/{provider}/runtime-config",
}


def test_real_gateway_mounts_channel_connection_routes(isolated_app) -> None:
    """Every route owned by channel_connections.router must be mounted on the real app."""
    paths = {route.path for route in isolated_app.routes}
    missing = _CHANNEL_CONNECTION_ROUTES - paths
    assert not missing, f"Gateway app is missing channel connection routes: {sorted(missing)}"


def test_real_gateway_serves_channel_endpoints_after_auth(isolated_app, monkeypatch) -> None:
    """Authenticated GETs return the default disabled/empty payloads, not 404."""
    monkeypatch.delenv("DEER_FLOW_AUTH_DISABLED", raising=False)
    with TestClient(isolated_app) as client:
        unauthorized = client.get("/api/channels/providers")
        assert unauthorized.status_code == 401, unauthorized.text

        registered = client.post(
            "/api/v1/auth/register",
            json={"email": "channel-providers@example.com", "password": "very-strong-password-123"},
        )
        assert registered.status_code == 201, registered.text

        providers = client.get("/api/channels/providers")
        assert providers.status_code == 200, providers.text
        assert providers.json() == {"enabled": False, "providers": []}

        connections = client.get("/api/channels/connections")
        assert connections.status_code == 200, connections.text
        assert connections.json() == {"connections": []}
