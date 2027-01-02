import { afterEach, beforeEach, describe, expect, it, rs } from "@rstest/core";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

const state = rs.hoisted(() => ({
  shouldThrow: false,
  previewShouldThrow: false,
}));

rs.mock("@/core/artifacts/hooks", () => ({
  useStandaloneArtifactContent: () => {
    if (state.shouldThrow) {
      throw new Error("SECRET_ARTIFACT_ERROR_SHOULD_NOT_LEAK");
    }
    return {
      content: "# Quarterly report",
      url: "/api/artifacts/report.md",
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
  ArtifactFilePreview: () => {
    if (state.previewShouldThrow) {
      throw new Error("SECRET_PREVIEW_ERROR_SHOULD_NOT_LEAK");
    }
    return <div data-testid="artifact-preview">preview</div>;
  },
}));

rs.mock("@/core/artifacts/preview", () => ({
  getTabularDelimiter: () => null,
}));

rs.mock("@/core/artifacts/utils", () => ({
  urlOfArtifact: () => "/api/artifacts/report.md",
}));

rs.mock("@/core/artifacts/viewer", () => ({
  resolveStoredArtifactLanguage: () => "markdown",
}));

rs.mock("@/core/utils/files", () => ({
  getFileIcon: () => "",
  getFileName: (filepath: string) => filepath.split("/").pop() ?? filepath,
}));

import { ArtifactViewer } from "@/components/workspace/artifacts/artifact-viewer";
import { I18nProvider } from "@/core/i18n/context";

const filepath = "/mnt/user-data/outputs/report.md";
const threadId = "7cfa5f8f-a2f8-47ad-acbd-da7137baf990";

function renderViewer() {
  return render(
    <I18nProvider initialLocale="en-US">
      <ArtifactViewer filepath={filepath} threadId={threadId} />
    </I18nProvider>,
  );
}

describe("ArtifactViewer error boundary mount", () => {
  beforeEach(() => {
    state.shouldThrow = false;
    state.previewShouldThrow = false;
  });

  afterEach(() => {
    cleanup();
  });

  it("renders the artifact preview when no error occurs", () => {
    renderViewer();
    expect(screen.getByTestId("artifact-preview")).toBeInTheDocument();
    expect(screen.queryByTestId("error-boundary-fallback")).toBeNull();
  });

  it("shows a safe fallback without leaking error details when a child throws", () => {
    rs.spyOn(console, "error").mockImplementation(() => undefined);
    state.previewShouldThrow = true;

    renderViewer();

    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();
    expect(screen.getByText("Something went wrong")).toBeInTheDocument();
    expect(screen.getByText("Try Again")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(
      "SECRET_PREVIEW_ERROR_SHOULD_NOT_LEAK",
    );
  });

  it("shows a safe fallback when the content hook throws", () => {
    rs.spyOn(console, "error").mockImplementation(() => undefined);
    state.shouldThrow = true;

    renderViewer();

    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(
      "SECRET_ARTIFACT_ERROR_SHOULD_NOT_LEAK",
    );
  });

  it("recovers through the retry button after the child stops throwing", () => {
    rs.spyOn(console, "error").mockImplementation(() => undefined);
    state.previewShouldThrow = true;

    const { rerender } = renderViewer();
    expect(screen.getByTestId("error-boundary-fallback")).toBeInTheDocument();

    state.previewShouldThrow = false;
    rerender(
      <I18nProvider initialLocale="en-US">
        <ArtifactViewer filepath={filepath} threadId={threadId} />
      </I18nProvider>,
    );
    fireEvent.click(screen.getByTestId("error-boundary-retry"));

    expect(screen.getByTestId("artifact-preview")).toBeInTheDocument();
    expect(screen.queryByTestId("error-boundary-fallback")).toBeNull();
  });
});
