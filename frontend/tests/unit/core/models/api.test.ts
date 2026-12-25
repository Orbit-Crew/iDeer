import { describe, test, expect, vi, beforeEach, afterEach } from "vitest";

vi.mock("@/core/config", () => ({
  getBackendBaseURL: vi.fn(() => "http://localhost:8000"),
}));

vi.mock("@/core/static-mode", () => ({
  isStaticWebsiteOnly: vi.fn(() => false),
}));

vi.mock("@/env", () => ({
  env: {
    NEXT_PUBLIC_BACKEND_BASE_URL: "http://localhost:8000",
    NEXT_PUBLIC_STATIC_WEBSITE_ONLY: "false",
  },
}));

describe("loadModels", () => {
  beforeEach(async () => {
    const { isStaticWebsiteOnly } = await import("@/core/static-mode");
    vi.mocked(isStaticWebsiteOnly).mockReturnValue(false);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    vi.resetModules();
  });

  test("returns models list on success", async () => {
    const mockResponse = {
      models: [
        {
          id: "gpt-4",
          name: "gpt-4",
          model: "gpt-4",
          display_name: "GPT-4",
        },
      ],
      token_usage: { enabled: true },
    };

    globalThis.fetch = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify(mockResponse), { status: 200 }),
      );

    const { loadModels } = await import("@/core/models/api");
    const result = await loadModels();

    expect(result.models).toHaveLength(1);
    expect(result.models[0]!.name).toBe("gpt-4");
    expect(result.token_usage.enabled).toBe(true);
  });

  test("returns defaults when response has missing fields", async () => {
    globalThis.fetch = vi
      .fn()
      .mockResolvedValue(new Response(JSON.stringify({}), { status: 200 }));

    const { loadModels } = await import("@/core/models/api");
    const result = await loadModels();

    expect(result.models).toEqual([]);
    expect(result.token_usage).toEqual({ enabled: false });
  });

  test("throws error on non-ok response", async () => {
    const errorRes = new Response(JSON.stringify({ detail: "Server error" }), {
      status: 500,
      statusText: "Internal Server Error",
    });
    globalThis.fetch = vi.fn().mockResolvedValue(errorRes);

    const { loadModels } = await import("@/core/models/api");

    await expect(loadModels()).rejects.toThrow("Server error");
  });

  test("returns static response in static mode", async () => {
    // Clear any globalThis.fetch from previous tests
    const originalFetch = globalThis.fetch;
    globalThis.fetch = vi.fn();

    // Override the hoisted mock to return true for static mode
    const { isStaticWebsiteOnly } = await import("@/core/static-mode");
    vi.mocked(isStaticWebsiteOnly).mockReturnValue(true);

    const { loadModels } = await import("@/core/models/api");
    const result = await loadModels();

    expect(result.models).toEqual([]);
    expect(result.token_usage.enabled).toBe(false);
    expect(globalThis.fetch).not.toHaveBeenCalled();

    globalThis.fetch = originalFetch;
  });

  test("loadModels includes credentials for authenticated gateway requests", async () => {
    let requestedInit: RequestInit | undefined;
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        requestedInit = init;
        return new Response(
          JSON.stringify({
            models: [
              {
                id: "model-1",
                name: "model-1",
                model: "model-1",
                display_name: "Model 1",
              },
            ],
            token_usage: { enabled: true },
          }),
          { status: 200 },
        );
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    const { loadModels } = await import("@/core/models/api");

    await expect(loadModels()).resolves.toMatchObject({
      models: [{ id: "model-1" }],
      token_usage: { enabled: true },
    });
    expect(requestedInit?.credentials).toBe("include");
  });

  test("loadModels rejects unsuccessful gateway responses", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({ detail: "Model registry unavailable" }),
            {
              status: 503,
              statusText: "Service Unavailable",
            },
          ),
      ),
    );

    const { loadModels } = await import("@/core/models/api");

    await expect(loadModels()).rejects.toThrow("Model registry unavailable");
  });

  test("loadModels exposes the typed 401 redirect error", async () => {
    // `search` and `hash` are always strings on a real Location; the redirect
    // target is built from pathname + search + hash so the stub carries all
    // three.
    const location = {
      href: "",
      pathname: "/workspace/chats",
      search: "",
      hash: "",
    };
    vi.stubGlobal("window", { location });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(null, { status: 401 })),
    );

    const [{ loadModels }, { UnauthorizedError }] = await Promise.all([
      import("@/core/models/api"),
      import("@/core/api/errors"),
    ]);

    await expect(loadModels()).rejects.toBeInstanceOf(UnauthorizedError);
    expect(location.href).toBe("/login?next=%2Fworkspace%2Fchats");
  });

  test("loadModels includes the status code when statusText is empty", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response("upstream unavailable", {
            status: 503,
            statusText: "",
          }),
      ),
    );

    const { loadModels } = await import("@/core/models/api");

    await expect(loadModels()).rejects.toThrow("Failed to load models: 503");
  });
});
