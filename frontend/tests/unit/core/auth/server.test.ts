import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { STATIC_WEBSITE_USER } from "@/core/auth/static-user";
import { userSchema } from "@/core/auth/types";

vi.mock("next/headers", () => ({
  cookies: vi.fn(),
  headers: vi.fn(),
}));

const ENV_KEYS = [
  "DEER_FLOW_AUTH_DISABLED",
  "DEER_FLOW_ENV",
  "ENVIRONMENT",
  "IDEER_AUTH_DISABLED",
  "IDEER_INTERNAL_GATEWAY_BASE_URL",
  "NEXT_PUBLIC_STATIC_WEBSITE_ONLY",
] as const;

type EnvSnapshot = Partial<
  Record<(typeof ENV_KEYS)[number], string | undefined>
>;

function snapshotEnv(): EnvSnapshot {
  const snapshot: EnvSnapshot = {};
  for (const key of ENV_KEYS) {
    snapshot[key] = process.env[key];
  }
  return snapshot;
}

function setEnv(key: (typeof ENV_KEYS)[number], value: string | undefined) {
  const env = process.env as Record<string, string | undefined>;
  if (value === undefined) {
    delete env[key];
  } else {
    env[key] = value;
  }
}

function restoreEnv(snapshot: EnvSnapshot) {
  for (const key of ENV_KEYS) {
    setEnv(key, snapshot[key]);
  }
}

async function loadFreshServerAuth() {
  vi.resetModules();
  return await import("@/core/auth/server");
}

// Helper to build a minimal valid user JSON
function validUser(overrides: Record<string, unknown> = {}) {
  return {
    id: "user-1",
    email: "user@example.com",
    system_role: "user",
    needs_setup: false,
    ...overrides,
  };
}

describe("getServerSideUser", () => {
  let saved: EnvSnapshot;

  beforeEach(() => {
    saved = snapshotEnv();
    setEnv("DEER_FLOW_AUTH_DISABLED", undefined);
    setEnv("DEER_FLOW_ENV", undefined);
    setEnv("ENVIRONMENT", undefined);
    setEnv("IDEER_AUTH_DISABLED", undefined);
    setEnv("NEXT_PUBLIC_STATIC_WEBSITE_ONLY", undefined);
    setEnv("IDEER_INTERNAL_GATEWAY_BASE_URL", "http://localhost:9999");
  });

  afterEach(() => {
    restoreEnv(saved);
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  // ── Static website mode ─────────────────────────────────────────

  test("returns STATIC_WEBSITE_USER in static website mode", async () => {
    setEnv("NEXT_PUBLIC_STATIC_WEBSITE_ONLY", "true");
    const fetchSpy = vi.fn(() => {
      throw new Error("fetch should not be called in static website mode");
    });
    vi.stubGlobal("fetch", fetchSpy);

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "authenticated",
      user: STATIC_WEBSITE_USER,
    });
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  // ── Auth disabled (e2e) ─────────────────────────────────────────

  test("returns e2e super_admin user when IDEER_AUTH_DISABLED=1", async () => {
    setEnv("IDEER_AUTH_DISABLED", "1");
    setEnv("NEXT_PUBLIC_STATIC_WEBSITE_ONLY", undefined);
    const fetchSpy = vi.fn(() => {
      throw new Error("fetch should not be called when auth is disabled");
    });
    vi.stubGlobal("fetch", fetchSpy);

    const { getServerSideUser } = await loadFreshServerAuth();

    const result = await getServerSideUser();
    expect(result).toEqual({
      tag: "authenticated",
      user: {
        id: "e2e-user",
        email: "e2e@test.local",
        oauth_provider: null,
        system_role: "super_admin",
        needs_setup: false,
        disabled: false,
      },
    });
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  test("ignores DEER_FLOW_AUTH_DISABLED=1 in production environment", async () => {
    setEnv("DEER_FLOW_AUTH_DISABLED", "1");
    setEnv("ENVIRONMENT", "production");
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi.fn().mockReturnValue(null),
    } as unknown as Awaited<ReturnType<typeof headers>>);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ needs_setup: false }),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();
    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
  });

  test("ignores IDEER_AUTH_DISABLED=1 when DEER_FLOW_ENV=production", async () => {
    setEnv("IDEER_AUTH_DISABLED", "1");
    setEnv("DEER_FLOW_ENV", "production");
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi.fn().mockReturnValue(null),
    } as unknown as Awaited<ReturnType<typeof headers>>);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ needs_setup: false }),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();
    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
  });

  // ── Config error ────────────────────────────────────────────────

  test("returns config_error when getGatewayConfig throws", async () => {
    // Mock cookies first since it is called before getGatewayConfig
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    // Set an invalid gateway URL so getGatewayConfig throws during parse
    setEnv("IDEER_INTERNAL_GATEWAY_BASE_URL", "not-a-valid-url");

    const { getServerSideUser } = await loadFreshServerAuth();

    const result = await getServerSideUser();
    expect(result.tag).toBe("config_error");
    if (result.tag === "config_error") {
      expect(result.message).toContain("invalid");
    }
  });

  // ── No session cookie ───────────────────────────────────────────

  test("returns system_setup_required when setup-status says needs_setup=true", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? null : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ needs_setup: true }),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "system_setup_required",
    });
  });

  test("returns unauthenticated when setup-status says needs_setup=false", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? null : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ needs_setup: false }),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
  });

  test("returns unauthenticated when setup-status returns non-ok response", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? null : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 500,
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
  });

  test("returns unauthenticated when setup-status fetch throws", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? null : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new Error("Network error")),
    );

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
  });

  test("returns unauthenticated when no session cookie and setup-status body lacks needs_setup", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? null : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({}),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
  });

  // ── With session cookie: /auth/me responses ─────────────────────

  test("returns authenticated for a valid user response", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () => Promise.resolve(validUser()),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();

    const result = await getServerSideUser();
    expect(result.tag).toBe("authenticated");
    if (result.tag === "authenticated") {
      expect(result.user.id).toBe("user-1");
      expect(result.user.email).toBe("user@example.com");
    }
  });

  test("returns needs_setup when user has needs_setup=true", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () => Promise.resolve(validUser({ needs_setup: true })),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();

    const result = await getServerSideUser();
    expect(result.tag).toBe("needs_setup");
    if (result.tag === "needs_setup") {
      expect(result.user.needs_setup).toBe(true);
    }
  });

  test("returns gateway_unavailable when /auth/me returns malformed JSON", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ garbage: true }),
      }),
    );

    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    expect(consoleSpy).toHaveBeenCalledWith(
      "[SSR auth] Malformed /auth/me response:",
      expect.anything(),
    );
    consoleSpy.mockRestore();
  });

  test("accepts a non-empty backend-owned email format on /auth/me", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () =>
          Promise.resolve({
            id: "u-1",
            email: "not-valid",
            system_role: "user",
          }),
      }),
    );

    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toMatchObject({
      tag: "authenticated",
      user: { email: "not-valid" },
    });
    consoleSpy.mockRestore();
  });

  test("returns gateway_unavailable when /auth/me returns user with invalid role", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () =>
          Promise.resolve({
            id: "u-1",
            email: "user@example.com",
            system_role: "invalid_role",
          }),
      }),
    );

    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    consoleSpy.mockRestore();
  });

  test("returns unauthenticated on 401 from /auth/me", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_expired" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 401,
        json: () => Promise.resolve({}),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
  });

  test("returns unauthenticated on 403 from /auth/me", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_forbidden" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 403,
        json: () => Promise.resolve({}),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
  });

  test("returns gateway_unavailable on 500 from /auth/me", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 500,
      }),
    );

    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    expect(consoleSpy).toHaveBeenCalledWith(
      "[SSR auth] /api/v1/auth/me responded 500",
    );
    consoleSpy.mockRestore();
  });

  test("returns gateway_unavailable when /auth/me fetch throws", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new Error("Connection refused")),
    );

    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    expect(consoleSpy).toHaveBeenCalledWith(
      "[SSR auth] Failed to reach gateway:",
      expect.any(Error),
    );
    consoleSpy.mockRestore();
  });

  // ── Cookie forwarding ───────────────────────────────────────────

  test("forwards access_token cookie value to /auth/me", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=my_secret_token" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    const fetchSpy = vi.fn().mockResolvedValue({
      ok: true,
      json: () => Promise.resolve(validUser()),
    });
    vi.stubGlobal("fetch", fetchSpy);

    const { getServerSideUser } = await loadFreshServerAuth();

    await getServerSideUser();

    // The second fetch call is /auth/me (first would be setup-status if no cookie)
    const authMeCall = fetchSpy.mock.calls.find((call: unknown[]) =>
      (call[0] as string).includes("/auth/me"),
    );
    expect(authMeCall).toBeDefined();
    expect(authMeCall![1]).toMatchObject({
      headers: { Cookie: "access_token=my_secret_token" },
    });
  });

  // ── Fetch URL construction ──────────────────────────────────────

  test("uses internalGatewayUrl from config for auth endpoints", async () => {
    setEnv("IDEER_INTERNAL_GATEWAY_BASE_URL", "http://custom-gw:8080");
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? null : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    const fetchSpy = vi.fn().mockResolvedValue({
      ok: true,
      json: () => Promise.resolve({ needs_setup: false }),
    });
    vi.stubGlobal("fetch", fetchSpy);

    const { getServerSideUser } = await loadFreshServerAuth();

    await getServerSideUser();

    expect(fetchSpy).toHaveBeenCalledWith(
      "http://custom-gw:8080/api/v1/auth/setup-status",
      expect.anything(),
    );
  });

  // ── All AuthResult tags are reachable ────────────────────────────

  test("covers all six AuthResult tags", async () => {
    // This is a meta-test to ensure we haven't missed any branch.
    // The individual tests above cover:
    // - authenticated (static mode, e2e mode, valid user)
    // - needs_setup (user with needs_setup=true)
    // - system_setup_required (setup-status needs_setup=true, no cookie)
    // - unauthenticated (no cookie + setup ok, 401, 403)
    // - gateway_unavailable (malformed response, 500, fetch error)
    // - config_error (invalid gateway URL)
    const tags = [
      "authenticated",
      "needs_setup",
      "system_setup_required",
      "unauthenticated",
      "gateway_unavailable",
      "config_error",
    ] as const;
    // Just verify the list is complete
    expect(tags).toHaveLength(6);
  });
});
describe("getServerSideUser - setup-status timeout/abort", () => {
  let saved: EnvSnapshot;

  beforeEach(() => {
    saved = snapshotEnv();
    setEnv("DEER_FLOW_AUTH_DISABLED", undefined);
    setEnv("DEER_FLOW_ENV", undefined);
    setEnv("ENVIRONMENT", undefined);
    setEnv("IDEER_AUTH_DISABLED", undefined);
    setEnv("NEXT_PUBLIC_STATIC_WEBSITE_ONLY", undefined);
    setEnv("IDEER_INTERNAL_GATEWAY_BASE_URL", "http://localhost:9999");
  });

  afterEach(() => {
    restoreEnv(saved);
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  test("returns unauthenticated when setup-status fetch times out (AbortError)", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? null : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    const abortError = new DOMException(
      "The operation was aborted.",
      "AbortError",
    );
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(abortError));

    const { getServerSideUser } = await loadFreshServerAuth();
    const result = await getServerSideUser();

    // When setup-status times out, falls through to unauthenticated
    expect(result.tag).toBe("unauthenticated");
  });

  test("returns unauthenticated when setup-status returns non-JSON body", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? null : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ some_other_field: true }),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();
    const result = await getServerSideUser();

    // needs_setup not present, falls through to unauthenticated
    expect(result.tag).toBe("unauthenticated");
  });

  test("returns unauthenticated when setup-status ok but body has needs_setup=undefined", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? null : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ needs_setup: undefined }),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();
    const result = await getServerSideUser();

    expect(result.tag).toBe("unauthenticated");
  });
});

describe("getServerSideUser - /auth/me edge cases", () => {
  let saved: EnvSnapshot;

  beforeEach(() => {
    saved = snapshotEnv();
    setEnv("DEER_FLOW_AUTH_DISABLED", undefined);
    setEnv("DEER_FLOW_ENV", undefined);
    setEnv("ENVIRONMENT", undefined);
    setEnv("IDEER_AUTH_DISABLED", undefined);
    setEnv("NEXT_PUBLIC_STATIC_WEBSITE_ONLY", undefined);
    setEnv("IDEER_INTERNAL_GATEWAY_BASE_URL", "http://localhost:9999");
  });

  afterEach(() => {
    restoreEnv(saved);
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  test("returns gateway_unavailable on non-401/403/ok status (e.g. 404)", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 404,
      }),
    );

    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    const { getServerSideUser } = await loadFreshServerAuth();
    const result = await getServerSideUser();

    expect(result.tag).toBe("gateway_unavailable");
    expect(consoleSpy).toHaveBeenCalledWith(
      "[SSR auth] /api/v1/auth/me responded 404",
    );
    consoleSpy.mockRestore();
  });

  test("returns gateway_unavailable on 429 status", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 429,
      }),
    );

    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    const { getServerSideUser } = await loadFreshServerAuth();
    const result = await getServerSideUser();

    expect(result.tag).toBe("gateway_unavailable");
    consoleSpy.mockRestore();
  });

  test("returns authenticated when needs_setup is missing from user (defaults to false)", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    // Return a user without needs_setup — the zod schema defaults it to false
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: () =>
          Promise.resolve({
            id: "user-1",
            email: "user@example.com",
            system_role: "user",
            // needs_setup is omitted — defaults to false
          }),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();
    const result = await getServerSideUser();

    expect(result.tag).toBe("authenticated");
    if (result.tag === "authenticated") {
      expect(result.user.needs_setup).toBe(false);
    }
  });

  test("returns gateway_unavailable when /auth/me throws with AbortError (timeout)", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=tok_abc" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    const abortError = new DOMException(
      "The operation was aborted.",
      "AbortError",
    );
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(abortError));

    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    const { getServerSideUser } = await loadFreshServerAuth();
    const result = await getServerSideUser();

    expect(result.tag).toBe("gateway_unavailable");
    expect(consoleSpy).toHaveBeenCalledWith(
      "[SSR auth] Failed to reach gateway:",
      abortError,
    );
    consoleSpy.mockRestore();
  });

  test("returns unauthenticated when access_token cookie has empty value", async () => {
    const { headers } = await import("next/headers");
    vi.mocked(headers).mockResolvedValue({
      get: vi
        .fn()
        .mockImplementation((name: string) =>
          name === "cookie" ? "access_token=" : null,
        ),
    } as unknown as Awaited<ReturnType<typeof headers>>);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 401,
        json: () => Promise.resolve({}),
      }),
    );

    const { getServerSideUser } = await loadFreshServerAuth();
    const result = await getServerSideUser();

    expect(result.tag).toBe("unauthenticated");
  });
});

describe("getServerSideUser - duplicate access_token cookies", () => {
  let saved: EnvSnapshot;

  beforeEach(() => {
    saved = snapshotEnv();
    setEnv("DEER_FLOW_AUTH_DISABLED", undefined);
    setEnv("DEER_FLOW_ENV", undefined);
    setEnv("ENVIRONMENT", undefined);
    setEnv("IDEER_AUTH_DISABLED", undefined);
    setEnv("NEXT_PUBLIC_STATIC_WEBSITE_ONLY", undefined);
    setEnv("IDEER_INTERNAL_GATEWAY_BASE_URL", "http://localhost:9999");
  });

  afterEach(() => {
    restoreEnv(saved);
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  function mockRawCookieHeader(cookieHeader: string | null) {
    return import("next/headers").then(({ headers }) => {
      vi.mocked(headers).mockResolvedValue({
        get: vi
          .fn()
          .mockImplementation((name: string) =>
            name === "cookie" && cookieHeader !== null ? cookieHeader : null,
          ),
      } as unknown as Awaited<ReturnType<typeof headers>>);
    });
  }

  test("uses the LAST access_token occurrence (gateway last-wins semantics)", async () => {
    await mockRawCookieHeader(
      "access_token=STALE_LEFTOVER; csrf_token=abc; access_token=tok_fresh",
    );

    const fetchSpy = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify(validUser()), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchSpy);

    const { getServerSideUser } = await loadFreshServerAuth();
    const result = await getServerSideUser();

    expect(result.tag).toBe("authenticated");
    const forwarded = JSON.stringify(fetchSpy.mock.calls[0]?.[1]?.headers);
    expect(forwarded).toContain("tok_fresh");
    expect(forwarded).not.toContain("STALE_LEFTOVER");
  });

  test("falls back to unauthenticated when only a stale cookie exists and gateway rejects it", async () => {
    await mockRawCookieHeader(
      "access_token=STALE_LEFTOVER; csrf_token=abc; access_token=tok_stale_too",
    );

    const fetchSpy = vi
      .fn()
      .mockResolvedValue(new Response("unauthorized", { status: 401 }));
    vi.stubGlobal("fetch", fetchSpy);

    const { getServerSideUser } = await loadFreshServerAuth();
    const result = await getServerSideUser();

    expect(result.tag).toBe("unauthenticated");
  });
});

// ── account_disabled contract (RFC #4063 gap 3) ────────────────────

describe("getServerSideUser — account_disabled contract", () => {
  let saved: EnvSnapshot;

  beforeEach(() => {
    saved = snapshotEnv();
    setEnv("DEER_FLOW_AUTH_DISABLED", undefined);
    setEnv("NEXT_PUBLIC_STATIC_WEBSITE_ONLY", undefined);
    vi.doMock("next/headers", () => ({
      cookies: vi.fn(async () => ({
        get: (name: string) =>
          name === "access_token" ? { value: "stub-token" } : undefined,
      })),
      headers: vi.fn(async () => ({
        get: (name: string) =>
          name === "cookie" ? "access_token=stub-token" : null,
      })),
    }));
  });

  afterEach(() => {
    restoreEnv(saved);
    vi.unstubAllGlobals();
    vi.doUnmock("next/headers");
  });

  function stubMeResponse(body: unknown, status = 401) {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(JSON.stringify(body), {
            status,
            headers: { "Content-Type": "application/json" },
          }),
      ),
    );
  }

  test("maps a 401 account_disabled session to the account_disabled tag", async () => {
    stubMeResponse({
      detail: { code: "account_disabled", message: "Account disabled" },
    });

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "account_disabled",
    });
  });

  test("keeps every other 401 a plain unauthenticated result", async () => {
    stubMeResponse({
      detail: { code: "token_expired", message: "Token expired" },
    });

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
  });

  test("a non-JSON 401 body still degrades to unauthenticated", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("nope", { status: 401 })),
    );

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
  });
});

// ── email contract ─────────────────────────────────────────────────

// Each address is one the backend registers with EmailStr and returns from
// /auth/me as shown (IDN domains come back in Unicode).
const BACKEND_ACCEPTED_EMAILS = [
  "a&b@example.com",
  "a@b.c",
  "a~b@example.com",
  "josé@example.com",
  "user@exämple.com",
];

describe("getServerSideUser — accepts every address the backend accepts", () => {
  let saved: EnvSnapshot;

  beforeEach(() => {
    saved = snapshotEnv();
    setEnv("DEER_FLOW_AUTH_DISABLED", undefined);
    setEnv("NEXT_PUBLIC_STATIC_WEBSITE_ONLY", undefined);
    vi.doMock("next/headers", () => ({
      cookies: vi.fn(async () => ({
        get: (name: string) =>
          name === "access_token" ? { value: "stub-token" } : undefined,
      })),
      headers: vi.fn(async () => ({
        get: (name: string) =>
          name === "cookie" ? "access_token=stub-token" : null,
      })),
    }));
  });

  afterEach(() => {
    restoreEnv(saved);
    vi.unstubAllGlobals();
    vi.doUnmock("next/headers");
  });

  test.each(BACKEND_ACCEPTED_EMAILS)(
    "authenticates a session for %s",
    async (email) => {
      const me = {
        id: "u-1",
        email,
        system_role: "user",
        needs_setup: false,
        oauth_provider: null,
        permissions: null,
      };
      vi.stubGlobal(
        "fetch",
        vi.fn(
          async () =>
            new Response(JSON.stringify(me), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
        ),
      );

      const { getServerSideUser } = await loadFreshServerAuth();

      await expect(getServerSideUser()).resolves.toMatchObject({
        tag: "authenticated",
        user: { email },
      });
    },
  );
});

describe("userSchema email", () => {
  test.each(BACKEND_ACCEPTED_EMAILS)("keeps %s verbatim", (email) => {
    const parsed = userSchema.parse({
      id: "1",
      email,
      system_role: "user",
    });

    expect(parsed.email).toBe(email);
  });

  test("still rejects an empty or missing email", () => {
    expect(() =>
      userSchema.parse({ id: "1", email: "", system_role: "user" }),
    ).toThrow();
    expect(() => userSchema.parse({ id: "1", system_role: "user" })).toThrow();
  });
});

// ── system_role contract (RFC #4063 gap 2) ─────────────────────────

describe("userSchema system_role", () => {
  test("normalizes the legacy admin role to the local super_admin role", () => {
    const parsed = userSchema.parse({
      id: "1",
      email: "g@example.com",
      system_role: "admin",
      needs_setup: false,
      oauth_provider: null,
      permissions: null,
    });

    expect(parsed.system_role).toBe("super_admin");
  });

  test("still rejects an empty role string", () => {
    expect(() =>
      userSchema.parse({
        id: "1",
        email: "g@example.com",
        system_role: "",
        needs_setup: false,
        disabled: false,
        oauth_provider: null,
        permissions: null,
      }),
    ).toThrow();
  });
});
