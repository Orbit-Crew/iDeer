import type { AIMessage, Message, Run } from "@langchain/langgraph-sdk";
import { useStream } from "@langchain/langgraph-sdk/react";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { getAPIClient } from "../api";
import { fetch } from "../api/fetcher";
import { getBackendBaseURL } from "../config";
import { useI18n } from "../i18n/hooks";
import {
  type FileInMessage,
  hasContent,
  isHiddenFromUIMessage,
} from "../messages/utils";
import { useSubtaskContext, useUpdateSubtask } from "../tasks/context";
import { taskEventToSubtaskUpdate } from "../tasks/lifecycle";
import { messageToStep } from "../tasks/steps";
import {
  type CodeEvidencePackage,
  type PromptInputMessage,
  promptInputFilePartToFile,
  type UploadedFileInfo,
  uploadFiles,
} from "../uploads";
import { uuid } from "../utils/uuid";

import { mergeMessages, messageIdentity } from "./message-order";
import {
  hasRenderedThreadStateUpdate,
  reduceThreadStateUpdates,
} from "./stream-state";
import {
  areOptimisticMessagesConfirmed,
  computeSummarizationTransientMessages,
  countHumanMessagesExcludingSuperseded,
  findMessageRunIdByIdentity,
  getConfirmedPreSubmitHistoryIdentities,
  getCurrentTurnRunIds,
  getMessagesAfterBaseline,
  getSummarizationMiddlewareMessages,
  getVisibleOptimisticMessages,
  type LocalTurnAnchor,
  maxMessageSeq,
  mergeRenderedMessageLedger,
  mergeTransientHistoryBridge,
  mergeTransientHistoryBridgeOrder,
  pruneConfirmedTransientMessages,
  removeSetItems,
  resolveThreadTransientHistoryBridge,
  restoreLocalTurnMessageOrder,
  restoreReconnectedTurnMessageOrder,
  threadHistoryQueryKey,
} from "./thread-history-reconcile";
import {
  setThreadTitleInCaches,
  upsertThreadInInfiniteCache,
  upsertThreadInSearchCache,
  useThreadHistory,
  useThreadRuns,
} from "./thread-queries";
import {
  getStreamErrorMessage,
  INFINITE_THREADS_QUERY_KEY_PREFIX,
  invalidateStoppedThreadCaches,
  readResponseErrorMessage,
  stopThreadAndInvalidateCaches,
  useCoalescedStreamMessages,
} from "./thread-stream-coalesce";
import {
  ACTIVE_RUN_REJOIN_RETRY_DELAYS_MS,
  ACTIVE_RUN_STATUSES,
  type ActiveRunRejoinState,
  buildHumanMessageAdditionalKwargs,
  buildRunContext,
  buildThreadSubmitMessages,
  clearReconnectRun,
  createActiveRunRejoinState,
  type EditRegeneratePrepareResponse,
  EMPTY_MESSAGE_IDENTITIES,
  EMPTY_MESSAGES,
  EMPTY_THREAD_VALUES,
  isNonEmptyString,
  MAX_ACTIVE_RUN_REJOIN_ATTEMPTS,
  type PendingPreparedReplayMask,
  readReconnectRun,
  type RegeneratePrepareResponse,
  rememberReconnectRun,
  type SendMessageOptions,
  type ThreadStreamOptions,
} from "./thread-submit-helpers";
import { threadTokenUsageQueryKey } from "./token-usage";
import { createTurnSubmitGate } from "./turn-submit";
import type { AgentThreadState } from "./types";

const MAX_COMPACTED_METADATA_IDS = 1_000;
const MAX_SUMMARIZED_IDS = 100;
const MAX_TRANSIENT_HISTORY_ORDER = 500;

function isValidMessage(value: unknown): value is Message {
  return Boolean(value) && typeof value === "object";
}

/**
 * Guard against sparse arrays (empty holes) and non-object entries from SDK
 * MessageTupleManager index drift after compaction. Avoids allocating on the
 * common dense-valid path so downstream memos preserve array identity.
 */
function sanitizeMessages(
  messages: readonly Message[] | null | undefined,
): Message[] {
  if (!Array.isArray(messages) || messages.length === 0) {
    return EMPTY_MESSAGES;
  }
  let hasInvalid = false;
  for (const item of messages) {
    if (!isValidMessage(item)) {
      hasInvalid = true;
      break;
    }
  }
  if (!hasInvalid) {
    return messages as Message[];
  }
  const dense: Message[] = [];
  for (const item of messages) {
    if (isValidMessage(item)) {
      dense.push(item);
    }
  }
  return dense.length === 0 ? EMPTY_MESSAGES : dense;
}

function trimSetToLimit(values: Set<string>, limit: number): void {
  if (values.size <= limit) {
    return;
  }
  const excess = values.size - limit;
  let removed = 0;
  for (const entry of values) {
    values.delete(entry);
    removed += 1;
    if (removed >= excess) {
      break;
    }
  }
}

function capTransientHistoryOrder(
  order: readonly string[],
  activeBridgeMessages: readonly Message[],
  limit = MAX_TRANSIENT_HISTORY_ORDER,
): readonly string[] {
  if (order.length <= limit) {
    return order;
  }
  const requiredIdentities = new Set(
    activeBridgeMessages.map(messageIdentity).filter(isNonEmptyString),
  );
  const tailStart = Math.max(0, order.length - limit);
  const capped: string[] = [];
  for (let index = 0; index < order.length; index += 1) {
    const identity = order[index]!;
    if (index >= tailStart || requiredIdentities.has(identity)) {
      capped.push(identity);
    }
  }
  return capped;
}

export function useThreadStream({
  threadId,
  displayThreadId,
  assistantId = "lead_agent",
  context,
  isMock,
  onSend,
  onStart,
  onFinish,
  onToolEnd,
  prepareSubmit,
  onThreadCreated,
  turnSubmitGate,
}: ThreadStreamOptions) {
  const { t, locale } = useI18n();
  // The one duplicate-submission fence of this view. Pages coordinating the
  // full turn-submit chain pass their controller's gate in; standalone
  // consumers fall back to a private gate.
  const privateTurnSubmitGate = useMemo(() => createTurnSubmitGate(), []);
  const turnSubmit = turnSubmitGate ?? privateTurnSubmitGate;
  const currentViewThreadId = displayThreadId ?? threadId ?? null;
  const currentViewThreadIdRef = useRef(currentViewThreadId);
  currentViewThreadIdRef.current = currentViewThreadId;
  // Optimistic messages shown before the server stream responds.
  const [optimisticMessages, setOptimisticMessages] = useState<Message[]>([]);
  const [optimisticThreadId, setOptimisticThreadId] = useState<string | null>(
    null,
  );
  const [liveMessagesThreadId, setLiveMessagesThreadId] = useState<
    string | null
  >(null);
  const [pendingSupersededRunIds, setPendingSupersededRunIds] = useState<
    ReadonlySet<string>
  >(() => new Set());
  const [pendingSupersededMessageIds, setPendingSupersededMessageIds] =
    useState<ReadonlySet<string>>(() => new Set());
  const [isUploading, setIsUploading] = useState(false);
  const [compactionVersion, setCompactionVersion] = useState(0);
  // Message IDs dropped from the live checkpoint window by compaction whose
  // stale streamMetadata may still linger inside SDK MessageTupleManager.
  const compactedOutMessageIdsRef = useRef<Set<string>>(new Set());
  // Track the thread ID that is currently streaming to handle thread changes during streaming
  const [onStreamThreadId, setOnStreamThreadId] = useState(() => threadId);
  // Ref to track current thread ID across async callbacks without causing re-renders,
  // and to allow access to the current thread id in onUpdateEvent
  const threadIdRef = useRef<string | null>(threadId ?? null);
  const startedRef = useRef(false);
  const pendingUsageBaselineMessageIdsRef = useRef<Set<string>>(new Set());
  const pendingPreparedReplayRef = useRef<PendingPreparedReplayMask | null>(
    null,
  );
  const listeners = useRef({
    onSend,
    onStart,
    onFinish,
    onToolEnd,
    onThreadCreated,
  });

  const {
    messages: history,
    hasMore: hasMoreHistory,
    loadMore: loadMoreHistory,
    loading: isHistoryLoading,
  } = useThreadHistory(onStreamThreadId ?? "", {
    enabled: !isMock,
    pendingSupersededRunIds,
  });
  const runsQuery = useThreadRuns(onStreamThreadId ?? undefined, {
    enabled: !isMock,
  });
  const activeRunId = useMemo(
    () =>
      runsQuery.data?.find((run) => ACTIVE_RUN_STATUSES.has(String(run.status)))
        ?.run_id,
    [runsQuery.data],
  );
  const activeRunRejoinRef = useRef<ActiveRunRejoinState>(
    createActiveRunRejoinState(),
  );
  const [activeRunRejoinRetry, setActiveRunRejoinRetry] = useState(0);
  // Runs reads can lag behind SDK completion, including the initial read.
  // Keep completed IDs across recovery-state resets so stale "running" data
  // cannot restart a submitted or natively reconnected stream.
  const completedRunIdsRef = useRef(new Set<string>());
  // onCreated fires only for runs this hook submitted. A failed submit stays
  // with the submit flow; only SDK reconnects are handed to recovery.
  const submittedRunIdRef = useRef<string | null>(null);

  // Keep listeners ref updated with latest callbacks
  useEffect(() => {
    listeners.current = {
      onSend,
      onStart,
      onFinish,
      onToolEnd,
      onThreadCreated,
    };
  }, [onSend, onStart, onFinish, onToolEnd, onThreadCreated]);

  useEffect(() => {
    const normalizedThreadId = threadId ?? null;
    if (!normalizedThreadId) {
      // Reset when the UI moves back to a brand new unsaved thread.
      startedRef.current = false;
      setOnStreamThreadId(normalizedThreadId);
    } else {
      setOnStreamThreadId(normalizedThreadId);
    }
    threadIdRef.current = normalizedThreadId;
  }, [threadId]);

  const handleStreamStart = useCallback((_threadId: string, _runId: string) => {
    threadIdRef.current = _threadId;
    setOptimisticThreadId((currentOptimisticThreadId) => {
      const currentView = currentViewThreadIdRef.current;
      if (
        currentOptimisticThreadId &&
        (currentOptimisticThreadId === currentView ||
          currentOptimisticThreadId === _threadId)
      ) {
        return _threadId;
      }
      return currentOptimisticThreadId;
    });
    setLiveMessagesThreadId((currentLiveMessagesThreadId) => {
      const currentView = currentViewThreadIdRef.current;
      if (
        currentLiveMessagesThreadId &&
        (currentLiveMessagesThreadId === currentView ||
          currentLiveMessagesThreadId === _threadId)
      ) {
        return _threadId;
      }
      return currentLiveMessagesThreadId;
    });
    if (!startedRef.current) {
      listeners.current.onStart?.(_threadId, _runId);
      startedRef.current = true;
    }
    setOnStreamThreadId(_threadId);
  }, []);

  const queryClient = useQueryClient();
  const { tasksRef, setTasks } = useSubtaskContext();
  const updateSubtask = useUpdateSubtask();

  const scheduleActiveRunRejoinRetry = useCallback(
    (run: Pick<Run, "thread_id" | "run_id"> | undefined) => {
      const rejoin = activeRunRejoinRef.current;
      // SDK 1.6.0 LGP joinStream errors include { thread_id, run_id }; history
      // errors omit it. Re-verify this callback contract when upgrading the SDK.
      if (
        run &&
        !rejoin.inFlight &&
        run.run_id !== submittedRunIdRef.current &&
        readReconnectRun(run.thread_id) === run.run_id
      ) {
        // The SDK's same-tab reconnect tries once and keeps its pointer on
        // error, so the recovery effect would keep deferring to a stream that
        // no longer exists. Release the pointer and let recovery take over.
        clearReconnectRun(run.thread_id, run.run_id);
        setActiveRunRejoinRetry((current) => current + 1);
        return;
      }
      if (
        !rejoin.inFlight ||
        !rejoin.threadId ||
        !rejoin.runId ||
        run?.thread_id !== rejoin.threadId ||
        run?.run_id !== rejoin.runId
      ) {
        return;
      }

      rejoin.inFlight = false;
      clearReconnectRun(rejoin.threadId, rejoin.runId);
      const retryDelay = ACTIVE_RUN_REJOIN_RETRY_DELAYS_MS[rejoin.attempts - 1];
      if (retryDelay === undefined) {
        return;
      }

      rejoin.retryTimer = setTimeout(() => {
        rejoin.retryTimer = null;
        setActiveRunRejoinRetry((current) => current + 1);
      }, retryDelay);
    },
    [],
  );

  const settleActiveRunRejoin = useCallback(() => {
    const rejoin = activeRunRejoinRef.current;
    if (!rejoin.inFlight) {
      return;
    }
    rejoin.inFlight = false;
    rejoin.settled = true;
    if (rejoin.retryTimer !== null) {
      clearTimeout(rejoin.retryTimer);
      rejoin.retryTimer = null;
    }
  }, []);

  const clearPreparedReplayMasks = useCallback(
    (replay: PendingPreparedReplayMask | null) => {
      if (!replay) {
        return;
      }
      setPendingSupersededRunIds((current) =>
        removeSetItems(current, [replay.targetRunId]),
      );
      setPendingSupersededMessageIds((current) =>
        removeSetItems(current, replay.supersededMessageIds),
      );
      if (pendingPreparedReplayRef.current === replay) {
        pendingPreparedReplayRef.current = null;
      }
    },
    [],
  );

  // `thread.submit` only queues the run, so settlement (`markDispatched`,
  // cache invalidation, fence release) waits for a stream callback; the
  // single pending send settles exactly once, on the first terminal one.
  // Each arm gets a monotonic token plus the run that was current when it
  // was armed, so a prior run's terminal event cannot settle a newer send.
  // A replay arm additionally carries a waiter: `true` only on `onCreated`,
  // `false` on any other terminal settlement, so `submitPreparedReplay`
  // cannot report success before the run actually exists.
  const pendingSendSettlementRef = useRef<{
    token: number;
    createdRunId: string | null;
    resolve?: (settled: boolean) => void;
    onCreated?: () => void;
  } | null>(null);
  const sendSettlementTokenRef = useRef(0);
  const pendingSawLoadingRef = useRef(false);
  const isPriorRunTerminal = useCallback((runId: string | undefined) => {
    const createdRunId = pendingSendSettlementRef.current?.createdRunId;
    return Boolean(createdRunId) && runId === createdRunId;
  }, []);
  const settlePendingSend = useCallback(
    (outcome: "created" | "error" | "finish" | "aborted", runId?: string) => {
      const pending = pendingSendSettlementRef.current;
      if ((outcome === "created" || outcome === "aborted") && !pending) {
        return;
      }
      // A terminal event for the run that was current when this send was
      // armed belongs to that earlier run, not to the pending send.
      if (
        (outcome === "error" || outcome === "finish") &&
        isPriorRunTerminal(runId)
      ) {
        return;
      }
      pendingSendSettlementRef.current = null;
      pendingSawLoadingRef.current = false;
      if (outcome === "created") {
        pending?.onCreated?.();
        turnSubmit.markDispatched();
        void queryClient.invalidateQueries({
          queryKey: ["threads", "search"],
        });
        void queryClient.invalidateQueries({
          queryKey: INFINITE_THREADS_QUERY_KEY_PREFIX,
        });
        turnSubmit.endSend();
      } else if (outcome === "aborted") {
        // Pending implies undispatched: `onCreated` would have settled it.
        // Surface the failure so the composer restores its text.
        turnSubmit.failTurn();
        turnSubmit.endSend();
      } else {
        // `onError`/`onFinish` already ran `failTurn`/`completeTurn`.
        turnSubmit.endSend();
      }
      // Resolve after every settle side effect so an awaiting replay
      // observes the final fence/cache/mask state.
      pending?.resolve?.(outcome === "created");
    },
    [isPriorRunTerminal, queryClient, turnSubmit],
  );

  const thread = useStream<AgentThreadState>({
    client: getAPIClient(isMock),
    assistantId,
    threadId: onStreamThreadId,
    reconnectOnMount: true,
    fetchStateHistory: { limit: 1 },
    // Batch stream updates received in the same macrotask without adding a
    // fixed debounce interval that could delay a continuously active stream.
    // Coalesce same-tick stream events into one React notification. Only the
    // boolean tier is safe: the SDK's numeric tier is a trailing debounce that
    // starves UI updates while chunks keep arriving faster than the window.
    // Keep explicit: SDK types claim @default true, but runtime uses throttle ?? false.
    throttle: true,
    onLangChainEvent(event) {
      if (event.event === "on_tool_end") {
        listeners.current.onToolEnd?.({
          name: event.name,
          data: event.data,
        });
      }
    },
    onCreated(meta) {
      settlePendingSend("created");
      submittedRunIdRef.current = meta.run_id;
      handleStreamStart(meta.thread_id, meta.run_id);
      const now = new Date().toISOString();
      upsertThreadInSearchCache(queryClient, {
        thread_id: meta.thread_id,
        created_at: now,
        updated_at: now,
        metadata: context.agent_name ? { agent_name: context.agent_name } : {},
        status: "busy",
        values: {
          title: t.pages.newChat,
          messages: [],
          artifacts: [],
        },
        interrupts: {},
      });
      upsertThreadInInfiniteCache(queryClient, {
        thread_id: meta.thread_id,
        created_at: now,
        updated_at: now,
        metadata: context.agent_name ? { agent_name: context.agent_name } : {},
        status: "busy",
        values: {
          title: t.pages.newChat,
          messages: [],
          artifacts: [],
        },
        interrupts: {},
      });
      if (context.agent_name && !isMock) {
        void getAPIClient()
          .threads.update(meta.thread_id, {
            metadata: { agent_name: context.agent_name },
          })
          .catch(() => ({}));
      }
    },
    onUpdateEvent(data, { mutate }) {
      if (hasRenderedThreadStateUpdate(data)) {
        mutate((previous) => reduceThreadStateUpdates(previous, data) ?? {});
      }

      const _messages = sanitizeMessages(
        getSummarizationMiddlewareMessages(data),
      );
      if (_messages.length >= 2) {
        const currentSummarized = summarizedRef.current ?? new Set<string>();
        summarizedRef.current = currentSummarized;
        const retainedWindowIds = new Set<string>();
        const retainedSummaryIds = new Set<string>();

        for (const m of _messages) {
          // Backward-compat shim: pre-PR2 threads may still carry a synthetic
          // HumanMessage(name="summary") from the old summarization path. New
          // threads keep the summary in ThreadState.summary_text instead.
          if (m.name === "summary" && m.type === "human") {
            const summaryId = m.id ?? "";
            currentSummarized.add(summaryId);
            retainedSummaryIds.add(summaryId);
          }
          if (
            m.type !== "remove" &&
            typeof m.id === "string" &&
            m.id.length > 0
          ) {
            retainedWindowIds.add(m.id);
          }
        }
        const previousMessages = sanitizeMessages(messagesRef.current);
        const previousRenderedMessages =
          renderedMessageSnapshotRef.current.threadId === threadIdRef.current
            ? sanitizeMessages(renderedMessageSnapshotRef.current.messages)
            : EMPTY_MESSAGES;
        const transientMessages = computeSummarizationTransientMessages(
          previousMessages,
          _messages,
          currentSummarized,
          previousRenderedMessages,
        );

        // Clean stale SDK MessageTupleManager streamMetadata references for
        // messages dropped outside the retained compaction window.
        const compactedIds = compactedOutMessageIdsRef.current;
        for (const retainedId of retainedWindowIds) {
          compactedIds.delete(retainedId);
        }
        for (const m of [
          ...transientMessages,
          ...previousMessages,
          ...previousRenderedMessages,
        ]) {
          if (
            typeof m.id === "string" &&
            m.id.length > 0 &&
            !retainedWindowIds.has(m.id)
          ) {
            compactedIds.add(m.id);
          }
        }
        trimSetToLimit(compactedIds, MAX_COMPACTED_METADATA_IDS);

        // Drop old summary IDs no longer in the retained compaction window so
        // summarizedRef stays bounded across repeated compactions.
        for (const summaryId of currentSummarized) {
          if (!retainedSummaryIds.has(summaryId)) {
            currentSummarized.delete(summaryId);
          }
        }
        trimSetToLimit(currentSummarized, MAX_SUMMARIZED_IDS);

        transientHistoryBridgeRef.current = mergeTransientHistoryBridge(
          transientHistoryBridgeRef.current,
          transientMessages,
        );
        transientHistoryOrderRef.current = capTransientHistoryOrder(
          mergeTransientHistoryBridgeOrder(
            transientHistoryOrderRef.current,
            transientMessages,
          ),
          transientHistoryBridgeRef.current,
        );
        transientHistoryThreadIdRef.current = threadIdRef.current;
        messagesRef.current = [];
        setCompactionVersion((version) => version + 1);
      }

      const updates: Array<Partial<AgentThreadState> | null> = Object.values(
        data || {},
      );
      for (const update of updates) {
        if (update && "title" in update && update.title) {
          const currentThreadId = threadIdRef.current;
          if (currentThreadId) {
            setThreadTitleInCaches(queryClient, currentThreadId, update.title);
          }
        }
      }
    },
    onCustomEvent(event: unknown) {
      // Narrow `event.type` once; taskEventToSubtaskUpdate already validated the
      // task_* events, so the per-branch re-narrowing below reads this single
      // source of truth instead of re-checking the object shape each time.
      const eventType =
        typeof event === "object" && event !== null && "type" in event
          ? (event as { type: unknown }).type
          : undefined;

      if (eventType === "stream_replay_gap") {
        setOptimisticMessages([]);
        setOptimisticThreadId(null);
        setLiveMessagesThreadId(null);
        setPendingSupersededRunIds(new Set());
        setPendingSupersededMessageIds(new Set());
        messagesRef.current = [];
        transientHistoryBridgeRef.current = [];
        transientHistoryOrderRef.current = EMPTY_MESSAGE_IDENTITIES;
        transientHistoryThreadIdRef.current = null;
        summarizedRef.current = new Set<string>();
        compactedOutMessageIdsRef.current = new Set<string>();
        pendingUsageBaselineMessageIdsRef.current = new Set();
        localTurnAnchorRef.current = null;
        tasksRef.current = {};
        setTasks({});
        invalidateStoppedThreadCaches(queryClient, threadIdRef.current, isMock);
        toast.warning(t.conversation.streamReplayGap);
        return;
      }

      const taskUpdate = taskEventToSubtaskUpdate(event);
      if (taskUpdate) {
        updateSubtask(taskUpdate);
      }

      if (eventType === "task_running") {
        const e = event as {
          type: "task_running";
          task_id: string;
          message: AIMessage;
          message_index?: number;
        };
        // Accumulate the full step history instead of overwriting (#3779): keep
        // latestMessage for the collapsed-header tool-call hint, and append the
        // normalized step (assistant turn or tool output) to the timeline.
        updateSubtask({
          id: e.task_id,
          latestMessage: e.message,
          steps: [messageToStep(e.message, e.message_index ?? 0)],
        });
        return;
      }

      if (eventType === "llm_retry") {
        const e = event as { type: "llm_retry"; message?: unknown };
        if (typeof e.message === "string" && e.message.trim()) {
          toast(e.message);
        }
      }
    },
    onError(error, run) {
      const priorRun = isPriorRunTerminal(run?.run_id);
      if (!priorRun) {
        turnSubmit.failTurn();
        // A prior run's error must not wipe a queued send's optimistic
        // bubble, which is still awaiting its own run creation.
        setOptimisticMessages([]);
        setOptimisticThreadId(null);
        setLiveMessagesThreadId(null);
        // Likewise, a prior run's error must not clear a queued replay's
        // superseded mask: the replay is still awaiting its own run.
        pendingPreparedReplayRef.current = null;
        setPendingSupersededRunIds(new Set());
        setPendingSupersededMessageIds(new Set());
      }
      settlePendingSend("error", run?.run_id);
      scheduleActiveRunRejoinRetry(run);
      toast.error(getStreamErrorMessage(error));
      pendingUsageBaselineMessageIdsRef.current = new Set(
        messagesRef.current
          .map(messageIdentity)
          .filter((id): id is string => Boolean(id)),
      );
      if (threadIdRef.current && !isMock) {
        void queryClient.invalidateQueries({
          queryKey: threadHistoryQueryKey(threadIdRef.current),
        });
        void queryClient.invalidateQueries({
          queryKey: threadTokenUsageQueryKey(threadIdRef.current),
        });
      }
    },
    onFinish(state, run) {
      if (!isPriorRunTerminal(run?.run_id)) {
        turnSubmit.completeTurn();
        // A prior run finishing must not clear a queued replay's mask.
        pendingPreparedReplayRef.current = null;
      }
      settlePendingSend("finish", run?.run_id);
      if (run) {
        completedRunIdsRef.current.add(run.run_id);
      }
      settleActiveRunRejoin();
      listeners.current.onFinish?.(state.values);
      pendingUsageBaselineMessageIdsRef.current = new Set(
        messagesRef.current
          .map(messageIdentity)
          .filter((id): id is string => Boolean(id)),
      );
      invalidateStoppedThreadCaches(queryClient, threadIdRef.current, isMock);
    },
  });
  const { isLoading: isThreadLoading, joinStream } = thread;
  const threadRef = useRef(thread);
  threadRef.current = thread;

  // Safety net for runs that end without `onCreated`: the SDK swallows
  // `AbortError`/`TimeoutError` (skipping `onError`) and only forwards
  // `onFinish` when a head refetch succeeds, so a silent termination
  // would leave the fence held forever. A `true` -> `false` `isLoading`
  // transition with a still-armed pending send is exactly that case.
  useEffect(() => {
    if (isThreadLoading) {
      pendingSawLoadingRef.current = true;
      return;
    }
    if (pendingSawLoadingRef.current && pendingSendSettlementRef.current) {
      pendingSawLoadingRef.current = false;
      settlePendingSend("aborted");
    }
  }, [isThreadLoading, settlePendingSend]);

  // reconnectOnMount only knows the run id stored in this tab's
  // sessionStorage. A reopened browser or a new tab has no pointer, so recover
  // the newest active run from the server and join its resumable SSE stream.
  useEffect(() => {
    const resolvedThreadId = onStreamThreadId ?? null;
    const resolvedRunId = activeRunId ?? null;
    let rejoin = activeRunRejoinRef.current;

    if (
      rejoin.threadId !== resolvedThreadId ||
      rejoin.runId !== resolvedRunId
    ) {
      if (rejoin.retryTimer !== null) {
        clearTimeout(rejoin.retryTimer);
      }
      if (rejoin.attempts > 0 && rejoin.threadId && rejoin.runId) {
        clearReconnectRun(rejoin.threadId, rejoin.runId);
      }
      rejoin = createActiveRunRejoinState(resolvedThreadId, resolvedRunId);
      activeRunRejoinRef.current = rejoin;
    }

    if (
      !resolvedThreadId ||
      !resolvedRunId ||
      completedRunIdsRef.current.has(resolvedRunId) ||
      rejoin.inFlight ||
      rejoin.retryTimer !== null ||
      rejoin.settled ||
      rejoin.attempts >= MAX_ACTIVE_RUN_REJOIN_ATTEMPTS ||
      isThreadLoading
    ) {
      return;
    }

    // A matching pointer means the SDK's native same-tab reconnect owns this
    // run. Do not create a second SSE consumer; if that reconnect fails,
    // scheduleActiveRunRejoinRetry releases the pointer.
    if (readReconnectRun(resolvedThreadId) === resolvedRunId) {
      return;
    }

    rejoin.attempts += 1;
    rejoin.inFlight = true;
    rememberReconnectRun(resolvedThreadId, resolvedRunId);
    // Track the rejoined run as the current one: no `onCreated` fires
    // for it, so a later send must still recognise its terminal events
    // as belonging to a prior run.
    submittedRunIdRef.current = resolvedRunId;
    void joinStream(resolvedRunId);
  }, [
    activeRunId,
    activeRunRejoinRetry,
    isThreadLoading,
    joinStream,
    onStreamThreadId,
  ]);

  useEffect(
    () => () => {
      const rejoin = activeRunRejoinRef.current;
      if (rejoin.threadId !== (onStreamThreadId ?? null)) {
        return;
      }
      if (rejoin.retryTimer !== null) {
        clearTimeout(rejoin.retryTimer);
      }
      if (rejoin.attempts > 0 && rejoin.threadId && rejoin.runId) {
        clearReconnectRun(rejoin.threadId, rejoin.runId);
      }
      activeRunRejoinRef.current = createActiveRunRejoinState();
    },
    [onStreamThreadId],
  );

  const stopThread = useCallback(async () => {
    const hadPendingSend = pendingSendSettlementRef.current !== null;
    // Settle an unsettled send first: abort/timeout errors skip
    // `onError`, so without this the fence could leak permanently.
    settlePendingSend("aborted");
    const stoppedThreadId =
      threadIdRef.current ?? displayThreadId ?? threadId ?? null;
    const pendingReplay = pendingPreparedReplayRef.current;
    await stopThreadAndInvalidateCaches(
      queryClient,
      () => threadRef.current.stop(),
      stoppedThreadId,
      isMock,
    );
    if (pendingReplay || hadPendingSend) {
      // The composer restores its text via `failTurn`; the aborted
      // optimistic bubble must not stay visible alongside it.
      setOptimisticMessages([]);
      setOptimisticThreadId(null);
      clearPreparedReplayMasks(pendingReplay);
    }
  }, [
    clearPreparedReplayMasks,
    displayThreadId,
    isMock,
    queryClient,
    settlePendingSend,
    threadId,
  ]);

  const submitThread = useCallback<typeof thread.submit>(
    (...args) => threadRef.current.submit(...args),
    [],
  );

  const getThreadMessagesMetadata = useCallback<
    NonNullable<typeof thread.getMessagesMetadata>
  >(
    (message, index) => {
      if (!isValidMessage(message)) {
        return undefined;
      }
      const raw = threadRef.current.getMessagesMetadata?.(message, index);
      if (!raw) {
        return raw;
      }
      if (
        typeof message.id === "string" &&
        message.id.length > 0 &&
        compactedOutMessageIdsRef.current.has(message.id)
      ) {
        if (raw.streamMetadata === undefined) {
          return raw;
        }
        const rest: Record<string, unknown> = {};
        for (const [key, value] of Object.entries(raw)) {
          if (key !== "streamMetadata") {
            rest[key] = value;
          }
        }
        return Object.keys(rest).length > 0 ? (rest as typeof raw) : undefined;
      }
      return raw;
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps -- compactionVersion intentionally invalidates downstream streaming-metadata lookups when compaction prunes stale entries
    [compactionVersion],
  );

  const hasVisibleStreamState =
    Boolean(threadId) || liveMessagesThreadId === currentViewThreadId;
  const persistedMessages = useMemo(() => {
    if (!hasVisibleStreamState) {
      return EMPTY_MESSAGES;
    }
    const sanitized = sanitizeMessages(thread.messages);
    const filtered = sanitized.filter(
      (message) => !message.id || !pendingSupersededMessageIds.has(message.id),
    );
    // The SDK getter mints a fresh [] on every read while the stream has no
    // values; normalize to a stable identity so downstream effects keyed on
    // this array cannot re-fire (and setState-loop) on idle renders.
    return filtered.length === 0 ? EMPTY_MESSAGES : filtered;
  }, [hasVisibleStreamState, pendingSupersededMessageIds, thread.messages]);
  const visibleHistory = useMemo(
    () => (threadId ? history : []),
    [history, threadId],
  );
  // Render-facing coalesced snapshot. Optimistic-input confirmation and the
  // turn anchor observe THIS snapshot — the same frames the user sees — so a
  // human echo landing in the per-chunk SDK array one coalesce interval early
  // can no longer withdraw the local input before the snapshot shows it.
  // Refs, summarization capture, and token-usage tracking keep consuming the
  // per-chunk `persistedMessages` array above, unchanged.
  const renderMessages = useCoalescedStreamMessages(
    persistedMessages,
    thread.isLoading,
  );
  const humanMessageCount = renderMessages.filter(
    (m) => m.type === "human",
  ).length;
  const latestMessageCountsRef = useRef({ humanMessageCount });
  const activeTraceIdRef = useRef<string | null>(null);
  const firstDisplayedTraceIdRef = useRef<string | null>(null);
  const messagesRef = useRef<Message[]>([]);
  // Non-null only after a turn submitted by this mounted client. Keep it after
  // finish/stop/error because the SDK can retain its transient event order in
  // the settled frame. The next local submit replaces it and a thread switch or
  // replay gap clears it. An empty set is meaningful for a new thread and must
  // not be confused with a reconnect that has no local turn anchor.
  const localTurnAnchorRef = useRef<LocalTurnAnchor | null>(null);
  // Current-stream lifecycle bridge for messages removed from the checkpoint
  // tail before the canonical run-event page refetch observes the journal
  // flush. It is never appended into useThreadHistory's persisted pages.
  const transientHistoryBridgeRef = useRef<Message[]>([]);
  // Full identity order of each captured checkpoint. Confirmed bridge entries
  // are pruned from the message buffer, but remain here as non-rendering
  // anchors so an older rescue can be placed before a newest-first page.
  const transientHistoryOrderRef = useRef<readonly string[]>(
    EMPTY_MESSAGE_IDENTITIES,
  );
  const transientHistoryThreadIdRef = useRef<string | null>(null);
  // The run-scoped committed display ledger supplies message objects when a
  // compaction replacement outruns React or several rolling checkpoint windows
  // pass between compactions. The merged order separately anchors those
  // objects against canonical history.
  const renderedMessageSnapshotRef = useRef<{
    threadId: string | null;
    messages: Message[];
    order: readonly string[];
  }>({
    threadId: null,
    messages: EMPTY_MESSAGES,
    order: EMPTY_MESSAGE_IDENTITIES,
  });
  const summarizedRef = useRef<Set<string>>(null);
  // Track human message count before sending to prevent clearing optimistic
  // messages before the server's human message arrives (e.g. when AI messages
  // from "messages-tuple" events arrive before the input human message from
  // "values" events).
  const prevHumanMsgCountRef = useRef(humanMessageCount);

  latestMessageCountsRef.current = { humanMessageCount };
  summarizedRef.current ??= new Set<string>();

  // Reset thread-local pending UI state when switching between threads so
  // optimistic messages and in-flight guards do not leak across chat views.
  useEffect(() => {
    startedRef.current = false;
    // Open the send-phase fence for the new conversation even if the previous
    // conversation's send is still settling; its terminal events still reach
    // the gate's lifecycle (matching the old in-flight flag reset).
    const pendingSettlement = pendingSendSettlementRef.current;
    pendingSendSettlementRef.current = null;
    pendingSawLoadingRef.current = false;
    turnSubmit.endSend();
    activeTraceIdRef.current = null;
    firstDisplayedTraceIdRef.current = null;
    messagesRef.current = [];
    transientHistoryBridgeRef.current = [];
    transientHistoryOrderRef.current = EMPTY_MESSAGE_IDENTITIES;
    transientHistoryThreadIdRef.current = null;
    renderedMessageSnapshotRef.current = {
      threadId: null,
      messages: EMPTY_MESSAGES,
      order: EMPTY_MESSAGE_IDENTITIES,
    };
    summarizedRef.current = new Set<string>();
    compactedOutMessageIdsRef.current = new Set<string>();
    pendingUsageBaselineMessageIdsRef.current = new Set();
    pendingPreparedReplayRef.current = null;
    setPendingSupersededRunIds(new Set());
    setPendingSupersededMessageIds(new Set());
    prevHumanMsgCountRef.current =
      latestMessageCountsRef.current.humanMessageCount;
    // A switch is not a send failure (no `failTurn`), but a queued replay
    // must never hang waiting for a run that will never be created here.
    pendingSettlement?.resolve?.(false);
  }, [threadId, turnSubmit]);

  // Unmount settles a queued replay the same way a switch does: resolve
  // `false` without touching the gate, so its promise cannot leak.
  useEffect(() => {
    return () => {
      const pending = pendingSendSettlementRef.current;
      if (!pending) {
        return;
      }
      pendingSendSettlementRef.current = null;
      pendingSawLoadingRef.current = false;
      pending.resolve?.(false);
    };
  }, []);

  // Confirming a new thread only assigns its SDK id; the displayed
  // conversation and its submitted human anchor have not changed.
  useEffect(() => {
    localTurnAnchorRef.current = null;
  }, [currentViewThreadId]);

  // Release entries individually once canonical history confirms their stable
  // identities. Keep unconfirmed entries across failure/refetch within this
  // page lifecycle so a temporary persistence gap cannot hide a turn.
  useEffect(() => {
    transientHistoryBridgeRef.current = pruneConfirmedTransientMessages(
      transientHistoryBridgeRef.current,
      visibleHistory,
    );
    if (transientHistoryBridgeRef.current.length === 0) {
      transientHistoryOrderRef.current = EMPTY_MESSAGE_IDENTITIES;
      transientHistoryThreadIdRef.current = null;
    }
  }, [visibleHistory]);

  useEffect(() => {
    if (optimisticThreadId && optimisticThreadId !== currentViewThreadId) {
      setOptimisticMessages([]);
      setOptimisticThreadId(null);
    }
    if (liveMessagesThreadId && liveMessagesThreadId !== currentViewThreadId) {
      setLiveMessagesThreadId(null);
    }
  }, [currentViewThreadId, liveMessagesThreadId, optimisticThreadId]);

  // When streaming starts without a baseline (e.g. reconnection, run started
  // from another client, or page reload mid-stream), snapshot the current
  // messages so only *new* messages are treated as "pending" for token usage.
  useEffect(() => {
    if (
      thread.isLoading &&
      pendingUsageBaselineMessageIdsRef.current.size === 0
    ) {
      pendingUsageBaselineMessageIdsRef.current = new Set(
        persistedMessages
          .map(messageIdentity)
          .filter((id): id is string => Boolean(id)),
      );
    }
  }, [persistedMessages, thread.isLoading]);

  // Clear optimistic when server messages arrive.
  // For messages with a human optimistic message, wait until the server's
  // human message has arrived in the RENDER SNAPSHOT — identity match first,
  // human-count growth of the rendered frames as fallback for runtime-re-keyed
  // first turns — never in the unthrottled per-chunk array, which would
  // withdraw the local input one coalesce interval before the user can see
  // its confirmed copy.
  const optimisticMessageCount = optimisticMessages.length;
  const hasHumanOptimistic = optimisticMessages.some((m) => m.type === "human");
  useEffect(() => {
    if (optimisticMessageCount === 0) return;

    const newHumanMsgArrived = humanMessageCount > prevHumanMsgCountRef.current;

    if (!hasHumanOptimistic || newHumanMsgArrived) {
      setOptimisticMessages([]);
      setOptimisticThreadId(null);
    }
  }, [hasHumanOptimistic, humanMessageCount, optimisticMessageCount]);

  useEffect(() => {
    if (
      optimisticMessageCount > 0 &&
      areOptimisticMessagesConfirmed(optimisticMessages, renderMessages)
    ) {
      setOptimisticMessages([]);
      setOptimisticThreadId(null);
    }
  }, [optimisticMessageCount, optimisticMessages, renderMessages]);

  const sendMessage = useCallback(
    async (
      threadId: string,
      message: PromptInputMessage,
      extraContext?: Record<string, unknown>,
      options?: SendMessageOptions,
    ) => {
      // The one duplicate-submission fence (core/threads/turn-submit): a
      // coordinated composer turn joins first (its lifecycle wins), a direct
      // sender opens an anonymous turn. The lifecycle rides the gate instead
      // of third-party refs, so exactly one submission's callbacks are
      // registered at a time.
      if (
        !turnSubmit.beginSend({
          onSent: options?.onSent,
          onSendFailed: options?.onSendFailed,
          onSendCompleted: options?.onSendCompleted,
        })
      ) {
        return;
      }

      // The send has genuinely proceeded past the fence, so registered
      // one-time cleanup has fired by now.
      const traceId = options?.traceId ?? crypto.randomUUID();
      activeTraceIdRef.current = traceId;
      firstDisplayedTraceIdRef.current = null;
      if (typeof performance !== "undefined") {
        performance.mark(`deerflow:send:${traceId}`);
      }

      const text = message.text.trim();

      // Capture the current human message count before showing optimistic
      // messages so we can wait for the server's copy of the user input.
      prevHumanMsgCountRef.current = humanMessageCount;
      pendingUsageBaselineMessageIdsRef.current = new Set(
        persistedMessages
          .map(messageIdentity)
          .filter((id): id is string => Boolean(id)),
      );
      // One client-generated id for this turn's human input: the optimistic
      // display copy and the submitted message share it, so the render
      // snapshot confirms the exact identity it already shows instead of the
      // ordering repair guessing from the baseline (a compaction-trimmed
      // checkpoint must never promote an older history-only human into this
      // turn's anchor).
      const hideFromUI = options?.additionalKwargs?.hide_from_ui === true;
      const humanMessageId = `local-human-${uuid()}`;
      localTurnAnchorRef.current = {
        threadId,
        humanIdentity: hideFromUI ? null : `message:${humanMessageId}`,
        baselineIdentities: new Set(pendingUsageBaselineMessageIdsRef.current),
        preSubmitHistoryIdentities: new Set(
          visibleHistory.map(messageIdentity).filter(isNonEmptyString),
        ),
        preSubmitBridgeIdentities: new Set(
          transientHistoryThreadIdRef.current === threadId
            ? transientHistoryBridgeRef.current
                .map(messageIdentity)
                .filter(isNonEmptyString)
            : EMPTY_MESSAGE_IDENTITIES,
        ),
        preSubmitMaxSeq: maxMessageSeq([
          ...visibleHistory,
          ...persistedMessages,
        ]),
      };

      // Build optimistic files list with uploading status
      const optimisticFiles: FileInMessage[] = (message.files ?? []).map(
        (f) => ({
          filename: f.filename ?? "",
          size: 0,
          status: "uploading" as const,
        }),
      );

      const newOptimistic: Message[] = [];
      if (!hideFromUI) {
        newOptimistic.push({
          type: "human",
          id: humanMessageId,
          content: text ? [{ type: "text", text }] : "",
          additional_kwargs: buildHumanMessageAdditionalKwargs(
            options?.additionalKwargs,
            optimisticFiles,
          ),
        });
      }

      if (optimisticFiles.length > 0 && !hideFromUI) {
        // Mock AI message while files are being uploaded
        newOptimistic.push({
          type: "ai",
          id: `opt-ai-${Date.now()}`,
          content: t.uploads.uploadingFiles,
          additional_kwargs: { element: "task" },
        });
      }
      setOptimisticThreadId(threadId);
      setLiveMessagesThreadId(threadId);
      setOptimisticMessages(newOptimistic);

      listeners.current.onSend?.(threadId);

      // Shared by the optimistic bubble and the submit, so the files the
      // user sees are exactly the files that are sent.
      let uploadedFiles: FileInMessage[] = [];
      let uploadedFileInfo: UploadedFileInfo[] = [];
      // Set once `thread.submit` returns; a throw before that is a
      // pre-handoff failure, while a returned submit settles via callbacks.
      let handedOff = false;
      let token: number | undefined;

      try {
        // T6: start thread creation and file conversion concurrently. The
        // upload still needs the created id, but conversion must not wait
        // for the network round trip.
        const shouldPrepare = threadId === "new" && prepareSubmit;
        const preparePromise = shouldPrepare
          ? prepareSubmit(threadId)
          : Promise.resolve({
              threadId,
              context: {} as Record<string, unknown>,
            });
        const conversionPromise =
          message.files && message.files.length > 0
            ? Promise.all(
                message.files.map((fileUIPart) =>
                  promptInputFilePartToFile(fileUIPart),
                ),
              )
            : null;
        // If creation fails, conversion may still reject later — mark it
        // handled so it never surfaces as an unhandled rejection; the
        // await below still throws the original conversion error.
        conversionPromise?.then(undefined, () => undefined);

        const prepared = await preparePromise;
        const submitThreadId = prepared.threadId;
        let preparedContext: Record<string, unknown> = prepared.context ?? {};
        if (shouldPrepare) {
          listeners.current.onThreadCreated?.(submitThreadId);
        }

        // Upload files first if any. Attachments selected in an existing
        // thread are pre-uploaded by the composer; reuse those results to
        // remove upload time from the send-to-first-token path.
        if (conversionPromise) {
          setIsUploading(true);
          try {
            const conversionResults = await conversionPromise;
            const files = conversionResults.filter(
              (file): file is File => file !== null,
            );
            const failedConversions = conversionResults.length - files.length;

            if (failedConversions > 0) {
              throw new Error(
                `Failed to prepare ${failedConversions} attachment(s) for upload. Please retry.`,
              );
            }

            if (!submitThreadId) {
              throw new Error("Thread is not ready for file upload.");
            }

            if (files.length > 0) {
              const preuploadedFiles = options?.preuploadedFiles;
              const canReusePreuploads =
                preuploadedFiles &&
                files.every((file) => preuploadedFiles.has(file));
              let codePackages: CodeEvidencePackage[] = [];
              if (canReusePreuploads) {
                uploadedFileInfo = files.map(
                  (file) => preuploadedFiles.get(file)!,
                );
                codePackages = files.flatMap((file) => {
                  const codePackage =
                    options?.preuploadedCodePackages?.get(file);
                  return codePackage ? [codePackage] : [];
                });
              } else {
                const uploadResponse = await uploadFiles(
                  submitThreadId,
                  files,
                  traceId,
                );
                uploadedFileInfo = uploadResponse.files;
                codePackages = uploadResponse.code_packages ?? [];
              }
              if (codePackages.length > 1) {
                throw new Error("Upload one code ZIP per message.");
              }
              if (codePackages[0]) {
                preparedContext = {
                  ...preparedContext,
                  code_package_id: codePackages[0].package_id,
                };
              }
              uploadedFiles = uploadedFileInfo.map((info) => ({
                filename: info.filename,
                size: info.size,
                path: info.virtual_path,
                status: "uploaded" as const,
              }));

              // Update optimistic human message with uploaded status + paths
              setOptimisticMessages((messages) => {
                if (messages.length > 1 && messages[0]) {
                  const humanMessage: Message = messages[0];
                  return [
                    {
                      ...humanMessage,
                      additional_kwargs: buildHumanMessageAdditionalKwargs(
                        options?.additionalKwargs,
                        uploadedFiles,
                      ),
                    },
                    ...messages.slice(1),
                  ];
                }
                return messages;
              });
            }
          } catch (error) {
            const errorMessage =
              error instanceof Error
                ? error.message
                : "Failed to upload files.";
            toast.error(errorMessage);
            setOptimisticMessages([]);
            setOptimisticThreadId(null);
            setLiveMessagesThreadId(null);
            throw error;
          } finally {
            setIsUploading(false);
          }
        }

        // The run is not created yet: arm settlement so a stream callback
        // fires `onSent`, invalidates caches, and releases the fence.
        token = ++sendSettlementTokenRef.current;
        pendingSawLoadingRef.current = false;
        pendingSendSettlementRef.current = {
          token,
          // Fall back to the server-reported active run: a native
          // `reconnectOnMount` never reaches the `joinStream` effect
          // above, so `submittedRunIdRef` alone misses it.
          createdRunId: submittedRunIdRef.current ?? activeRunId ?? null,
        };
        await thread.submit(
          {
            messages: buildThreadSubmitMessages({
              text,
              additionalKwargs: options?.additionalKwargs,
              additionalInputMessages: options?.additionalInputMessages,
              filesForSubmit: uploadedFiles,
              humanMessageId,
            }),
          },
          {
            threadId: submitThreadId,
            // No streamSubgraphs: subtask progress arrives via root-namespace
            // custom events, while subgraph frames would leak a delegated
            // subagent's values/messages into the thread view (#4399).
            streamResumable: true,
            config: {
              recursion_limit: 1000,
            },
            context: {
              // Local extension: prepared context (uploads/human-input
              // preparation) and the client trace id ride along on every run.
              ...preparedContext,
              trace_id: traceId,
              // Upstream base: settings + conversation references via
              // buildRunContext (it also filters the UI-managed
              // conversation_references settings field out of the run
              // context and thinking/mode flags in).
              ...buildRunContext({
                settings: context,
                threadId: submitThreadId,
                locale,
                extraContext,
                conversationReferences: options?.conversationReferences,
              }),
            },
          },
        );
        handedOff = true;
      } catch (error) {
        if (!handedOff) {
          turnSubmit.failTurn();
          if (pendingSendSettlementRef.current?.token === token) {
            pendingSendSettlementRef.current = null;
          }
        }
        setOptimisticMessages([]);
        setOptimisticThreadId(null);
        setLiveMessagesThreadId(null);
        setIsUploading(false);
        localTurnAnchorRef.current = null;
        throw error;
      } finally {
        if (!handedOff) {
          turnSubmit.endSend();
        }
      }
    },
    [
      activeRunId,
      thread,
      t.uploads.uploadingFiles,
      locale,
      context,
      humanMessageCount,
      persistedMessages,
      prepareSubmit,
      turnSubmit,
      visibleHistory,
    ],
  );

  const submitPreparedReplay = useCallback(
    async <TPrepared extends RegeneratePrepareResponse>({
      threadId,
      prepare,
      getSupersededMessageIds,
      getOptimisticMessages,
    }: {
      threadId: string;
      prepare: () => Promise<TPrepared>;
      getSupersededMessageIds: (prepared: TPrepared) => string[];
      getOptimisticMessages?: (prepared: TPrepared) => Message[];
    }) => {
      // An edit replay is a direct send: an anonymous gate turn keeps it
      // fenced against concurrent submissions without a composer lifecycle.
      if (!threadId || !turnSubmit.beginSend()) {
        return false;
      }
      prevHumanMsgCountRef.current = humanMessageCount;
      pendingUsageBaselineMessageIdsRef.current = new Set(
        persistedMessages
          .map(messageIdentity)
          .filter((id): id is string => Boolean(id)),
      );
      localTurnAnchorRef.current = {
        threadId,
        // Replay turns submit no new visible human; an edit replay adopts the
        // prepare response's replacement identity once it lands below.
        humanIdentity: null,
        baselineIdentities: new Set(pendingUsageBaselineMessageIdsRef.current),
        preSubmitHistoryIdentities: new Set(
          visibleHistory.map(messageIdentity).filter(isNonEmptyString),
        ),
        preSubmitBridgeIdentities: new Set(
          transientHistoryThreadIdRef.current === threadId
            ? transientHistoryBridgeRef.current
                .map(messageIdentity)
                .filter(isNonEmptyString)
            : EMPTY_MESSAGE_IDENTITIES,
        ),
        preSubmitMaxSeq: maxMessageSeq([
          ...visibleHistory,
          ...persistedMessages,
        ]),
      };
      setLiveMessagesThreadId(threadId);
      listeners.current.onSend?.(threadId);
      let preparedSupersededRunId: string | null = null;
      let preparedSupersededMessageIds: string[] = [];
      let pendingReplay: PendingPreparedReplayMask | null = null;
      // Set once `thread.submit` returns; a throw before that is a
      // pre-handoff failure, while a returned submit settles via callbacks.
      let handedOff = false;
      let token: number | undefined;

      try {
        const prepared = await prepare();
        preparedSupersededRunId = prepared.target_run_id;
        preparedSupersededMessageIds = getSupersededMessageIds(prepared);
        prevHumanMsgCountRef.current = countHumanMessagesExcludingSuperseded(
          persistedMessages,
          preparedSupersededMessageIds,
        );
        const replacementHumanMessageId =
          "replacement_human_message_id" in prepared &&
          typeof prepared.replacement_human_message_id === "string"
            ? prepared.replacement_human_message_id
            : undefined;
        const replayAnchor = localTurnAnchorRef.current;
        if (replayAnchor?.threadId === threadId && replacementHumanMessageId) {
          // The edit replay reuses the server-prepared replacement identity;
          // supersede semantics stay with the prepare response.
          localTurnAnchorRef.current = {
            ...replayAnchor,
            humanIdentity: `message:${replacementHumanMessageId}`,
          };
        }
        pendingReplay = {
          kind: replacementHumanMessageId ? "edit" : "regenerate",
          targetRunId: prepared.target_run_id,
          supersededMessageIds: preparedSupersededMessageIds,
          replacementHumanMessageId,
        };
        pendingPreparedReplayRef.current = pendingReplay;
        setPendingSupersededRunIds((current) => {
          const next = new Set(current);
          next.add(prepared.target_run_id);
          return next;
        });
        setPendingSupersededMessageIds((current) => {
          const next = new Set(current);
          for (const id of preparedSupersededMessageIds) {
            next.add(id);
          }
          return next;
        });

        const nextOptimisticMessages = getOptimisticMessages?.(prepared) ?? [];
        if (nextOptimisticMessages.length > 0) {
          setOptimisticThreadId(threadId);
          setOptimisticMessages(nextOptimisticMessages);
        }

        // Arm settlement before submitting, like `sendMessage`: the replay
        // reports success only once `onCreated` proves the run exists, and
        // resolves `false` on `onError`/`stopThread`/switch/unmount instead
        // of dropping the fence and losing the editor draft. The
        // `createdRunId` guard keeps a prior run's terminal event from
        // settling this waiter.
        token = ++sendSettlementTokenRef.current;
        pendingSawLoadingRef.current = false;
        let resolveSettlement: (settled: boolean) => void = () => undefined;
        const settlementPromise = new Promise<boolean>((resolve) => {
          resolveSettlement = resolve;
        });
        pendingSendSettlementRef.current = {
          token,
          createdRunId: submittedRunIdRef.current ?? activeRunId ?? null,
          resolve: resolveSettlement,
          onCreated: () => {
            void queryClient.invalidateQueries({
              queryKey: ["thread", threadId],
            });
            void queryClient.invalidateQueries({
              queryKey: threadHistoryQueryKey(threadId),
            });
            void queryClient.invalidateQueries({
              queryKey: threadTokenUsageQueryKey(threadId),
            });
          },
        };
        await thread.submit(prepared.input, {
          threadId,
          checkpoint: prepared.checkpoint,
          metadata: prepared.metadata,
          // No streamSubgraphs — same contract as the main submit path (#4399).
          streamResumable: true,
          config: {
            recursion_limit: 1000,
          },
          // Replaying a turn never carries conversation references: the grant
          // is per send, so a regenerate or edit runs without them unless the
          // user attaches them again.
          context: buildRunContext({ settings: context, threadId, locale }),
        });
        handedOff = true;
        if (!(await settlementPromise)) {
          // `onError` and `stopThread` already cleared the masks; clearing
          // again is idempotent and covers switch/unmount settlements.
          clearPreparedReplayMasks(pendingReplay);
          return false;
        }
        return true;
      } catch (error) {
        if (
          !handedOff &&
          token !== undefined &&
          pendingSendSettlementRef.current?.token === token
        ) {
          pendingSendSettlementRef.current = null;
        }
        setOptimisticMessages([]);
        setOptimisticThreadId(null);
        setLiveMessagesThreadId(null);
        localTurnAnchorRef.current = null;
        if (preparedSupersededRunId) {
          const supersededRunId = preparedSupersededRunId;
          pendingPreparedReplayRef.current = null;
          setPendingSupersededRunIds((current) =>
            removeSetItems(current, [supersededRunId]),
          );
          setPendingSupersededMessageIds((current) =>
            removeSetItems(current, preparedSupersededMessageIds),
          );
        }
        toast.error(getStreamErrorMessage(error));
        return false;
      } finally {
        if (!handedOff) {
          turnSubmit.endSend();
        }
      }
    },
    [
      activeRunId,
      clearPreparedReplayMasks,
      context,
      locale,
      humanMessageCount,
      persistedMessages,
      queryClient,
      thread,
      turnSubmit,
      visibleHistory,
    ],
  );

  const regenerateMessage = useCallback(
    async (
      threadId: string,
      messageId: string,
      supersededMessageIds: string[] = [messageId],
    ) => {
      if (!messageId) {
        return false;
      }
      return submitPreparedReplay({
        threadId,
        prepare: async () => {
          const response = await fetch(
            `${getBackendBaseURL()}/api/threads/${encodeURIComponent(
              threadId,
            )}/runs/regenerate/prepare`,
            {
              method: "POST",
              headers: {
                "Content-Type": "application/json",
              },
              credentials: "include",
              body: JSON.stringify({ message_id: messageId }),
            },
          );
          if (!response.ok) {
            throw new Error(await readResponseErrorMessage(response));
          }
          return (await response.json()) as RegeneratePrepareResponse;
        },
        getSupersededMessageIds: () => supersededMessageIds,
      });
    },
    [submitPreparedReplay],
  );

  const editAndRegenerateMessage = useCallback(
    async (
      threadId: string,
      humanMessageId: string,
      replacementText: string,
      additionalKwargs?: Record<string, unknown>,
    ) => {
      if (!humanMessageId) {
        return false;
      }
      return submitPreparedReplay<EditRegeneratePrepareResponse>({
        threadId,
        prepare: async () => {
          const response = await fetch(
            `${getBackendBaseURL()}/api/threads/${encodeURIComponent(
              threadId,
            )}/runs/edit-regenerate/prepare`,
            {
              method: "POST",
              headers: {
                "Content-Type": "application/json",
              },
              credentials: "include",
              body: JSON.stringify({
                human_message_id: humanMessageId,
                replacement_text: replacementText,
              }),
            },
          );
          if (!response.ok) {
            throw new Error(await readResponseErrorMessage(response));
          }
          const prepared =
            (await response.json()) as EditRegeneratePrepareResponse;
          if (!additionalKwargs || !Array.isArray(prepared.input.messages)) {
            return prepared;
          }
          const messages = [...prepared.input.messages];
          for (let index = messages.length - 1; index >= 0; index -= 1) {
            const message = messages[index];
            if (message?.type !== "human") continue;
            messages[index] = {
              ...message,
              additional_kwargs: {
                ...message.additional_kwargs,
                ...additionalKwargs,
              },
            };
            break;
          }
          return { ...prepared, input: { ...prepared.input, messages } };
        },
        getSupersededMessageIds: (prepared) => prepared.source_message_ids,
        getOptimisticMessages: (prepared) => prepared.input.messages ?? [],
      });
    },
    [submitPreparedReplay],
  );

  // Cache the latest thread messages in a ref to compare against incoming history messages for deduplication,
  // and to allow access to the full message list in onUpdateEvent without causing re-renders.
  if (persistedMessages.length >= messagesRef.current.length) {
    messagesRef.current = persistedMessages;
  }

  const rawVisibleOptimisticMessages = getVisibleOptimisticMessages(
    optimisticThreadId === currentViewThreadId ? optimisticMessages : [],
    prevHumanMsgCountRef.current,
    humanMessageCount,
  );
  const visibleOptimisticMessages =
    rawVisibleOptimisticMessages.length === 0
      ? EMPTY_MESSAGES
      : rawVisibleOptimisticMessages;

  const transientHistoryOrder =
    transientHistoryBridgeRef.current.length > 0 &&
    transientHistoryThreadIdRef.current === threadId
      ? mergeTransientHistoryBridgeOrder(
          transientHistoryOrderRef.current,
          persistedMessages,
        )
      : transientHistoryOrderRef.current;
  const previouslyRenderedOrder =
    transientHistoryBridgeRef.current.length > 0 &&
    renderedMessageSnapshotRef.current.threadId === threadId
      ? renderedMessageSnapshotRef.current.order
      : EMPTY_MESSAGE_IDENTITIES;

  // Commit the extended non-rendering order skeleton after React commits this
  // render. The local value above keeps this render correctly anchored without
  // mutating a ref during render.
  useEffect(() => {
    if (
      transientHistoryBridgeRef.current.length > 0 &&
      transientHistoryThreadIdRef.current === threadId
    ) {
      transientHistoryOrderRef.current = capTransientHistoryOrder(
        mergeTransientHistoryBridgeOrder(
          transientHistoryOrderRef.current,
          persistedMessages,
        ),
        transientHistoryBridgeRef.current,
      );
    }
  }, [persistedMessages, threadId]);

  // The transient-bridge refs mutate in lockstep with stream/history updates
  // already captured by these deps, and resolveTransientHistoryBridge is
  // idempotent for entries canonical history has absorbed, so memoizing on the
  // coalesced snapshot cannot pin a stale bridge.
  const mergedMessages = useMemo(() => {
    const safeVisibleHistory = sanitizeMessages(visibleHistory);
    const safeRenderMessages = sanitizeMessages(renderMessages);
    const safeOptimisticMessages = sanitizeMessages(visibleOptimisticMessages);
    const effectiveHistory = resolveThreadTransientHistoryBridge(
      safeVisibleHistory,
      sanitizeMessages(transientHistoryBridgeRef.current),
      transientHistoryThreadIdRef.current,
      threadId,
      transientHistoryOrder,
      previouslyRenderedOrder,
    );
    const merged = mergeMessages(
      effectiveHistory,
      safeRenderMessages,
      safeOptimisticMessages,
    );
    const localTurnAnchor =
      localTurnAnchorRef.current?.threadId === currentViewThreadId
        ? localTurnAnchorRef.current
        : null;
    const canonicalHistoryIdentities = new Set(
      safeVisibleHistory.map(messageIdentity).filter(isNonEmptyString),
    );
    // Only established history known to predate this local submit may be moved
    // across its human anchor. The fixed identity snapshots cover messages
    // already loaded from REST and pre-existing transient-bridge rescue; the
    // authoritative seq boundary also admits older pages that finish loading
    // after submit. Post-submit rescue and later external turns stay outside.
    const confirmedHistoryIdentities = getConfirmedPreSubmitHistoryIdentities(
      safeVisibleHistory,
      localTurnAnchor,
    );
    // The current turn's run(s): visible ai/tool steps that appear in the live
    // checkpoint but are neither part of the pre-submit baseline nor already
    // canonical REST history. These are output from the in-flight submit and
    // must never be moved before their human.
    const currentTurnRunIds = getCurrentTurnRunIds(
      safeRenderMessages,
      localTurnAnchor ? localTurnAnchor.baselineIdentities : null,
      canonicalHistoryIdentities,
    );
    if (localTurnAnchor?.humanIdentity) {
      // The surviving merged copy of the submitted human can be the run_id-less
      // optimistic one; recover the run from any rendered or canonical copy so
      // an interrupt-flushed current-run step is still recognised as ours.
      const anchorRunId =
        findMessageRunIdByIdentity(
          safeRenderMessages,
          localTurnAnchor.humanIdentity,
        ) ??
        findMessageRunIdByIdentity(
          effectiveHistory,
          localTurnAnchor.humanIdentity,
        );
      if (anchorRunId) {
        currentTurnRunIds.add(anchorRunId);
      }
    }
    return localTurnAnchor === null
      ? restoreReconnectedTurnMessageOrder(merged)
      : restoreLocalTurnMessageOrder(
          merged,
          localTurnAnchor.baselineIdentities,
          confirmedHistoryIdentities,
          currentTurnRunIds,
          localTurnAnchor.humanIdentity,
          canonicalHistoryIdentities,
        );
  }, [
    currentViewThreadId,
    previouslyRenderedOrder,
    renderMessages,
    threadId,
    transientHistoryOrder,
    visibleHistory,
    visibleOptimisticMessages,
  ]);
  useEffect(() => {
    // The committed render ledger excludes hidden control copies and the
    // still-unconfirmed optimistic ones (keyed by identity, since the local
    // input now shares its id with the submit instead of an `opt-` prefix):
    // a failed send must never pin a message the server never saw.
    const pendingOptimisticIdentities = new Set(
      (optimisticThreadId === currentViewThreadId
        ? optimisticMessages
        : EMPTY_MESSAGES
      )
        .map(messageIdentity)
        .filter(isNonEmptyString),
    );
    const visibleMergedMessages = mergedMessages.filter((message) => {
      if (isHiddenFromUIMessage(message)) {
        return false;
      }
      const identity = messageIdentity(message);
      return (
        identity === undefined || !pendingOptimisticIdentities.has(identity)
      );
    });
    const previousLedger =
      thread.isLoading &&
      renderedMessageSnapshotRef.current.threadId === threadId
        ? renderedMessageSnapshotRef.current.messages
        : EMPTY_MESSAGES;
    const renderedMessageLedger = mergeRenderedMessageLedger(
      previousLedger,
      visibleMergedMessages,
      pendingSupersededMessageIds,
    );
    const nextOrder = renderedMessageLedger
      .map(messageIdentity)
      .filter(isNonEmptyString);
    const previousOrder = renderedMessageSnapshotRef.current.order;
    const stableOrder =
      nextOrder.length === previousOrder.length &&
      nextOrder.every((id, index) => id === previousOrder[index])
        ? previousOrder
        : nextOrder;
    renderedMessageSnapshotRef.current = {
      threadId: threadId ?? null,
      messages: renderedMessageLedger,
      order: stableOrder,
    };

    // This effect runs after React commits the merged list. Mark the first
    // newly displayed assistant content for browser click-to-display timing
    // (local TTFT instrumentation, P026).
    const traceId = activeTraceIdRef.current;
    if (traceId && firstDisplayedTraceIdRef.current !== traceId) {
      const baseline = pendingUsageBaselineMessageIdsRef.current;
      const hasNewAssistantText = visibleMergedMessages.some(
        (message) =>
          message.type === "ai" &&
          hasContent(message) &&
          !baseline.has(messageIdentity(message) ?? ""),
      );
      if (hasNewAssistantText && typeof performance !== "undefined") {
        performance.mark(`deerflow:display:${traceId}`);
        try {
          performance.measure(
            `deerflow:e2e-ttft:${traceId}`,
            `deerflow:send:${traceId}`,
            `deerflow:display:${traceId}`,
          );
        } catch {
          // The send mark may be unavailable after a page lifecycle reset.
        }
        firstDisplayedTraceIdRef.current = traceId;
      }
    }
  }, [
    mergedMessages,
    optimisticMessages,
    optimisticThreadId,
    currentViewThreadId,
    pendingSupersededMessageIds,
    thread.isLoading,
    threadId,
  ]);
  const pendingUsageMessages = thread.isLoading
    ? getMessagesAfterBaseline(
        persistedMessages,
        pendingUsageBaselineMessageIdsRef.current,
      )
    : [];

  // Merge history, live stream, and optimistic messages for display
  // History messages may overlap with thread.messages; thread.messages take precedence
  const threadValues = hasVisibleStreamState
    ? thread.values
    : EMPTY_THREAD_VALUES;
  const threadError = thread.error;
  const threadIsThreadLoading = thread.isThreadLoading;
  const threadBranch = thread.branch;
  const threadInterrupt = thread.interrupt;
  const threadAssistantId = thread.assistantId;
  const threadClient = thread.client;
  const threadSetBranch = thread.setBranch;
  const hasGetMessagesMetadata =
    typeof thread.getMessagesMetadata === "function";

  const mergedThread = useMemo(
    () =>
      ({
        ...threadRef.current,
        assistantId: threadAssistantId,
        branch: threadBranch,
        client: threadClient,
        error: threadError,
        interrupt: threadInterrupt,
        isLoading: isThreadLoading,
        isThreadLoading: threadIsThreadLoading,
        setBranch: threadSetBranch,
        stop: stopThread,
        submit: submitThread,
        ...(hasGetMessagesMetadata
          ? { getMessagesMetadata: getThreadMessagesMetadata }
          : {}),
        values: threadValues,
        messages: mergedMessages,
      }) as typeof thread,
    [
      getThreadMessagesMetadata,
      hasGetMessagesMetadata,
      isThreadLoading,
      mergedMessages,
      stopThread,
      submitThread,
      threadAssistantId,
      threadBranch,
      threadClient,
      threadError,
      threadInterrupt,
      threadIsThreadLoading,
      threadSetBranch,
      threadValues,
    ],
  );

  return {
    thread: mergedThread,
    pendingUsageMessages,
    sendMessage,
    regenerateMessage,
    editAndRegenerateMessage,
    isUploading,
    isHistoryLoading,
    hasMoreHistory,
    loadMoreHistory,
  } as const;
}
