import type { Message } from "@langchain/langgraph-sdk";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, renderHook } from "@testing-library/react";
import { createElement, memo, type ReactNode, useMemo, useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  ThreadActionsContext,
  ThreadContext,
  ThreadStateContext,
  useThread,
  useThreadActions,
  useThreadState,
} from "@/components/workspace/messages/context";
import { I18nContext } from "@/core/i18n/context";
import { enUS } from "@/core/i18n/locales/en-US";
import {
  getMessageGroups,
  getStreamingMessageLookup,
  getStreamMetadataSnapshot,
  isAssistantMessageGroupStreaming,
} from "@/core/messages/utils";
import { DEFAULT_LOCAL_SETTINGS } from "@/core/settings/local";
import { SubtasksProvider } from "@/core/tasks/context";
import { useThreadStream } from "@/core/threads/hooks";
import type { AgentThreadState } from "@/core/threads/types";

type MockStreamOptions = {
  onUpdateEvent?: (
    data: unknown,
    options: {
      mutate: (
        updater:
          | Partial<AgentThreadState>
          | ((previous: AgentThreadState) => Partial<AgentThreadState>),
      ) => void;
    },
  ) => void;
};

const streamMock = vi.hoisted(() => ({
  isLoading: false,
  error: undefined as unknown,
  messages: [] as Message[],
  values: {
    title: "Test Chat",
    messages: [] as Message[],
    artifacts: [],
    todos: [],
  } as AgentThreadState,
  stop: vi.fn(async () => undefined),
  submit: vi.fn(async (..._args: unknown[]) => undefined),
  setBranch: vi.fn(),
  client: {},
  getMessagesMetadata: vi.fn<
    (
      message: Message,
      index?: number,
    ) => { streamMetadata?: Record<string, unknown> } | undefined
  >(() => undefined),
  onUpdateEvent: undefined as MockStreamOptions["onUpdateEvent"],
}));

vi.mock("@langchain/langgraph-sdk/react", () => ({
  useStream: (options: MockStreamOptions) => {
    streamMock.onUpdateEvent = options.onUpdateEvent;
    // Return a fresh wrapper object literal per render with fresh action
    // closures — matching the real @langchain/langgraph-sdk/react useStreamLGP
    // implementation so memoization is exercised against production behavior.
    return {
      isLoading: streamMock.isLoading,
      isThreadLoading: false,
      error: streamMock.error,
      messages: streamMock.messages,
      values: streamMock.values,
      stop: () => streamMock.stop(),
      submit: (...args: unknown[]) => streamMock.submit(...args),
      getMessagesMetadata: (message: Message, index?: number) =>
        streamMock.getMessagesMetadata(message, index),
      branch: "",
      setBranch: streamMock.setBranch,
      history: [],
      interrupt: undefined,
      client: streamMock.client,
      assistantId: "lead_agent",
      joinStream: async () => undefined,
    };
  },
}));

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return function TestWrapper({ children }: { children: ReactNode }) {
    return createElement(
      QueryClientProvider,
      { client: queryClient },
      createElement(
        I18nContext.Provider,
        {
          value: {
            locale: "en-US",
            setLocale: () => undefined,
            t: enUS,
          },
        },
        createElement(SubtasksProvider, null, children),
      ),
    );
  };
}

describe("ThreadContext dual-track split & mergedThread memoization", () => {
  beforeEach(() => {
    streamMock.isLoading = false;
    streamMock.error = undefined;
    streamMock.messages = [
      { id: "h1", type: "human", content: "Hello" } as Message,
      { id: "a1", type: "ai", content: "Hi there" } as Message,
    ];
    streamMock.values = {
      title: "Test Chat",
      messages: streamMock.messages,
      artifacts: [],
      todos: [],
    };
    streamMock.stop.mockClear();
    streamMock.submit.mockClear();
    streamMock.getMessagesMetadata.mockReset();
    streamMock.getMessagesMetadata.mockReturnValue(undefined);
    streamMock.onUpdateEvent = undefined;
  });

  it("keeps mergedThread referentially stable across unrelated re-renders", () => {
    const wrapper = createWrapper();
    const { result, rerender } = renderHook(
      ({ unrelatedCounter }: { unrelatedCounter: number }) => {
        void unrelatedCounter;
        return useThreadStream({
          threadId: "thread-stable",
          context: DEFAULT_LOCAL_SETTINGS.context,
          isMock: true,
        });
      },
      { wrapper, initialProps: { unrelatedCounter: 0 } },
    );

    const firstThread = result.current.thread;

    rerender({ unrelatedCounter: 1 });
    expect(result.current.thread).toBe(firstThread);

    rerender({ unrelatedCounter: 2 });
    expect(result.current.thread).toBe(firstThread);
  });

  it("does not re-render useThreadActions consumers during high-frequency stream state updates", async () => {
    let actionsRenderCount = 0;
    let latestActions: ReturnType<typeof useThreadActions> | undefined;
    let latestState: ReturnType<typeof useThreadState> | undefined;
    let latestCompat: ReturnType<typeof useThread> | undefined;

    const ActionsConsumer = memo(function ActionsConsumer() {
      actionsRenderCount += 1;
      latestActions = useThreadActions();
      return null;
    });

    const StateConsumer = memo(function StateConsumer() {
      latestState = useThreadState();
      return null;
    });

    const CompatConsumer = memo(function CompatConsumer() {
      latestCompat = useThread();
      return null;
    });

    let triggerTick: (() => void) | undefined;

    function Harness() {
      const [, setTick] = useState(0);
      triggerTick = () => setTick((n) => n + 1);

      const { thread } = useThreadStream({
        threadId: "thread-stream-ticks",
        context: DEFAULT_LOCAL_SETTINGS.context,
        isMock: true,
      });

      const threadActionsValue = useMemo(
        () => ({
          stop: thread.stop,
          submit: thread.submit,
          isMock: true,
        }),
        [thread.stop, thread.submit],
      );
      const threadStateValue = useMemo(
        () => ({
          messages: thread.messages,
          values: thread.values,
          isLoading: thread.isLoading,
          error: thread.error,
        }),
        [thread.error, thread.isLoading, thread.messages, thread.values],
      );
      const threadContextValue = useMemo(
        () => ({ thread, isMock: true }),
        [thread],
      );

      return createElement(
        ThreadActionsContext.Provider,
        { value: threadActionsValue },
        createElement(
          ThreadStateContext.Provider,
          { value: threadStateValue },
          createElement(
            ThreadContext.Provider,
            { value: threadContextValue },
            createElement(ActionsConsumer),
            createElement(StateConsumer),
            createElement(CompatConsumer),
          ),
        ),
      );
    }

    const Wrapper = createWrapper();
    render(createElement(Wrapper, null, createElement(Harness)));

    expect(actionsRenderCount).toBe(1);
    expect(latestActions?.isMock).toBe(true);
    expect(latestState?.isLoading).toBe(false);
    expect(latestCompat?.thread.messages).toHaveLength(2);

    // Simulate 5 high-frequency streaming token updates changing messages,
    // values, and isLoading on every tick.
    for (let tick = 1; tick <= 5; tick += 1) {
      act(() => {
        streamMock.isLoading = true;
        streamMock.messages = [
          { id: "h1", type: "human", content: "Hello" } as Message,
          {
            id: "a1",
            type: "ai",
            content: `Streaming token ${tick}`,
          } as Message,
        ];
        streamMock.values = {
          title: `Test Chat ${tick}`,
          messages: streamMock.messages,
          artifacts: [],
          todos: [],
        };
        triggerTick?.();
      });
    }

    expect(actionsRenderCount).toBe(1);
    expect(latestState?.isLoading).toBe(true);
    expect(latestState?.values.title).toBe("Test Chat 5");
    expect(latestCompat?.thread.isLoading).toBe(true);

    // Actions returned on the first render still invoke the latest stream methods.
    await act(async () => {
      await latestActions?.stop();
    });
    expect(streamMock.stop).toHaveBeenCalledTimes(1);
  });

  it("throws when useThreadActions or useThreadState is used outside its provider", () => {
    expect(() => renderHook(() => useThreadActions())).toThrow(
      "useThreadActions must be used within a ThreadActionsContext",
    );
    expect(() => renderHook(() => useThreadState())).toThrow(
      "useThreadState must be used within a ThreadStateContext",
    );
  });
});

describe("Compaction cleanup and sparse array guards", () => {
  beforeEach(() => {
    streamMock.isLoading = true;
    streamMock.error = undefined;
    streamMock.messages = [];
    streamMock.values = {
      title: "Compaction Chat",
      messages: [],
      artifacts: [],
      todos: [],
    };
    streamMock.stop.mockClear();
    streamMock.submit.mockClear();
    streamMock.getMessagesMetadata.mockReset();
    streamMock.getMessagesMetadata.mockReturnValue(undefined);
    streamMock.onUpdateEvent = undefined;
  });

  it("handles sparse arrays and undefined holes in streaming lookup and grouping helpers without throwing", () => {
    const ai1 = { id: "ai-1", type: "ai", content: "first" } as Message;
    const ai2 = { id: "ai-2", type: "ai", content: "second" } as Message;
    const sparse = new Array<Message>(5);
    sparse[0] = ai1;
    // index 1 is a true sparse hole
    sparse[2] = undefined as unknown as Message;
    sparse[3] = null as unknown as Message;
    sparse[4] = ai2;

    const metaById = new Map<string, Record<string, unknown>>([
      ["ai-1", { langgraph_node: "model" }],
      ["ai-2", { langgraph_node: "model" }],
    ]);
    const getMeta = (message: Message) => {
      const meta = message.id ? metaById.get(message.id) : undefined;
      return meta ? { streamMetadata: meta } : undefined;
    };

    const snapshot = getStreamMetadataSnapshot(sparse, getMeta);
    expect(snapshot.ids.get("ai-1")).toBe(metaById.get("ai-1"));
    expect(snapshot.ids.get("ai-2")).toBe(metaById.get("ai-2"));

    const lookup = getStreamingMessageLookup(sparse, true, getMeta);
    expect(lookup.ids.has("ai-1")).toBe(true);
    expect(lookup.ids.has("ai-2")).toBe(true);
    expect(isAssistantMessageGroupStreaming(sparse, lookup)).toBe(true);

    const groups = getMessageGroups(sparse);
    expect(groups.flatMap((g) => g.messages)).toEqual([ai1, ai2]);
  });

  it("filters sparse holes on compaction and clears stale streamMetadata for compacted-out messages", () => {
    const h1 = { id: "h1", type: "human", content: "turn 1" } as Message;
    const ai1 = { id: "ai1", type: "ai", content: "answer 1" } as Message;
    const h2 = { id: "h2", type: "human", content: "turn 2" } as Message;
    const ai2 = {
      id: "ai2",
      type: "ai",
      content: "streaming answer 2",
    } as Message;

    const staleAi1Meta = { langgraph_node: "model", run_id: "run-1" };
    const activeAi2Meta = { langgraph_node: "model", run_id: "run-2" };

    // Simulate SDK MessageTupleManager retaining streamMetadata for every
    // message ever seen on the stream, even after compaction removes ai1.
    streamMock.getMessagesMetadata.mockImplementation((message: Message) => {
      if (message.id === "ai1") {
        return {
          branch: "main",
          streamMetadata: staleAi1Meta,
        } as { streamMetadata?: Record<string, unknown> };
      }
      if (message.id === "ai2") {
        return { streamMetadata: activeAi2Meta };
      }
      return undefined;
    });

    streamMock.messages = [h1, ai1, h2, ai2];
    streamMock.values = {
      title: "Compaction Chat",
      messages: streamMock.messages,
      artifacts: [],
      todos: [],
    };

    const wrapper = createWrapper();
    const { result, rerender } = renderHook(
      () =>
        useThreadStream({
          threadId: "thread-compact",
          context: DEFAULT_LOCAL_SETTINGS.context,
          isMock: true,
        }),
      { wrapper },
    );

    // Before compaction, both ai1 and ai2 appear streaming because
    // MessageTupleManager holds metadata for both.
    const beforeLookup = getStreamingMessageLookup(
      result.current.thread.messages,
      true,
      result.current.thread.getMessagesMetadata,
    );
    expect(beforeLookup.ids.has("ai1")).toBe(true);
    expect(beforeLookup.ids.has("ai2")).toBe(true);

    // Compaction fires with sparse holes, undefined/null elements, RemoveMessage,
    // a synthetic summary message, and only the retained window [h2, ai2].
    const sparseCompactionMessages = new Array<Message>(6);
    sparseCompactionMessages[0] = {
      id: "__remove_all__",
      type: "remove",
      content: "",
    } as Message;
    // index 1 is a sparse hole
    sparseCompactionMessages[2] = undefined as unknown as Message;
    sparseCompactionMessages[3] = {
      id: "summary-1",
      name: "summary",
      type: "human",
      content: "Summary of turn 1",
    } as Message;
    sparseCompactionMessages[4] = h2;
    sparseCompactionMessages[5] = ai2;

    // Live stream array also temporarily contains a sparse hole + undefined.
    const sparseLiveMessages = new Array<Message>(4);
    sparseLiveMessages[0] = h2;
    // index 1 is a sparse hole
    sparseLiveMessages[2] = undefined as unknown as Message;
    sparseLiveMessages[3] = ai2;

    act(() => {
      streamMock.onUpdateEvent?.(
        {
          "DeerFlowSummarizationMiddleware.before_model": {
            messages: sparseCompactionMessages,
          },
        },
        { mutate: vi.fn() },
      );
      streamMock.messages = sparseLiveMessages;
      streamMock.values = {
        ...streamMock.values,
        messages: sparseLiveMessages,
      };
      rerender();
    });

    // No sparse/undefined elements survive into merged messages, and rescued
    // turn 1 remains visible alongside retained turn 2.
    expect(result.current.thread.messages.every((m) => Boolean(m))).toBe(true);
    expect(result.current.thread.messages.map((m) => m.id)).toEqual([
      "h1",
      "ai1",
      "h2",
      "ai2",
    ]);

    // Compaction cleared stale streamMetadata for compacted-out ai1 while
    // preserving non-stream metadata and keeping retained ai2 streaming.
    const ai1MetaAfter = result.current.thread.getMessagesMetadata?.(ai1, 1);
    expect(ai1MetaAfter?.streamMetadata).toBeUndefined();
    expect((ai1MetaAfter as { branch?: string } | undefined)?.branch).toBe(
      "main",
    );

    const afterLookup = getStreamingMessageLookup(
      result.current.thread.messages,
      true,
      result.current.thread.getMessagesMetadata,
    );
    expect(afterLookup.ids.has("ai1")).toBe(false);
    expect(afterLookup.ids.has("ai2")).toBe(true);
  });

  it("cleans up across repeated compactions and resets stale metadata tracking on thread switch", () => {
    vi.useFakeTimers();
    try {
      const h1 = { id: "h1", type: "human", content: "turn 1" } as Message;
      const ai1 = { id: "ai1", type: "ai", content: "answer 1" } as Message;
      const h2 = { id: "h2", type: "human", content: "turn 2" } as Message;
      const ai2 = { id: "ai2", type: "ai", content: "answer 2" } as Message;
      const h3 = { id: "h3", type: "human", content: "turn 3" } as Message;
      const ai3 = { id: "ai3", type: "ai", content: "answer 3" } as Message;

      streamMock.getMessagesMetadata.mockImplementation((message: Message) => {
        if (message.type === "ai" && message.id) {
          return {
            streamMetadata: { langgraph_node: "model", id: message.id },
          };
        }
        return undefined;
      });

      streamMock.messages = [h1, ai1, h2, ai2];
      streamMock.values = {
        title: "Compaction Chat",
        messages: streamMock.messages,
        artifacts: [],
        todos: [],
      };

      const wrapper = createWrapper();
      const { result, rerender } = renderHook(
        ({ threadId }: { threadId: string }) =>
          useThreadStream({
            threadId,
            context: DEFAULT_LOCAL_SETTINGS.context,
            isMock: true,
          }),
        { wrapper, initialProps: { threadId: "thread-a" } },
      );

      // First compaction drops h1/ai1 and introduces summary-1.
      const summary1 = {
        id: "summary-1",
        name: "summary",
        type: "human",
        content: "Summary 1",
      } as Message;
      act(() => {
        streamMock.onUpdateEvent?.(
          {
            "SummarizationMiddleware.before_model": {
              messages: [
                {
                  id: "__remove_all__",
                  type: "remove",
                  content: "",
                } as Message,
                summary1,
                h2,
                ai2,
              ],
            },
          },
          { mutate: vi.fn() },
        );
        streamMock.messages = [summary1, h2, ai2, h3, ai3];
        streamMock.values = {
          ...streamMock.values,
          messages: streamMock.messages,
        };
        rerender({ threadId: "thread-a" });
      });
      act(() => {
        vi.advanceTimersByTime(100);
      });

      // Second compaction drops summary-1/h2/ai2 and introduces summary-2.
      const summary2 = {
        id: "summary-2",
        name: "summary",
        type: "human",
        content: "Summary 2",
      } as Message;
      act(() => {
        streamMock.onUpdateEvent?.(
          {
            "SummarizationMiddleware.before_model": {
              messages: [
                {
                  id: "__remove_all__",
                  type: "remove",
                  content: "",
                } as Message,
                summary2,
                h3,
                ai3,
              ],
            },
          },
          { mutate: vi.fn() },
        );
        streamMock.messages = [summary2, h3, ai3];
        streamMock.values = {
          ...streamMock.values,
          messages: streamMock.messages,
        };
        rerender({ threadId: "thread-a" });
      });
      act(() => {
        vi.advanceTimersByTime(100);
      });

      const ids = result.current.thread.messages.map((m) => m.id);
      expect(ids).not.toContain("summary-1");
      expect(ids).toContain("ai1");
      expect(ids).toContain("ai2");
      expect(ids).toContain("ai3");

      const lookupAfterSecondCompaction = getStreamingMessageLookup(
        result.current.thread.messages,
        true,
        result.current.thread.getMessagesMetadata,
      );
      expect(lookupAfterSecondCompaction.ids.has("ai1")).toBe(false);
      expect(lookupAfterSecondCompaction.ids.has("ai2")).toBe(false);
      expect(lookupAfterSecondCompaction.ids.has("ai3")).toBe(true);

      // Switching threads resets compacted metadata tracking.
      act(() => {
        streamMock.messages = [ai1];
        streamMock.values = {
          ...streamMock.values,
          messages: streamMock.messages,
        };
        rerender({ threadId: "thread-b" });
      });
      act(() => {
        vi.advanceTimersByTime(100);
      });
      const lookupAfterThreadSwitch = getStreamingMessageLookup(
        result.current.thread.messages,
        true,
        result.current.thread.getMessagesMetadata,
      );
      expect(lookupAfterThreadSwitch.ids.has("ai1")).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });
});
