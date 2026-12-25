import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

vi.mock("@/core/auth/types", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/core/auth/types")>();
  return {
    ...actual,
    buildLoginUrl: vi.fn(
      (path: string) => `/login?redirect=${encodeURIComponent(path)}`,
    ),
  };
});

describe("core api client", () => {
  const originalCookie = document.cookie;

  beforeEach(() => {
    vi.resetModules();
    vi.restoreAllMocks();
    document.cookie = "csrf_token=; Max-Age=0; path=/";
  });

  afterEach(() => {
    document.cookie = originalCookie;
    vi.unstubAllGlobals();
  });

  test("readCsrfCookie returns decoded token or null", async () => {
    const { readCsrfCookie } = await import("@/core/api/client");

    expect(readCsrfCookie()).toBeNull();

    document.cookie = "csrf_token=token%20value; path=/";
    expect(readCsrfCookie()).toBe("token value");
  });

  test("clientFetch includes credentials and injects CSRF for state-changing requests", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    document.cookie = "csrf_token=csrf-123; path=/";
    const { clientFetch } = await import("@/core/api/client");

    await clientFetch("/api/items", { method: "POST" });

    const request = fetchMock.mock.calls[0];
    if (!request) {
      throw new Error("Expected clientFetch to call fetch");
    }
    const [, init] = request;
    if (!init) {
      throw new Error("Expected clientFetch to pass request options");
    }
    expect(init.credentials).toBe("include");
    expect(init.headers.get("X-CSRF-Token")).toBe("csrf-123");
  });

  test("clientFetch preserves existing CSRF header and can skip 401 redirect", async () => {
    const existingHeaders = new Headers({ "X-CSRF-Token": "already-set" });
    const fetchMock = vi
      .fn()
      .mockResolvedValue(new Response("{}", { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    document.cookie = "csrf_token=new-token; path=/";
    const { clientFetch } = await import("@/core/api/client");

    const response = await clientFetch("/api/items", {
      method: "DELETE",
      headers: existingHeaders,
      redirectOn401: false,
    });

    expect(response.status).toBe(401);
    const request = fetchMock.mock.calls[0];
    if (!request) {
      throw new Error("Expected clientFetch to call fetch");
    }
    const [, init] = request;
    if (!init) {
      throw new Error("Expected clientFetch to pass request options");
    }

    expect(init.headers.get("X-CSRF-Token")).toBe("already-set");
  });

  test("clientFetch redirects on 401 by default", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(new Response("{}", { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("window", {
      location: {
        pathname: "/workspace",
        // The 401 redirect preserves the query string so routes that carry
        // their target in the URL survive the login round trip.
        search: "",
        hash: "",
        href: "",
      },
    });
    const { clientFetch } = await import("@/core/api/client");

    await expect(clientFetch("/api/protected")).rejects.toThrow("Unauthorized");

    expect(window.location.href).toBe("/login?redirect=%2Fworkspace");
  });

  test("getCsrfHeaders returns a token header only when the cookie exists", async () => {
    const { getCsrfHeaders } = await import("@/core/api/client");

    expect(getCsrfHeaders()).toEqual({});

    document.cookie = "csrf_token=csrf-456; path=/";
    expect(getCsrfHeaders()).toEqual({ "X-CSRF-Token": "csrf-456" });
  });
});

describe("api config urls", () => {
  beforeEach(() => {
    vi.resetModules();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  test("builds backend and langgraph URLs from explicit env values", async () => {
    vi.doMock("@/env", () => ({
      env: {
        NEXT_PUBLIC_BACKEND_BASE_URL: "/backend/",
        NEXT_PUBLIC_LANGGRAPH_BASE_URL: "https://langgraph.example.test/api",
      },
    }));
    vi.stubGlobal("window", {
      location: { origin: "https://app.example.test" },
    });
    const { getBackendBaseURL, getLangGraphBaseURL } =
      await import("@/core/api/config");

    expect(getBackendBaseURL()).toBe("https://app.example.test/backend");
    expect(getLangGraphBaseURL()).toBe("https://langgraph.example.test/api");
  });

  test("uses mock and SSR fallbacks when env values are empty", async () => {
    vi.doMock("@/env", () => ({
      env: {
        NEXT_PUBLIC_BACKEND_BASE_URL: "",
        NEXT_PUBLIC_LANGGRAPH_BASE_URL: "",
      },
    }));
    vi.stubGlobal("window", undefined);
    const { getBackendBaseURL, getLangGraphBaseURL, isDevEnvironment } =
      await import("@/core/api/config");

    expect(getBackendBaseURL()).toBe("");
    expect(getLangGraphBaseURL(true)).toBe("http://localhost:3000/mock/api");
    expect(getLangGraphBaseURL(false)).toBe(
      "http://localhost:2026/api/langgraph",
    );
    expect(isDevEnvironment()).toBe(false);
  });

  test("uses SSR origin for relative explicit backend URL", async () => {
    vi.doMock("@/env", () => ({
      env: {
        NEXT_PUBLIC_BACKEND_BASE_URL: "/backend/",
        NEXT_PUBLIC_LANGGRAPH_BASE_URL: "",
      },
    }));
    vi.stubGlobal("window", undefined);
    const { getBackendBaseURL } = await import("@/core/api/config");

    expect(getBackendBaseURL()).toBe("http://localhost:2026/backend");
  });

  test("uses window origin for mock and default LangGraph URLs", async () => {
    vi.doMock("@/env", () => ({
      env: {
        NEXT_PUBLIC_BACKEND_BASE_URL: "",
        NEXT_PUBLIC_LANGGRAPH_BASE_URL: "",
      },
    }));
    vi.stubGlobal("window", {
      location: { origin: "https://app.example.test" },
    });
    const { getLangGraphBaseURL } = await import("@/core/api/config");

    expect(getLangGraphBaseURL(true)).toBe("https://app.example.test/mock/api");
    expect(getLangGraphBaseURL()).toBe(
      "https://app.example.test/api/langgraph",
    );
  });

  test("isDevEnvironment reflects the development environment", async () => {
    vi.doMock("@/env", () => ({
      env: {
        NEXT_PUBLIC_BACKEND_BASE_URL: "",
        NEXT_PUBLIC_LANGGRAPH_BASE_URL: "",
      },
    }));
    vi.stubEnv("NODE_ENV", "development");
    const { isDevEnvironment } = await import("@/core/api/config");

    expect(isDevEnvironment()).toBe(true);
  });

  test("isDevEnvironment is false outside development", async () => {
    vi.doMock("@/env", () => ({
      env: {
        NEXT_PUBLIC_BACKEND_BASE_URL: "",
        NEXT_PUBLIC_LANGGRAPH_BASE_URL: "",
      },
    }));
    vi.stubEnv("NODE_ENV", "production");
    const { isDevEnvironment } = await import("@/core/api/config");

    expect(isDevEnvironment()).toBe(false);
  });

  test("isDevEnvironment falls back to false without NODE_ENV", async () => {
    vi.doMock("@/env", () => ({
      env: {
        NEXT_PUBLIC_BACKEND_BASE_URL: "",
        NEXT_PUBLIC_LANGGRAPH_BASE_URL: "",
      },
    }));
    vi.stubEnv("NODE_ENV", "");
    const { isDevEnvironment } = await import("@/core/api/config");

    expect(isDevEnvironment()).toBe(false);
  });
});
