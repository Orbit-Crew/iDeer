import { afterEach, beforeEach, describe, expect, it, rs } from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

const state = rs.hoisted(() => ({
  shouldThrow: false,
  previewShouldThrow: false,
}));

rs.mock("@/core/artifacts/hooks", () => ({
  useArtifactContent: () => {
    if (state.shouldThrow) {
      throw new Error("SECRET_INLINE_ARTIFACT_ERROR_SHOULD_NOT_LEAK");
    }
    return {
      content: "# Quarterly report",
      url: "/api/artifacts/report.md",
      sha256: undefined,
      truncated: false,
      previewBytes: 17,
      totalBytes: 17,
      fullContentRequested: false,
      loadFullContent: () => undefined,
      isLoading: false,
      error: null,
    };
  },
}));

rs.mock("@/components/workspace/artifacts/artifact-file-preview", () => ({
  formatArtifactBytes: (bytes: number | undefined) =>
    bytes === undefined ? undefined : `${bytes} bytes`,
  ArtifactDownloadFallback: () => null,
  ArtifactPreviewError: () => null,
  ArtifactFilePreview: () => {
    if (state.previewShouldThrow) {
      throw new Error("SECRET_INLINE_PREVIEW_ERROR_SHOULD_NOT_LEAK");
    }
    return <div data-testid="artifact-preview">preview</div>;
  },
}));

rs.mock("@/components/workspace/code-editor", () => ({
  CodeEditor: () => <div data-testid="code-editor">editor</div>,
}));

rs.mock("@/components/workspace/messages/context", () => ({
  useThread: () => ({
    thread: { isLoading: false, messages: [] },
    isMock: false,
  }),
}));

rs.mock("@/components/workspace/artifacts/context", () => ({
  useArtifacts: () => ({
    artifacts: ["/mnt/user-data/outputs/report.md"],
    setArtifacts: rs.fn(),
    selectedArtifact: "/mnt/user-data/outputs/report.md",
    autoSelect: false,
    select: rs.fn(),
    deselect: rs.fn(),
    open: true,
    autoOpen: false,
    setOpen: rs.fn(),
    drafts: {},
    setDrafts: rs.fn(),
    editingPath: null,
    setEditingPath: rs.fn(),
  }),
}));

rs.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({ user: null }),
}));

rs.mock("@/core/config", () => ({
  getBackendBaseURL: () => "/backend",
}));

rs.mock("@/env", () => ({
  env: { NEXT_PUBLIC_STATIC_WEBSITE_ONLY: "false" },
}));

import { ArtifactFileDetail } from "@/components/workspace/artifacts/artifact-file-detail";
import { I18nProvider } from "@/core/i18n/context";

const filepath = "/mnt/user-data/outputs/report.md";
const otherFilepath = "/mnt/user-data/outputs/other.md";
const threadId = "7cfa5f8f-a2f8-47ad-acbd-da7137baf990";

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return {
    queryClient,
    renderDetail: (nextFilepath = filepath, nextThreadId = threadId) => {
      return render(
        <QueryClientProvider client={queryClient}>
          <I18nProvider initialLocale="en-US">
            <ArtifactFileDetail
              filepath={nextFilepath}
              threadId={nextThreadId}
            />
          </I18nProvider>
        </QueryClientProvider>,
      );
    },
  };
}

describe("ArtifactFileDetail error boundary mount", () => {
  beforeEach(() => {
    state.shouldThrow = false;
    state.previewShouldThrow = false;
  });

  afterEach(() => {
    cleanup();
    rs.restoreAllMocks();
  });

  it("renders the artifact preview when no error occurs", () => {
    const { renderDetail } = createWrapper();
    renderDetail();

    expect(screen.getByTestId("artifact-preview")).toBeInTheDocument();
    expect(screen.queryByTestId("error-boundary-fallback")).toBeNull();
  });

  it("shows a safe fallback without leaking error details when a child throws", () => {
    rs.spyOn(console, "error").mockImplementation(() => undefined);
    state.previewShouldThrow = true;

    const { renderDetail } = createWrapper();
    renderDetail();

    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();
    expect(screen.getByText("Something went wrong")).toBeInTheDocument();
    expect(screen.getByText("Try Again")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(
      "SECRET_INLINE_PREVIEW_ERROR_SHOULD_NOT_LEAK",
    );
  });

  it("shows a safe fallback without leaking error details when the content hook throws", () => {
    rs.spyOn(console, "error").mockImplementation(() => undefined);
    state.shouldThrow = true;

    const { renderDetail } = createWrapper();
    renderDetail();

    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(
      "SECRET_INLINE_ARTIFACT_ERROR_SHOULD_NOT_LEAK",
    );
  });

  it("recovers through the retry button after the child stops throwing", () => {
    rs.spyOn(console, "error").mockImplementation(() => undefined);
    state.previewShouldThrow = true;

    const { queryClient, renderDetail } = createWrapper();
    const { rerender } = renderDetail();
    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();

    state.previewShouldThrow = false;
    rerender(
      <QueryClientProvider client={queryClient}>
        <I18nProvider initialLocale="en-US">
          <ArtifactFileDetail filepath={filepath} threadId={threadId} />
        </I18nProvider>
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByTestId("error-boundary-retry"));

    expect(screen.getByTestId("artifact-preview")).toBeInTheDocument();
    expect(screen.queryByTestId("error-boundary-fallback")).toBeNull();
  });

  it("resets the boundary when filepath changes", () => {
    rs.spyOn(console, "error").mockImplementation(() => undefined);
    state.previewShouldThrow = true;

    const { queryClient, renderDetail } = createWrapper();
    const { rerender } = renderDetail(filepath, threadId);
    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();

    state.previewShouldThrow = false;
    rerender(
      <QueryClientProvider client={queryClient}>
        <I18nProvider initialLocale="en-US">
          <ArtifactFileDetail filepath={otherFilepath} threadId={threadId} />
        </I18nProvider>
      </QueryClientProvider>,
    );

    expect(screen.getByTestId("artifact-preview")).toBeInTheDocument();
    expect(screen.queryByTestId("error-boundary-fallback")).toBeNull();
  });
});
