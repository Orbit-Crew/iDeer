import type { NextRequest } from "next/server";

import { MEMORY_BACKEND_BASE_URL, proxyMemoryRequest } from "../_shared";

const MEMORY_PROXY_PREFIX = "/api/memory/";

/**
 * Only plain path segments may reach the gateway. Next.js decodes dynamic
 * segments before routing, so a raw join would let "." / ".." (or percent
 * forms that normalize to them) escape the memory prefix inside `new URL`.
 */
function isSafeMemoryPathSegment(segment: string): boolean {
  return (
    segment.length > 0 &&
    segment !== "." &&
    segment !== ".." &&
    !/[/\\%?#]/.test(segment)
  );
}

function buildBackendUrl(
  request: NextRequest,
  pathSegments: string[],
): URL | null {
  if (!pathSegments.every(isSafeMemoryPathSegment)) {
    return null;
  }

  const url = new URL(
    `${MEMORY_PROXY_PREFIX}${pathSegments.map(encodeURIComponent).join("/")}`,
    MEMORY_BACKEND_BASE_URL,
  );
  // Query parameters are forwarded like upstream's proxy; the path prefix
  // guard above stays in force for the pathname only.
  url.search = request.nextUrl.search;

  // Defense in depth: URL normalization must never escape the memory prefix.
  if (!url.pathname.startsWith(MEMORY_PROXY_PREFIX)) {
    return null;
  }

  return url;
}

async function proxyRequest(request: NextRequest, pathSegments: string[]) {
  const backendUrl = buildBackendUrl(request, pathSegments);
  if (!backendUrl) {
    return new Response(null, { status: 404 });
  }

  return proxyMemoryRequest(request, backendUrl);
}

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, (await params).path);
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, (await params).path);
}

export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, (await params).path);
}

export async function PATCH(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, (await params).path);
}
