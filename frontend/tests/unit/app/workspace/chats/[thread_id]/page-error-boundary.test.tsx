import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

const state = vi.hoisted(() => ({
  titleShouldThrow: false,
  hookShouldThrow: false,
}));

const stub = vi.hoisted(() => (testId: string) => {
  function Stub() {
    return <div data-testid={testId} />;
  }
  return Stub;
});

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({ thread_id: "test-thread-id" }),
  usePathname: () => "/workspace/chats/test-thread-id",
  useRouter: () => ({
    push: vi.fn(),
    replace: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
    refresh: vi.fn(),
    prefetch: vi.fn(),
  }),
}));

vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

vi.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({ user: null }),
}));

vi.mock("@/components/workspace/chats", () => ({
  ChatBox: ({ children }: { children: React.ReactNode }) => (
    <div data-testid="chat-box">{children}</div>
  ),
  useSpecificChatMode: () => undefined,
  useThreadChat: () => {
    if (state.hookShouldThrow) {
      throw new Error("SECRET_WORKSPACE_CHAT_HOOK_ERROR_SHOULD_NOT_LEAK");
    }
    return {
      threadId: "test-thread-id",
      setThreadId: vi.fn(),
      isNewThread: false,
      setIsNewThread: vi.fn(),
      isMock: false,
      selectedConnector: undefined,
    };
  },
}));

vi.mock("@/components/workspace/chats/knowledge-scope-selector", () => ({
  KnowledgeScopeSelector: () => null,
}));

vi.mock("@/core/settings", () => ({
  useLocalSettings: () => [{ tokenUsage: { inlineMode: "off" } }, vi.fn()],
  useThreadSettings: () => [{ context: { mode: "chat" } }, vi.fn()],
}));

vi.mock("@/core/settings/store", () => ({
  resolveThreadContext: vi.fn(),
}));

vi.mock("@/core/features", () => ({
  useBrowserControlEnabled: () => ({ enabled: false, isLoading: false }),
}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    locale: "en-US",
    t: {
      common: { notAvailableInDemoMode: "Not available in demo mode" },
      projects: { projectUnavailable: "Project unavailable" },
      inputBox: { disclaimer: "AI generated" },
      workbench: {
        recentTasks: "Recent tasks",
        reviewQuestion: "Review?",
        reviewAnswer: "Answer",
        defaultTaskType: "Task",
        defaultStatus: "Active",
        exploreQuestion: "Explore?",
        exploreAnswer: "Explore answer",
        focusQuestion: "Focus?",
        focusAnswer: "Focus answer",
      },
      scenarios: {},
    },
  }),
}));

vi.mock("@/core/agents/hooks", () => ({
  useAgents: () => ({ agents: [] }),
  useAgent: () => ({ agent: null }),
}));

vi.mock("@/core/skills/hooks", () => ({
  useSkills: () => ({ skills: [] }),
}));

vi.mock("@/core/library", () => ({
  useAgentKnowledgeScope: () => ({ data: null, isError: false }),
}));

vi.mock("@/core/models/hooks", () => ({
  useModels: () => ({ models: [], tokenUsageEnabled: false }),
}));

vi.mock("@/core/scenarios/binding", () => ({
  buildScenarioSubmissionBinding: () => ({
    valid: true,
    context: { mode: "chat" },
  }),
  useScenarioBinding: () => ({
    selectedScenario: "daily",
    selectedPill: null,
    selectedChip: null,
    selectScenario: vi.fn(),
    selectAgent: vi.fn(),
    togglePill: vi.fn(),
    toggleChip: vi.fn(),
    activeBinding: { tags: [], promptTemplate: null },
    resetSelection: vi.fn(),
  }),
}));

vi.mock("@/core/threads/hooks", () => ({
  INFINITE_THREADS_QUERY_KEY_PREFIX: ["threads"],
  useThreadTokenUsage: () => ({ data: null }),
  useThreads: () => ({ data: [] }),
}));

vi.mock("@/core/threads/use-thread-page", () => ({
  useThreadPage: () => ({
    thread: {
      values: {},
      messages: [],
      isLoading: false,
      error: null,
    },
    pendingUsageMessages: [],
    sendMessage: vi.fn(),
    isUploading: false,
    isHistoryLoading: false,
    hasMoreHistory: false,
    loadMoreHistory: vi.fn(),
    isWelcomeMode: false,
    threadMetadata: { data: null },
    branchPending: false,
    turnSubmit: undefined,
    modelControl: {
      request: null,
      busy: false,
      choose: vi.fn(),
    },
    modelChoiceSummary: null,
    prepareModelSubmission: vi.fn(),
    scheduledTaskEvents: { data: [] },
    handleStop: vi.fn(),
    handleRegenerate: vi.fn(),
    handleEditAndRegenerate: vi.fn(),
    handleBranchTurn: vi.fn(),
  }),
}));

vi.mock("@/core/threads/api", () => ({ createThread: vi.fn() }));
vi.mock("@/core/api", () => ({ getAPIClient: vi.fn() }));
vi.mock("@/core/threads/token-usage", () => ({
  threadTokenUsageToTokenUsage: () => null,
  selectContextUsage: () => null,
}));
vi.mock("@/core/threads/utils", () => ({
  pathOfThread: (threadId: string) => `/workspace/chats/${threadId}`,
  projectIdOfThread: () => null,
  textOfMessage: () => "",
  titleOfThread: () => "Untitled",
}));
vi.mock("@/core/messages/human-input", () => ({
  createHumanInputSubmitter: () => vi.fn(),
  hasOpenHumanInputRequest: () => false,
}));
vi.mock("@/core/messages/utils", () => ({
  isHiddenFromUIMessage: () => false,
}));
vi.mock("@/components/workspace/use-active-goal", () => ({
  useActiveGoal: () => ({
    activeGoal: null,
    hasGoal: false,
    goalOutcome: null,
    setLocalGoal: vi.fn(),
  }),
}));
vi.mock("@/env", () => ({
  env: { NEXT_PUBLIC_STATIC_WEBSITE_ONLY: "false" },
}));

vi.mock("@/components/workspace/artifacts", () => ({
  ArtifactTrigger: stub("artifact-trigger"),
}));
vi.mock("@/components/workspace/browser-view", () => ({
  BrowserTrigger: stub("browser-trigger"),
}));
vi.mock("@/components/workspace/context-usage-badge", () => ({
  ContextUsageBadge: stub("context-usage-badge"),
}));
vi.mock("@/components/workspace/export-trigger", () => ({
  ExportTrigger: stub("export-trigger"),
}));
vi.mock("@/components/workspace/goal-status", () => ({
  GoalStatus: stub("goal-status"),
}));
vi.mock("@/components/workspace/input-box", () => ({
  InputBox: stub("input-box"),
}));
vi.mock("@/components/workspace/messages", () => ({
  MessageList: stub("message-list"),
  MESSAGE_LIST_DEFAULT_PADDING_BOTTOM: 24,
}));
vi.mock("@/components/workspace/messages/context", () => ({
  ThreadContext: {
    Provider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  },
}));
vi.mock("@/components/workspace/messages/human-input-card", () => ({
  HumanInputCard: stub("human-input-card"),
}));
vi.mock("@/components/workspace/scenario", () => ({
  ScenarioCascadeBar: stub("scenario-cascade-bar"),
}));
vi.mock("@/components/workspace/scenario/scenario-tabs", () => ({
  ScenarioTabs: stub("scenario-tabs"),
}));
vi.mock("@/components/workspace/sidecar", () => ({
  SidecarProvider: ({ children }: { children: React.ReactNode }) => (
    <>{children}</>
  ),
  SidecarTrigger: stub("sidecar-trigger"),
}));
vi.mock("@/components/workspace/thread-archive-status", () => ({
  ThreadArchiveStatus: () => null,
}));
vi.mock("@/components/workspace/thread-background-tasks", () => ({
  ThreadBackgroundTasks: () => null,
}));
vi.mock("@/components/workspace/thread-extension-actions", () => ({
  ThreadExtensionActions: () => null,
}));
vi.mock("@/components/workspace/thread-scheduled-tasks-link", () => ({
  ThreadScheduledTasksLink: () => null,
}));
vi.mock("@/components/workspace/thread-subagent-batches", () => ({
  ThreadSubagentBatches: () => null,
}));
vi.mock("@/components/workspace/thread-title", () => ({
  ThreadTitle: () => {
    if (state.titleShouldThrow) {
      throw new Error("SECRET_WORKSPACE_CHAT_CHILD_ERROR_SHOULD_NOT_LEAK");
    }
    return <div data-testid="thread-title">Workspace chat title</div>;
  },
}));
vi.mock("@/components/workspace/todo-list", () => ({
  TodoList: stub("todo-list"),
}));
vi.mock("@/components/workspace/token-usage-indicator", () => ({
  TokenUsageIndicator: stub("token-usage-indicator"),
}));
vi.mock("@/components/workspace/welcome", () => ({
  Welcome: () => null,
}));
vi.mock("@/components/workspace/workspace-sidebar-trigger", () => ({
  WorkspaceSidebarTrigger: () => null,
}));

import ChatPage from "@/app/workspace/chats/[thread_id]/page";

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <ChatPage />
      </QueryClientProvider>,
    ),
  };
}

describe("Workspace ChatPage error boundary mount", () => {
  beforeEach(() => {
    state.titleShouldThrow = false;
    state.hookShouldThrow = false;
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  test("renders the workspace chat container when no error occurs", () => {
    renderPage();

    expect(screen.getByTestId("chat-box")).toBeInTheDocument();
    expect(screen.getByTestId("thread-title")).toBeInTheDocument();
    expect(
      screen.queryByTestId("error-boundary-fallback"),
    ).not.toBeInTheDocument();
  });

  test("shows a safe fallback without leaking error details when a child throws", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    state.titleShouldThrow = true;

    renderPage();

    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();
    expect(screen.getByText("Something went wrong")).toBeInTheDocument();
    expect(screen.getByText("Try Again")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(
      "SECRET_WORKSPACE_CHAT_CHILD_ERROR_SHOULD_NOT_LEAK",
    );
  });

  test("shows a safe fallback without leaking error details when a route hook throws before ChatBox mounts", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    state.hookShouldThrow = true;

    renderPage();

    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(
      "SECRET_WORKSPACE_CHAT_HOOK_ERROR_SHOULD_NOT_LEAK",
    );
  });

  test("recovers through the retry button after the error clears", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    state.hookShouldThrow = true;

    const { queryClient, rerender } = renderPage();
    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();

    state.hookShouldThrow = false;
    rerender(
      <QueryClientProvider client={queryClient}>
        <ChatPage />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByTestId("error-boundary-retry"));

    expect(screen.getByTestId("thread-title")).toBeInTheDocument();
    expect(
      screen.queryByTestId("error-boundary-fallback"),
    ).not.toBeInTheDocument();
  });
});
