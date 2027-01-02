"use client";

import { BotIcon, PlusSquare } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { PromptInputMessage } from "@/components/ai-elements/prompt-input";
import { Button } from "@/components/ui/button";
import { AgentWelcome } from "@/components/workspace/agent-welcome";
import { ArtifactTrigger } from "@/components/workspace/artifacts";
import { BrowserTrigger } from "@/components/workspace/browser-view";
import {
  ChatBox,
  useSpecificChatMode,
  useThreadChat,
} from "@/components/workspace/chats";
import { ContextUsageBadge } from "@/components/workspace/context-usage-badge";
import { ExportTrigger } from "@/components/workspace/export-trigger";
import { GoalStatus } from "@/components/workspace/goal-status";
import {
  InputBox,
  type InputBoxSubmitOptions,
} from "@/components/workspace/input-box";
import { KnowledgeScopeSelector } from "@/components/workspace/knowledge-scope-selector";
import {
  MessageList,
  MESSAGE_LIST_DEFAULT_PADDING_BOTTOM,
} from "@/components/workspace/messages";
import {
  ThreadActionsContext,
  ThreadContext,
  ThreadStateContext,
} from "@/components/workspace/messages/context";
import { HumanInputCard } from "@/components/workspace/messages/human-input-card";
import {
  SidecarProvider,
  SidecarTrigger,
} from "@/components/workspace/sidecar";
import { ThreadArchiveStatus } from "@/components/workspace/thread-archive-status";
import { ThreadBackgroundTasks } from "@/components/workspace/thread-background-tasks";
import { ThreadExtensionActions } from "@/components/workspace/thread-extension-actions";
import { ThreadScheduledTasksLink } from "@/components/workspace/thread-scheduled-tasks-link";
import { ThreadSubagentBatches } from "@/components/workspace/thread-subagent-batches";
import { ThreadTitle } from "@/components/workspace/thread-title";
import { TodoList } from "@/components/workspace/todo-list";
import { TokenUsageIndicator } from "@/components/workspace/token-usage-indicator";
import { Tooltip } from "@/components/workspace/tooltip";
import { useActiveGoal } from "@/components/workspace/use-active-goal";
import { WorkspaceSidebarTrigger } from "@/components/workspace/workspace-sidebar-trigger";
import { useAgent } from "@/core/agents";
import { getAPIClient } from "@/core/api";
import { useAuth } from "@/core/auth/AuthProvider";
import { hasPermission, PERMISSIONS } from "@/core/auth/permissions";
import { presentAgent, presentSkill } from "@/core/capabilities/presentation";
import {
  useBrowserControlEnabled,
  useKnowledgeBaseEnabled,
} from "@/core/features";
import { useI18n } from "@/core/i18n/hooks";
import {
  buildKnowledgeScopeSnapshot,
  KNOWLEDGE_SCOPE_KEY,
  knowledgeScopeToSelection,
  type KnowledgeScopeSelection,
} from "@/core/knowledge";
import {
  createHumanInputSubmitter,
  hasOpenHumanInputRequest,
} from "@/core/messages/human-input";
import { isHiddenFromUIMessage } from "@/core/messages/utils";
import { useModels } from "@/core/models/hooks";
import { useLocalSettings, useThreadSettings } from "@/core/settings";
import { resolveThreadContext } from "@/core/settings/store";
import { useSkills } from "@/core/skills/hooks";
import { resolveSkills } from "@/core/skills/identity";
import { useThreadTokenUsage } from "@/core/threads/hooks";
import {
  selectContextUsage,
  threadTokenUsageToTokenUsage,
} from "@/core/threads/token-usage";
import { useThreadPage } from "@/core/threads/use-thread-page";
import { pathOfThread, projectIdOfThread } from "@/core/threads/utils";
import { env } from "@/env";
import { cn } from "@/lib/utils";

export default function AgentChatPage() {
  const { locale, t } = useI18n();
  const { user } = useAuth();
  const canStopStreaming = hasPermission(user, PERMISSIONS.RUNS_CANCEL);
  const canCreateRuns = hasPermission(user, PERMISSIONS.RUNS_CREATE);
  const router = useRouter();

  const { agent_name } = useParams<{
    agent_name: string;
  }>();

  const { agent } = useAgent(agent_name);
  const { skills } = useSkills();
  const presentation = agent ? presentAgent(agent, locale) : undefined;
  const welcomeSkillLabels = Array.from(
    new Set(
      resolveSkills(skills, agent?.skills)
        .map((skill) => presentSkill(skill, locale).title)
        .filter(Boolean),
    ),
  );

  const { threadId, setThreadId, isNewThread, setIsNewThread, isMock } =
    useThreadChat();
  // Prefills the composer from a `?prompt=` URL param on new threads
  // (e.g. workbench suggestion cards).
  useSpecificChatMode();
  const [settings, setSettings] = useThreadSettings(threadId);
  const [localSettings, setLocalSettings] = useLocalSettings();
  const { enabled: browserControlEnabled } = useBrowserControlEnabled();
  const { scopeSelectionEnabled } = useKnowledgeBaseEnabled();
  const { tokenUsageEnabled } = useModels();
  const threadTokenUsage = useThreadTokenUsage(
    isNewThread || isMock ? undefined : threadId,
    { enabled: tokenUsageEnabled && !isMock },
  );
  const backendTokenUsage = threadTokenUsageToTokenUsage(threadTokenUsage.data);
  const contextUsage = selectContextUsage(threadTokenUsage.data);
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    setMounted(true);
  }, []);

  // The page-level wiring seam (stream, welcome state, redirect, stop/
  // regenerate, turn-submit controller); this route contributes the agent
  // binding as the lazy-thread pre-create metadata and the run-request
  // context, and scopes every thread URL to the agent route.
  const {
    thread,
    pendingUsageMessages,
    sendMessage,
    isUploading,
    isHistoryLoading,
    hasMoreHistory,
    loadMoreHistory,
    isWelcomeMode,
    threadMetadata,
    branchPending,
    turnSubmit,
    modelControl,
    modelChoiceSummary,
    prepareModelSubmission,
    scheduledTaskEvents,
    handleStop,
    handleRegenerate,
    handleEditAndRegenerate,
    handleBranchTurn,
  } = useThreadPage({
    threadId,
    isNewThread,
    isMock,
    setThreadId,
    setIsNewThread,
    context: {
      ...settings.context,
      agent_name: agent_name,
    },
    threadPath: (threadId: string) => pathOfThread(threadId, { agent_name }),
    prepareSubmit: async () => {
      const created = await getAPIClient().threads.create({
        metadata: { agent_name },
      });
      return { threadId: created.thread_id };
    },
    extraContext: () => ({ agent_name }),
    userId: user?.id ?? null,
    modelControlScope: agent_name,
  });

  const selectorVisible =
    scopeSelectionEnabled && env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true";
  const agentKnowledgeEnabled =
    agent !== null &&
    (agent.tool_groups == null || agent.tool_groups.includes("knowledge"));
  const [knowledgeScopeOverride, setKnowledgeScopeOverride] =
    useState<KnowledgeScopeSelection | null>(null);
  const previousConversationRef = useRef({
    agentName: agent_name,
    threadId,
    isNewThread,
  });
  const knowledgeScope = useMemo(
    () =>
      knowledgeScopeOverride ??
      knowledgeScopeToSelection(agent?.knowledge_scope),
    [knowledgeScopeOverride, agent?.knowledge_scope],
  );
  useEffect(() => {
    const previous = previousConversationRef.current;
    if (previous.agentName !== agent_name || previous.threadId !== threadId) {
      const isNewThreadRouteReplacement =
        previous.agentName === agent_name &&
        previous.isNewThread &&
        !isNewThread;
      if (!isNewThreadRouteReplacement) {
        setKnowledgeScopeOverride(null);
      }
    }
    previousConversationRef.current = {
      agentName: agent_name,
      threadId,
      isNewThread,
    };
  }, [agent_name, isNewThread, threadId]);
  const currentKnowledgeScopeSnapshot = useMemo(
    () =>
      selectorVisible && agentKnowledgeEnabled && knowledgeScope
        ? buildKnowledgeScopeSnapshot(knowledgeScope)
        : null,
    [agentKnowledgeEnabled, knowledgeScope, selectorVisible],
  );

  const handlePrepareSubmit = useCallback(
    async (message: PromptInputMessage, options?: InputBoxSubmitOptions) => {
      return prepareModelSubmission(message, options, {
        knowledgeScopeSnapshot: currentKnowledgeScopeSnapshot,
        extraContext: { agent_name },
      });
    },
    [agent_name, currentKnowledgeScopeSnapshot, prepareModelSubmission],
  );

  const handleSubmitHumanInput = useMemo(
    () =>
      createHumanInputSubmitter({
        sendMessage,
        threadId,
        agentName: agent_name,
        additionalKwargs: currentKnowledgeScopeSnapshot
          ? { [KNOWLEDGE_SCOPE_KEY]: currentKnowledgeScopeSnapshot }
          : undefined,
      }),
    [agent_name, currentKnowledgeScopeSnapshot, sendMessage, threadId],
  );

  const tokenUsageInlineMode = tokenUsageEnabled
    ? localSettings.tokenUsage.inlineMode
    : "off";
  const hasTodos = (thread.values.todos?.length ?? 0) > 0;
  const agentBrowserEnabled =
    agent !== null &&
    (agent.tool_groups == null || agent.tool_groups.includes("browser"));
  const browserEnabled =
    !isNewThread && !isMock && browserControlEnabled && agentBrowserEnabled;
  const { activeGoal, hasGoal, goalOutcome, setLocalGoal } = useActiveGoal(
    threadId,
    thread.values.goal,
    thread.values.goal_outcome,
    thread.messages,
  );
  const hasOpenHumanInputCard = useMemo(
    () =>
      hasOpenHumanInputRequest(
        thread.messages,
        (message) => !isHiddenFromUIMessage(message),
      ),
    [thread.messages],
  );
  // A goal blocks edit-and-rerun server-side; show the pencil locked.
  const editBase =
    !isNewThread &&
    !isMock &&
    env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" &&
    !isUploading &&
    !thread.isLoading &&
    !branchPending &&
    !hasOpenHumanInputCard;

  const threadActionsValue = useMemo(
    () => ({
      stop: thread.stop,
      submit: thread.submit,
      isMock,
    }),
    [isMock, thread.stop, thread.submit],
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
    () => ({ thread, isMock }),
    [isMock, thread],
  );

  return (
    <ThreadActionsContext.Provider value={threadActionsValue}>
      <ThreadStateContext.Provider value={threadStateValue}>
        <ThreadContext.Provider value={threadContextValue}>
          <SidecarProvider
            parentThreadId={threadId}
            context={{ ...settings.context, agent_name }}
            isMock={isMock}
          >
            <ChatBox threadId={threadId} browserEnabled={browserEnabled}>
              <div className="relative flex size-full min-h-0 justify-between">
                <header
                  className={cn(
                    "absolute top-0 right-0 left-0 z-30 flex h-12 shrink-0 items-center gap-2 px-2 sm:px-4",
                    isWelcomeMode
                      ? "bg-background/0 z-40 backdrop-blur-none"
                      : "bg-background/80 shadow-xs backdrop-blur",
                  )}
                >
                  <WorkspaceSidebarTrigger className="md:hidden" />
                  {/* Agent badge */}
                  <div className="flex min-w-0 shrink-0 items-center gap-1.5 rounded-md border px-2 py-1">
                    <BotIcon className="text-primary h-3.5 w-3.5" />
                    <span className="type-compact hidden max-w-24 truncate font-medium sm:inline sm:max-w-none">
                      {agent?.name ?? agent_name}
                    </span>
                  </div>

                  <div className="type-body flex min-w-0 flex-1 items-center font-medium">
                    <ThreadTitle
                      threadId={threadId}
                      thread={thread}
                      canonicalTitle={threadMetadata.data?.values?.title}
                    />
                    {!isNewThread &&
                      !isMock &&
                      env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" && (
                        <ThreadArchiveStatus
                          threadId={threadId}
                          metadata={threadMetadata.data?.metadata}
                        />
                      )}
                  </div>
                  <div className="flex shrink-0 items-center sm:mr-4">
                    {!isNewThread &&
                      !isMock &&
                      env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" && (
                        <ThreadBackgroundTasks threadId={threadId} />
                      )}
                    {!isNewThread &&
                      !isMock &&
                      env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" && (
                        <ThreadSubagentBatches threadId={threadId} />
                      )}
                    {!isNewThread && !isMock && (
                      <ThreadScheduledTasksLink threadId={threadId} />
                    )}
                    <Tooltip content={t.agents.newChat}>
                      <Button
                        className="px-2 sm:px-3"
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          router.push(pathOfThread("new", { agent_name }));
                        }}
                      >
                        <PlusSquare />
                        <span className="hidden sm:inline">
                          {t.agents.newChat}
                        </span>
                      </Button>
                    </Tooltip>
                    {tokenUsageEnabled ? (
                      <TokenUsageIndicator
                        threadId={isNewThread ? undefined : threadId}
                        backendUsage={backendTokenUsage}
                        contextUsage={contextUsage}
                        enabled={tokenUsageEnabled}
                        messages={thread.messages}
                        pendingMessages={pendingUsageMessages}
                        preferences={localSettings.tokenUsage}
                        onPreferencesChange={(preferences) =>
                          setLocalSettings("tokenUsage", preferences)
                        }
                      />
                    ) : (
                      <ContextUsageBadge contextUsage={contextUsage} />
                    )}
                    <SidecarTrigger />
                    {browserEnabled && <BrowserTrigger />}
                    <ExportTrigger threadId={threadId} />
                    <ThreadExtensionActions threadId={threadId} />
                    <ArtifactTrigger />
                  </div>
                </header>

                <main className="flex min-h-0 max-w-full grow flex-col">
                  <div className="flex min-h-0 flex-1 justify-center">
                    <MessageList
                      archiveDownloadsEnabled={
                        isNewThread || isMock || threadMetadata.data != null
                      }
                      className={cn("size-full", !isWelcomeMode && "pt-10")}
                      testId="main-message-list"
                      threadId={threadId}
                      thread={thread}
                      scheduledTaskEvents={scheduledTaskEvents.data}
                      enableConversationOutline
                      paddingBottom={MESSAGE_LIST_DEFAULT_PADDING_BOTTOM}
                      hasMoreHistory={hasMoreHistory}
                      loadMoreHistory={loadMoreHistory}
                      isHistoryLoading={isHistoryLoading}
                      tokenUsageInlineMode={tokenUsageInlineMode}
                      canRegenerate={
                        !isNewThread &&
                        !isMock &&
                        env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" &&
                        !isUploading &&
                        !thread.isLoading
                      }
                      onRegenerateMessage={handleRegenerate}
                      canEdit={editBase && !hasGoal}
                      editLockedByGoal={editBase && hasGoal}
                      onEditAndRegenerateMessage={(
                        messageId,
                        replacementText,
                      ) =>
                        handleEditAndRegenerate(
                          messageId,
                          replacementText,
                          currentKnowledgeScopeSnapshot
                            ? {
                                [KNOWLEDGE_SCOPE_KEY]:
                                  currentKnowledgeScopeSnapshot,
                              }
                            : undefined,
                        )
                      }
                      onSubmitHumanInput={
                        isMock || env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true"
                          ? undefined
                          : handleSubmitHumanInput
                      }
                      canBranch={
                        !isNewThread &&
                        !isMock &&
                        env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" &&
                        !isUploading &&
                        !thread.isLoading &&
                        !branchPending
                      }
                      onBranchTurn={handleBranchTurn}
                    />
                  </div>

                  <div
                    className={cn(
                      "right-0 bottom-0 left-0 z-30 flex justify-center px-3 sm:px-4",
                      isWelcomeMode ? "absolute" : "relative shrink-0 pb-4",
                    )}
                  >
                    <div
                      className={cn(
                        "relative w-full",
                        isWelcomeMode &&
                          "-translate-y-[calc(50vh-48px)] sm:-translate-y-[calc(50vh-96px)]",
                        isWelcomeMode
                          ? "max-w-(--container-width-sm)"
                          : "max-w-(--container-width-md)",
                      )}
                    >
                      {(hasGoal || goalOutcome !== null || hasTodos) && (
                        <div
                          className={cn(
                            "right-0 left-0 z-0",
                            isWelcomeMode ? "absolute -top-4" : "relative",
                          )}
                        >
                          <div
                            className={cn(
                              "right-0 bottom-0 left-0 flex flex-col",
                              isWelcomeMode ? "absolute" : "relative",
                            )}
                          >
                            <GoalStatus
                              goal={activeGoal}
                              outcome={goalOutcome}
                              isRunning={thread.isLoading}
                              hasOpenHumanInputCard={hasOpenHumanInputCard}
                            />
                            {hasTodos && (
                              <TodoList
                                className="bg-background/5"
                                todos={thread.values.todos ?? []}
                                hidden={false}
                              />
                            )}
                          </div>
                        </div>
                      )}

                      {modelControl.request && (
                        <div
                          className="mb-3"
                          data-testid="model-selection-card"
                        >
                          <HumanInputCard
                            request={modelControl.request}
                            onSubmit={(response) =>
                              modelControl.choose(response)
                            }
                          />
                        </div>
                      )}
                      {modelChoiceSummary && (
                        <p
                          className="text-muted-foreground type-supporting mb-2"
                          data-testid="model-selection-applied"
                        >
                          {modelChoiceSummary}
                        </p>
                      )}

                      {isWelcomeMode && agent && (
                        <div className="mb-4 flex max-w-xl flex-col items-center px-6 text-center">
                          <AgentWelcome
                            agent={agent}
                            agentName={agent_name}
                            title={presentation?.title}
                            description={presentation?.description}
                          />
                          {welcomeSkillLabels.length > 0 && (
                            <p className="type-body text-muted-foreground mt-1">
                              {t.agents.skilledAt(welcomeSkillLabels)}
                            </p>
                          )}
                        </div>
                      )}

                      {mounted ? (
                        <InputBox
                          className={cn(
                            "bg-background/5 w-full",
                            isWelcomeMode && "-translate-y-2 sm:-translate-y-4",
                          )}
                          isWelcomeMode={isWelcomeMode}
                          threadId={threadId}
                          projectId={
                            !isNewThread && threadMetadata.data
                              ? projectIdOfThread(threadMetadata.data)
                              : null
                          }
                          draftThreadId={isNewThread ? "new" : threadId}
                          draftAgentName={agent_name}
                          defaultModelName={agent?.model}
                          agentSkillNames={agent?.skills}
                          knowledgeScopeControl={
                            selectorVisible && knowledgeScope ? (
                              <KnowledgeScopeSelector
                                agentName={agent_name}
                                disabled={thread.isLoading || isUploading}
                                selection={knowledgeScope}
                                unavailableReason={
                                  agentKnowledgeEnabled
                                    ? undefined
                                    : t.knowledge.scope.agentUnavailable
                                }
                                onChange={setKnowledgeScopeOverride}
                              />
                            ) : undefined
                          }
                          autoFocus={isWelcomeMode}
                          status={
                            thread.error
                              ? "error"
                              : thread.isLoading
                                ? "streaming"
                                : "ready"
                          }
                          context={{
                            ...settings.context,
                            agent_name,
                          }}
                          // The expert session's slash skill panel only offers the
                          // Agent's dependency closure (the published config's Skill
                          // list); the backend rejects anything else with
                          // skill_outside_agent_closure. Unfiltered while the
                          // details load — same fallback as the workspace chat page.
                          allowedSkillNames={
                            agent ? (agent.skills ?? []) : undefined
                          }
                          disabled={
                            isMock ||
                            env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true" ||
                            isUploading ||
                            modelControl.busy ||
                            (selectorVisible && agent === null) ||
                            (!isNewThread && isHistoryLoading)
                          }
                          onContextChange={(context, options) => {
                            if (options?.automatic) {
                              resolveThreadContext(threadId, context);
                            } else {
                              setSettings("context", context);
                            }
                          }}
                          onGoalChange={setLocalGoal}
                          turnSubmit={turnSubmit}
                          onPrepareSubmit={handlePrepareSubmit}
                          onStop={handleStop}
                          canStopStreaming={canStopStreaming}
                          canCreateRuns={canCreateRuns}
                          onReferenceFileAttached={() => {
                            if (!isNewThread) return;
                            history.replaceState(
                              null,
                              "",
                              pathOfThread(threadId, { agent_name }),
                            );
                            setThreadId(threadId);
                            setIsNewThread(false);
                          }}
                        />
                      ) : (
                        <div
                          aria-hidden="true"
                          className="bg-background/5 h-32 w-full rounded-2xl"
                        />
                      )}
                      {env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true" && (
                        <div className="text-muted-foreground/67 type-body w-full translate-y-12 text-center">
                          {t.common.notAvailableInDemoMode}
                        </div>
                      )}
                    </div>
                  </div>
                </main>
              </div>
            </ChatBox>
          </SidecarProvider>
        </ThreadContext.Provider>
      </ThreadStateContext.Provider>
    </ThreadActionsContext.Provider>
  );
}
