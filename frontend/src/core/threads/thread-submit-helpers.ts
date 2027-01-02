import type { Message } from "@langchain/langgraph-sdk";

import type { Locale } from "../i18n/locale";
import { isErrorToolMessage } from "../messages/tool-error";
import type { FileInMessage } from "../messages/utils";
import type { LocalSettings } from "../settings";
import type { CodeEvidencePackage, UploadedFileInfo } from "../uploads";

import type { TurnSubmitGate } from "./turn-submit";
import type { AgentThreadState, RunMessage } from "./types";

export type ToolEndEvent = {
  name: string;
  data: unknown;
};

export type ThreadStreamOptions = {
  threadId?: string | null | undefined;
  displayThreadId?: string | null | undefined;
  /**
   * Assistant identity sent to the Gateway for run admission and execution.
   * Default-chat and sidecar callers use the lead agent; custom-agent pages
   * pass their stable agent name so server-side capability checks see the same
   * assistant that the runtime loads from the request context.
   */
  assistantId?: string;
  context: LocalSettings["context"];
  isMock?: boolean;
  onSend?: (threadId: string) => void;
  onStart?: (threadId: string, runId: string) => void;
  onFinish?: (state: AgentThreadState) => void;
  onToolEnd?: (event: ToolEndEvent) => void;
  prepareSubmit?: (threadId: string) => Promise<{
    threadId: string;
    context?: Record<string, unknown>;
  }>;
  onThreadCreated?: (threadId: string) => void;
  /**
   * The shared turn-submit fence for this view (core/threads/turn-submit).
   * When provided, the page's TurnSubmitController and this hook share one
   * duplicate-submission fence and one lifecycle owner; without it the hook
   * fences its own sends with a private gate (direct senders such as the
   * sidecar panel).
   */
  turnSubmitGate?: TurnSubmitGate;
};

export type SendMessageOptions = {
  additionalKwargs?: Record<string, unknown>;
  additionalInputMessages?: Message[];
  preuploadedFiles?: ReadonlyMap<File, UploadedFileInfo>;
  preuploadedCodePackages?: ReadonlyMap<File, CodeEvidencePackage>;
  traceId?: string;
  /**
   * Thread IDs of conversations the user attached for this run. They ride in
   * `context.conversation_references`, which the Gateway consumes at admission;
   * the LangGraph SDK drops unknown top-level body fields, so the top-level
   * request field is not reachable from here. Display metadata for the
   * transcript travels separately in `additionalKwargs`.
   */
  conversationReferences?: string[];
  /**
   * Invoked exactly once when the send is genuinely dispatched: after the
   * in-flight guard and after any attachments upload, right before the run is
   * submitted. It never fires for a dropped send or one whose attachments fail
   * to prepare or upload, so callers can safely perform one-time cleanup (e.g.
   * clearing quoted references) without losing state a retry still needs.
   * The guarantee ends at dispatch: a run that fails afterwards does not
   * reject `thread.submit` (the SDK reports it through the stream's
   * `onError`), so the send resolves and the composer is cleared as a whole.
   */
  onSent?: () => void;
  onSendFailed?: () => void;
  onSendCompleted?: () => void;
};

export type RegeneratePrepareResponse = {
  input: Partial<AgentThreadState>;
  checkpoint: {
    checkpoint_ns: string;
    checkpoint_id: string;
    checkpoint_map: Record<string, unknown> | null;
  };
  metadata: Record<string, unknown>;
  target_run_id: string;
};

export type EditRegeneratePrepareResponse = RegeneratePrepareResponse & {
  replacement_human_message_id: string;
  source_message_ids: string[];
};

export type PendingPreparedReplayMask = {
  kind: "regenerate" | "edit";
  targetRunId: string;
  supersededMessageIds: string[];
  replacementHumanMessageId?: string;
};

export type ToolResultStatus = "pending" | "success" | "error";

export function getToolResultStatus(
  messages: Message[],
  toolName: string,
): ToolResultStatus {
  let latestToolCallId: string | undefined;
  for (const message of messages) {
    if (message.type !== "ai") {
      continue;
    }
    for (const toolCall of message.tool_calls ?? []) {
      if (toolCall.name === toolName && toolCall.id) {
        latestToolCallId = toolCall.id;
      }
    }
  }

  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index];
    if (message?.type !== "tool") {
      continue;
    }
    const matches = latestToolCallId
      ? message.tool_call_id === latestToolCallId
      : message.name === toolName;
    if (matches) {
      return isErrorToolMessage(message) ? "error" : "success";
    }
  }

  return "pending";
}

export function hasToolResult(messages: Message[], toolName: string): boolean {
  return getToolResultStatus(messages, toolName) !== "pending";
}

/**
 * `additional_kwargs` of this turn's visible human message. The optimistic
 * display copy (before and after the upload) and the submitted message all
 * build it here, so caller metadata such as quotes and conversation
 * references stays on the bubble through the upload. Files staged out-of-band
 * (e.g. a project document attached to this thread and carried in
 * ``additionalKwargs.files``) ride alongside ``files`` instead of being
 * overwritten by them.
 */
export function buildHumanMessageAdditionalKwargs(
  additionalKwargs: Record<string, unknown> | undefined,
  files: FileInMessage[],
): Record<string, unknown> {
  const stagedFiles = Array.isArray(additionalKwargs?.files)
    ? (additionalKwargs.files as FileInMessage[])
    : [];
  const allFiles = [...stagedFiles, ...files];
  return {
    ...additionalKwargs,
    ...(allFiles.length > 0 ? { files: allFiles } : {}),
  };
}

export function buildThreadSubmitMessages({
  text,
  additionalKwargs,
  additionalInputMessages = [],
  filesForSubmit = [],
  humanMessageId,
}: {
  text: string;
  additionalKwargs?: Record<string, unknown>;
  additionalInputMessages?: Message[];
  filesForSubmit?: FileInMessage[];
  /**
   * Client-generated id for the visible human message. The optimistic display
   * copy and the actual submit share it, so the server echo (`<id>__user`)
   * confirms the exact message the user already sees.
   */
  humanMessageId?: string;
}): Message[] {
  return [
    ...additionalInputMessages,
    {
      type: "human",
      ...(humanMessageId ? { id: humanMessageId } : {}),
      content: [
        {
          type: "text",
          text,
        },
      ],
      additional_kwargs: buildHumanMessageAdditionalKwargs(
        additionalKwargs,
        filesForSubmit,
      ),
    } as Message,
  ];
}

/**
 * Run context sent with `thread.submit`. Both submit paths (send, and the
 * regenerate/edit replay) build it here so the client half of the Gateway
 * contract stays in one place: conversation references travel only as a plain
 * `string[]` under `context.conversation_references`, only when the caller
 * attached them, and never from local settings. A stray key in settings is
 * dropped rather than forwarded, so a stale value can never grant access.
 * `client_timezone` carries the browser's zone (scheduled-task default only).
 * `locale` carries the live UI language and overrides any saved value.
 */
export function buildRunContext({
  settings,
  threadId,
  locale,
  extraContext,
  conversationReferences,
}: {
  settings: LocalSettings["context"];
  threadId: string;
  locale?: Locale;
  extraContext?: Record<string, unknown>;
  conversationReferences?: string[];
}): Record<string, unknown> {
  const ownedSettings = Object.fromEntries(
    Object.entries(settings).filter(
      ([key]) => key !== "conversation_references",
    ),
  );
  return {
    ...extraContext,
    ...ownedSettings,
    ...(typeof extraContext?.model_name === "string"
      ? { model_name: extraContext.model_name }
      : {}),
    ...(conversationReferences?.length
      ? { conversation_references: [...conversationReferences] }
      : {}),
    thinking_enabled: settings.mode !== "flash",
    is_plan_mode: settings.mode === "pro" || settings.mode === "ultra",
    subagent_enabled: settings.mode === "ultra",
    reasoning_effort:
      settings.reasoning_effort ??
      (settings.mode === "ultra"
        ? "high"
        : settings.mode === "pro"
          ? "medium"
          : settings.mode === "thinking"
            ? "low"
            : undefined),
    thread_id: threadId,
    ...(locale ? { locale } : {}),
    ...clientTimezoneContext(),
  };
}

/**
 * The browser's IANA zone as `context.client_timezone`. The Gateway reads it
 * only to offer a default zone when a chat creates a scheduled task; it never
 * reaches the model's context. Omitted when the browser cannot tell.
 */
function clientTimezoneContext(): { client_timezone?: string } {
  try {
    const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return typeof timeZone === "string" && timeZone.length > 0
      ? { client_timezone: timeZone }
      : {};
  } catch {
    return {};
  }
}

// Stable identity for "no optimistic messages" so the merged-messages memo
// is not invalidated by a fresh empty array on every render.
export const EMPTY_MESSAGES: Message[] = [];
export const EMPTY_RUN_MESSAGES: RunMessage[] = [];
export const EMPTY_MESSAGE_IDENTITIES: readonly string[] = [];
export const EMPTY_MESSAGE_IDENTITIES_SET: ReadonlySet<string> =
  new Set<string>();
export const EMPTY_THREAD_VALUES: AgentThreadState = {
  title: "",
  messages: [],
  artifacts: [],
  todos: [],
};
export const ACTIVE_RUN_STATUSES = new Set(["pending", "running"]);
export const ACTIVE_RUN_REJOIN_RETRY_DELAYS_MS = [1_000, 2_000] as const;
export const MAX_ACTIVE_RUN_REJOIN_ATTEMPTS =
  ACTIVE_RUN_REJOIN_RETRY_DELAYS_MS.length + 1;

export type ActiveRunRejoinState = {
  attempts: number;
  inFlight: boolean;
  retryTimer: ReturnType<typeof setTimeout> | null;
  runId: string | null;
  settled: boolean;
  threadId: string | null;
};

export function createActiveRunRejoinState(
  threadId: string | null = null,
  runId: string | null = null,
): ActiveRunRejoinState {
  return {
    attempts: 0,
    inFlight: false,
    retryTimer: null,
    runId,
    settled: false,
    threadId,
  };
}

export function readReconnectRun(threadId: string): string | null {
  try {
    return window.sessionStorage.getItem(`lg:stream:${threadId}`);
  } catch {
    return null;
  }
}

export function rememberReconnectRun(threadId: string, runId: string): void {
  try {
    window.sessionStorage.setItem(`lg:stream:${threadId}`, runId);
  } catch {
    // The stream can still be joined, but SDK stop cannot cancel it without
    // the tab-local run pointer.
  }
}

export function clearReconnectRun(threadId: string, runId: string): void {
  try {
    const key = `lg:stream:${threadId}`;
    if (window.sessionStorage.getItem(key) === runId) {
      window.sessionStorage.removeItem(key);
    }
  } catch {
    // Storage access is best-effort and must never block stream cleanup.
  }
}

export function isNonEmptyString(value: string | undefined): value is string {
  return typeof value === "string" && value.length > 0;
}
