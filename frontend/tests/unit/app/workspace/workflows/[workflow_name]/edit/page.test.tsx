import {
  render,
  screen,
  cleanup,
  fireEvent,
  waitFor,
  act,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

const {
  mockPush,
  mockMutateAsync,
  mockValidateYaml,
  mockUseWorkflow,
  mockIsPending,
  mockResolvedTheme,
} = vi.hoisted(() => ({
  mockPush: vi.fn(),
  mockMutateAsync: vi.fn(),
  mockValidateYaml: vi.fn().mockReturnValue([]),
  mockUseWorkflow: vi.fn().mockReturnValue({
    workflow: {
      name: "test-workflow",
      version: "1",
      yaml_content: "name: test\nsteps: []",
    },
    isLoading: false,
  }),
  mockIsPending: { value: false },
  mockResolvedTheme: { value: "dark" as string },
}));

const resourceMocks = vi.hoisted(() => ({
  listKnowledgeBasesPreservingLoaded: vi.fn().mockResolvedValue({
    items: [],
    total: 0,
  }),
}));

vi.mock("next/navigation", () => ({
  useParams: () => ({ workflow_name: "test-workflow" }),
  useRouter: () => ({ push: mockPush }),
}));

vi.mock("next-themes", () => ({
  useTheme: () => ({ resolvedTheme: mockResolvedTheme.value }),
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

vi.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({
    user: { id: "user-1", name: "Test User", email: "test@example.com" },
    isAuthenticated: true,
    isLoading: false,
    logout: vi.fn(),
    refreshUser: vi.fn(),
  }),
}));

vi.mock("@/core/i18n/hooks", async () => {
  const { createI18nMock } = await import("../../../../../helpers/i18n");
  return createI18nMock();
});

vi.mock("@/core/workflows", () => ({
  useWorkflow: (...args: any[]) => mockUseWorkflow(...args),
  useUpdateWorkflow: () => ({
    mutateAsync: (...args: any[]) => mockMutateAsync(...args),
    get isPending() {
      return mockIsPending.value;
    },
  }),
}));

vi.mock("@/core/workflows/validate", () => ({
  validateYaml: (...args: any[]) => mockValidateYaml(...args),
}));

vi.mock("@/core/library", () => ({
  usePublishedKnowledgeRevisions: () => ({
    publishedRevisions: {},
    isError: false,
  }),
}));

vi.mock("@/core/resources/api", () => resourceMocks);

vi.mock("@uiw/react-codemirror", () => ({
  __esModule: true,
  default: ({ value, onChange }: any) => (
    <textarea
      data-testid="code-editor"
      value={value}
      onChange={(e: any) => onChange(e.target.value)}
    />
  ),
}));

vi.mock("@codemirror/lang-yaml", () => ({ yaml: () => [] }));
vi.mock("@uiw/codemirror-theme-basic", () => ({ basicLightInit: () => ({}) }));
vi.mock("@uiw/codemirror-theme-monokai", () => ({ monokaiInit: () => ({}) }));

vi.mock("@/components/workspace/workspace-breadcrumb", () => ({
  WorkspaceBreadcrumb: () => <div data-testid="breadcrumb" />,
}));

vi.mock("@/components/ui/alert", () => ({
  Alert: ({ children }: any) => <div data-testid="alert">{children}</div>,
  AlertDescription: ({ children }: any) => <div>{children}</div>,
}));

vi.mock("@/components/ui/button", () => ({
  Button: ({ children, ...props }: any) => (
    <button {...props}>{children}</button>
  ),
}));

import WorkflowEditPage from "@/app/workspace/workflows/[workflow_name]/edit/page";

interface KnowledgeBasesLoadResult {
  items: Array<{ id: string; slug: string; display_name: string }>;
  total: number;
  pageError?: Error;
}

/** Lets a test resolve one request independently of the others in flight. */
function createDeferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("WorkflowEditPage", () => {
  beforeEach(() => {
    resourceMocks.listKnowledgeBasesPreservingLoaded
      .mockReset()
      .mockResolvedValue({ items: [], total: 0 });
    mockUseWorkflow.mockReturnValue({
      workflow: {
        name: "test-workflow",
        version: "1",
        yaml_content: "name: test\nsteps: []",
      },
      isLoading: false,
    });
    mockValidateYaml.mockReturnValue([]);
    mockMutateAsync.mockResolvedValue({});
    mockIsPending.value = false;
  });

  test("renders page title", () => {
    render(<WorkflowEditPage />);
    expect(screen.getByText("Edit")).toBeInTheDocument();
  });

  test("renders workflow name", () => {
    render(<WorkflowEditPage />);
    expect(screen.getByText("test-workflow")).toBeInTheDocument();
  });

  test("renders YAML editor with workflow content", () => {
    render(<WorkflowEditPage />);
    const editor = screen.getByTestId("code-editor");
    expect((editor as HTMLInputElement).value).toBe("name: test\nsteps: []");
  });

  test("renders save button", () => {
    render(<WorkflowEditPage />);
    expect(screen.getByText("Save Changes")).toBeInTheDocument();
  });

  test("renders cancel button", () => {
    render(<WorkflowEditPage />);
    expect(screen.getByText("Cancel")).toBeInTheDocument();
  });

  test("shows loading state", () => {
    mockUseWorkflow.mockReturnValue({ workflow: null, isLoading: true });
    render(<WorkflowEditPage />);
    expect(screen.getByText("Loading...")).toBeInTheDocument();
  });

  test("shows not found state", () => {
    mockUseWorkflow.mockReturnValue({ workflow: null, isLoading: false });
    render(<WorkflowEditPage />);
    expect(screen.getByText("Workflow not found")).toBeInTheDocument();
  });

  test("renders back button in not found state", () => {
    mockUseWorkflow.mockReturnValue({ workflow: null, isLoading: false });
    render(<WorkflowEditPage />);
    expect(screen.getByText("Back to Workflows")).toBeInTheDocument();
  });

  test("navigates to workflows list from not found back button", () => {
    mockUseWorkflow.mockReturnValue({ workflow: null, isLoading: false });
    render(<WorkflowEditPage />);
    fireEvent.click(screen.getByText("Back to Workflows"));
    expect(mockPush).toHaveBeenCalledWith("/workspace/workflows");
  });

  test("renders breadcrumb", () => {
    render(<WorkflowEditPage />);
    expect(screen.getByTestId("breadcrumb")).toBeInTheDocument();
  });

  test("renders YAML editor label", () => {
    render(<WorkflowEditPage />);
    expect(screen.getByText("YAML Editor")).toBeInTheDocument();
  });

  test("navigates back when cancel is clicked", () => {
    render(<WorkflowEditPage />);
    fireEvent.click(screen.getByText("Cancel"));
    expect(mockPush).toHaveBeenCalledWith("/workspace/workflows/test-workflow");
  });

  test("navigates back when back button is clicked", () => {
    render(<WorkflowEditPage />);
    // The back button is the first button rendered (ArrowLeftIcon)
    const buttons = screen.getAllByRole("button");
    // First button is the back button (ghost variant with ArrowLeftIcon)
    fireEvent.click(buttons[0]!);
    expect(mockPush).toHaveBeenCalledWith("/workspace/workflows/test-workflow");
  });

  test("displays validation errors", () => {
    mockValidateYaml.mockReturnValue(["Missing name field", "Invalid YAML"]);

    render(<WorkflowEditPage />);
    const editor = screen.getByTestId("code-editor");
    fireEvent.change(editor, { target: { value: "bad yaml" } });

    expect(screen.getByText("Missing name field")).toBeInTheDocument();
    expect(screen.getByText("Invalid YAML")).toBeInTheDocument();
  });

  test("hides alert when no validation errors", () => {
    mockValidateYaml.mockReturnValue([]);
    render(<WorkflowEditPage />);
    expect(screen.queryByTestId("alert")).not.toBeInTheDocument();
  });

  test("calls updateWorkflow on save", async () => {
    mockValidateYaml.mockReturnValue([]);

    render(<WorkflowEditPage />);
    fireEvent.click(screen.getByText("Save Changes"));

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenCalledWith({
        name: "test-workflow",
        data: { yaml_content: "name: test\nsteps: []", version: 1 },
      });
    });
  });

  test("saves LIVE knowledge base dependencies with a workflow draft", async () => {
    resourceMocks.listKnowledgeBasesPreservingLoaded.mockResolvedValue({
      items: [{ id: "kb-1", slug: "docs", display_name: "Docs" }],
      total: 1,
    });
    mockUseWorkflow.mockReturnValue({
      workflow: {
        name: "test-workflow",
        resource_id: "workflow-1",
        version: "1",
        draft_revision: 2,
        yaml_content: "name: test\nsteps: []",
        knowledge_dependencies: [],
      },
      isLoading: false,
    });

    render(<WorkflowEditPage />);
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Knowledge Bases" }),
      ).toBeInTheDocument(),
    );
    expect(
      screen.queryByRole("checkbox", { name: /Docs/ }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Knowledge Bases" }));
    const checkbox = await waitFor(() =>
      screen.getByRole("checkbox", { name: /Docs/ }),
    );
    fireEvent.click(checkbox);
    fireEvent.click(screen.getByText("Save Changes"));

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenCalledWith({
        name: "test-workflow",
        data: expect.objectContaining({
          knowledge_dependencies: [
            expect.objectContaining({
              resource_id: "kb-1",
              dependency_mode: "live",
            }),
          ],
        }),
      });
    });
  });

  test("navigates to workflow detail after save", async () => {
    mockValidateYaml.mockReturnValue([]);
    mockMutateAsync.mockResolvedValue({});

    render(<WorkflowEditPage />);
    fireEvent.click(screen.getByText("Save Changes"));

    await waitFor(() => {
      expect(mockPush).toHaveBeenCalledWith(
        "/workspace/workflows/test-workflow",
      );
    });
  });

  test("shows error toast when save fails", async () => {
    const { toast } = await import("sonner");
    mockValidateYaml.mockReturnValue([]);
    mockMutateAsync.mockRejectedValue(new Error("Save failed"));

    render(<WorkflowEditPage />);
    fireEvent.click(screen.getByText("Save Changes"));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith("Save failed");
    });
  });

  test("does not save when validation errors exist", async () => {
    mockValidateYaml.mockReturnValue(["Missing name"]);

    render(<WorkflowEditPage />);
    const editor = screen.getByTestId("code-editor");
    fireEvent.change(editor, { target: { value: "bad" } });

    expect(mockMutateAsync).not.toHaveBeenCalled();
  });

  test("not found state does not render loading", () => {
    mockUseWorkflow.mockReturnValue({ workflow: null, isLoading: false });
    render(<WorkflowEditPage />);
    expect(screen.queryByText("Loading...")).not.toBeInTheDocument();
  });

  test("loading state does not render not found", () => {
    mockUseWorkflow.mockReturnValue({ workflow: null, isLoading: true });
    render(<WorkflowEditPage />);
    expect(screen.queryByText("Workflow not found")).not.toBeInTheDocument();
  });

  test("shows error toast when save fails with non-Error throw", async () => {
    const { toast } = await import("sonner");
    mockValidateYaml.mockReturnValue([]);
    mockMutateAsync.mockRejectedValue("raw string error");

    render(<WorkflowEditPage />);
    fireEvent.click(screen.getByText("Save Changes"));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith("raw string error");
    });
  });

  test("shows Saving... text when update is pending", () => {
    mockIsPending.value = true;
    render(<WorkflowEditPage />);
    expect(screen.getByText("Saving...")).toBeInTheDocument();
  });

  test("handleSave returns early when validation errors exist (line 64)", async () => {
    mockValidateYaml.mockReturnValue(["Missing name field"]);

    render(<WorkflowEditPage />);
    fireEvent.click(screen.getByText("Save Changes"));

    // mutateAsync should NOT be called because validation errors cause early return
    await waitFor(() => {
      expect(mockMutateAsync).not.toHaveBeenCalled();
    });
  });

  test("renders with light theme (line 165)", () => {
    mockResolvedTheme.value = "light";
    render(<WorkflowEditPage />);
    expect(screen.getByText("Edit")).toBeInTheDocument();
    mockResolvedTheme.value = "dark";
  });

  test("keeps loaded knowledge bases and prompts retry when a later page fails", async () => {
    resourceMocks.listKnowledgeBasesPreservingLoaded.mockResolvedValue({
      items: [{ id: "kb-1", slug: "docs", display_name: "Docs" }],
      total: 2,
      pageError: new Error("page two failed"),
    });
    mockUseWorkflow.mockReturnValue({
      workflow: {
        name: "test-workflow",
        resource_id: "workflow-1",
        version: "1",
        draft_revision: 2,
        yaml_content: "name: test\nsteps: []",
        knowledge_dependencies: [
          {
            resource_id: "kb-1",
            dependency_mode: "live",
            revision_id: null,
            required: true,
            purpose: null,
          },
        ],
      },
      isLoading: false,
    });

    render(<WorkflowEditPage />);

    // The partially loaded knowledge base stays available instead of
    // being cleared by the failed follow-up page.
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Knowledge Bases" }),
      ).toBeInTheDocument(),
    );
    // A retryable prompt is shown instead of a silent empty list.
    expect(
      screen.getByText("Knowledge bases could not be loaded. You can retry."),
    ).toBeInTheDocument();

    // The existing selection is preserved, not cleared.
    fireEvent.click(screen.getByRole("button", { name: "Knowledge Bases" }));
    const checkbox = await waitFor(() =>
      screen.getByRole("checkbox", { name: /Docs/ }),
    );
    expect(checkbox).toBeChecked();
  });

  test("retries the knowledge base load and clears the prompt on success", async () => {
    resourceMocks.listKnowledgeBasesPreservingLoaded
      .mockResolvedValueOnce({
        items: [{ id: "kb-1", slug: "docs", display_name: "Docs" }],
        total: 2,
        pageError: new Error("page two failed"),
      })
      .mockResolvedValueOnce({
        items: [
          { id: "kb-1", slug: "docs", display_name: "Docs" },
          { id: "kb-2", slug: "wiki", display_name: "Wiki" },
        ],
        total: 2,
      });

    render(<WorkflowEditPage />);
    await waitFor(() =>
      expect(
        screen.getByText("Knowledge bases could not be loaded. You can retry."),
      ).toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await waitFor(() =>
      expect(
        resourceMocks.listKnowledgeBasesPreservingLoaded,
      ).toHaveBeenCalledTimes(2),
    );
    await waitFor(() =>
      expect(
        screen.queryByText(
          "Knowledge bases could not be loaded. You can retry.",
        ),
      ).not.toBeInTheDocument(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Knowledge Bases" }));
    expect(
      await waitFor(() => screen.getByRole("checkbox", { name: /Wiki/ })),
    ).toBeInTheDocument();
  });

  test("prompts retry when the first knowledge base page fails", async () => {
    resourceMocks.listKnowledgeBasesPreservingLoaded.mockRejectedValue(
      new Error("backend down"),
    );

    render(<WorkflowEditPage />);

    await waitFor(() =>
      expect(
        screen.getByText("Knowledge bases could not be loaded. You can retry."),
      ).toBeInTheDocument(),
    );
    // Without any loaded option the knowledge base button stays hidden,
    // but the retry prompt keeps the failure recoverable.
    expect(
      screen.queryByRole("button", { name: "Knowledge Bases" }),
    ).not.toBeInTheDocument();
  });

  test("a retry that fails on an earlier page keeps the larger already-loaded list", async () => {
    const firstPartial = Array.from({ length: 400 }, (_, index) => ({
      id: `kb-${index}`,
      slug: `kb-${index}`,
      display_name: `KnowledgeBase ${index}`,
    }));
    resourceMocks.listKnowledgeBasesPreservingLoaded
      .mockResolvedValueOnce({
        items: firstPartial,
        total: 600,
        pageError: new Error("page three failed"),
      })
      .mockResolvedValueOnce({
        // The retry fails on an earlier boundary and returns a smaller subset.
        items: firstPartial.slice(0, 200),
        total: 600,
        pageError: new Error("page two failed"),
      });
    mockUseWorkflow.mockReturnValue({
      workflow: {
        name: "test-workflow",
        resource_id: "workflow-1",
        version: "1",
        draft_revision: 2,
        yaml_content: "name: test\nsteps: []",
        knowledge_dependencies: [
          {
            resource_id: "kb-300",
            dependency_mode: "live",
            revision_id: null,
            required: true,
            purpose: null,
          },
        ],
      },
      isLoading: false,
    });

    render(<WorkflowEditPage />);
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Knowledge Bases" }),
      ).toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() =>
      expect(
        resourceMocks.listKnowledgeBasesPreservingLoaded,
      ).toHaveBeenCalledTimes(2),
    );

    // The smaller partial retry result must not shrink the loaded list.
    fireEvent.click(screen.getByRole("button", { name: "Knowledge Bases" }));
    const checkboxes = await waitFor(() => screen.getAllByRole("checkbox"));
    expect(checkboxes).toHaveLength(400);
    // The selection from the range the retry lost stays visible and checked.
    expect(
      screen.getByRole("checkbox", { name: /KnowledgeBase 300/ }),
    ).toBeChecked();
    // The retry prompt remains after a partial retry.
    expect(
      screen.getByText("Knowledge bases could not be loaded. You can retry."),
    ).toBeInTheDocument();
  });

  test("an out-of-order older retry result cannot overwrite the newest one", async () => {
    const kb = (index: number) => ({
      id: `kb-${index}`,
      slug: `kb-${index}`,
      display_name: `KnowledgeBase ${index}`,
    });
    const latePartial = createDeferred<KnowledgeBasesLoadResult>();
    const newerFull = createDeferred<KnowledgeBasesLoadResult>();
    resourceMocks.listKnowledgeBasesPreservingLoaded
      .mockResolvedValueOnce({
        items: [kb(1)],
        total: 3,
        pageError: new Error("page two failed"),
      })
      .mockResolvedValueOnce(latePartial.promise)
      .mockResolvedValueOnce(newerFull.promise);

    render(<WorkflowEditPage />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument(),
    );

    // Two rapid retries are both in flight at the same time.
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(
      resourceMocks.listKnowledgeBasesPreservingLoaded,
    ).toHaveBeenCalledTimes(3);

    // The newer request resolves first with the complete list ...
    newerFull.resolve({ items: [kb(1), kb(2), kb(3)], total: 3 });
    await waitFor(() =>
      expect(
        screen.queryByText(
          "Knowledge bases could not be loaded. You can retry.",
        ),
      ).not.toBeInTheDocument(),
    );

    // ... and the older request lands afterwards with a partial failure.
    await act(async () => {
      latePartial.resolve({
        items: [kb(1)],
        total: 3,
        pageError: new Error("page two failed again"),
      });
    });

    // The stale result must not re-show the prompt or shrink the list.
    expect(
      screen.queryByText("Knowledge bases could not be loaded. You can retry."),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Knowledge Bases" }));
    const checkboxes = await waitFor(() => screen.getAllByRole("checkbox"));
    expect(checkboxes).toHaveLength(3);
  });
});
