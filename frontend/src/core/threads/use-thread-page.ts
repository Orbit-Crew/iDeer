/**
 * Thread page — the shared wiring of the three chat routes (spec: 2026-10-03
 * architecture deepening, candidate 4).
 *
 * One hook owns what the showcase chat, the workspace chat, and the agent
 * chat routes each assembled: the stream wiring (identity gating, thread
 * adoption, finish notifications), the welcome-mode state, the empty-thread
 * redirect, and the stop/branch/regenerate handlers, plus the view's
 * turn-submit controller on the shared fence. The routes keep their own JSX
 * and hero differences and consume this hook as their single page seam;
 * the upstream route files see only call-site replacement.
 */

import type { Message } from "@langchain/langgraph-sdk";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import type { PromptInputMessage } from "@/components/ai-elements/prompt-input";
import { useMarkOpenThreadRead } from "@/components/workspace/chats/use-mark-open-thread-read";
import { useI18n } from "@/core/i18n/hooks";
import { KNOWLEDGE_SCOPE_KEY } from "@/core/knowledge";
import { modelTaskInput } from "@/core/models/control";
import { useModelControl } from "@/core/models/use-model-control";
import { notificationBody } from "@/core/notification/body";
import { useNotification } from "@/core/notification/hooks";
import { useThreadScheduledTaskEvents } from "@/core/scheduled-tasks/events";
import { useScheduleToolResultRefresh } from "@/core/scheduled-tasks/hooks";
import { selectThreadModel } from "@/core/settings/store";
import { env } from "@/env";

import { createThread } from "./api";
import { useBranchThread, useThreadMetadata, useThreadStream } from "./hooks";
import {
  createTurnSubmitGate,
  useViewTurnSubmit,
  type TurnDispatchOptions,
} from "./turn-submit";
import { textOfMessage } from "./utils";

/** Options the composer hands its page-level submit handler. */
export type ChatSubmitOptions = {
  additionalKwargs?: Record<string, unknown>;
  additionalInputMessages?: Message[];
  conversationReferences?: string[];
  onSent?: () => void;
};

/** The page-incremental inputs a chat route contributes to the shared wiring. */
export type UseThreadPageArgs = {
  /** Thread identity from the route's chat-mode hook. */
  threadId: string;
  isNewThread: boolean;
  isMock: boolean;
  setThreadId: (threadId: string) => void;
  setIsNewThread: (isNewThread: boolean) => void;
  /** Run context for the stream (settings or the page's selection binding). */
  context: Parameters<typeof useThreadStream>[0]["context"];
  /**
   * Route path for a thread id — the one URL policy this page uses for
   * thread adoption (`history.replaceState`), the empty-thread redirect,
   * and branch navigation.
   */
  threadPath: (threadId: string) => string;
  /** Lazy-thread pre-create on the stream module (workbench/agent routes). */
  prepareSubmit?: Parameters<typeof useThreadStream>[0]["prepareSubmit"];
  /** Turn-submit port: pre-dispatch preparation (project thread pre-create). */
  prepare?: () => Promise<void>;
  /** Turn-submit port: page admission guard (false drops the send). */
  admit?: () => boolean;
  /** Turn-submit port: run-request context (selection/agent binding). */
  extraContext?: () => Record<string, unknown> | undefined;
  /**
   * Extra invalidation scope for the submission fence cleanup (e.g. the
   * new-chat project param, which can change without a thread-id change).
   */
  scopeKey?: string | null;
  /** Authenticated user id (model-control state is owner-scoped). */
  userId?: string | null;
  /** Optional scope segment (agent name) in the model-control owner key. */
  modelControlScope?: string;
};

export function useThreadPage({
  threadId,
  isNewThread,
  isMock,
  setThreadId,
  setIsNewThread,
  context,
  threadPath,
  prepareSubmit,
  prepare,
  admit,
  extraContext,
  scopeKey,
  userId,
  modelControlScope,
}: UseThreadPageArgs) {
  const router = useRouter();
  const { locale, t } = useI18n();
  const { showNotification } = useNotification();

  // `isNewThread` tracks whether the backend has the thread yet — gates the
  // SDK's history fetch (see issue #2746).  `isWelcomeMode` is the visual
  // welcome layout (centered input, hero, quick actions); we flip it to false
  // the moment the user submits so the UI animates immediately, even though
  // `isNewThread` stays true until the backend actually creates the thread.
  const [isWelcomeMode, setIsWelcomeMode] = useState(isNewThread);
  // Keep the welcome layout in sync when navigating between threads (sidebar
  // clicks, "new chat" button).  Submitting flips the layout via the stream's
  // onSend below — `isNewThread` stays true until onStart, so this effect is
  // harmless during the submit transition.
  useEffect(() => {
    setIsWelcomeMode(isNewThread);
  }, [isNewThread]);

  // The shared turn-submit fence of this view: opened by the controller
  // below (composer submit chain) and joined by useThreadStream's send
  // paths, so duplicate submissions are fenced in exactly one place.
  const turnSubmitGate = useMemo(() => createTurnSubmitGate(), []);

  // The canonical-title metadata query; keeping it on in mock mode is what
  // lets a rename reach the header (the mock implements the single-thread
  // GET and the rename's updateState write-back).
  const threadMetadata = useThreadMetadata(threadId, {
    enabled: !isNewThread,
    isMock,
  });

  // A saved thread that exists on the server is being read while open:
  // clears its unread dot (sidebar and chats list) on every device.
  const markThreadRead = useMarkOpenThreadRead(threadId, {
    enabled: !isNewThread && !isMock && threadMetadata.data != null,
  });
  // Lifecycle lines of schedules created in this chat ("Paused by agent",
  // "Finished"); they stay after the task is deleted.
  const scheduledTaskEvents = useThreadScheduledTaskEvents(threadId, {
    isNewThread,
    enabled: !isMock,
  });

  const stream = useThreadStream({
    threadId: isNewThread ? undefined : threadId,
    // Keep the client-visible thread id flowing into the stream hooks so
    // optimistic messages and live-message attribution stay attached to the
    // view while `threadId` itself is gated on backend thread creation.
    displayThreadId: threadId,
    context,
    isMock,
    turnSubmitGate,
    prepareSubmit,
    onThreadCreated: (createdThreadId) => {
      setThreadId(createdThreadId);
      setIsNewThread(false);
      history.replaceState(null, "", threadPath(createdThreadId));
    },
    // onSend only animates the UI; do NOT flip `isNewThread` here — the
    // LangGraph SDK eagerly fetches /history the moment it receives a
    // thread id and assumes the thread exists on the backend (issue #2746).
    onSend: () => {
      setIsWelcomeMode(false);
    },
    onStart: (createdThreadId) => {
      setThreadId(createdThreadId);
      setIsNewThread(false);
      // ! Important: Never use next.js router for navigation in this case,
      // otherwise it will cause the thread to re-mount and lose all states.
      // Use native history API instead.
      history.replaceState(null, "", threadPath(createdThreadId));
    },
    onFinish: (state) => {
      // A run in this thread ended (a send, or a joined scheduled run) while
      // it is open: it has been read.
      markThreadRead();
      if (document.hidden || !document.hasFocus()) {
        const lastMessage = state.messages.at(-1);
        showNotification(state.title, {
          body: notificationBody(
            lastMessage ? textOfMessage(lastMessage) : null,
          ),
        });
      }
    },
  });

  // A schedule_task result refreshes the header button and cards at once.
  useScheduleToolResultRefresh(
    isMock ? null : threadId,
    stream.thread.messages,
  );

  // A bookmarked/expired thread id has no metadata; fall back to a fresh
  // chat instead of an eternal empty transcript.
  const hasThreadMessages = stream.thread.messages.length > 0;
  useEffect(() => {
    if (
      !isNewThread &&
      !isMock &&
      threadMetadata.data == null &&
      !threadMetadata.isLoading &&
      !threadMetadata.isFetching &&
      !stream.isHistoryLoading &&
      !stream.hasMoreHistory &&
      !hasThreadMessages
    ) {
      router.replace(threadPath("new"));
    }
  }, [
    hasThreadMessages,
    isNewThread,
    isMock,
    router,
    stream.hasMoreHistory,
    stream.isHistoryLoading,
    threadMetadata.data,
    threadMetadata.isFetching,
    threadMetadata.isLoading,
    threadPath,
  ]);

  // Turn-submit controller: owns the message submit chain (duplicate fence,
  // draft policy, attachment pre-uploads, lifecycle) on top of the stream
  // module's send; the page contributes its admission/prepare/context ports.
  const turnSubmit = useViewTurnSubmit({
    gate: turnSubmitGate,
    sendMessage: stream.sendMessage,
    prepare,
    admit,
    extraContext,
  });

  // The cleanup runs when the conversation switches on a persisted route
  // (sidebar navigation keeps the page mounted), when the view's scope
  // changes, or on unmount: a navigation during the pre-dispatch await must
  // not let the stale continuation start a run for the abandoned
  // conversation.
  useEffect(() => {
    return () => {
      turnSubmit.invalidate();
    };
  }, [turnSubmit, threadId, scopeKey]);

  const handleStop = useCallback(async () => {
    await stream.thread.stop();
  }, [stream.thread]);

  const handleRegenerate = useCallback(
    (messageId: string, supersededMessageIds: string[]) =>
      stream.regenerateMessage(threadId, messageId, supersededMessageIds),
    [stream, threadId],
  );

  const handleEditAndRegenerate = useCallback(
    (
      messageId: string,
      replacementText: string,
      additionalKwargs?: Record<string, unknown>,
    ) =>
      stream.editAndRegenerateMessage(
        threadId,
        messageId,
        replacementText,
        additionalKwargs,
      ),
    [stream, threadId],
  );

  // Model controls (slash-less "use model X" command in the composer): the
  // model-control card and the per-scope selection it resolves on submit.
  const modelControl = useModelControl(
    `${userId ?? "anonymous"}${modelControlScope ? `:${modelControlScope}` : ""}:${threadId}`,
    locale,
  );
  const [modelChoiceSummary, setModelChoiceSummary] = useState("");
  useEffect(() => {
    setModelChoiceSummary("");
  }, [threadId, userId]);

  /**
   * Resolve model-control intent for one composer submission and fold the
   * knowledge-scope snapshot into its options. Returns null when the
   * submission only set the conversation default model (no run started).
   */
  const prepareModelSubmission = useCallback(
    async (
      message: PromptInputMessage,
      options?: ChatSubmitOptions,
      {
        knowledgeScopeSnapshot,
        extraContext: extra,
      }: {
        knowledgeScopeSnapshot?: Record<string, unknown> | null;
        extraContext?: Record<string, unknown>;
      } = {},
    ): Promise<{
      message: PromptInputMessage;
      options?: TurnDispatchOptions & { onSent?: () => void };
      extraContext?: Record<string, unknown>;
    } | null> => {
      const generation = turnSubmitGate.generation();
      const zh = locale.startsWith("zh");
      setModelChoiceSummary("");
      const choice = await modelControl.prepare(message.text);
      if (turnSubmitGate.generation() !== generation)
        throw new Error("thread-submission-stale");
      const modelInput = modelTaskInput(message.text, choice);
      const runContext: Record<string, unknown> = {
        ...(extraContext?.() ?? {}),
        ...(extra ?? {}),
      };
      if (choice?.model_name) {
        if (choice.scope === "task") {
          if (context.mode !== "ultra") {
            toast.error(
              zh
                ? "当前未启用子任务，请先启用 Ultra 模式。"
                : "Subtasks are disabled. Enable Ultra mode first.",
            );
            throw new Error("subtasks-disabled");
          }
          runContext.subagent_model_name = choice.model_name;
        } else {
          runContext.model_name = choice.model_name;
          runContext.model_selection_requested = choice.model_name;
        }
      }
      if (
        choice?.scope === "conversation" &&
        !modelInput.text &&
        message.files.length === 0 &&
        isNewThread
      ) {
        if (prepare) await prepare();
        await createThread(threadId);
        if (turnSubmitGate.generation() !== generation)
          throw new Error("thread-submission-stale");
      }
      if (choice?.model_name) {
        if (choice.scope === "conversation") {
          try {
            selectThreadModel(threadId, choice.model_name);
          } catch (error) {
            toast.error(
              zh
                ? "无法在浏览器保存本对话的默认模型，请检查存储权限。"
                : "Unable to save this conversation's default model. Check browser storage permissions.",
            );
            throw error;
          }
        }
        const label =
          choice.candidates.find((item) => item.name === choice.model_name)
            ?.label ?? choice.model_name;
        const scopeLabel = zh
          ? ({
              task: "本次子任务",
              turn: "仅本次主任务",
              conversation: "本对话默认模型",
            } as const)
          : ({
              task: "This subtask",
              turn: "This turn only",
              conversation: "Conversation default",
            } as const);
        setModelChoiceSummary(`${scopeLabel[choice.scope!]} · ${label}`);
      } else setModelChoiceSummary("");
      const scopedOptions = knowledgeScopeSnapshot
        ? {
            ...options,
            additionalKwargs: {
              ...options?.additionalKwargs,
              [KNOWLEDGE_SCOPE_KEY]: knowledgeScopeSnapshot,
            },
          }
        : options;
      const { onSent, ...dispatchOptions } = scopedOptions ?? {};
      if (
        choice?.scope === "turn" &&
        !modelInput.text &&
        message.files.length === 0
      ) {
        toast.info(
          zh
            ? "请补充这次需要处理的任务。"
            : "Please include the task to run with this model.",
        );
        throw new Error("model-task-missing");
      }
      if (
        choice?.scope === "conversation" &&
        !modelInput.text &&
        message.files.length === 0
      ) {
        if (isNewThread) {
          history.replaceState(null, "", threadPath(threadId));
          setThreadId(threadId);
          setIsNewThread(false);
        }
        onSent?.();
        toast.success(
          zh ? "已设置本对话的默认模型。" : "Conversation default model saved.",
        );
        return null;
      }
      const executionOptions = {
        ...dispatchOptions,
        additionalKwargs: {
          ...dispatchOptions.additionalKwargs,
          ...modelInput.additionalKwargs,
        },
      };
      return {
        message: { ...message, text: modelInput.text },
        options: { ...executionOptions, onSent },
        extraContext: runContext,
      };
    },
    [
      context.mode,
      extraContext,
      isNewThread,
      locale,
      modelControl,
      prepare,
      setThreadId,
      setIsNewThread,
      threadId,
      threadPath,
      turnSubmitGate,
    ],
  );

  const branchThread = useBranchThread();
  const handleBranchTurn = useCallback(
    async (messageId: string, messageIds: string[]) => {
      if (
        isNewThread ||
        isMock ||
        env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true"
      ) {
        return;
      }

      try {
        const response = await branchThread.mutateAsync({
          threadId,
          messageId,
          messageIds,
        });
        toast.success(t.conversation.branchCreated);
        router.push(threadPath(response.thread_id));
      } catch (error) {
        toast.error(
          error instanceof Error ? error.message : t.conversation.branchFailed,
        );
      }
    },
    [branchThread, isMock, isNewThread, router, t, threadId, threadPath],
  );

  return {
    ...stream,
    isWelcomeMode,
    threadMetadata,
    markThreadRead,
    scheduledTaskEvents,
    modelControl,
    modelChoiceSummary,
    setModelChoiceSummary,
    prepareModelSubmission,
    /** Branch mutation in flight (message-list edit/branch gating). */
    branchPending: branchThread.isPending,
    turnSubmitGate,
    turnSubmit,
    handleStop,
    handleRegenerate,
    handleEditAndRegenerate,
    handleBranchTurn,
  };
}

export type ThreadPage = ReturnType<typeof useThreadPage>;
