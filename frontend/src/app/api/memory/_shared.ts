import type { NextRequest } from "next/server";

export const MEMORY_BACKEND_BASE_URL =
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

export function buildForwardedRequestHeaders(source: Headers): Headers {
  const headers = new Headers();
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = source.get(name);
    if (value !== null) {
      headers.set(name, value);
    }
  }
  return headers;
}

export function buildSafeResponseHeaders(source: Headers): Headers {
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

export async function proxyMemoryRequest(
  request: NextRequest,
  backendUrl: URL,
): Promise<Response> {
  const headers = buildForwardedRequestHeaders(request.headers);
  const hasBody = !["GET", "HEAD"].includes(request.method);
  const timeoutSignal = AbortSignal.timeout(PROXY_TIMEOUT_MS);
  const requestSignal = (request as { signal?: AbortSignal }).signal;
  const signal =
    requestSignal && typeof AbortSignal.any === "function"
      ? AbortSignal.any([requestSignal, timeoutSignal])
      : timeoutSignal;
  try {
    const response = await fetch(backendUrl, {
      method: request.method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      signal,
    });

    const body = await response.arrayBuffer();
    return new Response(body, {
      status: response.status,
      headers: buildSafeResponseHeaders(response.headers),
    });
  } catch (error) {
    if (timeoutSignal.aborted) {
      return Response.json(
        { detail: "Memory backend request timed out." },
        { status: 504 },
      );
    }
    throw error;
  }
}
