import type { Message } from "@langchain/langgraph-sdk";

import { fetch } from "../api/fetcher";
import { getBackendBaseURL } from "../config";
import { getMessageRunId } from "../messages/run-duration";
import {
  extractContentFromMessage,
  hasToolCalls,
  isHiddenFromUIMessage,
} from "../messages/utils";

import {
  dedupeMessagesByIdentity,
  insertByTrustedSeq,
  isValidMessageSeq,
  MESSAGE_SEQ_KEY,
  mergeMessages,
  messageIdentity,
  trustedMessageSeq,
} from "./message-order";
import {
  EMPTY_MESSAGE_IDENTITIES,
  EMPTY_MESSAGE_IDENTITIES_SET,
  EMPTY_MESSAGES,
  isNonEmptyString,
} from "./thread-submit-helpers";
import type { RunMessage } from "./types";

/**
 * The turn this client submitted, recorded at dispatch time. The visible human
 * input gets one client-generated identity shared by the optimistic display
 * copy and the submitted message, so the turn anchor is a *known* identity
 * instead of a guess derived from the pre-submit baseline. `humanIdentity` is
 * the normalized identity (`message:<id>`) of that human, or null when the
 * turn has no visible human (hidden human-input reply, regenerate replay) —
 * such turns must never borrow an older visible human as their anchor.
 */
export type LocalTurnAnchor = {
  threadId: string;
  humanIdentity: string | null;
  baselineIdentities: ReadonlySet<string>;
  /** Canonical REST-history identities already loaded when this turn began. */
  preSubmitHistoryIdentities: ReadonlySet<string>;
  /** Transient-bridge identities already established before this turn began. */
  preSubmitBridgeIdentities: ReadonlySet<string>;
  /**
   * Highest authoritative feed position known before submit. Older pages that
   * arrive later may still be confirmed as pre-submit history through this
   * boundary; messages from later external turns may not.
   */
  preSubmitMaxSeq?: number;
};

const SUMMARIZATION_MIDDLEWARE_UPDATE_KEYS = new Set([
  "SummarizationMiddleware.before_model",
  "DeerFlowSummarizationMiddleware.before_model",
]);

export function maxMessageSeq(messages: Message[]): number | undefined {
  let maxSeq: number | undefined;
  for (const message of messages) {
    const seq = trustedMessageSeq(message);
    if (seq !== undefined && (maxSeq === undefined || seq > maxSeq)) {
      maxSeq = seq;
    }
  }
  return maxSeq;
}

export function getConfirmedPreSubmitHistoryIdentities(
  visibleHistory: Message[],
  localTurnAnchor: LocalTurnAnchor | null,
): Set<string> {
  if (localTurnAnchor === null) {
    return new Set();
  }
  const confirmed = new Set([
    ...localTurnAnchor.preSubmitHistoryIdentities,
    ...localTurnAnchor.preSubmitBridgeIdentities,
  ]);
  const maxSeq = localTurnAnchor.preSubmitMaxSeq;
  if (maxSeq === undefined) {
    return confirmed;
  }
  for (const message of visibleHistory) {
    const identity = messageIdentity(message);
    const seq = trustedMessageSeq(message);
    if (identity !== undefined && seq !== undefined && seq <= maxSeq) {
      confirmed.add(identity);
    }
  }
  return confirmed;
}

export function findMessageRunIdByIdentity(
  messages: Message[],
  identity: string,
): string | undefined {
  for (const message of messages) {
    if (messageIdentity(message) !== identity) {
      continue;
    }
    const runId = getMessageRunId(message);
    if (runId) {
      return runId;
    }
  }
  return undefined;
}

function dedupeRunMessagesByIdentity(messages: RunMessage[]): RunMessage[] {
  const lastIndexByIdentity = new Map<string, number>();
  messages.forEach((message, index) => {
    const identity = messageIdentity(message.content);
    if (identity) {
      lastIndexByIdentity.set(`${message.run_id}:${identity}`, index);
    }
  });

  return messages.filter((message, index) => {
    const identity = messageIdentity(message.content);
    if (!identity) {
      return true;
    }
    return lastIndexByIdentity.get(`${message.run_id}:${identity}`) === index;
  });
}

export function removeSetItems<T>(
  values: ReadonlySet<T>,
  itemsToRemove: Iterable<T>,
) {
  const next = new Set(values);
  for (const item of itemsToRemove) {
    next.delete(item);
  }
  return next;
}

export function buildVisibleHistoryMessages(
  messageRows: RunMessage[],
  supersededRunIds: ReadonlySet<string>,
) {
  const visibleRows = messageRows.filter(
    (message) => !supersededRunIds.has(message.run_id),
  );
  // Content and position converge separately for a repeated identity: the
  // newest visible row supplies the content, but the position stays the
  // earliest trusted feed row — mirroring the backend `get_message_seqs`
  // earliest-seq-wins rule, so a re-persisted update cannot push the message
  // towards the tail. Hidden control copies never contribute a visible
  // position (they only serve as a fallback when no visible row carries the
  // identity).
  const earliestSeqByIdentity = new Map<string, number>();
  const earliestVisibleSeqByIdentity = new Map<string, number>();
  for (const row of visibleRows) {
    const identity = messageIdentity(row.content);
    if (!identity || !isValidMessageSeq(row.seq)) {
      continue;
    }
    const known = earliestSeqByIdentity.get(identity);
    if (known === undefined || row.seq < known) {
      earliestSeqByIdentity.set(identity, row.seq);
    }
    if (!isHiddenFromUIMessage(row.content)) {
      const knownVisible = earliestVisibleSeqByIdentity.get(identity);
      if (knownVisible === undefined || row.seq < knownVisible) {
        earliestVisibleSeqByIdentity.set(identity, row.seq);
      }
    }
  }
  const deduped = dedupeMessagesByIdentity([
    // Carry the owning run_id onto the content message so historical subtask
    // cards can fetch their persisted step history on expand (#3779). run_id
    // lives on the RunMessage wrapper and would otherwise be dropped here.
    // seq rides along for the same reason: it is the thread-global position
    // this feed is ordered by, and merging needs it on the message itself to
    // place a checkpoint copy that falls outside the loaded window (#4666).
    ...visibleRows.map((message) => ({
      ...message.content,
      run_id: message.run_id,
      additional_kwargs: {
        ...message.content.additional_kwargs,
        [MESSAGE_SEQ_KEY]: message.seq,
      },
    })),
  ]);
  return deduped.map((message) => {
    const identity = messageIdentity(message);
    if (!identity) {
      return message;
    }
    const earliestSeq =
      earliestVisibleSeqByIdentity.get(identity) ??
      earliestSeqByIdentity.get(identity);
    if (
      earliestSeq === undefined ||
      message.additional_kwargs?.[MESSAGE_SEQ_KEY] === earliestSeq
    ) {
      return message;
    }
    return {
      ...message,
      additional_kwargs: {
        ...message.additional_kwargs,
        [MESSAGE_SEQ_KEY]: earliestSeq,
      },
    } as Message;
  });
}

export type ThreadMessagesPageResponse = {
  data: RunMessage[];
  has_more: boolean;
  next_before_seq: number | null;
};

/**
 * Validate the sequence fields that history reconciliation and pagination use
 * as runtime identities. The static RunMessage type cannot protect this JSON
 * boundary from version skew or malformed responses.
 */
export function parseThreadMessagesPageResponse(
  value: unknown,
): ThreadMessagesPageResponse {
  if (typeof value !== "object" || value === null) {
    throw new Error("Thread history returned an invalid response.");
  }

  const data = Reflect.get(value, "data");
  const hasMore = Reflect.get(value, "has_more");
  const nextBeforeSeq = Reflect.get(value, "next_before_seq");
  if (!Array.isArray(data) || typeof hasMore !== "boolean") {
    throw new Error("Thread history returned an invalid response.");
  }

  const seenSeqs = new Set<number>();
  for (const row of data) {
    const seq =
      typeof row === "object" && row !== null
        ? Reflect.get(row, "seq")
        : undefined;
    if (!isValidMessageSeq(seq)) {
      throw new Error("Thread history returned a row with an invalid seq.");
    }
    if (seenSeqs.has(seq)) {
      throw new Error("Thread history returned duplicate seq values.");
    }
    seenSeqs.add(seq);
  }

  if (
    (hasMore && !isValidMessageSeq(nextBeforeSeq)) ||
    (!hasMore && nextBeforeSeq !== null)
  ) {
    throw new Error(
      "Thread history returned an invalid next_before_seq cursor.",
    );
  }

  return value as ThreadMessagesPageResponse;
}

export function getThreadHistoryNextPageParam(
  lastPage: ThreadMessagesPageResponse,
): number | undefined {
  if (!lastPage.has_more) {
    return undefined;
  }
  if (lastPage.next_before_seq === null) {
    console.warn(
      "Thread history returned has_more without next_before_seq; pagination cannot continue.",
    );
    return undefined;
  }
  return lastPage.next_before_seq;
}

export const threadHistoryQueryKey = (threadId: string) =>
  ["thread-messages", threadId] as const;

export function buildThreadMessagesPageUrl(
  baseUrl: string,
  threadId: string,
  beforeSeq?: number,
  limit?: number,
) {
  const normalizedBaseUrl = baseUrl.replace(/\/$/, "");
  const path = `/api/threads/${encodeURIComponent(threadId)}/messages/page`;
  const url = new URL(
    `${normalizedBaseUrl}${path}`,
    typeof window !== "undefined" ? window.location.origin : "http://localhost",
  );
  if (beforeSeq !== undefined) {
    url.searchParams.set("before_seq", String(beforeSeq));
  }
  if (limit !== undefined) url.searchParams.set("limit", String(limit));
  return normalizedBaseUrl ? url.toString() : `${url.pathname}${url.search}`;
}

export function flattenThreadHistoryPages(
  pages: ThreadMessagesPageResponse[],
): RunMessage[] {
  return dedupeRunMessagesByIdentity(
    pages
      .slice()
      .reverse()
      .flatMap((page) => page.data),
  );
}

/** Read persisted history independently of the loaded UI and compacted state. */
export async function fetchThreadExportMessages(threadId: string) {
  const pages: ThreadMessagesPageResponse[] = [];
  let beforeSeq: number | undefined;
  do {
    const response = await fetch(
      buildThreadMessagesPageUrl(getBackendBaseURL(), threadId, beforeSeq, 200),
    );
    if (!response.ok) {
      throw new Error("Failed to load conversation for export.");
    }
    const page = parseThreadMessagesPageResponse(await response.json());
    const next = getThreadHistoryNextPageParam(page);
    if (
      next !== undefined &&
      (page.data.length === 0 ||
        next !== page.data[0]?.seq ||
        (beforeSeq !== undefined && next >= beforeSeq))
    ) {
      throw new Error("Thread export history cursor did not advance.");
    }
    pages.push(page);
    beforeSeq = next;
  } while (beforeSeq !== undefined);
  return mergeMessages(
    buildVisibleHistoryMessages(
      flattenThreadHistoryPages(pages),
      new Set<string>(),
    ),
    [],
    [],
  );
}

/**
 * Preserve rows that this client has already loaded while newest-first cursor
 * pages move forward during a long run.
 *
 * A background refetch recalculates every loaded page from the refreshed first
 * page. When older pages have not all been loaded yet, that can displace rows
 * which were visible a moment ago even though they still exist on the server.
 * Thread-global seq is the authoritative order; refreshed copies win without
 * moving their established position.
 */
export function reconcileThreadHistoryRows(
  previousRows: RunMessage[],
  currentRows: RunMessage[],
  isAuthoritativeComplete: boolean,
): RunMessage[] {
  const sourceRows = isAuthoritativeComplete
    ? currentRows
    : [...previousRows, ...currentRows];
  if (sourceRows.some((row) => !isValidMessageSeq(row.seq))) {
    console.error(
      "Thread history reconciliation received an invalid sequence value.",
    );
    // Never skip an invalid row or feed it into Map/Array.sort: either choice
    // can silently lose or misorder messages. A failed refresh keeps the last
    // known-good snapshot; an invalid first snapshot degrades to server order.
    return previousRows.length > 0 ? previousRows : currentRows;
  }

  const rowsBySeq = new Map<number, RunMessage>();
  for (const row of sourceRows) {
    rowsBySeq.set(row.seq, row);
  }

  const sortedRows = [...rowsBySeq.values()].sort(
    (left, right) => left.seq - right.seq,
  );
  const reconciled = dedupeRunMessagesByIdentity(sortedRows);
  // Deduping collapses a re-persisted identity to its newest copy, but per
  // the backend `get_message_seqs` earliest-seq-wins rule the message keeps
  // the position it first occupied (see buildVisibleHistoryMessages).
  // Re-anchor the surviving row to the earliest seq the identity held in
  // this window, otherwise a re-persisted update pushes the message towards
  // the tail. Prefer visible rows so a hidden control copy cannot move its
  // visible twin; hidden rows provide a fallback only when no visible copy exists.
  const earliestSeqByRunIdentity = new Map<string, number>();
  const earliestVisibleSeqByRunIdentity = new Map<string, number>();
  for (const row of sortedRows) {
    const identity = messageIdentity(row.content);
    if (!identity || !isValidMessageSeq(row.seq)) {
      continue;
    }
    const key = `${row.run_id}:${identity}`;
    const known = earliestSeqByRunIdentity.get(key);
    if (known === undefined || row.seq < known) {
      earliestSeqByRunIdentity.set(key, row.seq);
    }
    if (!isHiddenFromUIMessage(row.content)) {
      const knownVisible = earliestVisibleSeqByRunIdentity.get(key);
      if (knownVisible === undefined || row.seq < knownVisible) {
        earliestVisibleSeqByRunIdentity.set(key, row.seq);
      }
    }
  }
  const anchored = reconciled.map((row) => {
    const identity = messageIdentity(row.content);
    if (!identity) {
      return row;
    }
    const key = `${row.run_id}:${identity}`;
    const earliestSeq =
      earliestVisibleSeqByRunIdentity.get(key) ??
      earliestSeqByRunIdentity.get(key);
    if (earliestSeq === undefined || row.seq === earliestSeq) {
      return row;
    }
    return { ...row, seq: earliestSeq };
  });
  // Re-anchoring can change row order. Sort before comparing with the retained
  // snapshot so unchanged reconciliations can still reuse the previous array.
  anchored.sort((left, right) => left.seq - right.seq);
  if (
    anchored.length === previousRows.length &&
    anchored.every((row, index) => {
      const previous = previousRows[index];
      if (!previous) {
        return false;
      }
      // Re-anchoring rebuilds the row object on every pass; treat a row whose
      // run_id, seq and content reference all match as unchanged so the
      // retained-history state can stay referentially stable.
      return (
        row === previous ||
        (row.run_id === previous.run_id &&
          row.seq === previous.seq &&
          row.content === previous.content)
      );
    })
  ) {
    return previousRows;
  }
  return anchored;
}

// mergeMessages now lives in ./message-order (pure, unit-testable ordering
// module); it is imported above and re-exported here so existing consumers of
// this module keep working unchanged.
export { mergeMessages };

/**
 * Collect live run ids that were not part of the pre-submit checkpoint.
 * An empty result is safe because restoreLocalTurnMessageOrder independently
 * anchors the current turn from the pending human's run_id when interrupt/stop
 * has already flushed the live steps into canonical history.
 */
export function getCurrentTurnRunIds(
  messages: Message[],
  baselineMessageIdentities: ReadonlySet<string> | null,
  confirmedHistoryIdentities: ReadonlySet<string> = EMPTY_MESSAGE_IDENTITIES_SET,
): Set<string> {
  const runIds = new Set<string>();
  if (baselineMessageIdentities === null) {
    return runIds;
  }

  for (const message of messages) {
    if (
      (message.type !== "ai" && message.type !== "tool") ||
      isHiddenFromUIMessage(message)
    ) {
      continue;
    }
    const identity = messageIdentity(message);
    const runId = getMessageRunId(message);
    if (
      runId &&
      (!identity ||
        (!baselineMessageIdentities.has(identity) &&
          !confirmedHistoryIdentities.has(identity)))
    ) {
      runIds.add(runId);
    }
  }
  return runIds;
}

/**
 * Keep messages from a locally submitted turn behind that turn's user input.
 * LangGraph `messages-tuple` events can publish the first AI/tool steps before
 * canonical history contains the user message. Those steps are not part of the
 * pre-submit baseline, so move only that visible pending segment behind the
 * latest new human message. Conversely, a baseline or history-confirmed message
 * from an established turn can be woven after that human before a live
 * checkpoint tail; move those established messages back before the input. The
 * caller keeps the baseline after stream completion because the SDK may retain
 * its transient event order until the next submit.
 */
export function restoreLocalTurnMessageOrder(
  messages: Message[],
  baselineMessageIdentities: ReadonlySet<string>,
  confirmedHistoryIdentities: ReadonlySet<string> = EMPTY_MESSAGE_IDENTITIES_SET,
  currentTurnRunIds: ReadonlySet<string> = EMPTY_MESSAGE_IDENTITIES_SET,
  anchorHumanIdentity?: string | null,
  canonicalHistoryIdentities: ReadonlySet<string> = confirmedHistoryIdentities,
): Message[] {
  // When the caller recorded the exact human identity this turn submitted
  // (LocalTurnAnchor), only that message may anchor the repair. `null` means
  // the turn has no visible human at all (hidden human-input reply,
  // regenerate replay): no human may be borrowed from history. An identity
  // that has not reached the render snapshot yet means the display is a frame
  // behind — keep the established order instead of re-anchoring on an older
  // history-only human (absence from the checkpoint baseline is not proof
  // that a message belongs to this turn).
  if (anchorHumanIdentity === null) {
    return messages;
  }
  let pendingHumanIndex = -1;
  if (anchorHumanIdentity !== undefined) {
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      const message = messages[index]!;
      if (
        message.type === "human" &&
        !isHiddenFromUIMessage(message) &&
        messageIdentity(message) === anchorHumanIdentity
      ) {
        pendingHumanIndex = index;
        break;
      }
    }
  } else {
    // Compat path for callers without a local-turn anchor. Context compaction
    // can omit an older human from the checkpoint while the REST history page
    // still supplies it, so anchor on the LATEST visible human that is not in
    // the baseline; an old history-only turn then cannot claim the current
    // stream. A freshly submitted human may not have a server id yet, and
    // identity-less messages are necessarily absent from the baseline.
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      const message = messages[index]!;
      const identity = messageIdentity(message);
      if (
        message.type === "human" &&
        !isHiddenFromUIMessage(message) &&
        (identity === undefined || !baselineMessageIdentities.has(identity))
      ) {
        pendingHumanIndex = index;
        break;
      }
    }
  }
  if (pendingHumanIndex < 0) {
    return messages;
  }

  // The fixed confirmed set decides which suffix messages may move back across
  // this turn's human. The wider canonical set has a different job in the
  // prefix: a REST-history message is not speculative current-turn output just
  // because the latest-page window advanced after submit.
  const isConfirmedHistoryMessage = (identity: string | undefined) =>
    identity !== undefined && confirmedHistoryIdentities.has(identity);
  const isCanonicalHistoryMessage = (identity: string | undefined) =>
    identity !== undefined && canonicalHistoryIdentities.has(identity);
  // Steps of the CURRENT run must never be treated as displaced history: after
  // an interrupt/stop the current turn's already-executed steps are persisted
  // into canonical history, but they still belong AFTER the new human input.
  // The pending human message itself carries the current run_id, so it is the
  // most reliable anchor even when the live checkpoint no longer holds the
  // current turn's steps (stop/interrupt can flush them to history).
  const effectiveCurrentTurnRunIds = new Set(currentTurnRunIds);
  const pendingHumanRunId = getMessageRunId(messages[pendingHumanIndex]!);
  if (pendingHumanRunId) {
    effectiveCurrentTurnRunIds.add(pendingHumanRunId);
  }
  const isCurrentTurnStep = (message: Message) => {
    const runId = getMessageRunId(message);
    return runId !== undefined && effectiveCurrentTurnRunIds.has(runId);
  };

  const stablePrefix: Message[] = [];
  const earlyPendingSteps: Message[] = [];
  for (const message of messages.slice(0, pendingHumanIndex)) {
    const identity = messageIdentity(message);
    const isVisiblePendingStep =
      (message.type === "ai" || message.type === "tool") &&
      !isHiddenFromUIMessage(message) &&
      identity !== undefined &&
      !baselineMessageIdentities.has(identity) &&
      ((!isCanonicalHistoryMessage(identity) &&
        !isConfirmedHistoryMessage(identity)) ||
        isCurrentTurnStep(message));
    if (isVisiblePendingStep) {
      earlyPendingSteps.push(message);
    } else {
      stablePrefix.push(message);
    }
  }
  const displacedMessages: Message[] = [];
  const stableSuffix: Message[] = [];
  for (const message of messages.slice(pendingHumanIndex + 1)) {
    const identity = messageIdentity(message);
    const wasPresentBeforeSubmit =
      identity !== undefined && baselineMessageIdentities.has(identity);
    const wasConfirmedInPreviousHistory =
      (message.type === "ai" || message.type === "tool") &&
      !isHiddenFromUIMessage(message) &&
      isConfirmedHistoryMessage(identity) &&
      !isCurrentTurnStep(message);
    if (wasPresentBeforeSubmit || wasConfirmedInPreviousHistory) {
      displacedMessages.push(message);
    } else {
      stableSuffix.push(message);
    }
  }
  if (earlyPendingSteps.length === 0 && displacedMessages.length === 0) {
    return messages;
  }

  return [
    ...stablePrefix,
    ...displacedMessages,
    messages[pendingHumanIndex]!,
    ...earlyPendingSteps,
    ...stableSuffix,
  ];
}

/**
 * Reconnect/reload counterpart of {@link restoreLocalTurnMessageOrder}.
 *
 * After a mid-run page reload the local-turn baseline is empty, so the local
 * restore never runs — yet the same ordering race still applies: replayed
 * `messages-tuple` steps can reach the merged list before the turn's human
 * message (the retained replay buffer may even have dropped it), and the
 * live-only human is then woven in before the next shared history anchor,
 * leaving steps of the SAME run above the user message they belong to.
 *
 * Canonical history is seq-sorted, so a visible AI/tool step sitting above
 * the last visible human while another message of the same run sits below it
 * (a "same-run sandwich") is provably misplaced. Run_id-less steps are
 * live-only (history rows always carry run_id) and are attributable to the
 * reconnected run only when a run_id-less step also follows the human.
 *
 * Only steps after the last terminal assistant answer (visible content, no
 * tool calls) in the segment are candidates: such an answer completes the
 * turn that owns it, so everything up to it belongs to a finished turn and
 * must keep its position even when run_ids are absent or uniform across
 * turns (branch-seeded history, mocked feeds). A still-streaming text step
 * can look like a terminal answer before its tool call arrives (#4304); it
 * then stays above the human until canonical history heals the order — an
 * accepted transient, far safer than pulling a completed turn's answer
 * below the next user message. A resent turn after an interrupted run and
 * pagination orphans from older turns (#4399) fail the checks as well and
 * are left untouched. When an interrupted turn and the next turn share one
 * synthetic run_id, the previous human anchor plus the missing terminal
 * answer makes step ownership ambiguous, so that layout is also preserved.
 */
export function restoreReconnectedTurnMessageOrder(
  messages: Message[],
): Message[] {
  let humanIndex = -1;
  for (let index = messages.length - 1; index >= 0; index--) {
    const message = messages[index];
    if (message?.type === "human" && !isHiddenFromUIMessage(message)) {
      humanIndex = index;
      break;
    }
  }
  if (humanIndex <= 0) {
    return messages;
  }

  // Only the segment since the previous visible human can belong to the
  // active turn; older turns are anchored by their own human message.
  let segmentStart = 0;
  for (let index = humanIndex - 1; index >= 0; index--) {
    const message = messages[index];
    if (message?.type === "human" && !isHiddenFromUIMessage(message)) {
      segmentStart = index + 1;
      break;
    }
  }
  if (segmentStart >= humanIndex) {
    return messages;
  }

  // A terminal assistant answer completes the turn that owns it. Only steps
  // after the last such boundary can belong to the active turn.
  let candidateStart = segmentStart;
  for (let index = segmentStart; index < humanIndex; index++) {
    const message = messages[index]!;
    if (
      message.type === "ai" &&
      !isHiddenFromUIMessage(message) &&
      // Thinking-only blocks (Anthropic) are not completed answers: require
      // extractable text/image content to close the turn.
      extractContentFromMessage(message).length > 0 &&
      !hasToolCalls(message)
    ) {
      candidateStart = index + 1;
    }
  }

  const previousHumanRunId =
    segmentStart > 0 ? getMessageRunId(messages[segmentStart - 1]!) : undefined;
  const hasUniformRunIdSincePreviousHuman =
    previousHumanRunId !== undefined &&
    messages
      .slice(segmentStart - 1)
      .every(
        (message) =>
          isHiddenFromUIMessage(message) ||
          getMessageRunId(message) === previousHumanRunId,
      );
  if (candidateStart === segmentStart && hasUniformRunIdSincePreviousHuman) {
    return messages;
  }

  const runIdsAfter = new Set<string>();
  let hasLiveOnlyStepAfter = false;
  for (const message of messages.slice(humanIndex + 1)) {
    const runId = getMessageRunId(message);
    if (runId) {
      runIdsAfter.add(runId);
    } else if (
      (message.type === "ai" || message.type === "tool") &&
      !isHiddenFromUIMessage(message)
    ) {
      hasLiveOnlyStepAfter = true;
    }
  }

  const misplacedSteps: Message[] = [];
  const stablePrefix = messages.slice(0, candidateStart);
  for (const message of messages.slice(candidateStart, humanIndex)) {
    const isVisibleStep =
      (message.type === "ai" || message.type === "tool") &&
      !isHiddenFromUIMessage(message);
    const runId = getMessageRunId(message);
    if (
      isVisibleStep &&
      ((runId !== undefined && runIdsAfter.has(runId)) ||
        (runId === undefined && hasLiveOnlyStepAfter))
    ) {
      misplacedSteps.push(message);
    } else {
      stablePrefix.push(message);
    }
  }
  if (misplacedSteps.length === 0) {
    return messages;
  }

  return [
    ...stablePrefix,
    messages[humanIndex]!,
    ...misplacedSteps,
    ...messages.slice(humanIndex + 1),
  ];
}

/**
 * Keep a run-scoped ledger of every visible message that reached a committed
 * UI frame. Live checkpoint windows can roll forward between two
 * summarization events; replacing this ledger with only the newest window
 * would make the intervening steps impossible to rescue at the next
 * RemoveMessage(ALL).
 *
 * The newest visible copy wins by identity without moving its established
 * position. Explicitly superseded messages are removed so regeneration cannot
 * revive an answer that the UI intentionally hid.
 */
export function mergeRenderedMessageLedger(
  previouslyRenderedMessages: Message[],
  visibleMessages: Message[],
  supersededMessageIds: ReadonlySet<string> = new Set<string>(),
): Message[] {
  const isEligible = (message: Message) =>
    messageIdentity(message) !== undefined &&
    (!message.id || !supersededMessageIds.has(message.id));
  const retainedPrevious =
    supersededMessageIds.size === 0
      ? previouslyRenderedMessages.filter(
          (message) => messageIdentity(message) !== undefined,
        )
      : previouslyRenderedMessages.filter(isEligible);
  const eligibleVisibleMessages = visibleMessages.filter(isEligible);
  if (retainedPrevious.length === 0) {
    return eligibleVisibleMessages;
  }
  return mergeMessages(retainedPrevious, eligibleVisibleMessages, []);
}

/**
 * Derive the live turns that context summarization is about to drop and that
 * therefore need a short-lived visual bridge until run-event history catches up.
 *
 * Summarization emits `RemoveMessage(ALL)` + a hidden summary + the retained
 * tail. Everything in the current live thread that is absent from the retained
 * visible window is being removed; we keep those (minus the summary control
 * messages already tracked) so the UI can still show the full conversation
 * (#3825). Comparing identities instead of slicing at the first retained
 * message also handles a protected early input followed by a recent tail.
 */
export function computeSummarizationTransientMessages(
  currentMessages: Message[],
  summarizationMessages: Message[],
  summarizedMessageIds: ReadonlySet<string>,
  previouslyRenderedMessages: Message[] = EMPTY_MESSAGES,
): Message[] {
  const retainedVisibleIdentities = new Set(
    summarizationMessages
      .filter((message) => message.type !== "remove")
      .filter((message) => !isHiddenFromUIMessage(message))
      .map(messageIdentity)
      .filter(isNonEmptyString),
  );

  // Updates can outrun React while the SDK applies RemoveMessage(ALL). In that
  // case currentMessages may already be the retained post-compaction window
  // even though the previous committed UI frame still showed the removed
  // processing steps. Use that frame as the chronological base, then overlay
  // fresher live copies. This rescues only messages the user actually saw and
  // preserves the unloaded-history-gap protection in the bridge resolver.
  const captureMessages =
    previouslyRenderedMessages.length > 0
      ? mergeMessages(previouslyRenderedMessages, currentMessages, [])
      : currentMessages;
  const moved: Message[] = [];
  for (const message of captureMessages) {
    const identity = messageIdentity(message);
    if (identity && retainedVisibleIdentities.has(identity)) {
      continue;
    }
    if (!summarizedMessageIds.has(message.id ?? "")) {
      moved.push(message);
    }
  }
  return moved;
}

/**
 * Overlay messages rescued from context summarization on top of the
 * (possibly stale) visible history so the merged view never drops them.
 *
 * Background (#3825): after summarization the backend removes every live
 * message (`RemoveMessage(ALL)`) while canonical run events can still be
 * waiting for the journal flush/refetch lifecycle. Reading the captured turns
 * from a synchronous transient buffer keeps the merge correct during that gap.
 *
 * Canonical history is cursor-paginated from newest to oldest. A rescued turn
 * can therefore be older than the first row in the currently loaded page even
 * though both came from the same pre-compression checkpoint. ``bridgeOrder``
 * retains identities that canonical history has already confirmed so missing
 * rescued turns can be inserted next to an overlapping anchor instead of being
 * blindly appended after the newest page. Canonical copies always win.
 */
export function resolveTransientHistoryBridge(
  visibleHistory: Message[],
  transientMessages: Message[],
  bridgeOrder: readonly string[] = transientMessages
    .map(messageIdentity)
    .filter(isNonEmptyString),
  previouslyRenderedOrder: readonly string[] = EMPTY_MESSAGE_IDENTITIES,
): Message[] {
  if (transientMessages.length === 0) {
    return visibleHistory;
  }
  const presentIdentities = new Set(
    visibleHistory.map(messageIdentity).filter(isNonEmptyString),
  );
  const missing = transientMessages.filter((message) => {
    const identity = messageIdentity(message);
    // Identity-less messages are intentionally skipped: without a stable
    // identity they cannot be matched against history to drain or dedupe, so
    // overlaying them would risk a permanent duplicate. Canonical history will
    // surface them after the run journal is flushed and the page refetches.
    return identity !== undefined && !presentIdentities.has(identity);
  });
  if (missing.length === 0) {
    return visibleHistory;
  }

  // Trusted seq outranks identity anchors — the same position priority
  // mergeMessages applies. A rescued message whose seq is known lands exactly
  // where the feed places it, even when no bridge identity overlaps the
  // loaded window; anchor weaving below remains the fallback for entries
  // without a trustworthy position.
  const seqPositioned: Message[] = [];
  const unpositioned: Message[] = [];
  for (const message of missing) {
    if (trustedMessageSeq(message) !== undefined) {
      seqPositioned.push(message);
    } else {
      unpositioned.push(message);
    }
  }
  // Place rescued seq rows first so weaving can anchor unsequenced
  // neighbors to them without a later insertion reversing their order.
  const positionedHistory = insertByTrustedSeq(visibleHistory, seqPositioned);
  const anchorIdentities = new Set(
    positionedHistory.map(messageIdentity).filter(isNonEmptyString),
  );
  const missingByIdentity = new Map(
    unpositioned.flatMap((message) => {
      const identity = messageIdentity(message);
      return identity ? [[identity, message] as const] : [];
    }),
  );
  // This mirrors mergeMessages' identity-anchor weaving shape, but transient
  // messages never replace canonical copies and identity-less entries are
  // intentionally excluded to avoid permanent duplicates.
  const beforeAnchor = new Map<string, Message[]>();
  const emittedMissingIdentities = new Set<string>();
  const previouslyRenderedIndex = new Map(
    previouslyRenderedOrder.map((identity, index) => [identity, index]),
  );
  let pending: Message[] = [];
  let lastAnchorIdentity: string | undefined;

  for (const identity of bridgeOrder) {
    if (anchorIdentities.has(identity)) {
      if (pending.length > 0) {
        // A rescued seq anchor preserves its captured prefix even if React
        // has not rendered it yet. Only a leading prefix anchored to loaded
        // history needs proof that it does not span an unloaded cursor gap.
        if (
          lastAnchorIdentity !== undefined ||
          !presentIdentities.has(identity)
        ) {
          beforeAnchor.set(identity, [
            ...(beforeAnchor.get(identity) ?? []),
            ...pending,
          ]);
        } else {
          const anchorRenderIndex = previouslyRenderedIndex.get(identity);
          if (anchorRenderIndex !== undefined) {
            const safeRenderedPrefix = pending
              .filter((message) => {
                const pendingIdentity = messageIdentity(message);
                const renderIndex = pendingIdentity
                  ? previouslyRenderedIndex.get(pendingIdentity)
                  : undefined;
                return (
                  renderIndex !== undefined && renderIndex < anchorRenderIndex
                );
              })
              .sort((left, right) => {
                const leftIndex =
                  previouslyRenderedIndex.get(messageIdentity(left) ?? "") ??
                  Number.MAX_SAFE_INTEGER;
                const rightIndex =
                  previouslyRenderedIndex.get(messageIdentity(right) ?? "") ??
                  Number.MAX_SAFE_INTEGER;
                return leftIndex - rightIndex;
              });
            if (safeRenderedPrefix.length > 0) {
              beforeAnchor.set(identity, safeRenderedPrefix);
            }
          }
        }
      }
      pending = [];
      lastAnchorIdentity = identity;
      continue;
    }
    const message = missingByIdentity.get(identity);
    if (message && !emittedMissingIdentities.has(identity)) {
      pending.push(message);
      emittedMissingIdentities.add(identity);
    }
  }

  // No bridge identity overlaps a positioned row. This is the original
  // persistence-gap case: loaded history is older and the rescued live turns
  // belong after it.
  if (!lastAnchorIdentity) {
    return [...positionedHistory, ...unpositioned];
  }

  // A candidate added before its ordering snapshot (or carrying an identity
  // absent from that snapshot) cannot be anchored. Keep it in capture order at
  // the trailing edge of the anchored bridge rather than dropping it.
  for (const message of unpositioned) {
    const identity = messageIdentity(message);
    if (identity && !emittedMissingIdentities.has(identity)) {
      pending.push(message);
      emittedMissingIdentities.add(identity);
    }
  }

  const resolved: Message[] = [];
  for (const message of positionedHistory) {
    const identity = messageIdentity(message);
    if (identity) {
      resolved.push(...(beforeAnchor.get(identity) ?? []));
    }
    resolved.push(message);
    if (identity === lastAnchorIdentity) {
      resolved.push(...pending);
    }
  }
  return resolved;
}

export function mergeTransientHistoryBridge(
  currentBridge: Message[],
  capturedMessages: Message[],
): Message[] {
  const merged = dedupeMessagesByIdentity(currentBridge);
  const indexByIdentity = new Map<string, number>();
  merged.forEach((message, index) => {
    const identity = messageIdentity(message);
    if (identity) {
      indexByIdentity.set(identity, index);
    }
  });

  for (const captured of dedupeMessagesByIdentity(capturedMessages)) {
    const identity = messageIdentity(captured);
    const existingIndex = identity ? indexByIdentity.get(identity) : undefined;
    if (existingIndex === undefined) {
      if (identity) {
        indexByIdentity.set(identity, merged.length);
      }
      merged.push(captured);
      continue;
    }

    const existing = merged[existingIndex];
    if (
      existing &&
      (!isHiddenFromUIMessage(captured) || isHiddenFromUIMessage(existing))
    ) {
      // Refresh the buffered snapshot without moving its first-known
      // chronological position — and without dropping a trusted position the
      // earlier copy already carried. Repeated compression can recapture
      // protected prefix messages before a newer tail; a refresh without seq
      // must not reset the position the bridge resolver relies on.
      const existingSeq = trustedMessageSeq(existing);
      const capturedSeq = trustedMessageSeq(captured);
      const keptSeq =
        existingSeq !== undefined &&
        (capturedSeq === undefined || existingSeq < capturedSeq)
          ? existingSeq
          : capturedSeq;
      merged[existingIndex] =
        keptSeq !== undefined && capturedSeq !== keptSeq
          ? ({
              ...captured,
              additional_kwargs: {
                ...captured.additional_kwargs,
                [MESSAGE_SEQ_KEY]: keptSeq,
              },
            } as Message)
          : captured;
    }
  }
  return merged;
}

/**
 * Preserve the complete checkpoint-relative identity order independently from
 * bridge candidates. Confirmed candidates are pruned from the render buffer,
 * but their identities remain useful as non-rendering pagination anchors.
 */
export function mergeTransientHistoryBridgeOrder(
  currentOrder: readonly string[],
  capturedMessages: Message[],
): readonly string[] {
  const capturedOrder = dedupeMessagesByIdentity(capturedMessages)
    .map(messageIdentity)
    .filter(isNonEmptyString);
  // Clone lazily and return the input when nothing is appended: this runs per
  // render while the bridge is active, and a fresh array would invalidate the
  // coalesced render memo on every chunk (#4409 Phase 1).
  let merged: string[] | null = null;
  const seen = new Set(currentOrder);
  for (const identity of capturedOrder) {
    if (!seen.has(identity)) {
      seen.add(identity);
      (merged ??= [...currentOrder]).push(identity);
    }
  }
  return merged ?? currentOrder;
}

export function resolveThreadTransientHistoryBridge(
  visibleHistory: Message[],
  transientMessages: Message[],
  bridgeThreadId: string | null,
  currentThreadId: string | null | undefined,
  bridgeOrder?: readonly string[],
  previouslyRenderedOrder?: readonly string[],
): Message[] {
  if (!bridgeThreadId || bridgeThreadId !== currentThreadId) {
    return visibleHistory;
  }
  return resolveTransientHistoryBridge(
    visibleHistory,
    transientMessages,
    bridgeOrder,
    previouslyRenderedOrder,
  );
}

/**
 * Drop transient-buffer entries that canonical history has already
 * absorbed. This keeps the buffer a transient bridge across the async gap
 * rather than a second long-lived source of truth — otherwise a stale copy
 * could resurrect a message that history later filtered out (e.g. a superseded
 * or regenerated run).
 */
export function pruneConfirmedTransientMessages(
  transientMessages: Message[],
  visibleHistory: Message[],
): Message[] {
  if (transientMessages.length === 0) {
    return transientMessages;
  }
  const confirmedIdentities = new Set(
    visibleHistory.map(messageIdentity).filter(isNonEmptyString),
  );
  return transientMessages.filter((message) => {
    const identity = messageIdentity(message);
    return !identity || !confirmedIdentities.has(identity);
  });
}

export function getMessagesAfterBaseline(
  messages: Message[],
  baselineMessageIds: ReadonlySet<string>,
): Message[] {
  return messages.filter((message) => {
    const id = messageIdentity(message);
    return !id || !baselineMessageIds.has(id);
  });
}

/**
 * Human-message baseline for a prepared replay (regenerate / edit).
 *
 * A replay masks the turn it supersedes, so those messages leave the live
 * message list the moment the mask is applied. Baselining on the pre-mask count
 * means the replacement only ever restores the count instead of exceeding it,
 * and the optimistic copy is never recognised as confirmed. That matters for
 * the first turn of a thread, where the runtime re-keys the replacement message
 * so identity comparison cannot stand in for the count either.
 */
export function countHumanMessagesExcludingSuperseded(
  messages: Message[],
  supersededMessageIds: readonly string[],
): number {
  const superseded = new Set(supersededMessageIds);
  return messages.filter(
    (message) =>
      message.type === "human" && (!message.id || !superseded.has(message.id)),
  ).length;
}

export function getVisibleOptimisticMessages(
  optimisticMessages: Message[],
  previousHumanMessageCount: number,
  currentHumanMessageCount: number,
): Message[] {
  if (
    optimisticMessages.some((message) => message.type === "human") &&
    currentHumanMessageCount > previousHumanMessageCount
  ) {
    return [];
  }
  return optimisticMessages;
}

export function areOptimisticMessagesConfirmed(
  optimisticMessages: Message[],
  persistedMessages: Message[],
): boolean {
  const optimisticIdentities = optimisticMessages
    .map(messageIdentity)
    .filter(isNonEmptyString);
  if (optimisticIdentities.length === 0) {
    return false;
  }
  const persistedIdentities = new Set(
    persistedMessages.map(messageIdentity).filter(isNonEmptyString),
  );
  return optimisticIdentities.every((identity) =>
    persistedIdentities.has(identity),
  );
}

export function getSummarizationMiddlewareMessages(
  data: unknown,
): Message[] | undefined {
  if (typeof data !== "object" || data === null) {
    return undefined;
  }

  for (const [key, update] of Object.entries(data)) {
    if (!SUMMARIZATION_MIDDLEWARE_UPDATE_KEYS.has(key)) {
      continue;
    }
    if (typeof update !== "object" || update === null) {
      continue;
    }

    const messages = Reflect.get(update, "messages");
    if (Array.isArray(messages)) {
      return [...messages] as Message[];
    }
  }

  return undefined;
}
