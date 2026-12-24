import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import React from "react";
import { toast } from "sonner";
import { describe, it, test, expect, vi, beforeEach, afterEach } from "vitest";

vi.mock("@/core/api/fetcher", () => ({
  fetch: vi.fn(),
}));

vi.mock("sonner", () => ({
  toast: {
    error: vi.fn(),
  },
}));

vi.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({
    user: { id: "user-1", system_role: "super_admin" },
  }),
}));

vi.mock("@/env", () => ({
  env: {
    NEXT_PUBLIC_BACKEND_BASE_URL: "",
    NEXT_PUBLIC_STATIC_WEBSITE_ONLY: "false",
  },
}));

import { fetch } from "@/core/api/fetcher";
import { MCPConfigRequestError, loadMCPConfig } from "@/core/mcp/api";
import {
  getEnableMCPServerMutationOptions,
  getMCPServerMutationOptions,
  useEnableMCPServer,
  useMCPConfig,
  useMCPServerMutation,
} from "@/core/mcp/hooks";

const mockedFetch = vi.mocked(fetch);
const mockedToastError = vi.mocked(toast.error);

const MOCK_MCP_CONFIG = {
  mcp_servers: {
    "test-server": {
      enabled: true,
      type: "stdio" as const,
      command: "node",
      args: ["server.js"],
      env: {},
      headers: {},
      description: "Test server",
    },
    "another-server": {
      enabled: false,
      type: "sse" as const,
      url: "http://localhost:3001",
      args: [],
      env: {},
      headers: {},
      description: "Another server",
    },
  },
};

function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, retryDelay: 0 },
      mutations: { retry: false },
    },
  });
}

function makeClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retryDelay: 0,
      },
    },
  });
}

function makeWrapper(queryClient?: QueryClient) {
  const client = queryClient ?? createQueryClient();
  return {
    wrapper: function Wrapper({ children }: { children: React.ReactNode }) {
      return React.createElement(QueryClientProvider, { client }, children);
    },
    queryClient: client,
  };
}

describe("useMCPConfig", () => {
  beforeEach(() => {
    mockedFetch.mockReset();
    mockedToastError.mockReset();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  test("returns MCP config on success", async () => {
    mockedFetch.mockResolvedValue(
      new Response(JSON.stringify(MOCK_MCP_CONFIG), { status: 200 }),
    );
    const { wrapper } = makeWrapper();
    const { result } = renderHook(() => useMCPConfig(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.config).toBeDefined();
    expect(result.current.config?.mcp_servers["test-server"]?.enabled).toBe(
      true,
    );
    expect(result.current.error).toBeNull();
  });

  test("returns undefined config on error", async () => {
    mockedFetch.mockResolvedValue(
      new Response(JSON.stringify({ detail: "Network error" }), {
        status: 500,
      }),
    );
    const { wrapper } = makeWrapper();
    const { result } = renderHook(() => useMCPConfig(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.config).toBeUndefined();
    expect(result.current.error).toBeDefined();
  });
});

describe("useMCPConfig retry policy", () => {
  beforeEach(() => {
    mockedFetch.mockReset();
    mockedToastError.mockReset();
  });

  it("does not retry when loadMCPConfig throws MCPConfigRequestError (403)", async () => {
    mockedFetch.mockResolvedValue({
      ok: false,
      status: 403,
      json: async () => ({ detail: "Forbidden" }),
    } as Response);

    const client = makeClient();
    await expect(
      client.fetchQuery({
        queryKey: ["mcpConfig"],
        queryFn: () => loadMCPConfig(),
        retry: (count, error) =>
          !(error instanceof MCPConfigRequestError) && count < 3,
      }),
    ).rejects.toBeInstanceOf(MCPConfigRequestError);

    expect(mockedFetch).toHaveBeenCalledTimes(1);
  });

  it("retries up to 3 times on generic errors", async () => {
    mockedFetch.mockRejectedValue(new Error("network down"));

    const client = makeClient();
    await expect(
      client.fetchQuery({
        queryKey: ["mcpConfig"],
        queryFn: () => loadMCPConfig(),
        retry: (count, error) =>
          !(error instanceof MCPConfigRequestError) && count < 3,
      }),
    ).rejects.toThrow("network down");

    // initial + 3 retries = 4 calls
    expect(mockedFetch).toHaveBeenCalledTimes(4);
  });

  it("does not retry on MCPConfigRequestError 5xx either (deterministic typed error)", async () => {
    mockedFetch.mockResolvedValue({
      ok: false,
      status: 500,
      json: async () => ({ detail: "Boom" }),
    } as Response);

    const client = makeClient();
    await expect(
      client.fetchQuery({
        queryKey: ["mcpConfig"],
        queryFn: () => loadMCPConfig(),
        retry: (count, error) =>
          !(error instanceof MCPConfigRequestError) && count < 3,
      }),
    ).rejects.toBeInstanceOf(MCPConfigRequestError);

    expect(mockedFetch).toHaveBeenCalledTimes(1);
  });
});

describe("useEnableMCPServer", () => {
  beforeEach(() => {
    mockedFetch.mockReset();
    mockedToastError.mockReset();
  });

  test("enables a disabled server via the state endpoint", async () => {
    mockedFetch.mockResolvedValue(
      new Response(JSON.stringify(MOCK_MCP_CONFIG), { status: 200 }),
    );
    const { wrapper } = makeWrapper();
    const { result } = renderHook(() => useEnableMCPServer(), { wrapper });

    result.current.mutate({ serverName: "another-server", enabled: true });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    const [url, request] = mockedFetch.mock.calls[0] as [string, RequestInit];
    expect(url.endsWith("/api/mcp/personal/config")).toBe(true);
    expect(request.method).toBe("PATCH");
    expect(JSON.parse(request.body as string)).toEqual({
      server_name: "another-server",
      enabled: true,
    });
  });

  test("surfaces an error when the state update fails", async () => {
    mockedFetch.mockResolvedValue(
      new Response(
        JSON.stringify({ detail: "Failed to update server state" }),
        { status: 500 },
      ),
    );
    const { wrapper } = makeWrapper();
    const { result } = renderHook(() => useEnableMCPServer(), { wrapper });

    result.current.mutate({ serverName: "test-server", enabled: false });

    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toBeDefined();
  });
});

describe("MCP config mutations", () => {
  beforeEach(() => {
    mockedFetch.mockReset();
    mockedToastError.mockReset();
  });

  test("creates servers via the create endpoint", async () => {
    mockedFetch.mockResolvedValue(
      new Response(JSON.stringify(MOCK_MCP_CONFIG), { status: 200 }),
    );
    const queryClient = createQueryClient();

    const { wrapper } = makeWrapper(queryClient);
    const { result } = renderHook(() => useMCPServerMutation(), { wrapper });

    result.current.mutate({
      operation: "create",
      servers: {
        "new-server": {
          enabled: true,
          type: "http",
          url: "http://localhost:3333",
          args: [],
          env: {},
          headers: {},
          description: "New server",
        },
      },
    });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const [url, request] = mockedFetch.mock.calls[0] as [string, RequestInit];
    expect(url.endsWith("/api/mcp/personal/config/servers")).toBe(true);
    expect(request.method).toBe("POST");
    expect(JSON.parse(request.body as string)).toEqual({
      mcp_servers: expect.objectContaining({
        "new-server": expect.objectContaining({ type: "http" }),
      }),
    });
  });

  test("updates an existing server via the update endpoint", async () => {
    mockedFetch.mockResolvedValue(
      new Response(JSON.stringify(MOCK_MCP_CONFIG), { status: 200 }),
    );
    const queryClient = createQueryClient();

    const { wrapper } = makeWrapper(queryClient);
    const { result } = renderHook(() => useMCPServerMutation(), { wrapper });

    result.current.mutate({
      operation: "update",
      serverName: "test-server",
      server: {
        ...MOCK_MCP_CONFIG.mcp_servers["test-server"],
        command: "python",
      },
    });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const [url, request] = mockedFetch.mock.calls[0] as [string, RequestInit];
    expect(url.endsWith("/api/mcp/personal/config/server")).toBe(true);
    expect(request.method).toBe("PUT");
    expect(JSON.parse(request.body as string)).toEqual({
      server_name: "test-server",
      server: expect.objectContaining({ command: "python" }),
    });
  });

  test("deletes a server via the delete endpoint", async () => {
    mockedFetch.mockResolvedValue(
      new Response(JSON.stringify(MOCK_MCP_CONFIG), { status: 200 }),
    );
    const queryClient = createQueryClient();

    const { wrapper } = makeWrapper(queryClient);
    const { result } = renderHook(() => useMCPServerMutation(), { wrapper });

    result.current.mutate({ operation: "delete", serverName: "test-server" });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const [url, request] = mockedFetch.mock.calls[0] as [string, RequestInit];
    expect(url.endsWith("/api/mcp/personal/config/servers/test-server")).toBe(
      true,
    );
    expect(request.method).toBe("DELETE");
  });

  test("surfaces an error when the mutation fails", async () => {
    mockedFetch.mockResolvedValue(
      new Response(JSON.stringify({ detail: "Failed to delete server" }), {
        status: 500,
      }),
    );
    const queryClient = createQueryClient();

    const { wrapper } = makeWrapper(queryClient);
    const { result } = renderHook(() => useMCPServerMutation(), { wrapper });

    result.current.mutate({ operation: "delete", serverName: "test-server" });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toBeDefined();
  });
});

describe.each(["deployment", "user"] as const)(
  "MCP server state mutation (%s)",
  (scope) => {
    beforeEach(() => {
      mockedFetch.mockReset();
      mockedToastError.mockReset();
    });

    it("invalidates MCP config after a successful targeted update", async () => {
      mockedFetch.mockResolvedValue(
        new Response(JSON.stringify({ mcp_servers: {} }), { status: 200 }),
      );
      const client = makeClient();
      const invalidateQueries = vi
        .spyOn(client, "invalidateQueries")
        .mockResolvedValue();
      const mutation = client
        .getMutationCache()
        .build(client, getEnableMCPServerMutationOptions(client, scope));

      await mutation.execute({ serverName: "github", enabled: false });
      const [url, request] = mockedFetch.mock.calls[0] as [string, RequestInit];
      expect(
        url.endsWith(
          scope === "user" ? "/api/mcp/personal/config" : "/api/mcp/config",
        ),
      ).toBe(true);
      expect(request.method).toBe("PATCH");

      expect(invalidateQueries).toHaveBeenCalledWith({
        queryKey: ["mcpConfig"],
      });
      expect(mockedToastError).not.toHaveBeenCalled();
    });

    it("shows the backend error detail when a targeted update fails", async () => {
      const detail =
        "MCP server 'semantic-scholar' uses disallowed stdio command 's2-mcp-server'.";
      mockedFetch.mockResolvedValue(
        new Response(JSON.stringify({ detail }), { status: 400 }),
      );
      const client = makeClient();
      const invalidateQueries = vi.spyOn(client, "invalidateQueries");
      const mutation = client
        .getMutationCache()
        .build(client, getEnableMCPServerMutationOptions(client, scope));

      await expect(
        mutation.execute({ serverName: "semantic-scholar", enabled: true }),
      ).rejects.toThrow(detail);

      expect(mockedToastError).toHaveBeenCalledWith(detail);
      expect(invalidateQueries).not.toHaveBeenCalled();
    });
  },
);

describe.each(["deployment", "user"] as const)(
  "MCP server CRUD mutation (%s)",
  (scope) => {
    beforeEach(() => {
      mockedFetch.mockReset();
      mockedToastError.mockReset();
    });

    it.each([
      {
        variables: {
          operation: "create" as const,
          servers: { github: { enabled: true, description: "GitHub" } },
        },
        path: "/api/mcp/config/servers",
        method: "POST",
        body: {
          mcp_servers: { github: { enabled: true, description: "GitHub" } },
        },
      },
      {
        variables: {
          operation: "update" as const,
          serverName: "github",
          server: { enabled: false, description: "GitHub tools" },
        },
        path: "/api/mcp/config/server",
        method: "PUT",
        body: {
          server_name: "github",
          server: { enabled: false, description: "GitHub tools" },
        },
      },
      {
        variables: {
          operation: "delete" as const,
          serverName: "team/tools",
        },
        path: "/api/mcp/config/servers/team%2Ftools",
        method: "DELETE",
        body: undefined,
      },
    ])(
      "sends a targeted $method request and invalidates the config",
      async ({ variables, path, method, body }) => {
        mockedFetch.mockResolvedValue(
          new Response(JSON.stringify({ mcp_servers: {} }), { status: 200 }),
        );
        const client = makeClient();
        const invalidateQueries = vi
          .spyOn(client, "invalidateQueries")
          .mockResolvedValue();
        const mutation = client
          .getMutationCache()
          .build(client, getMCPServerMutationOptions(client, scope));

        await mutation.execute(variables);

        const [url, request] = mockedFetch.mock.calls[0] as [
          string,
          RequestInit,
        ];
        expect(
          url.endsWith(
            scope === "user"
              ? path.replace("/mcp/config", "/mcp/personal/config")
              : path,
          ),
        ).toBe(true);
        expect(request.method).toBe(method);
        if (body === undefined) {
          expect(request.body).toBeUndefined();
        } else {
          expect(JSON.parse(request.body as string)).toEqual(body);
        }
        expect(invalidateQueries).toHaveBeenCalledWith({
          queryKey: ["mcpConfig"],
        });
        expect(mockedToastError).not.toHaveBeenCalled();
      },
    );

    it("keeps an empty server name addressable without a DELETE body", async () => {
      mockedFetch.mockResolvedValue(
        new Response(JSON.stringify({ mcp_servers: {} }), { status: 200 }),
      );
      const client = makeClient();
      vi.spyOn(client, "invalidateQueries").mockResolvedValue();
      const mutation = client
        .getMutationCache()
        .build(client, getMCPServerMutationOptions(client, scope));

      await mutation.execute({ operation: "delete", serverName: "" });

      const [url, request] = mockedFetch.mock.calls[0] as [string, RequestInit];
      expect(
        url.endsWith(
          scope === "user"
            ? "/api/mcp/personal/config/servers/"
            : "/api/mcp/config/servers/",
        ),
      ).toBe(true);
      expect(request.method).toBe("DELETE");
      expect(request.body).toBeUndefined();
    });

    it("surfaces the Gateway rejection detail without invalidating", async () => {
      const detail =
        "MCP server 'evil' uses disallowed stdio command 'bash'. Allowed commands: npx, uvx.";
      mockedFetch.mockResolvedValue(
        new Response(JSON.stringify({ detail }), { status: 400 }),
      );
      const client = makeClient();
      const invalidateQueries = vi.spyOn(client, "invalidateQueries");
      const mutation = client
        .getMutationCache()
        .build(client, getMCPServerMutationOptions(client, scope));

      await expect(
        mutation.execute({
          operation: "create",
          servers: { evil: { enabled: true, description: "" } },
        }),
      ).rejects.toThrow(detail);

      expect(mockedToastError).toHaveBeenCalledWith(detail);
      expect(invalidateQueries).not.toHaveBeenCalled();
    });
  },
);
