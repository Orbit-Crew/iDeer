import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, test, vi } from "vitest";

vi.mock("@/core/workflows/api", () => ({
  createWorkflow: vi.fn(),
  deleteWorkflow: vi.fn(),
  getRunArtifactContent: vi.fn(),
  getRunStatus: vi.fn(),
  getWorkflow: vi.fn(),
  listRunArtifacts: vi.fn(),
  listWorkflows: vi.fn(),
  runWorkflow: vi.fn(),
  submitWorkflowCommand: vi.fn(),
  toggleWorkflowFavorite: vi.fn(),
  updateWorkflow: vi.fn(),
  workflowEventsUrl: vi.fn(
    (name: string, runId: string, afterSeq: number) =>
      `/events/${name}/${runId}?after_seq=${afterSeq}`,
  ),
}));

type EventListener = (event: MessageEvent<string>) => void;

class MockEventSource {
  static instances: MockEventSource[] = [];
  readonly listeners = new Map<string, EventListener[]>();
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  readonly close = vi.fn();

  constructor(readonly url: string) {
    MockEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: EventListener) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }

  emit(type: string, seq: number, payload: Record<string, unknown>) {
    for (const listener of this.listeners.get(type) ?? []) {
      listener({
        type,
        lastEventId: String(seq),
        data: JSON.stringify(payload),
      } as MessageEvent<string>);
    }
  }
}

function wrapper({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return React.createElement(QueryClientProvider, { client }, children);
}

describe("useRunStatus", () => {
  afterEach(() => {
    MockEventSource.instances = [];
    vi.unstubAllGlobals();
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  test("replays approval state after a reconnect and falls back after repeated stream failures", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    const api = await import("@/core/workflows/api");
    vi.mocked(api.getRunStatus).mockResolvedValue({
      run_id: "run-1",
      workflow: "approval",
      status: "paused",
      error: null,
    });
    const { useRunStatus } = await import("@/core/workflows/hooks");
    const { result } = renderHook(() => useRunStatus("approval", "run-1"), {
      wrapper,
    });

    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1));
    act(() => {
      MockEventSource.instances[0]?.emit("resumed", 1, {});
      MockEventSource.instances[0]?.emit("action_token", 2, {
        node_id: "finish",
        text: "approved",
      });
    });
    await waitFor(() =>
      expect(result.current.runStatus?.action_tokens?.finish).toBe("approved"),
    );
    expect(result.current.runStatus?.status).toBe("running");

    vi.useFakeTimers();
    for (let attempt = 0; attempt < 3; attempt += 1) {
      act(() => MockEventSource.instances.at(-1)?.onerror?.());
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000 * 2 ** attempt);
      });
    }

    expect(MockEventSource.instances[1]?.url).toContain("after_seq=2");
    expect(result.current.fallbackPolling).toBe(true);
  });

  test("replays from zero in sequence order and does not duplicate a reconnect event", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    const api = await import("@/core/workflows/api");
    vi.mocked(api.getRunStatus).mockResolvedValue({
      run_id: "run-1",
      workflow: "approval",
      status: "running",
      error: null,
    });
    const { useRunStatus } = await import("@/core/workflows/hooks");
    const { result } = renderHook(() => useRunStatus("approval", "run-1"), {
      wrapper,
    });

    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1));
    expect(MockEventSource.instances[0]?.url).toContain("after_seq=0");
    act(() => {
      MockEventSource.instances[0]?.emit("node_started", 1, {
        node_id: "draft",
      });
      MockEventSource.instances[0]?.emit("action_token", 2, {
        node_id: "draft",
        text: "one",
      });
      MockEventSource.instances[0]?.emit("action_token", 2, {
        node_id: "draft",
        text: "one",
      });
    });

    await waitFor(() =>
      expect(
        result.current.runStatus?.events?.map((event) => event.seq),
      ).toEqual([1, 2]),
    );
    expect(result.current.runStatus?.action_tokens?.draft).toBe("one");
  });

  test("replays past a historical failure to the snapshot completion", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    const api = await import("@/core/workflows/api");
    vi.mocked(api.getRunStatus).mockResolvedValue({
      run_id: "run-1",
      workflow: "approval",
      status: "completed",
      error: null,
      last_event_seq: 6,
    });
    const { useRunStatus } = await import("@/core/workflows/hooks");
    const { result } = renderHook(() => useRunStatus("approval", "run-1"), {
      wrapper,
    });

    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1));
    const source = MockEventSource.instances[0]!;
    act(() =>
      source.emit("run_failed", 3, {
        summary: "old failure",
        code: "old_code",
      }),
    );
    expect(source.close).not.toHaveBeenCalled();

    act(() => source.emit("resumed", 4, {}));
    expect(result.current.runStatus?.error).toBeNull();
    expect(result.current.runStatus?.error_code).toBeNull();
    act(() => source.emit("run_completed", 6, {}));

    expect(result.current.runStatus?.status).toBe("completed");
    expect(result.current.runStatus?.error).toBeNull();
    expect(result.current.runStatus?.events?.map((event) => event.seq)).toEqual(
      [3, 4, 6],
    );
    expect(source.close).toHaveBeenCalledOnce();
  });

  test("retains only the newest events past the streaming window", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    const api = await import("@/core/workflows/api");
    vi.mocked(api.getRunStatus).mockResolvedValue({
      run_id: "run-1",
      workflow: "approval",
      status: "running",
      error: null,
    });
    const { useRunStatus } = await import("@/core/workflows/hooks");
    const { result } = renderHook(() => useRunStatus("approval", "run-1"), {
      wrapper,
    });

    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1));
    act(() => {
      for (let seq = 1; seq <= 1001; seq += 1) {
        MockEventSource.instances[0]?.emit("node_started", seq, {
          node_id: `node-${seq}`,
        });
      }
    });

    const events = result.current.runStatus?.events ?? [];
    expect(events).toHaveLength(1000);
    expect(events[0]?.seq).toBe(2);
    expect(events.at(-1)?.seq).toBe(1001);
  });

  test("closes the stream and stops fallback polling on a terminal event", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    const api = await import("@/core/workflows/api");
    vi.mocked(api.getRunStatus).mockResolvedValue({
      run_id: "run-1",
      workflow: "approval",
      status: "running",
      error: null,
    });
    const { useRunStatus } = await import("@/core/workflows/hooks");
    const { result } = renderHook(() => useRunStatus("approval", "run-1"), {
      wrapper,
    });

    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1));
    vi.useFakeTimers();
    for (let attempt = 0; attempt < 3; attempt += 1) {
      act(() => MockEventSource.instances.at(-1)?.onerror?.());
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000 * 2 ** attempt);
      });
    }
    expect(result.current.fallbackPolling).toBe(true);
    const polled = vi.mocked(api.getRunStatus).mock.calls.length;

    act(() => {
      MockEventSource.instances.at(-1)?.emit("run_completed", 3, {});
    });
    await vi.advanceTimersByTimeAsync(6000);

    expect(result.current.runStatus?.status).toBe("completed");
    expect(MockEventSource.instances.at(-1)?.close).toHaveBeenCalled();
    expect(vi.mocked(api.getRunStatus).mock.calls.length).toBe(polled);
  });

  test("re-opens the stream when a closed run is resumed and refetched as running", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    const api = await import("@/core/workflows/api");
    vi.mocked(api.getRunStatus)
      .mockResolvedValueOnce({
        run_id: "run-1",
        workflow: "approval",
        status: "running",
        error: null,
      })
      .mockResolvedValueOnce({
        run_id: "run-1",
        workflow: "approval",
        status: "running",
        error: null,
        last_event_seq: 4,
      });

    const { useRunStatus } = await import("@/core/workflows/hooks");
    const { result } = renderHook(() => useRunStatus("approval", "run-1"), {
      wrapper,
    });

    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1));
    const first = MockEventSource.instances[0]!;
    act(() => {
      first.emit("node_started", 1, { node_id: "draft" });
      first.emit("node_completed", 2, { node_id: "draft" });
      first.emit("run_failed", 3, { summary: "boom" });
    });
    expect(first.close).toHaveBeenCalledOnce();
    expect(result.current.runStatus?.status).toBe("failed");
    expect(result.current.runStatus?.steps?.draft?.status).toBe("completed");

    await act(async () => {
      await result.current.refetch();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    // Reconnects from the last applied event (seq 3), not from the snapshot
    // watermark, so pre-failure state and post-resume events are preserved.
    await waitFor(() => expect(MockEventSource.instances).toHaveLength(2));
    expect(MockEventSource.instances[1]?.url).toContain("after_seq=3");
    expect(result.current.runStatus?.steps?.draft?.status).toBe("completed");

    act(() => MockEventSource.instances[1]?.emit("resumed", 4, {}));
    expect(result.current.runStatus?.status).toBe("running");
    expect(result.current.runStatus?.steps?.draft?.status).toBe("completed");
  });

  test("marks a node skipped from a node_skipped stream event", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    const api = await import("@/core/workflows/api");
    vi.mocked(api.getRunStatus).mockResolvedValue({
      run_id: "run-1",
      workflow: "fault-zeroing",
      status: "running",
      error: null,
    });
    const { useRunStatus } = await import("@/core/workflows/hooks");
    const { result } = renderHook(
      () => useRunStatus("fault-zeroing", "run-1"),
      { wrapper },
    );

    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1));
    act(() => {
      MockEventSource.instances[0]?.emit("node_started", 1, {
        node_id: "corrective_actions",
      });
      MockEventSource.instances[0]?.emit("node_skipped", 2, {
        node_id: "corrective_actions",
        finished_at: "2026-08-18T02:00:00+00:00",
      });
      MockEventSource.instances[0]?.emit("run_completed", 3, {});
    });

    await waitFor(() =>
      expect(result.current.runStatus?.steps?.corrective_actions?.status).toBe(
        "skipped",
      ),
    );
    expect(result.current.runStatus?.status).toBe("completed");
    expect(result.current.runStatus?.current_step).toBeNull();
  });

  test("keeps the existing EventSource open when refetch returns a new snapshot reference", async () => {
    vi.stubGlobal("EventSource", MockEventSource);
    const api = await import("@/core/workflows/api");
    vi.mocked(api.getRunStatus)
      .mockResolvedValueOnce({
        run_id: "run-1",
        workflow: "approval",
        status: "running",
        error: null,
        current_step: "draft",
        last_event_seq: 1,
      })
      .mockResolvedValueOnce({
        run_id: "run-1",
        workflow: "approval",
        status: "running",
        error: null,
        current_step: "review",
        last_event_seq: 4,
      });

    const { useRunStatus } = await import("@/core/workflows/hooks");
    const { result } = renderHook(() => useRunStatus("approval", "run-1"), {
      wrapper,
    });

    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1));
    const source = MockEventSource.instances[0]!;

    await act(async () => {
      await result.current.refetch();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(api.getRunStatus).toHaveBeenCalledTimes(2);
    expect(MockEventSource.instances).toHaveLength(1);
    expect(source.close).not.toHaveBeenCalled();

    // Verify the updated snapshot watermark (last_event_seq=4) is respected
    // without tearing down and recreating the EventSource.
    act(() => source.emit("run_failed", 2, { summary: "stale failure" }));
    expect(source.close).not.toHaveBeenCalled();

    act(() => source.emit("run_completed", 4, {}));
    expect(source.close).toHaveBeenCalledOnce();
    expect(MockEventSource.instances).toHaveLength(1);
  });
});

describe("useRunArtifacts", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  test("lists run artifacts from the api", async () => {
    const api = await import("@/core/workflows/api");
    vi.mocked(api.listRunArtifacts).mockResolvedValue({
      run_id: "run-1",
      workflow: "fault-zeroing",
      artifacts: [
        { path: "/mnt/user-data/outputs/a.json", size: 4, modified: 1 },
      ],
    });
    const { useRunArtifacts } = await import("@/core/workflows/hooks");
    const { result } = renderHook(
      () => useRunArtifacts("fault-zeroing", "run-1"),
      { wrapper },
    );

    await waitFor(() =>
      expect(result.current.artifacts).toEqual([
        { path: "/mnt/user-data/outputs/a.json", size: 4, modified: 1 },
      ]),
    );
    expect(api.listRunArtifacts).toHaveBeenCalledWith("fault-zeroing", "run-1");
  });

  test("stays disabled without a run id", async () => {
    const api = await import("@/core/workflows/api");
    const { useRunArtifacts } = await import("@/core/workflows/hooks");
    const { result } = renderHook(
      () => useRunArtifacts("fault-zeroing", null),
      {
        wrapper,
      },
    );

    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(result.current.artifacts).toEqual([]);
    expect(api.listRunArtifacts).not.toHaveBeenCalled();
  });
});

describe("useRunArtifactContent", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  test("fetches content for a selected artifact path", async () => {
    const api = await import("@/core/workflows/api");
    vi.mocked(api.getRunArtifactContent).mockResolvedValue('{"fault": "x"}');
    const { useRunArtifactContent } = await import("@/core/workflows/hooks");
    const { result } = renderHook(
      () =>
        useRunArtifactContent(
          "fault-zeroing",
          "run-1",
          "/mnt/user-data/outputs/a.json",
        ),
      { wrapper },
    );

    await waitFor(() => expect(result.current.data).toBe('{"fault": "x"}'));
    expect(api.getRunArtifactContent).toHaveBeenCalledWith(
      "fault-zeroing",
      "run-1",
      "/mnt/user-data/outputs/a.json",
    );
  });

  test("stays disabled without a path", async () => {
    const api = await import("@/core/workflows/api");
    const { useRunArtifactContent } = await import("@/core/workflows/hooks");
    const { result } = renderHook(
      () => useRunArtifactContent("fault-zeroing", "run-1", null),
      { wrapper },
    );

    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(result.current.data).toBeUndefined();
    expect(api.getRunArtifactContent).not.toHaveBeenCalled();
  });
});
