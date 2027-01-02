import type { NextRequest } from "next/server";

import { MEMORY_BACKEND_BASE_URL, proxyMemoryRequest } from "./_shared";

function buildBackendUrl(request: NextRequest, pathname: string) {
  const url = new URL(pathname, MEMORY_BACKEND_BASE_URL);
  url.search = request.nextUrl.search;
  return url;
}

export async function GET(request: NextRequest) {
  return proxyMemoryRequest(request, buildBackendUrl(request, "/api/memory"));
}

export async function DELETE(request: NextRequest) {
  return proxyMemoryRequest(request, buildBackendUrl(request, "/api/memory"));
}
