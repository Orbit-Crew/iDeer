import { describe, expect, test, vi, afterEach } from "vitest";

vi.mock("@/core/api/fetcher", () => ({
  fetch: vi.fn(),
}));

vi.mock("@/core/api/errors", () => ({
  extractError: vi.fn(),
  parseErrorDetail: vi.fn(),
  formatDetail: vi.fn((detail: unknown, action: string, statusText: string) => {
    if (typeof detail === "string") return detail;
    if (typeof detail === "object" && detail !== null && "message" in detail)
      return (detail as { message: string }).message;
    return `${action}: ${statusText}`;
  }),
}));

vi.mock("@/core/config", () => ({
  getBackendBaseURL: vi.fn(() => "http://localhost:8000"),
}));

import {
  listAgents,
  getAgent,
  createAgent,
  AgentsApiDisabledError,
  exportAgentPackage,
  importAgentPackage,
  updateAgent,
  deleteAgent,
  checkAgentName,
  exportAgent,
  importAgent,
  toggleAgentFavorite,
  AgentNameCheckError,
} from "@/core/agents/api";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
import { extractError, parseErrorDetail } from "@/core/api/errors";
import { fetch } from "@/core/api/fetcher";

const mockFetch = fetch as ReturnType<typeof vi.fn>;
const mockExtractError = extractError as ReturnType<typeof vi.fn>;
const mockParseErrorDetail = parseErrorDetail as ReturnType<typeof vi.fn>;

afterEach(() => {
  vi.resetAllMocks();
});

// ── listAgents ───────────────────────────────────────────────────────────

describe("listAgents", () => {
  test("returns canonical Agents mapped to route identities", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve({
          items: [
            {
              id: "11111111-1111-1111-1111-111111111111",
              type: "agent",
              slug: "shared-agent",
              display_name: "Shared Agent",
              owner_id: "owner",
              visibility: "public",
              scope_department_id: null,
              latest_version: 1,
              draft_revision: 1,
              can_modify: false,
              provenance: "bundled",
            },
          ],
          total: 1,
        }),
    });

    const result = await listAgents();

    expect(mockFetch).toHaveBeenCalledTimes(1);
    expect(mockFetch).toHaveBeenCalledWith(
      "http://localhost:8000/api/resources?type=agent&limit=200",
    );
    expect(result).toEqual([
      expect.objectContaining({
        resource_id: "11111111-1111-1111-1111-111111111111",
        // Post-merge canonical surface: `name` mirrors the route identity
        // (slug) so API-identifier consumers can pass it back verbatim.
        name: "shared-agent",
        slug: "shared-agent",
        display_name: "Shared Agent",
        read_only: true,
        // Origin passes through untouched; presentation keys curated copy
        // on it instead of can_modify.
        provenance: "bundled",
      }),
    ]);
  });

  test("maps published agent summary fields from the resource list response", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve({
          items: [
            {
              id: "11111111-1111-1111-1111-111111111111",
              type: "agent",
              slug: "mainline-dev",
              display_name: "Mainline Dev",
              owner_id: "owner",
              visibility: "public",
              scope_department_id: null,
              latest_version: 1,
              draft_revision: 0,
              can_modify: false,
              model: "gpt-4",
              tool_groups: ["file:read", "bash"],
              skills: ["grill-with-docs", "tdd"],
            },
          ],
          total: 1,
        }),
    });

    const result = await listAgents();

    expect(result[0]).toEqual(
      expect.objectContaining({
        model: "gpt-4",
        tool_groups: ["file:read", "bash"],
        skills: ["grill-with-docs", "tdd"],
      }),
    );
  });

  test("loads every canonical Agent page", async () => {
    const first = {
      id: "11111111-1111-1111-1111-111111111111",
      type: "agent",
      slug: "first",
      display_name: "First Expert",
      owner_id: "owner",
      visibility: "public",
      scope_department_id: null,
      latest_version: 1,
      draft_revision: 1,
      can_modify: false,
    };
    const second = {
      ...first,
      id: "22222222-2222-2222-2222-222222222222",
      slug: "second",
      display_name: "Second Expert",
    };
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        json: () =>
          Promise.resolve({
            items: Array.from({ length: 200 }, (_, index) => ({
              ...first,
              id: `${index}`,
            })),
            total: 201,
            offset: 0,
            limit: 200,
          }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: () =>
          Promise.resolve({
            items: [second],
            total: 201,
            offset: 200,
            limit: 200,
          }),
      });

    const result = await listAgents();
    expect(result).toHaveLength(201);
    expect(result.at(-1)).toEqual(expect.objectContaining({ name: "second" }));
    expect(mockFetch).toHaveBeenNthCalledWith(
      2,
      "http://localhost:8000/api/resources?type=agent&limit=200&offset=200",
    );
  });

  test("calls extractError on failure", async () => {
    mockFetch.mockResolvedValue({ ok: false });
    mockExtractError.mockRejectedValue(
      new Error("Failed to load canonical agents"),
    );

    await expect(listAgents()).rejects.toThrow(
      "Failed to load canonical agents",
    );
    expect(mockExtractError).toHaveBeenCalledWith(
      expect.anything(),
      "Failed to load canonical agents",
    );
  });

  test("lists canonical Agents only, never reads the legacy Agent list", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve({ items: [], total: 0 }),
    });

    await expect(listAgents()).resolves.toEqual([]);
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  test("loads a UUID Agent from the canonical resources facade", async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: () =>
        Promise.resolve({
          resource: {
            id: "11111111-1111-1111-1111-111111111111",
            type: "agent",
            slug: "shared-agent",
            display_name: "Shared Agent",
            owner_id: "owner",
            visibility: "public",
            scope_department_id: null,
            draft_revision: 1,
            can_modify: false,
          },
          content: {
            config: {
              description: "Shared description",
              model: "gpt-4",
              tool_groups: ["web"],
              skills: [],
            },
            soul: "Shared soul",
          },
        }),
    });

    const result = await getAgent("11111111-1111-1111-1111-111111111111");

    expect(mockFetch).toHaveBeenCalledWith(
      "http://localhost:8000/api/resources/11111111-1111-1111-1111-111111111111/published",
    );
    expect(result).toEqual(
      expect.objectContaining({
        resource_id: "11111111-1111-1111-1111-111111111111",
        // `name` mirrors the route identity (slug) on the post-merge surface.
        name: "shared-agent",
        description: "Shared description",
        soul: "Shared soul",
      }),
    );
  });
});

// ── getAgent ─────────────────────────────────────────────────────────────

describe("getAgent", () => {
  test("calls extractError on failure", async () => {
    mockFetch.mockResolvedValue({ ok: false });
    mockExtractError.mockRejectedValue(new Error("Agent not found"));

    await expect(getAgent("nonexistent")).rejects.toThrow("Agent not found");
  });
});

// ── createAgent ──────────────────────────────────────────────────────────

describe("createAgent", () => {
  test("creates, drafts, and publishes a private canonical Agent", async () => {
    const resourceId = "11111111-1111-1111-1111-111111111111";
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        json: () =>
          Promise.resolve({
            id: resourceId,
            type: "agent",
            slug: "new-agent",
            display_name: "new-agent",
            owner_id: "owner",
            visibility: "private",
            scope_department_id: null,
            latest_version: 0,
            draft_revision: 0,
            can_modify: true,
          }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: () => Promise.resolve({ revision: 1 }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: () => Promise.resolve({ version: 1 }),
      });

    const result = await createAgent({ name: "new-agent", description: "New" });

    expect(mockFetch.mock.calls.map((call) => call[0])).toEqual([
      "http://localhost:8000/api/resources",
      `http://localhost:8000/api/resources/${resourceId}/agent-draft`,
      `http://localhost:8000/api/resources/${resourceId}/publish`,
    ]);
    expect(mockFetch).toHaveBeenNthCalledWith(
      1,
      "http://localhost:8000/api/resources",
      expect.objectContaining({
        method: "POST",
        headers: { "Content-Type": "application/json" },
      }),
    );
    expect(result).toMatchObject({
      resource_id: resourceId,
      name: "new-agent",
      read_only: false,
    });
  });

  test("delegates canonical resource creation failures", async () => {
    mockFetch.mockResolvedValue({ ok: false, status: 403 });
    mockExtractError.mockRejectedValue(new Error("create failed"));

    await expect(createAgent({ name: "test" })).rejects.toThrow(
      "create failed",
    );
  });

  test("submits non-private visibility through approval after publishing", async () => {
    const resourceId = "11111111-1111-1111-1111-111111111111";
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        json: () =>
          Promise.resolve({
            id: resourceId,
            type: "agent",
            slug: "shared-agent",
            display_name: "shared-agent",
            owner_id: "owner",
            visibility: "private",
            scope_department_id: null,
            latest_version: 0,
            draft_revision: 0,
            can_modify: true,
          }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: () => Promise.resolve({ revision: 1 }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: () => Promise.resolve({ version: 1 }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: () => Promise.resolve({ id: "app" }),
      });

    await createAgent({ name: "shared-agent", visibility: "public" });

    expect(mockFetch).toHaveBeenNthCalledWith(
      4,
      `http://localhost:8000/api/resources/${resourceId}/visibility-applications`,
      expect.objectContaining({ method: "POST" }),
    );
  });
});

// ── updateAgent ──────────────────────────────────────────────────────────

describe("updateAgent", () => {
  test("calls extractError on failure", async () => {
    mockFetch.mockResolvedValue({ ok: false });
    mockExtractError.mockRejectedValue(new Error("Failed to update agent"));

    await expect(
      updateAgent("agent1", { description: "test" }),
    ).rejects.toThrow("Failed to update agent");
  });

  test("saves and publishes canonical Agent drafts by UUID", async () => {
    const resourceId = "11111111-1111-1111-1111-111111111111";
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        json: () => Promise.resolve({ revision: 3 }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: () => Promise.resolve({ version: 2 }),
      })
      // Post-merge updateAgent re-reads the published agent so callers get
      // the fresh published state back.
      .mockResolvedValueOnce({
        ok: true,
        json: () =>
          Promise.resolve({
            resource: {
              id: resourceId,
              type: "agent",
              slug: "shared-agent",
              display_name: "Shared Agent",
              owner_id: "owner",
              visibility: "private",
              scope_department_id: null,
              latest_version: 2,
              draft_revision: 3,
              can_modify: true,
            },
            content: {
              config: { description: "Updated" },
              soul: "Soul",
            },
          }),
      });

    const result = await updateAgent(resourceId, {
      description: "Updated",
      skills: ["22222222-2222-2222-2222-222222222222"],
      soul: "Soul",
      draft_revision: 2,
    });

    expect(mockFetch).toHaveBeenNthCalledWith(
      1,
      `http://localhost:8000/api/resources/${resourceId}/agent-draft`,
      expect.objectContaining({
        method: "PUT",
        body: expect.stringContaining('"expected_revision":2'),
      }),
    );
    expect(mockFetch).toHaveBeenNthCalledWith(
      2,
      `http://localhost:8000/api/resources/${resourceId}/publish`,
      expect.objectContaining({ method: "POST" }),
    );
    expect(mockFetch).toHaveBeenNthCalledWith(
      3,
      `http://localhost:8000/api/resources/${resourceId}/published`,
    );
    expect(result).toMatchObject({
      resource_id: resourceId,
      description: "Updated",
      soul: "Soul",
    });
  });
});

// ── deleteAgent ──────────────────────────────────────────────────────────

describe("deleteAgent", () => {
  test("calls extractError on failure", async () => {
    mockFetch.mockResolvedValue({ ok: false });
    mockExtractError.mockRejectedValue(new Error("Failed to delete agent"));

    await expect(deleteAgent("agent1")).rejects.toThrow(
      "Failed to delete agent",
    );
  });

  test("archives canonical Agents instead of hard deleting them", async () => {
    const resourceId = "11111111-1111-1111-1111-111111111111";
    mockFetch.mockResolvedValue({ ok: true });

    await deleteAgent(resourceId);

    expect(mockFetch).toHaveBeenCalledWith(
      `http://localhost:8000/api/resources/${resourceId}/archive`,
      { method: "POST" },
    );
  });
});

describe("toggleAgentFavorite", () => {
  test("uses extractError when toggling favorite fails", async () => {
    mockFetch.mockResolvedValue({ ok: false });
    mockExtractError.mockRejectedValue(new Error("favorite failed"));

    await expect(toggleAgentFavorite("agent1")).rejects.toThrow(
      "favorite failed",
    );
  });

  test("unfavorites canonical Agents with the user-scoped resource endpoint", async () => {
    const resourceId = "11111111-1111-1111-1111-111111111111";
    mockFetch.mockResolvedValue({ ok: true });

    await expect(toggleAgentFavorite(resourceId, true)).resolves.toEqual({
      success: true,
      is_favorited: false,
    });
    expect(mockFetch).toHaveBeenCalledWith(
      `http://localhost:8000/api/resources/${resourceId}/favorite`,
      { method: "DELETE" },
    );
  });
});

// ── checkAgentName ───────────────────────────────────────────────────────

describe("checkAgentName", () => {
  test("throws AgentNameCheckError on network failure", async () => {
    mockFetch.mockRejectedValue(new Error("Network error"));

    await expect(checkAgentName("test")).rejects.toThrow(AgentNameCheckError);
    await expect(checkAgentName("test")).rejects.toThrow(
      "Could not reach the iDeer backend",
    );
  });

  test("throws AgentNameCheckError for backend_unreachable status (502)", async () => {
    mockFetch.mockResolvedValue({
      ok: false,
      status: 502,
      statusText: "Bad Gateway",
    });
    mockParseErrorDetail.mockResolvedValue({ detail: undefined });

    await expect(checkAgentName("test")).rejects.toThrow(AgentNameCheckError);
  });

  test("throws AgentNameCheckError for 503 status", async () => {
    mockFetch.mockResolvedValue({
      ok: false,
      status: 503,
      statusText: "Service Unavailable",
    });
    mockParseErrorDetail.mockResolvedValue({ detail: undefined });

    await expect(checkAgentName("test")).rejects.toThrow(AgentNameCheckError);
  });

  test("throws AgentNameCheckError for 504 status", async () => {
    mockFetch.mockResolvedValue({
      ok: false,
      status: 504,
      statusText: "Gateway Timeout",
    });
    mockParseErrorDetail.mockResolvedValue({ detail: undefined });

    await expect(checkAgentName("test")).rejects.toThrow(AgentNameCheckError);
  });

  test("throws AgentNameCheckError with request_failed for other errors", async () => {
    mockFetch.mockResolvedValue({
      ok: false,
      status: 400,
      statusText: "Bad Request",
    });
    mockParseErrorDetail.mockResolvedValue({ detail: "Invalid name" });

    try {
      await checkAgentName("test");
      expect.fail("Should have thrown");
    } catch (error) {
      expect(error).toBeInstanceOf(AgentNameCheckError);
      if (error instanceof AgentNameCheckError) {
        expect(error.reason).toBe("request_failed");
      }
    }
  });

  test("reports an alias hit as unavailable", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve({
          id: "11111111-1111-1111-1111-111111111111",
          type: "agent",
          slug: "existing-agent",
          display_name: "existing-agent",
          owner_id: "owner",
          visibility: "private",
          scope_department_id: null,
          latest_version: 1,
          draft_revision: 1,
          system_owned: false,
          can_modify: true,
        }),
    });

    const result = await checkAgentName("existing-agent");

    expect(result).toEqual({ available: false, name: "existing-agent" });
    expect(mockFetch).toHaveBeenNthCalledWith(
      1,
      "http://localhost:8000/api/resources/aliases/agent/existing-agent",
    );
  });

  test("reports an alias miss as available", async () => {
    mockFetch.mockResolvedValueOnce({ ok: false, status: 404 });

    const result = await checkAgentName("fresh-agent");

    expect(result).toEqual({ available: true, name: "fresh-agent" });
    expect(mockFetch).toHaveBeenNthCalledWith(
      1,
      "http://localhost:8000/api/resources/aliases/agent/fresh-agent",
    );
  });

  test("throws AgentNameCheckError when the alias lookup fails", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: false,
      status: 500,
      statusText: "Server Error",
    });
    mockParseErrorDetail.mockResolvedValue({ detail: undefined });

    await expect(checkAgentName("test")).rejects.toThrow(AgentNameCheckError);
  });
});

// ── exportAgent ──────────────────────────────────────────────────────────

describe("exportAgent", () => {
  test("calls extractError on failure", async () => {
    mockFetch.mockResolvedValue({ ok: false });
    mockExtractError.mockRejectedValue(new Error("Failed to export agent"));

    await expect(exportAgent("agent1")).rejects.toThrow(
      "Failed to export agent",
    );
  });

  test("exports a canonical immutable Agent version by UUID", async () => {
    const resourceId = "11111111-1111-1111-1111-111111111111";
    const mockBlob = new Blob(["canonical"]);
    mockFetch.mockResolvedValue({
      ok: true,
      blob: () => Promise.resolve(mockBlob),
    });

    await expect(exportAgent(resourceId)).resolves.toBe(mockBlob);
    expect(mockFetch).toHaveBeenCalledWith(
      `http://localhost:8000/api/resources/${resourceId}/export`,
      { method: "GET" },
    );
  });
});

// ── importAgent ──────────────────────────────────────────────────────────

describe("importAgent", () => {
  test("imports a canonical ZIP and reloads its published UUID version", async () => {
    const resourceId = "11111111-1111-1111-1111-111111111111";
    const file = new File(["zip"], "reviewer-v1.zip", {
      type: "application/zip",
    });
    const resource = {
      id: resourceId,
      type: "agent",
      slug: "reviewer",
      display_name: "reviewer",
      owner_id: "owner",
      visibility: "private",
      scope_department_id: null,
      latest_version: 1,
      draft_revision: 1,
      system_owned: false,
      can_modify: true,
    };
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        json: () => Promise.resolve(resource),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: () =>
          Promise.resolve({
            resource,
            version: { version: 1 },
            content: { config: { description: "Reviewer" }, soul: "Review" },
          }),
      });

    const result = await importAgent(file);

    expect(mockFetch).toHaveBeenNthCalledWith(
      1,
      "http://localhost:8000/api/resources/import/agent",
      expect.objectContaining({ method: "POST", body: expect.any(FormData) }),
    );
    expect(result).toMatchObject({ resource_id: resourceId, slug: "reviewer" });
  });
});

// ── AgentNameCheckError ──────────────────────────────────────────────────

describe("AgentNameCheckError", () => {
  test("has correct name and reason", () => {
    const error = new AgentNameCheckError(
      "test message",
      "backend_unreachable",
    );
    expect(error.name).toBe("AgentNameCheckError");
    expect(error.message).toBe("test message");
    expect(error.reason).toBe("backend_unreachable");
  });

  test("is instance of Error", () => {
    const error = new AgentNameCheckError("msg", "request_failed");
    expect(error).toBeInstanceOf(Error);
  });
});

describe("agent portability", () => {
  const agentPackage = {
    format: "deerflow.custom-agent" as const,
    version: 1 as const,
    agent: {
      name: "research-lead",
      description: "Coordinates research",
      model: "agent-model",
      tool_groups: ["web"],
      skills: ["literature-review"],
      allowed_subagents: ["researcher"],
      soul: "Delegate and synthesize.",
    },
  };

  test("exports the versioned package", async () => {
    mockFetch.mockReset();
    mockFetch.mockResolvedValueOnce(jsonResponse(200, agentPackage));

    await expect(exportAgentPackage("research lead/unsafe")).resolves.toEqual(
      agentPackage,
    );
    expect(mockFetch).toHaveBeenCalledWith(
      "http://localhost:8000/api/agents/research%20lead%2Funsafe/export",
    );
  });

  test("imports the exact package with an optional target name", async () => {
    mockFetch.mockReset();
    mockFetch.mockResolvedValueOnce(
      jsonResponse(201, { ...agentPackage.agent, name: "research-copy" }),
    );

    await importAgentPackage(agentPackage, "research-copy");

    const [url, init] = mockFetch.mock.calls[0]!;
    expect(url).toBe(
      "http://localhost:8000/api/agents/import?name=research-copy",
    );
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual(agentPackage);
  });

  test("surfaces explicit import conflicts from the backend", async () => {
    mockFetch.mockReset();
    mockFetch.mockResolvedValueOnce(
      jsonResponse(409, { detail: "Agent 'research-lead' already exists" }),
    );

    await expect(importAgentPackage(agentPackage)).rejects.toThrow(
      "Agent 'research-lead' already exists",
    );
  });

  test.each([
    {
      detail: [
        {
          type: "string_pattern_mismatch",
          loc: ["body", "agent", "name"],
          msg: "String should match pattern '^[A-Za-z0-9-]+$'",
          input: "research lead",
        },
      ],
      message: "String should match pattern '^[A-Za-z0-9-]+$'",
    },
    {
      detail: [
        {
          type: "literal_error",
          loc: ["body", "format"],
          msg: "Input should be 'deerflow.custom-agent'",
          input: "old-format",
        },
        {
          type: "extra_forbidden",
          loc: ["body", "agent", "github"],
          msg: "Extra inputs are not permitted",
          input: {},
        },
      ],
      message:
        "Input should be 'deerflow.custom-agent'; Extra inputs are not permitted",
    },
  ])(
    "surfaces package validation messages: $message",
    async ({ detail, message }) => {
      mockFetch.mockReset();
      mockFetch.mockResolvedValueOnce(jsonResponse(422, { detail }));

      await expect(importAgentPackage(agentPackage)).rejects.toMatchObject({
        message,
      });
    },
  );

  test("keeps readable validation messages when some entries are malformed", async () => {
    mockFetch.mockReset();
    mockFetch.mockResolvedValueOnce(
      jsonResponse(422, {
        detail: [null, { msg: 42 }, { msg: " " }, { msg: "Field required" }],
      }),
    );

    await expect(importAgentPackage(agentPackage)).rejects.toMatchObject({
      message: "Field required",
    });
  });

  test.each([
    null,
    { detail: { unexpected: "value" } },
    { detail: [] },
    { detail: [null, { msg: 42 }] },
    { detail: " " },
  ])(
    "falls back when an import error has no usable detail: %j",
    async (body) => {
      mockFetch.mockReset();
      mockFetch.mockResolvedValueOnce(
        new Response(JSON.stringify(body), {
          status: 503,
          statusText: "Service Unavailable",
        }),
      );

      await expect(importAgentPackage(agentPackage)).rejects.toMatchObject({
        message: "Failed to import agent: Service Unavailable",
      });
    },
  );

  test("falls back when an import error body is not JSON", async () => {
    mockFetch.mockReset();
    mockFetch.mockResolvedValueOnce(
      new Response("<html>Bad Gateway</html>", {
        status: 502,
        statusText: "Bad Gateway",
      }),
    );

    await expect(importAgentPackage(agentPackage)).rejects.toMatchObject({
      message: "Failed to import agent: Bad Gateway",
    });
  });
});

describe("checkAgentName — agents_api disabled detection", () => {
  test("recognises agents_api disabled detail and throws AgentsApiDisabledError", async () => {
    const detail =
      "Custom-agent management API is disabled. Set agents_api.enabled=true to expose agent and user-profile routes over HTTP.";
    mockFetch.mockReset();
    mockFetch.mockResolvedValueOnce({
      ok: false,
      status: 403,
      statusText: "Forbidden",
    });
    mockParseErrorDetail.mockResolvedValueOnce({ detail });

    await expect(checkAgentName("dealagent")).rejects.toBeInstanceOf(
      AgentsApiDisabledError,
    );
  });
});
