"""Response headers shared by every Server-Sent Events endpoint.

``no-transform`` tells compressing proxies (for example the Next.js rewrite
proxy used by ``pnpm start``) not to gzip the body. A compressing proxy has to
buffer a stream before it can emit compressed blocks, so without it SSE frames
reach the browser in bursts instead of as they are produced.
``X-Accel-Buffering: no`` does the same for nginx.
"""

from __future__ import annotations

SSE_CACHE_CONTROL = "no-cache, no-transform"


def sse_response_headers(*, content_location: str | None = None, location: str | None = None) -> dict[str, str]:
    """Return the headers for an SSE streaming response.

    ``content_location`` is set only by the routes that create a run, so the
    LangGraph SDK can read the run id from it. ``location`` is the
    ``apiUrl``-relative resume URL (``/threads/.../stream``) the SDK uses to
    rejoin the stream; it must not carry the ``/api`` prefix.
    """
    headers = {
        "Cache-Control": SSE_CACHE_CONTROL,
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    if content_location is not None:
        headers["Content-Location"] = content_location
    if location is not None:
        headers["Location"] = location
    return headers
