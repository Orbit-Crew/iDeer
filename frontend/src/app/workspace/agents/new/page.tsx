"use client";

import {
  ArrowLeftIcon,
  BotIcon,
  CheckCircleIcon,
  InfoIcon,
  MoreHorizontalIcon,
  SaveIcon,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import {
  PromptInput,
  PromptInputFooter,
  PromptInputSubmit,
  PromptInputTextarea,
} from "@/components/ai-elements/prompt-input";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ArtifactsProvider } from "@/components/workspace/artifacts";
import { MessageList } from "@/components/workspace/messages";
import {
  ThreadActionsContext,
  ThreadContext,
  ThreadStateContext,
} from "@/components/workspace/messages/context";
import type { Agent } from "@/core/agents";
import {
  AgentNameCheckError,
  AgentsApiDisabledError,
  checkAgentName,
  getAgent,
} from "@/core/agents/api";
import { useAuth } from "@/core/auth/AuthProvider";
import { useI18n } from "@/core/i18n/hooks";
import { createHumanInputSubmitter } from "@/core/messages/human-input";
import { safeLocalStorage } from "@/core/settings/local";
import { SubtasksProvider } from "@/core/tasks/context";
import { getToolResultStatus, useThreadStream } from "@/core/threads/hooks";
import { uuid } from "@/core/utils/uuid";
import { createVisibilityApplication } from "@/core/visibility-applications/api";
import { isIMEComposing } from "@/lib/ime";
import { cn } from "@/lib/utils";

type Step = "name" | "chat";
type SetupAgentStatus = "idle" | "requested" | "completed";

const NAME_RE = /^[A-Za-z0-9-]+$/;
const SAVE_HINT_STORAGE_KEY = "ideer.agent-create.save-hint-seen";
const AGENT_READ_RETRY_DELAYS_MS = [200, 500, 1_000, 2_000];

function wait(ms: number) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

async function getAgentWithRetry(agentName: string) {
  for (const delay of [0, ...AGENT_READ_RETRY_DELAYS_MS]) {
    if (delay > 0) {
      await wait(delay);
    }

    try {
      return await getAgent(agentName);
    } catch {
      // Retry until the write settles or the attempts are exhausted.
    }
  }

  return null;
}

type Visibility = "private" | "department" | "public";

// useThreadStream consumes the SubtaskContext, so the provider must wrap the
// component that calls the hook — mounting it deeper (inside the chat-step
// JSX) cannot satisfy a hook that runs during the same render and crashed
// the page's SSR (issue #93).
export default function NewAgentPage() {
  return (
    <SubtasksProvider>
      <NewAgentPageContent />
    </SubtasksProvider>
  );
}

function NewAgentPageContent() {
  const { t } = useI18n();
  const router = useRouter();
  const { user } = useAuth();

  const [step, setStep] = useState<Step>("name");
  const [nameInput, setNameInput] = useState("");
  const [nameError, setNameError] = useState("");
  const [isCheckingName, setIsCheckingName] = useState(false);
  const [agentName, setAgentName] = useState("");
  const [agent, setAgent] = useState<Agent | null>(null);
  const [showSaveHint, setShowSaveHint] = useState(false);
  const [setupAgentStatus, setSetupAgentStatus] =
    useState<SetupAgentStatus>("idle");
  const [visibility, setVisibility] = useState<Visibility>("private");
  const visibilityRequestResourceId = useRef<string | null>(null);

  const isAdmin =
    user?.system_role === "super_admin" ||
    user?.system_role === "department_admin";
  const canShareWithDepartment = isAdmin && Boolean(user?.department_id);

  const completeAgentCreation = useCallback(
    (createdAgent: Agent) => {
      setAgent(createdAgent);
      const resourceId = createdAgent.resource_id;
      if (
        !isAdmin ||
        (visibility === "department" && !canShareWithDepartment) ||
        visibility === "private" ||
        !resourceId ||
        visibilityRequestResourceId.current === resourceId
      ) {
        return;
      }
      visibilityRequestResourceId.current = resourceId;
      void createVisibilityApplication({
        resource_type: "agent",
        resource_id: resourceId,
        target_visibility: visibility,
        reason: t.agents.createPageTitle,
      })
        .then(() => toast.success(t.agents.applicationSubmitted))
        .catch((error) =>
          toast.error(error instanceof Error ? error.message : String(error)),
        );
    },
    [
      canShareWithDepartment,
      isAdmin,
      t.agents.applicationSubmitted,
      t.agents.createPageTitle,
      visibility,
    ],
  );

  // Each Save or later setup result supersedes earlier read-back callbacks.
  const saveAttempt = useRef(0);
  useEffect(
    () => () => {
      saveAttempt.current += 1;
    },
    [],
  );

  const threadId = useMemo(() => uuid(), []);

  const { thread, sendMessage } = useThreadStream({
    threadId: undefined,
    context: {
      mode: "flash",
      is_bootstrap: true,
    },
    onFinish(state) {
      if (agent || setupAgentStatus !== "requested") {
        return;
      }
      const attempt = ++saveAttempt.current;
      const resultStatus = getToolResultStatus(state.messages, "setup_agent");
      if (!agentName || resultStatus === "pending") {
        setSetupAgentStatus("idle");
        return;
      }
      if (resultStatus === "error") {
        setSetupAgentStatus("idle");
        toast.error(t.agents.agentSaveFailed);
        return;
      }
      void getAgentWithRetry(agentName).then((fetched) => {
        if (saveAttempt.current !== attempt) {
          return;
        }
        if (fetched) {
          setSetupAgentStatus("completed");
          completeAgentCreation(fetched);
          return;
        }

        setSetupAgentStatus("idle");
        toast.error(t.agents.agentCreatedPendingRefresh);
      });
    },
  });

  const resourceId =
    typeof thread.values?.created_agent_resource_id === "string"
      ? thread.values.created_agent_resource_id
      : undefined;

  useEffect(() => {
    if (!resourceId || agent) return;
    void getAgentWithRetry(resourceId).then((fetched) => {
      if (fetched) {
        completeAgentCreation(fetched);
        return;
      }

      toast.error(t.agents.agentCreatedPendingRefresh);
    });
  }, [
    agent,
    completeAgentCreation,
    resourceId,
    t.agents.agentCreatedPendingRefresh,
  ]);

  useEffect(() => {
    if (typeof window === "undefined" || step !== "chat") {
      return;
    }
    if (safeLocalStorage.getItem(SAVE_HINT_STORAGE_KEY) === "1") {
      return;
    }
    setShowSaveHint(true);
    safeLocalStorage.setItem(SAVE_HINT_STORAGE_KEY, "1");
  }, [step]);

  const handleConfirmName = useCallback(async () => {
    const trimmed = nameInput.trim();
    if (!trimmed) return;
    if (!NAME_RE.test(trimmed)) {
      setNameError(t.agents.nameStepInvalidError);
      return;
    }

    setNameError("");
    setIsCheckingName(true);
    try {
      const result = await checkAgentName(trimmed);
      if (!result.available) {
        setNameError(t.agents.nameStepAlreadyExistsError);
        return;
      }
    } catch (err) {
      if (err instanceof AgentsApiDisabledError) {
        setNameError(t.agents.nameStepApiDisabledError);
      } else if (
        err instanceof AgentNameCheckError &&
        err.reason === "backend_unreachable"
      ) {
        setNameError(t.agents.nameStepNetworkError);
      } else if (
        err instanceof AgentNameCheckError &&
        err.reason === "request_failed"
      ) {
        // Surface the backend-provided detail (e.g. validation error) when
        // one is present, wrapped in a localised prefix.
        setNameError(
          err.detail
            ? t.agents.nameStepCheckErrorWithDetail.replace(
                "{detail}",
                err.detail,
              )
            : t.agents.nameStepCheckError,
        );
      } else {
        setNameError(t.agents.nameStepCheckError);
      }
      return;
    } finally {
      setIsCheckingName(false);
    }

    setAgentName(trimmed);
    setStep("chat");
    await sendMessage(
      threadId,
      {
        text: t.agents.nameStepBootstrapMessage.replace("{name}", trimmed),
        files: [],
      },
      { agent_name: trimmed },
    );
  }, [
    nameInput,
    sendMessage,
    t.agents.nameStepAlreadyExistsError,
    t.agents.nameStepNetworkError,
    t.agents.nameStepBootstrapMessage,
    t.agents.nameStepCheckError,
    t.agents.nameStepCheckErrorWithDetail,
    t.agents.nameStepApiDisabledError,
    t.agents.nameStepInvalidError,
    threadId,
  ]);

  const handleNameKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" && !isIMEComposing(e)) {
      e.preventDefault();
      void handleConfirmName();
    }
  };

  const handleChatSubmit = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || thread.isLoading) return;
      await sendMessage(
        threadId,
        { text: trimmed, files: [] },
        { agent_name: agentName },
      );
    },
    [agentName, sendMessage, thread.isLoading, threadId],
  );

  // The setup assistant may answer with an ask-clarification card; without a
  // submit handler the card renders permanently disabled and creation stalls.
  const handleSubmitHumanInput = useMemo(
    () =>
      createHumanInputSubmitter({
        sendMessage,
        threadId,
        agentName,
      }),
    [agentName, sendMessage, threadId],
  );

  const handleSaveAgent = useCallback(async () => {
    if (
      !agentName ||
      agent ||
      thread.isLoading ||
      setupAgentStatus !== "idle"
    ) {
      return;
    }

    const attempt = ++saveAttempt.current;
    setSetupAgentStatus("requested");
    setShowSaveHint(false);
    try {
      await sendMessage(
        threadId,
        { text: t.agents.saveCommandMessage, files: [] },
        { agent_name: agentName },
        { additionalKwargs: { hide_from_ui: true } },
      );
      if (saveAttempt.current === attempt) {
        toast.success(t.agents.saveRequested);
      }
    } catch (error) {
      if (saveAttempt.current !== attempt) {
        return;
      }
      saveAttempt.current += 1;
      setSetupAgentStatus("idle");
      toast.error(error instanceof Error ? error.message : String(error));
    }
  }, [
    agent,
    agentName,
    sendMessage,
    setupAgentStatus,
    t.agents.saveCommandMessage,
    t.agents.saveRequested,
    thread.isLoading,
    threadId,
  ]);

  const threadActionsValue = useMemo(
    () => ({
      stop: thread.stop,
      submit: thread.submit,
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
  const threadContextValue = useMemo(() => ({ thread }), [thread]);

  const header = (
    <header className="flex shrink-0 items-center justify-between gap-3 border-b px-4 py-3">
      <div className="flex items-center gap-3">
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => router.push("/workspace/agents")}
        >
          <ArrowLeftIcon className="h-4 w-4" />
        </Button>
        <h1 className="type-page-title font-semibold">
          {t.agents.createPageTitle}
        </h1>
      </div>

      {step === "chat" ? (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label={t.agents.more}>
              <MoreHorizontalIcon className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem
              onSelect={() => void handleSaveAgent()}
              disabled={[
                Boolean(agent),
                thread.isLoading,
                setupAgentStatus !== "idle",
              ].some(Boolean)}
            >
              <SaveIcon className="h-4 w-4" />
              {setupAgentStatus === "requested"
                ? t.agents.saving
                : t.agents.save}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      ) : null}
    </header>
  );

  if (step === "name") {
    return (
      <div className="flex size-full flex-col">
        {header}
        <main className="flex flex-1 flex-col items-center justify-center px-4">
          <div className="w-full max-w-sm space-y-8">
            <div className="space-y-3 text-center">
              <div className="bg-primary/10 mx-auto flex h-14 w-14 items-center justify-center rounded-full">
                <BotIcon className="text-primary h-7 w-7" />
              </div>
              <div className="space-y-1">
                <h2 className="type-section-title font-semibold">
                  {t.agents.nameStepTitle}
                </h2>
                <p className="text-muted-foreground type-body">
                  {t.agents.nameStepHint}
                </p>
              </div>
            </div>

            <div className="space-y-3">
              <Input
                autoFocus
                placeholder={t.agents.nameStepPlaceholder}
                value={nameInput}
                onChange={(e) => {
                  setNameInput(e.target.value);
                  setNameError("");
                }}
                onKeyDown={handleNameKeyDown}
                className={cn(nameError && "border-destructive")}
              />
              {nameError ? (
                <p className="text-destructive type-body">{nameError}</p>
              ) : null}

              <div className="space-y-2">
                <Label htmlFor="visibility">{t.agents.visibility}</Label>
                <Select
                  value={visibility}
                  onValueChange={(v) => setVisibility(v as Visibility)}
                >
                  <SelectTrigger id="visibility" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="private">
                      {t.agents.visibilityPrivate}
                    </SelectItem>
                    <SelectItem
                      value="department"
                      disabled={!canShareWithDepartment}
                    >
                      {t.agents.visibilityDepartment}
                    </SelectItem>
                    <SelectItem value="public" disabled={!isAdmin}>
                      {t.agents.visibilityPublic}
                    </SelectItem>
                  </SelectContent>
                </Select>
                {isAdmin && visibility !== "private" && (
                  <p className="text-muted-foreground type-body">
                    {t.agents.visibilityUpgradeHint}
                  </p>
                )}
                {!isAdmin && (
                  <p className="text-muted-foreground type-body">
                    {t.agents.visibilityAdminOnly}
                  </p>
                )}
              </div>

              <Button
                className="w-full"
                onClick={() => void handleConfirmName()}
                disabled={!nameInput.trim() || isCheckingName}
              >
                {t.agents.nameStepContinue}
              </Button>
            </div>
          </div>
        </main>
      </div>
    );
  }

  return (
    <ThreadActionsContext.Provider value={threadActionsValue}>
      <ThreadStateContext.Provider value={threadStateValue}>
        <ThreadContext.Provider value={threadContextValue}>
          <ArtifactsProvider>
            <div className="flex size-full flex-col">
              {header}

              <main className="flex min-h-0 flex-1 flex-col">
                {showSaveHint ? (
                  <div className="px-4 pt-4">
                    <div className="mx-auto w-full max-w-(--container-width-md)">
                      <Alert>
                        <InfoIcon className="h-4 w-4" />
                        <AlertDescription>{t.agents.saveHint}</AlertDescription>
                      </Alert>
                    </div>
                  </div>
                ) : null}

                <div className="flex min-h-0 flex-1 justify-center">
                  <MessageList
                    className={cn("size-full", showSaveHint ? "pt-4" : "pt-10")}
                    threadId={threadId}
                    thread={thread}
                    onSubmitHumanInput={
                      agentName ? handleSubmitHumanInput : undefined
                    }
                  />
                </div>

                <div className="bg-background flex shrink-0 justify-center border-t px-4 py-4">
                  <div className="w-full max-w-(--container-width-md)">
                    {agent ? (
                      <div className="flex flex-col items-center gap-4 rounded-2xl border py-8 text-center">
                        <CheckCircleIcon className="text-primary h-10 w-10" />
                        <p className="font-semibold">{t.agents.agentCreated}</p>
                        <div className="flex gap-2">
                          <Button
                            onClick={() =>
                              router.push(
                                `/workspace/agents/${agentName}/chats/new`,
                              )
                            }
                          >
                            {t.agents.startChatting}
                          </Button>
                          <Button
                            variant="outline"
                            onClick={() => router.push("/workspace/agents")}
                          >
                            {t.agents.backToGallery}
                          </Button>
                        </div>
                      </div>
                    ) : (
                      <PromptInput
                        onSubmit={({ text }) => void handleChatSubmit(text)}
                      >
                        <PromptInputTextarea
                          autoFocus
                          placeholder={t.agents.createPageSubtitle}
                          disabled={thread.isLoading}
                        />
                        <PromptInputFooter className="justify-end">
                          <PromptInputSubmit disabled={thread.isLoading} />
                        </PromptInputFooter>
                      </PromptInput>
                    )}
                  </div>
                </div>
              </main>
            </div>
          </ArtifactsProvider>
        </ThreadContext.Provider>
      </ThreadStateContext.Provider>
    </ThreadActionsContext.Provider>
  );
}
