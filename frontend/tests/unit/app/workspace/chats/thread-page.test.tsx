import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { SidebarProvider } from "@/components/ui/sidebar";
const showcaseMocks = vi.hoisted(() => ({
  chat: {
    threadId: "test-thread-id",
    setThreadId: vi.fn(),
    isNewThread: false,
    setIsNewThread: vi.fn(),
    isMock: false,
  },
  tokenUsageEnabled: false,
  scopeSelectionEnabled: false,
  sendMessage: vi.fn(async (...args: any[]) => {
    args[3]?.onSent?.();
  }),
  tokenUsageCalls: [] as unknown[][],
  lastMessageListProps: { current: null as unknown },
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({}),
  usePathname: () => "/workspace/chats/new",
  useRouter: () => ({
    push: vi.fn(),
    replace: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
    refresh: vi.fn(),
    prefetch: vi.fn(),
  }),
}));

vi.mock("@/styles/globals.css", () => ({}));
vi.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({
    user: {
      id: "user-1",
      email: "user@example.test",
      system_role: "super_admin",
      needs_setup: false,
      oauth_provider: null,
      permissions: null,
    },
    isAuthenticated: true,
    isLoading: false,
  }),
}));
vi.mock("@/core/threads/use-mark-open-thread-read", () => ({
  useMarkOpenThreadRead: () => vi.fn(),
}));
vi.mock("@/core/scheduled-tasks/events", () => ({
  useThreadScheduledTaskEvents: () => ({ data: [] }),
}));
vi.mock("@/core/scheduled-tasks/hooks", () => ({
  useScheduleToolResultRefresh: () => undefined,
}));
vi.mock("@/core/models/use-model-control", () => ({
  useModelControl: () => ({
    choice: null,
    setChoice: vi.fn(),
    clear: vi.fn(),
    prepare: vi.fn().mockResolvedValue(null),
    busy: false,
    summary: "",
  }),
}));
vi.mock("@/core/features", () => ({
  useBrowserControlEnabled: () => ({ enabled: false, isLoading: false }),
  useKnowledgeBaseEnabled: () => ({
    scopeSelectionEnabled: showcaseMocks.scopeSelectionEnabled,
    isLoading: false,
  }),
  useKnowledgeCapability: () => ({
    enabled: false,
    providerAvailable: false,
    workerRunning: false,
    maxFileSize: 0,
    supportedExtensions: [],
    isLoading: false,
    error: null,
  }),
  useMcpTasksEnabled: () => ({ enabled: false, isLoading: false }),
  useSubagentBatchesCapability: () => ({
    repositoryAvailable: false,
    workerRunning: false,
    maxRunning: 0,
    isLoading: false,
  }),
  useConversationReferencesCapability: () => ({
    enabled: false,
    maxReferences: 0,
    isLoading: false,
    isSuccess: false,
    error: null,
    refetch: vi.fn(),
  }),
  useScheduledTasksFeature: () => ({
    available: false,
    running: false,
    toolEnabled: false,
    groupNotifications: false,
    minIntervalSeconds: 60,
    isLoading: false,
  }),
  useThreadActivityFeature: () => ({ available: false, isLoading: false }),
}));
vi.mock("katex/dist/katex.min.css", () => ({}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    locale: "en",
    t: {
      common: {
        loading: "Loading...",
        notAvailableInDemoMode: "Not available in demo mode",
      },
      chats: { searchChats: "Search chats..." },
      sidebar: { scheduledTasks: "Scheduled tasks" },
      inputBox: {
        createSkillPrompt: "Create a skill",
      },
      projects: { projectUnavailable: "会话创建失败，请稍后重试" },
      scenarios: {
        daily: "Daily Office",
        creative: "Creative Design",
        professional: "Professional Tasks",
      },
    },
  }),
}));

vi.mock("@/core/threads/hooks", () => ({
  useThreadStream: () => ({
    thread: {
      values: {},
      messages: [],
      isLoading: false,
      error: null,
      stop: vi.fn(),
    },
    pendingUsageMessages: [],
    sendMessage: showcaseMocks.sendMessage,
    isUploading: false,
    isHistoryLoading: false,
    hasMoreHistory: false,
    loadMoreHistory: vi.fn(),
  }),
  useThreadTokenUsage: (...args: unknown[]) => {
    showcaseMocks.tokenUsageCalls.push(args);
    return { data: null };
  },
  useThreads: () => ({ data: [] }),
  useThreadMetadata: () => ({ data: null }),
  useBranchThread: () => ({ mutate: vi.fn() }),
}));

vi.mock("@/components/workspace/chats", () => ({
  ChatBox: ({ children, threadId }: any) => (
    <div data-testid="chat-box" data-thread-id={threadId}>
      {children}
    </div>
  ),
  useSpecificChatMode: () => {},
  useThreadChat: () => showcaseMocks.chat,
}));

vi.mock("@/components/workspace/thread-scheduled-tasks-link", () => ({
  ThreadScheduledTasksLink: ({ threadId }: { threadId: string }) => (
    <div data-testid="scheduled-tasks-entry" data-thread-id={threadId} />
  ),
}));

vi.mock("@/components/workspace/messages", () => ({
  MessageList: (props: any) => {
    showcaseMocks.lastMessageListProps.current = props;
    return <div data-testid="message-list" />;
  },
  MESSAGE_LIST_DEFAULT_PADDING_BOTTOM: 96,
}));

vi.mock("../../../../../src/components/workspace/chats/chat-box", () => ({
  ChatBox: ({ children }: any) => (
    <div data-testid="showcase-chat-box">{children}</div>
  ),
}));
vi.mock("../../../../../src/components/workspace/chats/use-chat-mode", () => ({
  useSpecificChatMode: () => {},
}));
vi.mock(
  "../../../../../src/components/workspace/chats/use-thread-chat",
  () => ({ useThreadChat: () => showcaseMocks.chat }),
);
vi.mock("@/components/workspace/knowledge-scope-selector", () => ({
  KnowledgeScopeSelector: () => null,
}));
vi.mock("@/components/workspace/sidecar", () => ({
  SidecarProvider: ({ children }: any) => <div>{children}</div>,
  SidecarTrigger: () => null,
}));
vi.mock("@/components/workspace/thread-archive-status", () => ({
  ThreadArchiveStatus: () => null,
}));
vi.mock("@/components/workspace/thread-background-tasks", () => ({
  ThreadBackgroundTasks: () => null,
}));

vi.mock("@/components/workspace/messages/context", () => ({
  ThreadContext: {
    Provider: ({ children }: any) => (
      <div data-testid="thread-context">{children}</div>
    ),
  },
  useThread: () => ({
    thread: {
      messages: [],
      isLoading: false,
      isThreadLoading: false,
      values: {},
    },
    isMock: false,
  }),
}));

vi.mock("@/components/workspace/thread-title", () => ({
  ThreadTitle: () => <div data-testid="thread-title" />,
}));

vi.mock("@/components/workspace/todo-list", () => ({
  TodoList: () => <div data-testid="todo-list" />,
}));

vi.mock("@/components/workspace/thread-subagent-batches", () => ({
  ThreadSubagentBatches: () => <div data-testid="thread-subagent-batches" />,
}));

vi.mock("@/components/workspace/context-usage-badge", () => ({
  ContextUsageBadge: () => <div data-testid="context-usage-badge" />,
}));

vi.mock("@/components/workspace/token-usage-indicator", () => ({
  TokenUsageIndicator: () => <div data-testid="token-usage-indicator" />,
}));

vi.mock("@/components/workspace/welcome", () => ({
  Welcome: () => <div data-testid="welcome" />,
}));

vi.mock("@/components/workspace/input-box", () => ({
  InputBox: () => <div data-testid="input-box" />,
}));

vi.mock("@/components/workspace/export-trigger", () => ({
  ExportTrigger: () => <div data-testid="export-trigger" />,
}));

vi.mock("@/components/workspace/artifacts", () => ({
  ArtifactTrigger: () => <div data-testid="artifact-trigger" />,
}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    locale: "en",
    t: {
      common: {
        loading: "Loading...",
        notAvailableInDemoMode: "Not available in demo mode",
      },
      inputBox: {
        createSkillPrompt: "Create a skill",
      },
      sidebar: { scheduledTasks: "Scheduled tasks" },
      projects: { projectUnavailable: "会话创建失败，请稍后重试" },
      scenarios: {
        daily: "Daily Office",
        creative: "Creative Design",
        professional: "Professional Tasks",
      },
    },
  }),
}));

vi.mock("@/core/models/hooks", () => ({
  useModels: () => ({
    models: [],
    tokenUsageEnabled: showcaseMocks.tokenUsageEnabled,
  }),
}));

vi.mock("@/core/agents/hooks", () => ({
  useAgents: () => ({ agents: [] }),
  useAgent: () => ({ agent: null }),
}));

vi.mock("@/core/skills/hooks", () => ({
  useSkills: () => ({ skills: [], isLoading: false, error: null }),
}));

vi.mock("@/core/notification/hooks", () => ({
  useNotification: () => ({
    showNotification: vi.fn(),
  }),
}));

vi.mock("@/core/settings", () => ({
  useLocalSettings: () => [{ tokenUsage: { inlineMode: "off" } }, vi.fn()],
  useThreadSettings: () => [{ context: { mode: "chat" } }, vi.fn()],
}));

vi.mock("@/core/threads/token-usage", () => ({
  threadTokenUsageToTokenUsage: () => null,
  selectContextUsage: () => null,
}));

vi.mock("@/core/threads/utils", async (importOriginal) => ({
  // Keep the real isThreadArchived: the page header mounts the archive
  // status component, which reads it from this module.
  ...(await importOriginal<typeof import("@/core/threads/utils")>()),
  textOfMessage: () => "",
  pathOfThread: (thread: string | { thread_id: string }) =>
    `/workspace/chats/${typeof thread === "string" ? thread : thread.thread_id}`,
}));

vi.mock("@/env", () => ({
  env: {
    NEXT_PUBLIC_STATIC_WEBSITE_ONLY: "false",
  },
}));

vi.mock("@/lib/utils", () => ({
  cn: (...args: any[]) => args.filter(Boolean).join(" "),
}));

vi.mock("@/components/ai-elements/prompt-input", () => ({
  PromptInputMessage: {},
  usePromptInputController: () => ({
    textInput: { setInput: vi.fn() },
  }),
}));

import ChatPage from "@/app/workspace/chats/[thread_id]/page";
import ShowcaseChatPage from "@/components/workspace/chats/chat-page";

// jsdom has no matchMedia; the workspace sidebar's useIsMobile hook needs it.
vi.stubGlobal("matchMedia", (query: string) => ({
  matches: false,
  media: query,
  onchange: null,
  addEventListener: vi.fn(),
  removeEventListener: vi.fn(),
  addListener: vi.fn(),
  removeListener: vi.fn(),
  dispatchEvent: vi.fn(),
}));

// ChatPage reads feature flags through react-query; provide a client.
function renderWithProviders(ui: React.ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  // The page header renders a SidebarTrigger, which requires the sidebar
  // context (the workspace layout provides it in the real app).
  return render(
    <SidebarProvider>
      <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>
    </SidebarProvider>,
  );
}

afterEach(() => {
  vi.clearAllMocks();
});

describe("ChatPage", () => {
  test("renders chat box", () => {
    renderWithProviders(<ChatPage />);
    expect(screen.getByTestId("chat-box")).toBeInTheDocument();
    expect(screen.getByTestId("scheduled-tasks-entry")).toHaveAttribute(
      "data-thread-id",
      "test-thread-id",
    );
  });

  test("passes threadId to chat box", () => {
    renderWithProviders(<ChatPage />);
    const chatBox = screen.getByTestId("chat-box");
    expect(chatBox).toHaveAttribute("data-thread-id", "test-thread-id");
  });

  test("renders message list", () => {
    renderWithProviders(<ChatPage />);
    expect(screen.getByTestId("message-list")).toBeInTheDocument();
  });

  test("renders thread title", () => {
    renderWithProviders(<ChatPage />);
    expect(screen.getByTestId("thread-title")).toBeInTheDocument();
  });

  test("renders context usage badge placeholder when token usage is disabled", () => {
    renderWithProviders(<ChatPage />);
    expect(screen.getByTestId("context-usage-badge")).toBeInTheDocument();
  });

  test("renders export trigger", () => {
    renderWithProviders(<ChatPage />);
    expect(screen.getByTestId("export-trigger")).toBeInTheDocument();
  });

  test("renders artifact trigger", () => {
    renderWithProviders(<ChatPage />);
    expect(screen.getByTestId("artifact-trigger")).toBeInTheDocument();
  });

  test("mounts InputBox after mount effect", () => {
    renderWithProviders(<ChatPage />);
    expect(screen.getByTestId("input-box")).toBeInTheDocument();
  });

  test("wraps content in thread context provider", () => {
    renderWithProviders(<ChatPage />);
    expect(screen.getByTestId("thread-context")).toBeInTheDocument();
  });
});

describe("Showcase ChatPage", () => {
  beforeEach(() => {
    showcaseMocks.chat = {
      ...showcaseMocks.chat,
      threadId: "showcase-thread",
      setThreadId: vi.fn(),
      setIsNewThread: vi.fn(),
    };
    showcaseMocks.tokenUsageEnabled = false;
    showcaseMocks.scopeSelectionEnabled = false;
    showcaseMocks.tokenUsageCalls.length = 0;
  });

  test("keeps useThreadTokenUsage disabled when token usage is disabled, even when not mock", () => {
    renderWithProviders(<ShowcaseChatPage />);
    const lastCall = showcaseMocks.tokenUsageCalls.at(-1);
    expect(lastCall?.[1]).toEqual({ enabled: false });
  });

  test("HumanInputCard reply sends hidden human_input_response with knowledge_scope", async () => {
    showcaseMocks.scopeSelectionEnabled = true;
    renderWithProviders(<ShowcaseChatPage />);
    const handler = (showcaseMocks.lastMessageListProps.current as any)
      ?.onSubmitHumanInput;
    const request = {
      version: 1,
      kind: "human_input_request",
      source: "ask_clarification",
      request_id: "req-1",
      question: "Which?",
      input_mode: "free_text",
    };
    const response = {
      version: 1,
      kind: "human_input_response",
      source: "user",
      request_id: "req-1",
      response_kind: "text",
      value: "yes",
    };
    await act(async () => {
      await handler(request, response);
    });
    const [threadId, , extraContext, options] =
      showcaseMocks.sendMessage.mock.calls[0]!;
    expect(threadId).toBe("showcase-thread");
    expect(extraContext).toEqual({});
    expect(options.additionalKwargs).toMatchObject({
      hide_from_ui: true,
      human_input_response: response,
      knowledge_scope: { version: 1, mode: "all" },
    });
  });
});
