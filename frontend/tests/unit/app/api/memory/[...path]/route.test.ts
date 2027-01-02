import { afterAll, beforeEach, describe, expect, test, vi } from "vitest";

vi.hoisted(() => {
  vi.stubEnv(
    "IDEER_INTERNAL_GATEWAY_BASE_URL",
    "http://internal-gateway.test:9123",
  );
  vi.stubEnv("NEXT_PUBLIC_BACKEND_BASE_URL", "http://public-gateway.test:8123");
});

const mockFetch = vi.fn();
global.fetch = mockFetch;

vi.mock("next/server", () => ({
  NextRequest: class {},
  NextResponse: class {
    static json(data: unknown, init?: { status?: number }) {
      return { json: () => data, status: init?.status ?? 200 };
    }
  },
}));

import { GET, POST, DELETE, PATCH } from "@/app/api/memory/[...path]/route";

afterAll(() => {
  vi.unstubAllEnvs();
});

function createRequest(
  method = "GET",
  search = "",
  extraHeaders: Record<string, string> = {},
  signal: AbortSignal = new AbortController().signal,
) {
  const headers = new Headers({
    host: "localhost:3000",
    connection: "keep-alive",
    "content-length": "0",
    ...extraHeaders,
  });
  return {
    method,
    headers,
    nextUrl: { search },
    signal,
    arrayBuffer: () => Promise.resolve(new ArrayBuffer(0)),
  } as unknown as import("next/server").NextRequest;
}

const mockParams = { params: Promise.resolve({ path: ["facts"] }) };

describe("memory catch-all API route", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test("GET proxies to /api/memory/facts", async () => {
    const mockResponse = new Response(JSON.stringify({ facts: [] }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await GET(createRequest("GET"), mockParams);

    expect(mockFetch).toHaveBeenCalledOnce();
    const [url, options] = mockFetch.mock.calls[0]!;
    expect(url.toString()).toBe(
      "http://internal-gateway.test:9123/api/memory/facts",
    );
    expect(options.method).toBe("GET");
  });

  test("POST proxies to /api/memory/facts", async () => {
    const mockResponse = new Response(JSON.stringify({ ok: true }), {
      status: 200,
    });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await POST(createRequest("POST"), mockParams);

    const [url, options] = mockFetch.mock.calls[0]!;
    expect(url.toString()).toContain("/api/memory/facts");
    expect(options.method).toBe("POST");
  });

  test("DELETE proxies to /api/memory/facts", async () => {
    const mockResponse = new Response(JSON.stringify({ deleted: true }), {
      status: 200,
    });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await DELETE(createRequest("DELETE"), mockParams);

    const [url, options] = mockFetch.mock.calls[0]!;
    expect(url.toString()).toContain("/api/memory/facts");
    expect(options.method).toBe("DELETE");
  });

  test("PATCH proxies to /api/memory/facts", async () => {
    const mockResponse = new Response(JSON.stringify({ updated: true }), {
      status: 200,
    });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await PATCH(createRequest("PATCH"), mockParams);

    const [url, options] = mockFetch.mock.calls[0]!;
    expect(url.toString()).toContain("/api/memory/facts");
    expect(options.method).toBe("PATCH");
  });

  test("strips host and connection headers", async () => {
    const mockResponse = new Response("", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await GET(createRequest("GET"), mockParams);

    const [, options] = mockFetch.mock.calls[0]!;
    expect(options.headers.get("host")).toBeNull();
    expect(options.headers.get("connection")).toBeNull();
  });

  test("strips client-forged x-forwarded headers", async () => {
    const request = createRequest("GET");
    const headers = request.headers;
    headers.set("x-forwarded-for", "203.0.113.9");
    headers.set("x-forwarded-host", "evil.example");
    headers.set("x-forwarded-proto", "https");
    const mockResponse = new Response("", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await GET(request, mockParams);

    const [, options] = mockFetch.mock.calls[0]!;
    expect(options.headers.get("x-forwarded-for")).toBeNull();
    expect(options.headers.get("x-forwarded-host")).toBeNull();
    expect(options.headers.get("x-forwarded-proto")).toBeNull();
  });

  test("drops stale transfer headers from the decoded backend response", async () => {
    // undici already decoded the body; forwarding content-encoding/length
    // verbatim would make the browser double-decode once the gateway enables
    // compression (report 07-M3).
    const mockResponse = new Response("decoded", {
      status: 200,
      headers: {
        "content-type": "application/json",
        "content-encoding": "gzip",
        "content-length": "42",
        "transfer-encoding": "chunked",
      },
    });
    mockFetch.mockResolvedValueOnce(mockResponse);

    const proxied = await GET(createRequest("GET"), mockParams);

    expect(proxied.headers.get("content-encoding")).toBeNull();
    expect(proxied.headers.get("content-length")).toBeNull();
    expect(proxied.headers.get("transfer-encoding")).toBeNull();
    expect(proxied.headers.get("content-type")).toBe("application/json");
    await expect(proxied.text()).resolves.toBe("decoded");
  });

  test("forwards body for POST requests", async () => {
    const mockResponse = new Response("", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await POST(createRequest("POST"), mockParams);

    const [, options] = mockFetch.mock.calls[0]!;
    expect(options.body).toBeDefined();
  });

  test("does not forward body for GET requests", async () => {
    const mockResponse = new Response("", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await GET(createRequest("GET"), mockParams);

    const [, options] = mockFetch.mock.calls[0]!;
    expect(options.body).toBeUndefined();
  });

  test("joins multiple path segments", async () => {
    const mockResponse = new Response("", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    const multiParams = {
      params: Promise.resolve({ path: ["facts", "123", "edit"] }),
    };
    await GET(createRequest("GET"), multiParams);

    const [url] = mockFetch.mock.calls[0]!;
    expect(url.toString()).toContain("/api/memory/facts/123/edit");
  });

  // --- path traversal rejection ---

  test.each([
    {
      name: "multi-segment .. segments",
      path: ["..", "v1", "admin"],
    },
    {
      name: "decoded ..%2F.. form (slashes inside one segment)",
      path: ["../../v1/admin"],
    },
    {
      name: "re-encoded %2e%2e segment",
      path: ["%2e%2e", "v1", "admin"],
    },
    {
      name: ".. nested between valid segments",
      path: ["a", "..", ".."],
    },
    {
      name: "backslash traversal segment",
      path: ["..\\v1"],
    },
    {
      name: "empty segment",
      path: ["facts", ""],
    },
    {
      name: "single-dot segment",
      path: [".", "admin"],
    },
    {
      name: "percent-encoded slash inside a segment",
      path: ["facts%2F..%2Fadmin"],
    },
    {
      name: "query delimiter inside a segment",
      path: ["facts?admin=1"],
    },
    {
      name: "fragment delimiter inside a segment",
      path: ["facts#admin"],
    },
  ])("returns 404 for $name without proxying", async ({ path }) => {
    const traversalParams = { params: Promise.resolve({ path }) };
    const result = await GET(createRequest("GET"), traversalParams);

    expect(result.status).toBe(404);
    expect(mockFetch).not.toHaveBeenCalled();
    expect(await result.text()).toBe("");
  });

  test("forwards query parameters for safe paths", async () => {
    const mockResponse = new Response("", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await GET(createRequest("GET", "?limit=5&cursor=abc"), mockParams);

    const [url] = mockFetch.mock.calls[0]!;
    expect(url.toString()).toBe(
      "http://internal-gateway.test:9123/api/memory/facts?limit=5&cursor=abc",
    );
  });

  test("rejects traversal even when a query string is present", async () => {
    const traversalParams = {
      params: Promise.resolve({ path: ["..", "v1", "admin"] }),
    };
    const result = await GET(createRequest("GET", "?debug=1"), traversalParams);

    expect(result.status).toBe(404);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  test("returns the backend response", async () => {
    const body = JSON.stringify({ data: "test" });
    const mockResponse = new Response(body, {
      status: 201,
      headers: { "content-type": "application/json" },
    });
    mockFetch.mockResolvedValueOnce(mockResponse);

    const result = await GET(createRequest("GET"), mockParams);
    expect(result.status).toBe(201);
  });

  test("forwards only allowlisted request headers and strips hop-by-hop and forged headers", async () => {
    const mockResponse = new Response("{}", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    const request = createRequest("GET", "", {
      cookie: "session=abc",
      authorization: "Bearer token-123",
      "content-type": "application/json",
      "x-csrf-token": "csrf-xyz",
      "x-trace-id": "trace-42",
      accept: "application/json",
      "keep-alive": "timeout=5",
      "transfer-encoding": "chunked",
      "x-forwarded-for": "203.0.113.9",
      "x-forwarded-host": "evil.example",
      "x-forwarded-proto": "https",
      forwarded: "for=203.0.113.9;proto=https",
      "x-untrusted-header": "drop-me",
    });

    await GET(request, mockParams);

    const [, options] = mockFetch.mock.calls[0]!;
    expect(options.headers.get("cookie")).toBe("session=abc");
    expect(options.headers.get("authorization")).toBe("Bearer token-123");
    expect(options.headers.get("content-type")).toBe("application/json");
    expect(options.headers.get("x-csrf-token")).toBe("csrf-xyz");
    expect(options.headers.get("x-trace-id")).toBe("trace-42");
    expect(options.headers.get("accept")).toBe("application/json");

    expect(options.headers.get("host")).toBeNull();
    expect(options.headers.get("connection")).toBeNull();
    expect(options.headers.get("content-length")).toBeNull();
    expect(options.headers.get("keep-alive")).toBeNull();
    expect(options.headers.get("transfer-encoding")).toBeNull();
    expect(options.headers.get("x-forwarded-for")).toBeNull();
    expect(options.headers.get("x-forwarded-host")).toBeNull();
    expect(options.headers.get("x-forwarded-proto")).toBeNull();
    expect(options.headers.get("forwarded")).toBeNull();
    expect(options.headers.get("x-untrusted-header")).toBeNull();
  });

  test("strips hop-by-hop, content-encoding, and content-length headers from backend response", async () => {
    const mockResponse = new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: {
        "content-type": "application/json",
        "cache-control": "no-store",
        "x-trace-id": "trace-42",
        "transfer-encoding": "chunked",
        "content-encoding": "gzip",
        "content-length": "999",
        connection: "keep-alive, x-hop-custom",
        "keep-alive": "timeout=5",
        "proxy-authenticate": "Basic",
        "proxy-authorization": "Basic abc",
        te: "trailers",
        trailer: "Expires",
        upgrade: "websocket",
        "x-hop-custom": "drop-me",
      },
    });
    mockFetch.mockResolvedValueOnce(mockResponse);

    const result = await GET(createRequest("GET"), mockParams);

    expect(result.headers.get("transfer-encoding")).toBeNull();
    expect(result.headers.get("content-encoding")).toBeNull();
    expect(result.headers.get("content-length")).toBeNull();
    expect(result.headers.get("connection")).toBeNull();
    expect(result.headers.get("keep-alive")).toBeNull();
    expect(result.headers.get("proxy-authenticate")).toBeNull();
    expect(result.headers.get("proxy-authorization")).toBeNull();
    expect(result.headers.get("te")).toBeNull();
    expect(result.headers.get("trailer")).toBeNull();
    expect(result.headers.get("upgrade")).toBeNull();
    expect(result.headers.get("x-hop-custom")).toBeNull();
    expect(result.headers.get("content-type")).toBe("application/json");
    expect(result.headers.get("cache-control")).toBe("no-store");
    expect(result.headers.get("x-trace-id")).toBe("trace-42");
    await expect(result.json()).resolves.toEqual({ ok: true });
  });

  test("attaches an AbortSignal timeout to upstream proxy requests", async () => {
    const timeoutSpy = vi.spyOn(AbortSignal, "timeout");
    const mockResponse = new Response("{}", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    try {
      await DELETE(createRequest("DELETE"), mockParams);

      expect(timeoutSpy).toHaveBeenCalledWith(15_000);
      const [, options] = mockFetch.mock.calls[0]!;
      expect(options.signal).toBeInstanceOf(AbortSignal);
    } finally {
      timeoutSpy.mockRestore();
    }
  });
});
