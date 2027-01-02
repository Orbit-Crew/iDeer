import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/core/api/fetcher", () => ({ fetch: vi.fn() }));
vi.mock("@/core/config", () => ({ getBackendBaseURL: () => "" }));

import { fetch } from "@/core/api/fetcher";
import {
  useBrowserControlEnabled,
  useConversationReferencesCapability,
  useKnowledgeBaseEnabled,
  useKnowledgeCapability,
  useMcpTasksEnabled,
  useScheduledTasksFeature,
  useSubagentBatchesCapability,
  useThreadActivityFeature,
} from "@/core/features/hooks";

const mockedFetch = vi.mocked(fetch);

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function createWrapper() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return function QueryWrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
  };
}

describe("feature hooks consolidation", () => {
  beforeEach(() => {
    mockedFetch.mockReset();
  });

  it("issues a single /api/features request when all 8 feature hooks mount concurrently", async () => {
    mockedFetch.mockImplementation(async () =>
      jsonResponse({
        knowledge: {
          enabled: true,
          provider_available: true,
          worker_running: true,
          max_file_size: 10_485_760,
          supported_extensions: [".pdf", ".md"],
        },
        browser_control: { enabled: true },
        mcp_tasks: { enabled: true },
        subagent_batches: {
          enabled: false,
          repository_available: true,
          worker_running: true,
          max_running: 5,
        },
        conversation_references: { enabled: true, max_references: 4 },
        knowledge_base: { scope_selection_enabled: true },
        scheduled_tasks: {
          available: true,
          running: false,
          tool_enabled: true,
          group_notifications: true,
          min_interval_seconds: 30,
        },
        thread_activity: { available: true },
      }),
    );

    const { result } = renderHook(
      () => ({
        knowledge: useKnowledgeCapability(),
        browserControl: useBrowserControlEnabled(),
        mcpTasks: useMcpTasksEnabled(),
        subagentBatches: useSubagentBatchesCapability(),
        conversationReferences: useConversationReferencesCapability(),
        knowledgeBase: useKnowledgeBaseEnabled(),
        scheduledTasks: useScheduledTasksFeature(),
        threadActivity: useThreadActivityFeature(),
      }),
      { wrapper: createWrapper() },
    );

    await waitFor(() => {
      expect(result.current.knowledge.isLoading).toBe(false);
      expect(result.current.threadActivity.isLoading).toBe(false);
    });

    expect(mockedFetch).toHaveBeenCalledTimes(1);
    expect(mockedFetch).toHaveBeenCalledWith("/api/features");

    expect(result.current.knowledge).toMatchObject({
      enabled: true,
      providerAvailable: true,
      workerRunning: true,
      maxFileSize: 10_485_760,
      supportedExtensions: [".pdf", ".md"],
      isLoading: false,
      error: null,
    });
    expect(result.current.browserControl).toEqual({
      enabled: true,
      isLoading: false,
    });
    expect(result.current.mcpTasks).toEqual({
      enabled: true,
      isLoading: false,
    });
    expect(result.current.subagentBatches).toEqual({
      repositoryAvailable: true,
      workerRunning: true,
      maxRunning: 5,
      isLoading: false,
    });
    expect(result.current.conversationReferences).toMatchObject({
      enabled: true,
      maxReferences: 4,
      isLoading: false,
      isSuccess: true,
      error: null,
    });
    expect(result.current.knowledgeBase).toEqual({
      scopeSelectionEnabled: true,
      isLoading: false,
    });
    expect(result.current.scheduledTasks).toEqual({
      available: true,
      running: false,
      toolEnabled: true,
      groupNotifications: true,
      minIntervalSeconds: 30,
      isLoading: false,
    });
    expect(result.current.threadActivity).toEqual({
      available: true,
      isLoading: false,
    });
  });

  it("applies safe defaults when optional feature blocks are absent or malformed", async () => {
    mockedFetch.mockImplementation(async () =>
      jsonResponse({
        subagent_batches: { enabled: true, max_running: 2 },
        conversation_references: { enabled: true, max_references: "bad" },
        scheduled_tasks: {
          available: false,
          min_interval_seconds: -5,
          group_notifications: "true",
        },
      }),
    );

    const { result } = renderHook(
      () => ({
        knowledge: useKnowledgeCapability(),
        browserControl: useBrowserControlEnabled(),
        mcpTasks: useMcpTasksEnabled(),
        subagentBatches: useSubagentBatchesCapability(),
        conversationReferences: useConversationReferencesCapability(),
        knowledgeBase: useKnowledgeBaseEnabled(),
        scheduledTasks: useScheduledTasksFeature(),
        threadActivity: useThreadActivityFeature(),
      }),
      { wrapper: createWrapper() },
    );

    await waitFor(() => {
      expect(result.current.knowledge.isLoading).toBe(false);
    });

    expect(mockedFetch).toHaveBeenCalledTimes(1);
    expect(result.current.knowledge).toMatchObject({
      enabled: false,
      providerAvailable: false,
      workerRunning: false,
      maxFileSize: 0,
      supportedExtensions: [],
    });
    expect(result.current.browserControl.enabled).toBe(false);
    expect(result.current.mcpTasks.enabled).toBe(false);
    expect(result.current.subagentBatches).toEqual({
      repositoryAvailable: true,
      workerRunning: true,
      maxRunning: 2,
      isLoading: false,
    });
    expect(result.current.conversationReferences).toMatchObject({
      enabled: true,
      maxReferences: 0,
      isSuccess: true,
    });
    expect(result.current.knowledgeBase.scopeSelectionEnabled).toBe(false);
    expect(result.current.scheduledTasks).toEqual({
      available: false,
      running: true,
      toolEnabled: false,
      groupNotifications: false,
      minIntervalSeconds: 60,
      isLoading: false,
    });
    expect(result.current.threadActivity.available).toBe(false);
  });

  it("reuses the cached /api/features response within the 30s stale window on remount", async () => {
    mockedFetch.mockResolvedValue(
      jsonResponse({
        browser_control: { enabled: true },
        mcp_tasks: { enabled: false },
      }),
    );

    const wrapper = createWrapper();
    const first = renderHook(() => useBrowserControlEnabled(), { wrapper });
    await waitFor(() => expect(first.result.current.isLoading).toBe(false));
    first.unmount();

    const second = renderHook(() => useMcpTasksEnabled(), { wrapper });
    await waitFor(() => expect(second.result.current.isLoading).toBe(false));

    expect(mockedFetch).toHaveBeenCalledTimes(1);
    expect(second.result.current.enabled).toBe(false);
  });
});
