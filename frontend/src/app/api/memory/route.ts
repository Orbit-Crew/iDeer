import type { NextRequest } from "next/server";

const BACKEND_BASE_URL =
  process.env.IDEER_INTERNAL_GATEWAY_BASE_URL ??
  process.env.NEXT_PUBLIC_BACKEND_BASE_URL ??
  "http://127.0.0.1:8001";

const FORWARDED_REQUEST_HEADERS = [
  "cookie",
  "authorization",
  "content-type",
  "x-csrf-token",
  "x-trace-id",
  "accept",
] as const;

const STRIPPED_RESPONSE_HEADERS = [
  "transfer-encoding",
  "content-encoding",
  "content-length",
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "upgrade",
] as const;

const PROXY_TIMEOUT_MS = 15_000;

function buildBackendUrl(request: NextRequest, pathname: string) {
  const url = new URL(pathname, BACKEND_BASE_URL);
  url.search = request.nextUrl.search;
  return url;
}

function buildForwardedRequestHeaders(source: Headers): Headers {
  const headers = new Headers();
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = source.get(name);
    if (value !== null) {
      headers.set(name, value);
    }
  }
  return headers;
}

function buildSafeResponseHeaders(source: Headers): Headers {
  const headers = new Headers(source);
  const connectionHeader = source.get("connection");
  if (connectionHeader) {
    for (const token of connectionHeader.split(",")) {
      const trimmed = token.trim();
      if (trimmed) {
        headers.delete(trimmed);
      }
    }
  }
  for (const name of STRIPPED_RESPONSE_HEADERS) {
    headers.delete(name);
  }
  return headers;
}

async function proxyRequest(request: NextRequest, pathname: string) {
  const headers = buildForwardedRequestHeaders(request.headers);

  const hasBody = !["GET", "HEAD"].includes(request.method);
  const response = await fetch(buildBackendUrl(request, pathname), {
    method: request.method,
    headers,
    body: hasBody ? await request.arrayBuffer() : undefined,
    signal: AbortSignal.timeout(PROXY_TIMEOUT_MS),
  });

  const body = await response.arrayBuffer();
  return new Response(body, {
    status: response.status,
    headers: buildSafeResponseHeaders(response.headers),
  });
}

export async function GET(request: NextRequest) {
  return proxyRequest(request, "/api/memory");
}

export async function DELETE(request: NextRequest) {
  return proxyRequest(request, "/api/memory");
}
