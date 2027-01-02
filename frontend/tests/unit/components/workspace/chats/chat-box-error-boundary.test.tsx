import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

if (typeof window.matchMedia !== "function") {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }),
  });
}

const state = vi.hoisted(() => ({
  chatChildShouldThrow: false,
  artifactDetailShouldThrow: false,
  artifactsOpen: false,
  selectedArtifact: null as string | null,
  artifacts: [] as string[],
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/workspace/chats/thread-1",
}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    t: { common: { more: "More" } },
  }),
}));

vi.mock("@/env", () => ({
  env: { NEXT_PUBLIC_STATIC_WEBSITE_ONLY: "false" },
}));

vi.mock("@/components/workspace/messages/context", () => ({
  useThread: () => ({
    thread: { values: { artifacts: [] }, messages: [] },
  }),
}));

vi.mock("@/components/workspace/artifacts/artifact-file-detail", () => ({
  ArtifactFileDetail: ({ filepath }: { filepath: string }) => {
    if (state.artifactDetailShouldThrow) {
      throw new Error("SECRET_CHATBOX_ARTIFACT_ERROR_SHOULD_NOT_LEAK");
    }
    return <div data-testid="artifact-detail">{filepath}</div>;
  },
}));

vi.mock("@/components/workspace/artifacts/artifact-file-list", () => ({
  ArtifactFileList: () => <div data-testid="artifact-file-list" />,
}));

vi.mock("@/components/workspace/artifacts/context", () => ({
  useArtifacts: () => ({
    artifacts: state.artifacts,
    open: state.artifactsOpen,
    setOpen: vi.fn(),
    setArtifacts: vi.fn(),
    select: vi.fn(),
    deselect: vi.fn(),
    selectedArtifact: state.selectedArtifact,
  }),
}));

vi.mock("react-resizable-panels", () => ({
  GroupImperativeHandle: {},
  usePanelRef: () => ({ current: null }),
}));

vi.mock("@/components/ui/resizable", () => ({
  ResizablePanelGroup: ({ children }: { children: React.ReactNode }) => (
    <div data-testid="resizable-panel-group">{children}</div>
  ),
  ResizablePanel: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  ResizableHandle: () => <div />,
}));

vi.mock("@/components/ui/button", () => ({
  Button: ({
    children,
    onClick,
    ...props
  }: React.ButtonHTMLAttributes<HTMLButtonElement>) => (
    <button onClick={onClick} {...props}>
      {children}
    </button>
  ),
}));

vi.mock("@/components/ai-elements/conversation", () => ({
  ConversationEmptyState: () => <div data-testid="empty-state" />,
}));

import { ChatBox } from "@/components/workspace/chats/chat-box";

function ThrowingChatChild() {
  if (state.chatChildShouldThrow) {
    throw new Error("SECRET_CHATBOX_CHILD_ERROR_SHOULD_NOT_LEAK");
  }
  return <div data-testid="chat-child">Chat content</div>;
}

describe("ChatBox error boundary mounts", () => {
  beforeEach(() => {
    state.chatChildShouldThrow = false;
    state.artifactDetailShouldThrow = false;
    state.artifactsOpen = false;
    state.selectedArtifact = null;
    state.artifacts = [];
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  test("renders chat children when no error occurs", () => {
    render(
      <ChatBox threadId="thread-1">
        <ThrowingChatChild />
      </ChatBox>,
    );

    expect(screen.getByTestId("chat-child")).toBeInTheDocument();
    expect(
      screen.queryByTestId("error-boundary-fallback"),
    ).not.toBeInTheDocument();
  });

  test("shows a safe fallback without leaking error details when a chat child throws", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    state.chatChildShouldThrow = true;

    render(
      <ChatBox threadId="thread-1">
        <ThrowingChatChild />
      </ChatBox>,
    );

    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();
    expect(screen.getByText("Something went wrong")).toBeInTheDocument();
    expect(screen.getByText("Try Again")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(
      "SECRET_CHATBOX_CHILD_ERROR_SHOULD_NOT_LEAK",
    );
  });

  test("recovers through the retry button after the chat child stops throwing", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    state.chatChildShouldThrow = true;

    const { rerender } = render(
      <ChatBox threadId="thread-1">
        <ThrowingChatChild />
      </ChatBox>,
    );
    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();

    state.chatChildShouldThrow = false;
    rerender(
      <ChatBox threadId="thread-1">
        <ThrowingChatChild />
      </ChatBox>,
    );
    fireEvent.click(screen.getByTestId("error-boundary-retry"));

    expect(screen.getByTestId("chat-child")).toBeInTheDocument();
    expect(
      screen.queryByTestId("error-boundary-fallback"),
    ).not.toBeInTheDocument();
  });

  test("resets the chat boundary when threadId changes", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    state.chatChildShouldThrow = true;

    const { rerender } = render(
      <ChatBox threadId="thread-1">
        <ThrowingChatChild />
      </ChatBox>,
    );
    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();

    state.chatChildShouldThrow = false;
    rerender(
      <ChatBox threadId="thread-2">
        <ThrowingChatChild />
      </ChatBox>,
    );

    expect(screen.getByTestId("chat-child")).toBeInTheDocument();
    expect(
      screen.queryByTestId("error-boundary-fallback"),
    ).not.toBeInTheDocument();
  });

  test("isolates inline ArtifactFileDetail throws to the right panel and recovers on retry", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    state.artifactsOpen = true;
    state.selectedArtifact = "/mnt/user-data/outputs/broken.md";
    state.artifacts = [state.selectedArtifact];
    state.artifactDetailShouldThrow = true;

    const { rerender } = render(
      <ChatBox threadId="thread-1">
        <ThrowingChatChild />
      </ChatBox>,
    );

    // Wait for dynamic ArtifactFileDetail import to settle and trip the panel boundary.
    expect(
      await screen.findByTestId("error-boundary-fallback"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("chat-child")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(
      "SECRET_CHATBOX_ARTIFACT_ERROR_SHOULD_NOT_LEAK",
    );

    state.artifactDetailShouldThrow = false;
    rerender(
      <ChatBox threadId="thread-1">
        <ThrowingChatChild />
      </ChatBox>,
    );
    fireEvent.click(screen.getByTestId("error-boundary-retry"));

    expect(await screen.findByTestId("artifact-detail")).toBeInTheDocument();
    expect(
      screen.queryByTestId("error-boundary-fallback"),
    ).not.toBeInTheDocument();
  });

  test("resets the inline artifact boundary when selectedArtifact changes", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    state.artifactsOpen = true;
    state.selectedArtifact = "/mnt/user-data/outputs/broken.md";
    state.artifacts = [
      "/mnt/user-data/outputs/broken.md",
      "/mnt/user-data/outputs/healthy.md",
    ];
    state.artifactDetailShouldThrow = true;

    const { rerender } = render(
      <ChatBox threadId="thread-1">
        <ThrowingChatChild />
      </ChatBox>,
    );

    expect(
      await screen.findByTestId("error-boundary-fallback"),
    ).toBeInTheDocument();

    state.artifactDetailShouldThrow = false;
    state.selectedArtifact = "/mnt/user-data/outputs/healthy.md";
    rerender(
      <ChatBox threadId="thread-1">
        <ThrowingChatChild />
      </ChatBox>,
    );

    expect(await screen.findByTestId("artifact-detail")).toHaveTextContent(
      "/mnt/user-data/outputs/healthy.md",
    );
    expect(
      screen.queryByTestId("error-boundary-fallback"),
    ).not.toBeInTheDocument();
  });
});
