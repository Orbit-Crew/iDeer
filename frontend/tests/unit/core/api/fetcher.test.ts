import { describe, test, it, expect, vi, beforeEach, afterEach } from "vitest";

import { fetch as apiFetch } from "@/core/api/fetcher";

vi.mock("@/core/auth/types", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/core/auth/types")>();
  return {
    ...actual,
    buildLoginUrl: vi.fn(
      (path: string) => `/login?next=${encodeURIComponent(path)}`,
    ),
  };
});

vi.mock("@/env", () => ({
  env: {
    NEXT_PUBLIC_BACKEND_BASE_URL: "",
    NEXT_PUBLIC_STATIC_WEBSITE_ONLY: "false",
  },
}));

describe("fetcher", () => {
  let originalFetch: typeof globalThis.fetch;
  let originalLocation: Location;

  beforeEach(() => {
    originalFetch = globalThis.fetch;
    originalLocation = window.location;
    // Reset cookies
    Object.defineProperty(document, "cookie", {
      value: "",
      writable: true,
      configurable: true,
    });
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
    vi.resetModules();
  });

  describe("isStateChangingMethod", () => {
    test("returns true for POST, PUT, DELETE, PATCH", async () => {
      const { isStateChangingMethod } = await import("@/core/api/fetcher");
      expect(isStateChangingMethod("POST")).toBe(true);
      expect(isStateChangingMethod("PUT")).toBe(true);
      expect(isStateChangingMethod("DELETE")).toBe(true);
      expect(isStateChangingMethod("PATCH")).toBe(true);
    });

    test("returns false for GET, HEAD, OPTIONS", async () => {
      const { isStateChangingMethod } = await import("@/core/api/fetcher");
      expect(isStateChangingMethod("GET")).toBe(false);
      expect(isStateChangingMethod("HEAD")).toBe(false);
      expect(isStateChangingMethod("OPTIONS")).toBe(false);
    });

    test("handles case-insensitive method names", async () => {
      const { isStateChangingMethod } = await import("@/core/api/fetcher");
      expect(isStateChangingMethod("post")).toBe(true);
      expect(isStateChangingMethod("get")).toBe(false);
    });
  });

  describe("readCsrfCookie", () => {
    test("returns null when document is unavailable during SSR", async () => {
      vi.stubGlobal("document", undefined);
      const { readCsrfCookie } = await import("@/core/api/fetcher");

      expect(readCsrfCookie()).toBeNull();
      vi.unstubAllGlobals();
    });

    test("returns null when no csrf_token cookie exists", async () => {
      Object.defineProperty(document, "cookie", {
        value: "other_cookie=value",
        writable: true,
        configurable: true,
      });
      const { readCsrfCookie } = await import("@/core/api/fetcher");
      expect(readCsrfCookie()).toBeNull();
    });

    test("returns decoded csrf_token value", async () => {
      Object.defineProperty(document, "cookie", {
        value: "csrf_token=abc123; other=xyz",
        writable: true,
        configurable: true,
      });
      const { readCsrfCookie } = await import("@/core/api/fetcher");
      expect(readCsrfCookie()).toBe("abc123");
    });

    test("decodes URI-encoded csrf_token", async () => {
      Object.defineProperty(document, "cookie", {
        value: "csrf_token=abc%20123",
        writable: true,
        configurable: true,
      });
      const { readCsrfCookie } = await import("@/core/api/fetcher");
      expect(readCsrfCookie()).toBe("abc 123");
    });
  });

  describe("getCsrfHeaders", () => {
    test("returns empty object when no csrf cookie", async () => {
      Object.defineProperty(document, "cookie", {
        value: "",
        writable: true,
        configurable: true,
      });
      const { getCsrfHeaders } = await import("@/core/api/fetcher");
      expect(getCsrfHeaders()).toEqual({});
    });

    test("returns X-CSRF-Token header when cookie exists", async () => {
      Object.defineProperty(document, "cookie", {
        value: "csrf_token=mytoken",
        writable: true,
        configurable: true,
      });
      const { getCsrfHeaders } = await import("@/core/api/fetcher");
      expect(getCsrfHeaders()).toEqual({ "X-CSRF-Token": "mytoken" });
    });
  });

  describe("fetch", () => {
    test("calls globalThis.fetch with credentials include", async () => {
      const mockResponse = new Response("ok", { status: 200 });
      globalThis.fetch = vi.fn().mockResolvedValue(mockResponse);

      const { fetch: fetchWithAuth } = await import("@/core/api/fetcher");
      const result = await fetchWithAuth("/api/test");

      expect(globalThis.fetch).toHaveBeenCalledWith(
        "/api/test",
        expect.objectContaining({ credentials: "include" }),
      );
      expect(result).toBe(mockResponse);
    });

    test("adds CSRF header for POST requests when cookie exists", async () => {
      Object.defineProperty(document, "cookie", {
        value: "csrf_token=testtoken",
        writable: true,
        configurable: true,
      });
      const mockResponse = new Response("ok", { status: 200 });
      globalThis.fetch = vi.fn().mockResolvedValue(mockResponse);

      const { fetch: fetchWithAuth } = await import("@/core/api/fetcher");
      await fetchWithAuth("/api/test", { method: "POST" });

      const calledHeaders = (globalThis.fetch as ReturnType<typeof vi.fn>).mock
        .calls[0]![1].headers as Headers;
      expect(calledHeaders.get("X-CSRF-Token")).toBe("testtoken");
    });

    test("does not add a CSRF header when a state-changing request has no cookie", async () => {
      globalThis.fetch = vi.fn().mockResolvedValue(new Response("ok"));

      const { fetch: fetchWithAuth } = await import("@/core/api/fetcher");
      await fetchWithAuth("/api/test", { method: "POST" });

      expect(globalThis.fetch).toHaveBeenCalledWith(
        "/api/test",
        expect.objectContaining({ credentials: "include", method: "POST" }),
      );
    });

    test("does not add CSRF header for GET requests", async () => {
      Object.defineProperty(document, "cookie", {
        value: "csrf_token=testtoken",
        writable: true,
        configurable: true,
      });
      const mockResponse = new Response("ok", { status: 200 });
      globalThis.fetch = vi.fn().mockResolvedValue(mockResponse);

      const { fetch: fetchWithAuth } = await import("@/core/api/fetcher");
      await fetchWithAuth("/api/test", { method: "GET" });

      const calledInit = (globalThis.fetch as ReturnType<typeof vi.fn>).mock
        .calls[0]![1];
      // For GET requests, headers should not be a Headers object with CSRF token
      if (calledInit.headers instanceof Headers) {
        expect(calledInit.headers.has("X-CSRF-Token")).toBe(false);
      } else {
        // headers may be undefined or a plain object without CSRF
        expect(calledInit.headers).not.toEqual(
          expect.objectContaining({ "X-CSRF-Token": expect.anything() }),
        );
      }
    });

    test("does not override existing X-CSRF-Token header", async () => {
      Object.defineProperty(document, "cookie", {
        value: "csrf_token=cookietoken",
        writable: true,
        configurable: true,
      });
      const mockResponse = new Response("ok", { status: 200 });
      globalThis.fetch = vi.fn().mockResolvedValue(mockResponse);

      const { fetch: fetchWithAuth } = await import("@/core/api/fetcher");
      await fetchWithAuth("/api/test", {
        method: "POST",
        headers: { "X-CSRF-Token": "explicittoken" },
      });

      const calledHeaders = (globalThis.fetch as ReturnType<typeof vi.fn>).mock
        .calls[0]![1].headers as Headers;
      expect(calledHeaders.get("X-CSRF-Token")).toBe("explicittoken");
    });

    test("redirects to login on 401 by default", async () => {
      const mockResponse = new Response("Unauthorized", { status: 401 });
      globalThis.fetch = vi.fn().mockResolvedValue(mockResponse);

      const { fetch: fetchWithAuth } = await import("@/core/api/fetcher");

      await expect(fetchWithAuth("/api/test")).rejects.toThrow("Unauthorized");
    });

    test("does not redirect on 401 when redirectOn401 is false", async () => {
      const mockResponse = new Response("Unauthorized", { status: 401 });
      globalThis.fetch = vi.fn().mockResolvedValue(mockResponse);

      const { fetch: fetchWithAuth } = await import("@/core/api/fetcher");
      const result = await fetchWithAuth("/api/test", {
        redirectOn401: false,
      });

      expect(result.status).toBe(401);
    });

    test("handles Request object as input", async () => {
      const mockResponse = new Response("ok", { status: 200 });
      globalThis.fetch = vi.fn().mockResolvedValue(mockResponse);

      const { fetch: fetchWithAuth } = await import("@/core/api/fetcher");
      const req = new Request("http://localhost/api/test");
      await fetchWithAuth(req);

      expect(globalThis.fetch).toHaveBeenCalledWith(
        req,
        expect.objectContaining({ credentials: "include" }),
      );
    });
  });
});

describe("api fetcher Request inputs", () => {
  let sent: Request[];

  beforeEach(() => {
    sent = [];
    vi.stubGlobal("document", { cookie: "csrf_token=cookie-token" });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        sent.push(new Request(input, init));
        return new Response("ok");
      }),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("preserves a Request's method, body, headers and cancellation", async () => {
    const controller = new AbortController();
    const request = new Request("http://localhost/api/threads", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Request-ID": "run-1" },
      body: JSON.stringify({ title: "Research" }),
      signal: controller.signal,
    });

    await apiFetch(request);

    expect(sent[0]?.method).toBe("POST");
    expect(await sent[0]?.text()).toBe(JSON.stringify({ title: "Research" }));
    expect(sent[0]?.headers.get("Content-Type")).toBe("application/json");
    expect(sent[0]?.headers.get("X-Request-ID")).toBe("run-1");
    expect(sent[0]?.headers.get("X-CSRF-Token")).toBe("cookie-token");
    expect(sent[0]?.credentials).toBe("include");
    expect(request.headers.has("X-CSRF-Token")).toBe(false);
    controller.abort();
    expect(sent[0]?.signal.aborted).toBe(true);
  });

  it.each(["POST", "PUT", "PATCH", "DELETE"])(
    "injects CSRF for a Request with method %s",
    async (method) => {
      await apiFetch(new Request("http://localhost/api/threads", { method }));
      expect(sent[0]?.method).toBe(method);
      expect(sent[0]?.headers.get("X-CSRF-Token")).toBe("cookie-token");
    },
  );

  it.each(["GET", "HEAD", "OPTIONS"])(
    "does not inject CSRF for a Request with method %s",
    async (method) => {
      await apiFetch(new Request("http://localhost/api/threads", { method }));
      expect(sent[0]?.method).toBe(method);
      expect(sent[0]?.headers.has("X-CSRF-Token")).toBe(false);
    },
  );

  it("does not inject CSRF for TRACE in init", async () => {
    // Native Request rejects TRACE, so inspect options before that boundary.
    const nativeFetch = vi.fn().mockResolvedValue(new Response("ok"));
    vi.stubGlobal("fetch", nativeFetch);

    await apiFetch("http://localhost/api/threads", { method: "TRACE" });

    expect(nativeFetch).toHaveBeenCalledWith("http://localhost/api/threads", {
      method: "TRACE",
      headers: undefined,
      credentials: "include",
    });
  });

  it("preserves an explicit CSRF header inherited from the Request", async () => {
    await apiFetch(
      new Request("http://localhost/api/threads", {
        method: "POST",
        headers: { "X-CSRF-Token": "explicit-token" },
      }),
    );
    expect(sent[0]?.headers.get("X-CSRF-Token")).toBe("explicit-token");
  });

  it("lets init replace Request headers and body without mutating either header set", async () => {
    const request = new Request("http://localhost/api/threads", {
      method: "POST",
      headers: { "X-Original": "original", "X-CSRF-Token": "request-token" },
      body: "original body",
    });
    const headers = new Headers({ "X-Override": "override" });

    await apiFetch(request, {
      method: "PUT",
      headers,
      body: "replacement body",
    });

    expect(sent[0]?.method).toBe("PUT");
    expect(await sent[0]?.text()).toBe("replacement body");
    expect(sent[0]?.headers.get("X-Override")).toBe("override");
    expect(sent[0]?.headers.has("X-Original")).toBe(false);
    expect(sent[0]?.headers.get("X-CSRF-Token")).toBe("cookie-token");
    expect(headers.has("X-CSRF-Token")).toBe(false);
    expect(request.headers.get("X-CSRF-Token")).toBe("request-token");
  });

  it("uses an init method override when deciding whether CSRF is required", async () => {
    await apiFetch(
      new Request("http://localhost/api/threads", { method: "DELETE" }),
      { method: "GET" },
    );
    expect(sent[0]?.method).toBe("GET");
    expect(sent[0]?.headers.has("X-CSRF-Token")).toBe(false);
  });

  it("preserves Request headers and body when there is no CSRF cookie", async () => {
    document.cookie = "";
    await apiFetch(
      new Request("http://localhost/api/threads", {
        method: "POST",
        headers: { "X-Request-ID": "run-2" },
        body: "payload",
      }),
    );
    expect(sent[0]?.headers.get("X-Request-ID")).toBe("run-2");
    expect(sent[0]?.headers.has("X-CSRF-Token")).toBe(false);
    expect(await sent[0]?.text()).toBe("payload");
  });

  it("retains string-input behavior and an explicit init CSRF header", async () => {
    await apiFetch("http://localhost/api/threads", {
      method: "POST",
      headers: { "X-CSRF-Token": "init-token" },
      body: "payload",
    });
    expect(sent[0]?.method).toBe("POST");
    expect(sent[0]?.headers.get("X-CSRF-Token")).toBe("init-token");
    expect(await sent[0]?.text()).toBe("payload");
  });

  it.each(["%E0%A4%A", "abc%", "a+b%zz"])(
    "forwards a malformed CSRF cookie verbatim instead of throwing: %s",
    async (cookieValue) => {
      document.cookie = `csrf_token=${cookieValue}`;

      await apiFetch("http://localhost/api/threads", { method: "POST" });

      expect(sent[0]?.headers.get("X-CSRF-Token")).toBe(cookieValue);
    },
  );

  it("still decodes a percent-encoded CSRF cookie", async () => {
    document.cookie = "csrf_token=cookie%2Dtoken";

    await apiFetch("http://localhost/api/threads", { method: "POST" });

    expect(sent[0]?.headers.get("X-CSRF-Token")).toBe("cookie-token");
  });
});
