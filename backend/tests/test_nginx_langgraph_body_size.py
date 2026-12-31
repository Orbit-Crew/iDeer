"""Regression coverage for issue #3952: long chat prompts through nginx's
``/api/langgraph/`` route failing with a raw HTTP 500 (or 413) before the
request ever reaches Gateway's application-level error handling.

Root cause (confirmed by a live nginx reproduction during triage, not just
config reading): nginx's defaults are unfit for a text-chat proxy route.

- ``client_max_body_size`` defaults to ``1m``, well under a long pasted
  prompt -- nginx rejects anything larger with a 413 before the body is
  even read.
- ``proxy_request_buffering`` defaults to ``on``, which spools any request
  body larger than the in-memory ``client_body_buffer_size`` (~16k) to a
  temp file (``client_body_temp``, under the nginx ``-p`` prefix) before
  proxying it upstream. On a non-root local run -- the common ``make dev``
  case, and the same class of problem already documented elsewhere in these
  same config files for *response* buffering -- that temp directory can be
  unwritable, which makes nginx fail the request with a raw
  "500 Internal Server Error" page and a "Permission denied" line in the
  error log, matching the reporter's exact symptom (nginx error page, no
  DeerFlow JSON/SSE error) and reproduced independently while diagnosing
  this issue.

The uploads location (``/api/threads/{id}/uploads``) already carries both
settings for file uploads. This locks the same settings onto
``/api/langgraph/`` for chat prompts, sized for text rather than binary
uploads (see the range check below), across all three places this nginx
config is maintained: the Docker production config, the local-dev config
used by ``make dev``, and the Kubernetes/Helm ConfigMap template.
"""

from __future__ import annotations

import pytest
from support.nginx_conf import NGINX_CONFIGS
from support.nginx_conf import extract_location_block as _extract_location_block
from support.nginx_conf import iter_proxied_locations as _iter_proxied_locations
from support.nginx_conf import parse_body_size_bytes as _parse_body_size_bytes
from support.nginx_conf import parse_read_timeout_seconds as _parse_read_timeout_seconds
from support.nginx_conf import read_config as _read


def _extract_upstream_block(content: str, upstream_name: str) -> str:
    """Return the single ``upstream <name> { ... }`` block via brace matching."""
    import re

    match = re.search(r"upstream\s+" + re.escape(upstream_name) + r"\s*\{", content)
    assert match, f"could not find `upstream {upstream_name}` block"
    start = match.end() - 1
    depth = 0
    for i, ch in enumerate(content[start:], start=start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return content[start : i + 1]
    raise AssertionError(f"unbalanced braces in `upstream {upstream_name}` block")


# Text prompts never carry binary file attachments (those go through the
# dedicated uploads route), so the ceiling here is intentionally well below
# the uploads route's 100M -- generous for even a very long pasted document,
# while avoiding needlessly letting one chat request force Gateway to buffer
# and JSON-parse an arbitrarily large body in memory.
_MIN_EXPECTED_BODY_SIZE_BYTES = 5 * 1024 * 1024
_MAX_EXPECTED_BODY_SIZE_BYTES = 100 * 1024 * 1024

# The read timeout /api/langgraph/ already allows for a model-bound request.
_MIN_BLOCKING_READ_TIMEOUT_SECONDS = 600


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_langgraph_route_disables_request_buffering(path):
    content = _read(path)
    block = _extract_location_block(content, "/api/langgraph/")

    assert "proxy_request_buffering off;" in block, (
        f"{path}: /api/langgraph/ does not disable request buffering, so nginx "
        "spools long chat-prompt request bodies to a temp file before proxying "
        "them to Gateway, which can 500 with a permission error on non-root "
        "local runs -- see issue #3952"
    )


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_langgraph_route_raises_body_size_limit_for_text_prompts(path):
    content = _read(path)
    block = _extract_location_block(content, "/api/langgraph/")

    size_bytes = _parse_body_size_bytes(block)

    assert _MIN_EXPECTED_BODY_SIZE_BYTES <= size_bytes <= _MAX_EXPECTED_BODY_SIZE_BYTES, (
        f"{path}: /api/langgraph/ client_max_body_size is {size_bytes} bytes, "
        f"expected between {_MIN_EXPECTED_BODY_SIZE_BYTES} and "
        f"{_MAX_EXPECTED_BODY_SIZE_BYTES} bytes -- comfortably above nginx's 1m "
        "default (the actual bug) but below the uploads route's 100M, since "
        "this route only ever carries JSON chat text, never binary files"
    )


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_uploads_route_still_has_its_own_body_size_settings(path):
    """Non-regression guard: confirms the extraction helper is precise (the
    uploads location has both directives with its own, larger value) and that
    fixing the langgraph route does not accidentally touch the upload route's
    existing configuration."""
    content = _read(path)
    block = _extract_location_block(content, r"~ ^/api/threads/[^/]+/uploads")

    assert "client_max_body_size 100M;" in block
    assert "proxy_request_buffering off;" in block


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_threads_route_outlasts_blocking_gateway_calls(path):
    """The browser calls ``/api/threads/*`` directly, not through
    ``/api/langgraph/``. Routes such as ``/compact`` and ``/suggestions`` hold
    the response open for a whole model call, and ``/runs/wait`` for a whole
    run. Under nginx's 60s default the client gets a 504 mid-work: the
    compaction still commits behind the failed request, and ``/runs/wait``
    cancels its run on the disconnect."""
    content = _read(path)
    block = _extract_location_block(content, "~ ^/api/threads")

    timeout_seconds = _parse_read_timeout_seconds(block)

    assert timeout_seconds >= _MIN_BLOCKING_READ_TIMEOUT_SECONDS, f"{path}: the generic /api/threads location allows {timeout_seconds}s, expected at least {_MIN_BLOCKING_READ_TIMEOUT_SECONDS}s like /api/langgraph/"


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_api_catchall_outlasts_blocking_gateway_calls(path):
    """The routes that wait on Gateway are not all under ``/api/threads``.
    The stateless ``POST /api/runs/wait`` blocks on the same
    ``wait_for_run_completion`` and cancels its run when the client
    disconnects, and the composer's ``POST /api/input-polish`` waits for a
    one-shot model call. Both fall through to this catch-all, so it needs the
    same read timeout as the thread routes."""
    content = _read(path)
    block = _extract_location_block(content, "/api/")

    timeout_seconds = _parse_read_timeout_seconds(block)

    assert timeout_seconds >= _MIN_BLOCKING_READ_TIMEOUT_SECONDS, f"{path}: the /api/ catch-all allows {timeout_seconds}s, expected at least {_MIN_BLOCKING_READ_TIMEOUT_SECONDS}s like /api/langgraph/ and /api/threads"


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_skills_upload_route_allows_archive_plus_multipart_framing(path):
    """The upload route must stream archives and allow slow validation."""
    content = _read(path)
    block = _extract_location_block(content, "= /api/skills/install/upload")

    assert "client_max_body_size 101M;" in block
    assert "proxy_request_buffering off;" in block
    assert "proxy_read_timeout 600s;" in block


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_skills_prefix_outlasts_the_llm_security_scan(path):
    """Installing a ``.skill`` archive runs one LLM security scan per file in
    it, and editing or rolling back a custom skill runs one more; none of them
    sets an application-level timeout. The upload endpoint above already gets
    600s, but ``POST /api/skills/install`` and the custom-skill writes land
    here, so this prefix needs it too."""
    content = _read(path)
    block = _extract_location_block(content, "/api/skills")

    timeout_seconds = _parse_read_timeout_seconds(block)

    assert timeout_seconds >= _MIN_BLOCKING_READ_TIMEOUT_SECONDS, f"{path}: /api/skills allows {timeout_seconds}s, expected at least {_MIN_BLOCKING_READ_TIMEOUT_SECONDS}s like its own /api/skills/install/upload endpoint"


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_skills_prefix_keeps_default_request_body_policy(path):
    """Large bodies must be allowed only on the admin upload endpoint."""
    content = _read(path)
    block = _extract_location_block(content, "/api/skills")

    assert "client_max_body_size" not in block
    assert "proxy_request_buffering" not in block


# ---------------------------------------------------------------------------
# P0-7.4 (S8a/S8b): worker concurrency, upstream keepalive, /api/ streaming.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_worker_processes_auto_and_high_worker_connections(path):
    """Every maintained nginx config must scale workers and connections.

    A single worker with ``worker_connections 1024;`` caps the whole
    public entry under concurrent streaming traffic.
    """
    content = _read(path)

    assert "worker_processes auto;" in content, f"{path}: missing `worker_processes auto;`"
    assert "worker_connections 8192;" in content, f"{path}: missing `worker_connections 8192;`"
    assert "worker_connections 1024;" not in content, f"{path}: stale `worker_connections 1024;` still present"


def _extract_map_block(content: str, source: str, target: str) -> str:
    """Return the single ``map <source> <target> { ... }`` block via brace matching."""
    import re

    match = re.search(r"map\s+" + re.escape(source) + r"\s+" + re.escape(target) + r"\s*\{", content)
    assert match, f"could not find `map {source} {target}` block"
    start = match.end() - 1
    depth = 0
    for i, ch in enumerate(content[start:], start=start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return content[start : i + 1]
    raise AssertionError(f"unbalanced braces in `map {source} {target}` block")


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_connection_upgrade_map_clears_connection_for_non_upgrades(path):
    """Non-upgrade requests must send an empty ``Connection`` so keepalive works.

    ``location /`` is the only location proxying to the frontend upstream and
    sends ``proxy_set_header Connection $connection_upgrade;``. Mapping the
    empty ``$http_upgrade`` case to ``close`` makes every normal request send
    ``Connection: close``, defeating ``keepalive 64;`` on the frontend pool.
    The empty case must map to an empty string; upgrades still hit
    ``default upgrade;``.
    """
    content = _read(path)
    block = _extract_map_block(content, "$http_upgrade", "$connection_upgrade")

    assert "default upgrade;" in block, f"{path}: $connection_upgrade map must keep `default upgrade;` for WebSocket upgrades"
    assert "'' '';" in block, f"{path}: $connection_upgrade map must map empty $http_upgrade to '' (empty Connection) so frontend keepalive is reused"
    assert "'' close;" not in block, f"{path}: stale `'' close;` in $connection_upgrade map defeats keepalive 64 on the frontend upstream"


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_gateway_and_frontend_upstreams_use_keepalive_64(path):
    """Upstream connection pools must hold 64 idle connections."""
    content = _read(path)

    assert content.count("keepalive 64;") >= 2, f"{path}: expected `keepalive 64;` on at least the gateway and frontend upstreams, found {content.count('keepalive 64;')}"
    assert "keepalive 32;" not in content, f"{path}: stale `keepalive 32;` still present"


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_api_catchall_has_streaming_timeouts_and_no_buffering(path):
    """``/api/`` covers ``/api/runs/stream`` and ``/api/runs/wait``.

    Without the full streaming set, long waits are cut at nginx defaults
    and upstream responses are buffered instead of streamed.
    """
    content = _read(path)
    block = _extract_location_block(content, "/api/")

    assert "proxy_http_version 1.1;" in block, f"{path}: /api/ missing `proxy_http_version 1.1;`"
    assert 'proxy_set_header Connection "";' in block, f'{path}: /api/ missing `proxy_set_header Connection "";`'
    assert "proxy_set_header X-Accel-Buffering no;" in block, f"{path}: /api/ missing `X-Accel-Buffering no;`"
    assert "proxy_connect_timeout 600s;" in block, f"{path}: /api/ missing `proxy_connect_timeout 600s;`"
    assert "proxy_send_timeout 600s;" in block, f"{path}: /api/ missing `proxy_send_timeout 600s;`"
    assert "proxy_read_timeout 600s;" in block, f"{path}: /api/ missing `proxy_read_timeout 600s;`"


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_non_upgrade_proxied_locations_enable_upstream_keepalive(path):
    """Keepalive only takes effect on HTTP/1.1 with an empty Connection header.

    Without ``proxy_set_header Connection \"\";`` nginx closes the upstream
    connection after each request, defeating the upstream keepalive pool.
    WebSocket upgrade locations are exempt: they must forward the upgrade.
    """
    content = _read(path)

    for selector, block in _iter_proxied_locations(content):
        if "Upgrade $http_upgrade" in block:
            continue
        assert "proxy_http_version 1.1;" in block, f"{path}: location {selector} missing `proxy_http_version 1.1;`"
        assert 'proxy_set_header Connection "";' in block or "proxy_set_header Connection '';" in block, f"{path}: non-upgrade location {selector} missing empty `Connection` header for upstream keepalive"


def test_docker_nginx_upstreams_resolve_dynamically_with_keepalive():
    """Docker nginx: static upstreams with request-time DNS resolution.

    ``zone`` + ``server ... resolve`` (nginx >= 1.27.3, image pins
    1.31.2) keeps container IP changes from pinning stale upstream
    addresses, while the static upstream name keeps ``keepalive`` active.
    """
    content = _read("docker/nginx/nginx.conf")

    gateway = _extract_upstream_block(content, "gateway_upstream")
    assert "zone gateway_zone 64k;" in gateway
    assert "server gateway:8001 resolve;" in gateway
    assert "keepalive 64;" in gateway

    frontend = _extract_upstream_block(content, "frontend_upstream")
    assert "zone frontend_zone 64k;" in frontend
    assert "server frontend:3000 resolve;" in frontend
    assert "keepalive 64;" in frontend

    assert "resolver 127.0.0.11 valid=10s ipv6=off;" in content
    # Static upstream names, not variables, so keepalive applies.
    assert "proxy_pass http://gateway_upstream;" in content
    assert "proxy_pass http://frontend_upstream;" in content
    assert "proxy_pass http://$gateway_upstream;" not in content
    assert "proxy_pass http://$frontend_upstream;" not in content


def test_docker_nginx_provisioner_stays_variable_based():
    """Provisioner may be absent at nginx startup, so it must not be a
    statically resolved upstream that would fail config parsing."""
    import re

    content = _read("docker/nginx/nginx.conf")

    assert not re.search(r"^\s*upstream\s+provisioner", content, re.MULTILINE), "provisioner must not be a static upstream block"
    assert "set $provisioner_upstream provisioner:8002;" in content
    assert "proxy_pass http://$provisioner_upstream;" in content
