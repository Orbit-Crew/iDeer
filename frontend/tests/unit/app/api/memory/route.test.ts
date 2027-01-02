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

import { GET, DELETE } from "@/app/api/memory/route";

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

describe("memory API route", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test("GET proxies to /api/memory backend endpoint", async () => {
    const mockResponse = new Response(JSON.stringify({ messages: [] }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
    mockFetch.mockResolvedValueOnce(mockResponse);

    const request = createRequest("GET");
    await GET(request);

    expect(mockFetch).toHaveBeenCalledOnce();
    const [url, options] = mockFetch.mock.calls[0]!;
    expect(url.toString()).toBe("http://internal-gateway.test:9123/api/memory");
    expect(options.method).toBe("GET");
    expect(options.headers.get("host")).toBeNull();
    expect(options.headers.get("connection")).toBeNull();
  });

  test("GET returns response with correct status", async () => {
    const mockResponse = new Response(JSON.stringify({ ok: true }), {
      status: 200,
    });
    mockFetch.mockResolvedValueOnce(mockResponse);

    const result = await GET(createRequest("GET"));
    expect(result.status).toBe(200);
  });

  test("DELETE proxies to /api/memory backend endpoint", async () => {
    const mockResponse = new Response(JSON.stringify({ deleted: true }), {
      status: 200,
    });
    mockFetch.mockResolvedValueOnce(mockResponse);

    const request = createRequest("DELETE");
    await DELETE(request);

    const [url, options] = mockFetch.mock.calls[0]!;
    expect(url.toString()).toContain("/api/memory");
    expect(options.method).toBe("DELETE");
  });

  test("GET strips host and connection headers", async () => {
    const mockResponse = new Response("", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await GET(createRequest("GET"));

    const [, options] = mockFetch.mock.calls[0]!;
    expect(options.headers.get("host")).toBeNull();
    expect(options.headers.get("connection")).toBeNull();
  });

  test("DELETE strips host and connection headers", async () => {
    const mockResponse = new Response("", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await DELETE(createRequest("DELETE"));

    const [, options] = mockFetch.mock.calls[0]!;
    expect(options.headers.get("host")).toBeNull();
    expect(options.headers.get("connection")).toBeNull();
  });

  test("forwards query parameters to the backend memory endpoint", async () => {
    const mockResponse = new Response("", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await GET(createRequest("GET", "?q=hello&limit=10"));

    const [url] = mockFetch.mock.calls[0]!;
    expect(url.toString()).toBe(
      "http://internal-gateway.test:9123/api/memory?q=hello&limit=10",
    );
  });

  test("GET forwards non-GET method without body", async () => {
    const mockResponse = new Response("", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    await GET(createRequest("GET"));

    const [, options] = mockFetch.mock.calls[0]!;
    expect(options.body).toBeUndefined();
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
      "x-untrusted-header": "drop-me",
    });

    await GET(request);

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
    expect(options.headers.get("x-untrusted-header")).toBeNull();
  });

  test("strips hop-by-hop, content-encoding, and content-length headers from backend response", async () => {
    const mockResponse = new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: {
        "content-type": "application/json",
        "cache-control": "no-store",
        "transfer-encoding": "chunked",
        "content-encoding": "gzip",
        "content-length": "999",
        connection: "keep-alive, x-hop-custom",
        "keep-alive": "timeout=5",
        "x-hop-custom": "drop-me",
      },
    });
    mockFetch.mockResolvedValueOnce(mockResponse);

    const result = await GET(createRequest("GET"));

    expect(result.headers.get("transfer-encoding")).toBeNull();
    expect(result.headers.get("content-encoding")).toBeNull();
    expect(result.headers.get("content-length")).toBeNull();
    expect(result.headers.get("connection")).toBeNull();
    expect(result.headers.get("keep-alive")).toBeNull();
    expect(result.headers.get("x-hop-custom")).toBeNull();
    expect(result.headers.get("content-type")).toBe("application/json");
    expect(result.headers.get("cache-control")).toBe("no-store");
    await expect(result.json()).resolves.toEqual({ ok: true });
  });

  test("returns 504 when the upstream proxy request times out", async () => {
    const timeoutSpy = vi
      .spyOn(AbortSignal, "timeout")
      .mockReturnValue(AbortSignal.abort());
    mockFetch.mockRejectedValueOnce(
      new DOMException("The operation was aborted", "TimeoutError"),
    );
    try {
      const result = await GET(createRequest("GET"));
      expect(result.status).toBe(504);
      await expect(result.json()).resolves.toEqual({
        detail: "Memory backend request timed out.",
      });
    } finally {
      timeoutSpy.mockRestore();
    }
  });

  test("rethrows a client disconnect instead of returning 504", async () => {
    const controller = new AbortController();
    controller.abort();
    mockFetch.mockRejectedValueOnce(
      new DOMException("The operation was aborted", "AbortError"),
    );
    await expect(
      GET(createRequest("GET", "", {}, controller.signal)),
    ).rejects.toThrow();
    const [, options] = mockFetch.mock.calls[0]!;
    expect(options.signal.aborted).toBe(true);
  });

  test("attaches an AbortSignal timeout to upstream proxy requests", async () => {
    const timeoutSpy = vi.spyOn(AbortSignal, "timeout");
    const mockResponse = new Response("{}", { status: 200 });
    mockFetch.mockResolvedValueOnce(mockResponse);

    try {
      await DELETE(createRequest("DELETE"));

      expect(timeoutSpy).toHaveBeenCalledWith(15_000);
      const [, options] = mockFetch.mock.calls[0]!;
      expect(options.signal).toBeInstanceOf(AbortSignal);
    } finally {
      timeoutSpy.mockRestore();
    }
  });
});
