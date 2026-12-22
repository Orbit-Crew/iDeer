import {
  render,
  screen,
  fireEvent,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

// ---------------------------------------------------------------------------
// Mocks -- declared BEFORE component import (module hoisting order)
// Uses vi.hoisted() for ALL values referenced inside vi.mock() factories.
// ---------------------------------------------------------------------------

const mocks = vi.hoisted(() => ({
  push: vi.fn(),
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  mutateAsync: vi.fn().mockResolvedValue({}),
}));

const resourceMocks = vi.hoisted(() => ({
  listKnowledgeBases: vi.fn().mockResolvedValue([]),
  getResourceDependencies: vi.fn().mockResolvedValue([]),
  listResourceVersions: vi.fn().mockResolvedValue([]),
}));

vi.mock("next/navigation", () => ({
  useParams: () => ({ agent_name: "test-agent" }),
  useRouter: () => ({ push: mocks.push }),
}));

vi.mock("sonner", () => ({
  toast: { success: mocks.toastSuccess, error: mocks.toastError },
}));

const i18nState = vi.hoisted(() => ({
  locale: "en-US" as "en-US" | "zh-CN",
}));

// Full locale mock from tests/unit/helpers/i18n.ts (the real Translations
// objects) so this suite never drifts when translation keys are added; the
// locale stays switchable through i18nState for zh-CN renders.
vi.mock("@/core/i18n/hooks", async () => {
  const { createI18nMock } = await import("../../../../../helpers/i18n");
  const mocksByLocale = {
    "en-US": createI18nMock("en-US"),
    "zh-CN": createI18nMock("zh-CN"),
  };
  return {
    useI18n: () => mocksByLocale[i18nState.locale].useI18n(),
  };
});

// Agent mock state: mutable object referenced by the vi.mock factory.
const agentState = vi.hoisted(() => ({
  agent: {
    name: "test-agent",
    description: "A test agent",
    model: "gpt-4",
    tool_groups: ["bash", "web"],
    skills: ["skill-web-search-id", "skill-code-review-id"],
    soul: "Be helpful",
  } as any,
  isLoading: false as boolean,
}));

vi.mock("@/core/agents", () => ({
  useAgent: vi.fn(() => ({
    agent: agentState.agent,
    isLoading: agentState.isLoading,
    error: null,
  })),
  useUpdateAgent: vi.fn(() => ({
    mutateAsync: mocks.mutateAsync,
    isPending: false,
  })),
}));

vi.mock("@/core/models/hooks", () => ({
  useModels: vi.fn(() => ({
    models: [
      {
        id: "m1",
        model: "gpt-4",
        name: "GPT-4",
        display_name: "GPT-4",
        supports_thinking: true,
        supports_reasoning_effort: true,
      },
      {
        id: "m2",
        model: "claude-3",
        name: "Claude 3",
        display_name: "Claude 3 Opus",
      },
    ],
    tokenUsageEnabled: false,
    isLoading: false,
    error: null,
  })),
}));

const subagentsMocks = vi.hoisted(() => ({
  subagents: [
    {
      name: "reviewer",
      display_name: "Reviewer",
      description: "Reviews code",
      enabled: true,
      conflict: false,
    },
    {
      name: "disabled-agent",
      display_name: "Disabled agent",
      description: "Not selectable",
      enabled: false,
      conflict: false,
    },
  ] as any[],
}));

vi.mock("@/core/subagents", () => ({
  useSubagents: vi.fn(() => ({ subagents: subagentsMocks.subagents })),
}));

const skillsState = vi.hoisted(() => {
  const defaults = (): Array<Record<string, unknown>> => [
    {
      resource_id: "skill-web-search-id",
      slug: "web-search",
      name: "web-search",
      description: "Search the web",
      category: "general",
      license: "MIT",
      enabled: true,
    },
    {
      resource_id: "skill-code-review-id",
      slug: "code-review",
      name: "code-review",
      description: "Review code for issues",
      category: "dev",
      license: "MIT",
      enabled: true,
    },
    {
      resource_id: "skill-no-desc-id",
      slug: "no-desc-skill",
      name: "no-desc-skill",
      description: "",
      category: "misc",
      license: "MIT",
      enabled: true,
    },
  ];
  return {
    defaults,
    skills: defaults(),
    // Catalog query state: the page must fail closed while the catalog is
    // loading or the load failed (H-1 data-loss guard).
    isLoading: false as boolean,
    error: null as Error | null,
  };
});

vi.mock("@/core/skills/hooks", () => ({
  useSkills: vi.fn(() => ({
    skills: skillsState.skills,
    isLoading: skillsState.isLoading,
    error: skillsState.error,
  })),
}));

// Current-user state for owner-preferring skill reference resolution.
const authState = vi.hoisted(() => ({
  user: { id: "user-1" } as { id: string } | null,
}));

vi.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({ user: authState.user }),
}));

vi.mock("@/core/library", () => ({
  usePublishedKnowledgeRevisions: () => ({
    publishedRevisions: {},
    isError: false,
  }),
}));

vi.mock("@/core/resources/api", () => resourceMocks);

vi.mock("@/core/library/api", () => ({
  listKnowledgeRevisions: vi.fn().mockResolvedValue([]),
}));

vi.mock("@/components/workspace/workspace-breadcrumb", () => ({
  WorkspaceBreadcrumb: () => <div data-testid="breadcrumb" />,
}));

vi.mock("@/components/ui/button", () => ({
  Button: ({ children, ...props }: any) => (
    <button {...props}>{children}</button>
  ),
}));

vi.mock("@/components/ui/input", () => ({
  Input: (props: any) => <input {...props} />,
}));

vi.mock("@/components/ui/label", () => ({
  Label: ({ children, ...props }: any) => <label {...props}>{children}</label>,
}));

vi.mock("@/components/ui/select", () => ({
  Select: ({
    children,
    defaultValue,
    disabled,
    onValueChange,
    value,
    ...props
  }: any) => (
    <div
      data-testid="select"
      data-default-value={defaultValue}
      data-disabled={disabled}
      {...props}
    >
      <select
        data-testid="select-input"
        aria-hidden="true"
        role="presentation"
        value={value ?? defaultValue ?? ""}
        disabled={disabled}
        onChange={(event) => onValueChange?.(event.target.value)}
      >
        <option value="private">Private</option>
        <option value="department">Department</option>
        <option value="public">Public</option>
      </select>
    </div>
  ),
  SelectContent: ({ children }: any) => <div>{children}</div>,
  SelectItem: ({ children, value }: any) => (
    <div data-value={value}>{children}</div>
  ),
  SelectTrigger: ({ children }: any) => <div>{children}</div>,
  SelectValue: ({ placeholder }: any) => <span>{placeholder}</span>,
}));

vi.mock("@/components/ui/textarea", () => ({
  Textarea: (props: any) => <textarea {...props} />,
}));

// ---------------------------------------------------------------------------
// Import the component under test AFTER all mocks are set up
// ---------------------------------------------------------------------------

import AgentEditPage from "@/app/workspace/agents/[agent_name]/edit/page";
import { useAgent, useUpdateAgent } from "@/core/agents";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const DEFAULT_AGENT = {
  name: "test-agent",
  description: "A test agent",
  model: "gpt-4",
  tool_groups: ["bash", "web"],
  skills: ["skill-web-search-id", "skill-code-review-id"],
  soul: "Be helpful",
};

/** Find a checkbox by its associated label text (accessible name). */
function getCheckboxByLabel(name: string): HTMLInputElement {
  return screen.getByRole("checkbox", { name });
}

/**
 * Skill checkboxes have accessible names that combine the skill name and
 * description (e.g. "web-search Search the web"). This helper finds them
 * by a partial match on the accessible name.
 */
function getSkillCheckbox(skillName: string): HTMLInputElement {
  const checkboxes = screen.getAllByRole("checkbox");
  const match = checkboxes.find((cb) => {
    const label = cb.closest("label");
    if (!label) return false;
    const nameDiv = label.querySelector(".truncate.type-body.font-medium");
    return nameDiv?.textContent === skillName;
  });
  if (!match) throw new Error(`No checkbox found for skill "${skillName}"`);
  return match as HTMLInputElement;
}

/**
 * Find a missing-skill-reference row by its original reference text. Blank
 * references cannot be located this way; assert them by their status text.
 */
function getMissingSkillReferenceRow(reference: string): HTMLElement {
  const rows = screen.getAllByTestId("missing-skill-reference");
  const row = rows.find((item) => item.textContent?.includes(reference));
  if (!row) {
    throw new Error(`No missing skill reference row found for "${reference}"`);
  }
  return row;
}

/** Get the model select element. */
function getModelSelect(): HTMLSelectElement {
  return screen.getByRole("combobox", { name: "Model" });
}

/** Get the save button element. */
function getSaveButton(): HTMLButtonElement {
  return screen.getByText("Save Changes").closest("button")!;
}

/** Get one of the additional behavior selects by its label text. */
function getSelectByLabel(label: string): HTMLSelectElement {
  return screen.getByRole("combobox", { name: label });
}

// ---------------------------------------------------------------------------
// Setup / teardown
// ---------------------------------------------------------------------------

beforeEach(() => {
  mocks.push.mockClear();
  mocks.toastSuccess.mockClear();
  mocks.toastError.mockClear();
  resourceMocks.listKnowledgeBases.mockReset().mockResolvedValue([]);
  resourceMocks.getResourceDependencies.mockReset().mockResolvedValue([]);
  resourceMocks.listResourceVersions.mockReset().mockResolvedValue([]);

  i18nState.locale = "en-US";
  authState.user = { id: "user-1" };
  skillsState.skills = skillsState.defaults();
  skillsState.isLoading = false;
  skillsState.error = null;

  // Reset agent state to defaults
  agentState.agent = { ...DEFAULT_AGENT };
  agentState.isLoading = false;

  // Reset mockImplementation so the vi.fn reads from agentState at call time
  vi.mocked(useAgent).mockImplementation(() => ({
    agent: agentState.agent,
    isLoading: agentState.isLoading,
    error: null,
  }));

  mocks.mutateAsync = vi.fn().mockResolvedValue({});
  vi.mocked(useUpdateAgent).mockImplementation(
    () =>
      ({
        mutateAsync: mocks.mutateAsync,
        isPending: false,
      }) as unknown as ReturnType<typeof useUpdateAgent>,
  );
});

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe("AgentEditPage", () => {
  // =========================================================================
  // Loading state
  // =========================================================================
  describe("loading state", () => {
    test("renders loading indicator when agent is loading", () => {
      agentState.agent = null;
      agentState.isLoading = true;

      render(<AgentEditPage />);
      expect(screen.getByText("Loading...")).toBeInTheDocument();
    });

    test("does not render form when loading", () => {
      agentState.agent = null;
      agentState.isLoading = true;

      render(<AgentEditPage />);
      expect(screen.queryByText("Edit Agent")).not.toBeInTheDocument();
      expect(screen.queryByText("Save Changes")).not.toBeInTheDocument();
    });
  });

  // =========================================================================
  // Not found state
  // =========================================================================
  describe("not found state", () => {
    test("renders agent not found message", () => {
      agentState.agent = null;

      render(<AgentEditPage />);
      expect(screen.getByText("Agent not found")).toBeInTheDocument();
    });

    test("renders back to gallery button in not found state", () => {
      agentState.agent = null;

      render(<AgentEditPage />);
      expect(screen.getByText("Back to Gallery")).toBeInTheDocument();
    });

    test("navigates to agents gallery when back button clicked in not found state", async () => {
      agentState.agent = null;
      const user = userEvent.setup();

      render(<AgentEditPage />);
      await user.click(screen.getByText("Back to Gallery"));
      expect(mocks.push).toHaveBeenCalledWith("/workspace/agents");
    });

    test("does not render form in not found state", () => {
      agentState.agent = null;

      render(<AgentEditPage />);
      expect(screen.queryByText("Edit Agent")).not.toBeInTheDocument();
    });
  });

  // =========================================================================
  // Page header
  // =========================================================================
  describe("page header", () => {
    test("renders page title", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("Edit Agent")).toBeInTheDocument();
    });

    test("renders agent name below the title", () => {
      render(<AgentEditPage />);
      // Agent name appears in the header paragraph and in the disabled input
      const elements = screen.getAllByText("test-agent");
      expect(elements.length).toBeGreaterThanOrEqual(1);
    });

    test("renders breadcrumb component", () => {
      render(<AgentEditPage />);
      expect(screen.getByTestId("breadcrumb")).toBeInTheDocument();
    });

    test("back button navigates to agent detail page", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      // The back button has variant="ghost" -- it is the only ghost button
      const buttons = screen.getAllByRole("button");
      const backButton = buttons.find(
        (b) => b.getAttribute("variant") === "ghost",
      );
      expect(backButton).toBeInTheDocument();
      await user.click(backButton!);
      expect(mocks.push).toHaveBeenCalledWith("/workspace/agents/test-agent");
    });

    test("cancel button navigates to agent detail page", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.click(screen.getByText("Cancel"));
      expect(mocks.push).toHaveBeenCalledWith("/workspace/agents/test-agent");
    });
  });

  // =========================================================================
  // Save button states
  // =========================================================================
  describe("save button", () => {
    test("renders save button with default text", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("Save Changes")).toBeInTheDocument();
    });

    test("shows saving text when pending", () => {
      vi.mocked(useUpdateAgent).mockImplementation(
        () =>
          ({
            mutateAsync: mocks.mutateAsync,
            isPending: true,
          }) as unknown as ReturnType<typeof useUpdateAgent>,
      );

      render(<AgentEditPage />);
      expect(screen.getByText("Saving...")).toBeInTheDocument();
      expect(screen.queryByText("Save Changes")).not.toBeInTheDocument();
    });

    test("save button is disabled when pending", () => {
      vi.mocked(useUpdateAgent).mockImplementation(
        () =>
          ({
            mutateAsync: mocks.mutateAsync,
            isPending: true,
          }) as unknown as ReturnType<typeof useUpdateAgent>,
      );

      render(<AgentEditPage />);
      const savingBtn = screen.getByText("Saving...").closest("button");
      expect(savingBtn).toBeDisabled();
    });

    test("save button is enabled when not pending", () => {
      render(<AgentEditPage />);
      const saveBtn = screen.getByText("Save Changes").closest("button");
      expect(saveBtn).not.toBeDisabled();
    });
  });

  // =========================================================================
  // Form fields - Name (readonly)
  // =========================================================================
  describe("name field", () => {
    test("renders name input with agent name", () => {
      render(<AgentEditPage />);
      const input = screen.getByDisplayValue("test-agent");
      expect(input).toBeInTheDocument();
    });

    test("name input is disabled", () => {
      render(<AgentEditPage />);
      const input = screen.getByDisplayValue("test-agent");
      expect(input).toBeDisabled();
    });

    test("renders name label", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("Name")).toBeInTheDocument();
    });

    test("renders name cannot be changed hint", () => {
      render(<AgentEditPage />);
      expect(
        screen.getByText("Agent name cannot be changed after creation"),
      ).toBeInTheDocument();
    });
  });

  // =========================================================================
  // Form fields - Description
  // =========================================================================
  describe("description field", () => {
    test("renders description label", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("Description")).toBeInTheDocument();
    });

    test("renders description textarea with agent description", () => {
      render(<AgentEditPage />);
      const textarea = screen.getByPlaceholderText(
        /Describe what this agent does/,
      );
      expect(textarea).toHaveValue("A test agent");
    });

    test("updates description on change", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const textarea = screen.getByPlaceholderText(
        /Describe what this agent does/,
      );
      await user.clear(textarea);
      await user.type(textarea, "New description");
      expect(textarea).toHaveValue("New description");
    });
  });

  // =========================================================================
  // Form fields - Model
  // =========================================================================
  describe("model field", () => {
    test("renders model label", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("Model")).toBeInTheDocument();
    });

    test("renders model select with current model value", async () => {
      render(<AgentEditPage />);
      const select = getModelSelect();
      await waitFor(() => {
        expect(select.value).toBe("gpt-4");
      });
    });

    test("renders default model option", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("Default model")).toBeInTheDocument();
    });

    test("renders all model options from useModels", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("GPT-4")).toBeInTheDocument();
      expect(screen.getByText("Claude 3 Opus")).toBeInTheDocument();
    });

    test("updates model on change", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const select = getModelSelect();
      await user.selectOptions(select, "claude-3");
      expect(select.value).toBe("claude-3");
    });

    test("sets model to empty string when default option selected", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const select = getModelSelect();
      await user.selectOptions(select, "");
      expect(select.value).toBe("");
    });
  });

  // =========================================================================
  // Form fields - Model behavior settings (merged from the DeerFlow
  // expert settings dialog; issue 03)
  // =========================================================================
  describe("model behavior settings", () => {
    test("renders temperature and max tokens inputs", () => {
      render(<AgentEditPage />);
      expect(
        screen.getByRole("spinbutton", { name: "Temperature" }),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("spinbutton", { name: "Max output tokens" }),
      ).toBeInTheDocument();
    });

    test("seeds temperature and max tokens from agent model settings", () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        model_settings: { temperature: 0.5, max_tokens: 1024 },
      };
      render(<AgentEditPage />);
      expect(
        screen.getByRole("spinbutton", { name: "Temperature" }),
      ).toHaveValue(0.5);
      expect(
        screen.getByRole("spinbutton", { name: "Max output tokens" }),
      ).toHaveValue(1024);
    });

    test("renders thinking mode with the inherited value by default", () => {
      render(<AgentEditPage />);
      expect(getSelectByLabel("Thinking mode").value).toBe("__inherit__");
    });

    test("renders subagent access with the allowed list seeded", () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        allowed_subagents: ["reviewer"],
      };
      render(<AgentEditPage />);
      expect(getSelectByLabel("Subagent access").value).toBe("selected");
      const reviewer = getCheckboxByLabel("Reviewer Reviews code");
      expect(reviewer.checked).toBe(true);
    });

    test("hides the thinking mode select when the model does not support it", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      expect(
        screen.getByRole("combobox", { name: "Thinking mode" }),
      ).toBeInTheDocument();
      await user.selectOptions(getModelSelect(), "claude-3");
      expect(
        screen.queryByRole("combobox", { name: "Thinking mode" }),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole("combobox", { name: "Reasoning effort" }),
      ).not.toBeInTheDocument();
    });

    test("saves temperature, max tokens, thinking, effort, and subagents", async () => {
      const user = userEvent.setup();
      agentState.agent = {
        ...DEFAULT_AGENT,
        allowed_subagents: null,
      };
      render(<AgentEditPage />);

      await user.type(
        screen.getByRole("spinbutton", { name: "Temperature" }),
        "0.7",
      );
      await user.clear(
        screen.getByRole("spinbutton", { name: "Max output tokens" }),
      );
      await user.type(
        screen.getByRole("spinbutton", { name: "Max output tokens" }),
        "2048",
      );
      await user.selectOptions(getSelectByLabel("Thinking mode"), "off");
      await user.selectOptions(getSelectByLabel("Reasoning effort"), "high");
      await user.selectOptions(getSelectByLabel("Subagent access"), "none");
      await user.click(screen.getByText("Save Changes"));

      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalled();
      });
      const request = mocks.mutateAsync.mock.calls[0]![0].request;
      expect(request.model_settings).toEqual({
        temperature: 0.7,
        max_tokens: 2048,
      });
      expect(request.thinking_enabled).toBe(false);
      expect(request.reasoning_effort).toBe("high");
      expect(request.allowed_subagents).toEqual([]);
    });

    test("rejects an out-of-range temperature without saving", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.type(
        screen.getByRole("spinbutton", { name: "Temperature" }),
        "5",
      );
      await user.click(screen.getByText("Save Changes"));

      expect(mocks.toastError).toHaveBeenCalled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });
  });

  // =========================================================================
  // Form fields - Visibility
  // =========================================================================
  describe("visibility field", () => {
    test("renders visibility label", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("Visibility")).toBeInTheDocument();
    });

    test("renders visibility select as enabled", () => {
      render(<AgentEditPage />);
      const select = screen.getByTestId("select");
      expect(select).not.toHaveAttribute("data-disabled");
    });

    test("shows agent visibility from mock data", () => {
      render(<AgentEditPage />);
      const select = screen.getByTestId("select");
      expect(select).toBeInTheDocument();
    });

    test("renders visibility options", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("Private")).toBeInTheDocument();
      expect(screen.getByText("Department")).toBeInTheDocument();
      expect(screen.getByText("Public")).toBeInTheDocument();
    });

    test("renders visibility application hint", () => {
      render(<AgentEditPage />);
      expect(
        screen.getByText(
          "Visibility changes require an application submission",
        ),
      ).toBeInTheDocument();
    });

    test("keeps the edit page open when the application prompt is dismissed", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      fireEvent.change(screen.getByTestId("select-input"), {
        target: { value: "public" },
      });
      await user.click(screen.getByText("Save Changes"));
      expect(
        screen.getByText("Visibility Change Requires Application"),
      ).toBeInTheDocument();

      await user.click(screen.getByText("Stay on Edit Page"));
      expect(
        screen.queryByText("Visibility Change Requires Application"),
      ).not.toBeInTheDocument();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });

    test("navigates to the detail page from the application prompt", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      fireEvent.change(screen.getByTestId("select-input"), {
        target: { value: "department" },
      });
      await user.click(screen.getByText("Save Changes"));
      await user.click(screen.getByText("Go to Detail Page"));

      expect(mocks.push).toHaveBeenCalledWith("/workspace/agents/test-agent");
    });
  });

  // =========================================================================
  // Form fields - Tool Groups
  // =========================================================================
  describe("tool groups", () => {
    test("renders tool groups label", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("Tool Groups")).toBeInTheDocument();
    });

    test("renders all supported tool groups", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("File reading")).toBeInTheDocument();
      expect(screen.getByText("File writing")).toBeInTheDocument();
      expect(screen.getByText("Shell")).toBeInTheDocument();
      expect(screen.getByText("Web")).toBeInTheDocument();
      expect(screen.getByText("Browser")).toBeInTheDocument();
      expect(screen.getByText("Knowledge base")).toBeInTheDocument();
      expect(screen.getByText("Documents")).toBeInTheDocument();
      expect(screen.getByText("Code evidence")).toBeInTheDocument();
      expect(screen.getByText("Telemetry")).toBeInTheDocument();
      expect(screen.getByText("Fault analysis")).toBeInTheDocument();
      expect(screen.getByText("Enterprise")).toBeInTheDocument();
    });

    test("shows and toggles non-legacy tool groups from agent data", async () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        tool_groups: ["document", "fault-zeroing"],
      };
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const documentCheckbox = getCheckboxByLabel("Documents");
      const faultCheckbox = getCheckboxByLabel("Fault analysis");
      expect(documentCheckbox.checked).toBe(true);
      expect(faultCheckbox.checked).toBe(true);

      await user.click(documentCheckbox);
      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              tool_groups: ["fault-zeroing"],
            }),
          }),
        );
      });
    });

    test("pre-checks tool groups from agent data", () => {
      render(<AgentEditPage />);
      const bashCheckbox = getCheckboxByLabel("Shell");
      const webCheckbox = getCheckboxByLabel("Web");
      expect(bashCheckbox.checked).toBe(true);
      expect(webCheckbox.checked).toBe(true);
    });

    test("unchecks tool groups not in agent data", () => {
      render(<AgentEditPage />);
      const fileReadCheckbox = getCheckboxByLabel("File reading");
      const fileWriteCheckbox = getCheckboxByLabel("File writing");
      const enterpriseCheckbox = getCheckboxByLabel("Enterprise");
      expect(fileReadCheckbox.checked).toBe(false);
      expect(fileWriteCheckbox.checked).toBe(false);
      expect(enterpriseCheckbox.checked).toBe(false);
    });

    test("toggles a tool group on when unchecked", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const fileReadCheckbox = getCheckboxByLabel("File reading");
      expect(fileReadCheckbox.checked).toBe(false);
      await user.click(fileReadCheckbox);
      expect(fileReadCheckbox.checked).toBe(true);
    });

    test("toggles a tool group off when checked", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const bashCheckbox = getCheckboxByLabel("Shell");
      expect(bashCheckbox.checked).toBe(true);
      await user.click(bashCheckbox);
      expect(bashCheckbox.checked).toBe(false);
    });

    test("toggling tool group preserves other selections", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const bashCheckbox = getCheckboxByLabel("Shell");
      const webCheckbox = getCheckboxByLabel("Web");
      const fileReadCheckbox = getCheckboxByLabel("File reading");

      // Add file:read
      await user.click(fileReadCheckbox);
      expect(fileReadCheckbox.checked).toBe(true);
      expect(bashCheckbox.checked).toBe(true);
      expect(webCheckbox.checked).toBe(true);

      // Remove bash
      await user.click(bashCheckbox);
      expect(bashCheckbox.checked).toBe(false);
      expect(webCheckbox.checked).toBe(true);
      expect(fileReadCheckbox.checked).toBe(true);
    });
  });

  // =========================================================================
  // Form fields - Skills
  // =========================================================================
  describe("skills", () => {
    test("renders skills label", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("Skills")).toBeInTheDocument();
    });

    test("renders all skills", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("web-search")).toBeInTheDocument();
      expect(screen.getByText("code-review")).toBeInTheDocument();
      expect(screen.getByText("no-desc-skill")).toBeInTheDocument();
    });

    test("renders skill descriptions when present", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("Search the web")).toBeInTheDocument();
      expect(screen.getByText("Review code for issues")).toBeInTheDocument();
    });

    test("renders presented skill title and description for zh-CN while keeping identity", () => {
      i18nState.locale = "zh-CN";
      skillsState.skills = [
        {
          resource_id: "skill-academic",
          slug: "academic-paper-review",
          name: "学术论文评审",
          description: "Raw description",
          category: "public",
          license: "MIT",
          enabled: true,
          editable: true,
        },
      ];

      render(<AgentEditPage />);

      expect(screen.getByText("学术论文审阅")).toBeInTheDocument();
      expect(
        screen.getByText(
          "评审上传的论文 PDF，检查方法、贡献、文献定位并生成结构化审稿意见。",
        ),
      ).toBeInTheDocument();
      expect(screen.queryByText("Raw description")).not.toBeInTheDocument();
      expect(
        screen.getByRole("checkbox", { name: /学术论文审阅/ }),
      ).toBeInTheDocument();
    });

    test("does not render description div for skill with empty description", () => {
      render(<AgentEditPage />);
      const noDescSkillSection = screen
        .getByText("no-desc-skill")
        .closest("label");
      expect(noDescSkillSection).toBeInTheDocument();
      // skill.description is "" which is falsy, so the description div is not rendered
      const descDiv = noDescSkillSection!.querySelector(
        ".text-muted-foreground",
      );
      expect(descDiv).toBeNull();
    });

    test("pre-checks skills from agent data", () => {
      render(<AgentEditPage />);
      const webSearchCheckbox = getSkillCheckbox("web-search");
      const codeReviewCheckbox = getSkillCheckbox("code-review");
      expect(webSearchCheckbox.checked).toBe(true);
      expect(codeReviewCheckbox.checked).toBe(true);
    });

    test("unchecks skills not in agent data", () => {
      render(<AgentEditPage />);
      const noDescCheckbox = getSkillCheckbox("no-desc-skill");
      expect(noDescCheckbox.checked).toBe(false);
    });

    test("toggles a skill on when unchecked", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const noDescCheckbox = getSkillCheckbox("no-desc-skill");
      expect(noDescCheckbox.checked).toBe(false);
      await user.click(noDescCheckbox);
      expect(noDescCheckbox.checked).toBe(true);
    });

    test("toggles a skill off when checked", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const webSearchCheckbox = getSkillCheckbox("web-search");
      expect(webSearchCheckbox.checked).toBe(true);
      await user.click(webSearchCheckbox);
      expect(webSearchCheckbox.checked).toBe(false);
    });

    test("toggling skill preserves other skill selections", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const webSearchCheckbox = getSkillCheckbox("web-search");
      const codeReviewCheckbox = getSkillCheckbox("code-review");
      const noDescCheckbox = getSkillCheckbox("no-desc-skill");

      await user.click(noDescCheckbox);
      expect(noDescCheckbox.checked).toBe(true);
      expect(webSearchCheckbox.checked).toBe(true);
      expect(codeReviewCheckbox.checked).toBe(true);

      await user.click(webSearchCheckbox);
      expect(webSearchCheckbox.checked).toBe(false);
      expect(codeReviewCheckbox.checked).toBe(true);
      expect(noDescCheckbox.checked).toBe(true);
    });
  });

  // =========================================================================
  // Form fields - Skill identity resolution
  // =========================================================================
  describe("skill identity", () => {
    const differentiatedSkill = {
      resource_id: "skill-deep-id",
      slug: "deep-research",
      name: "深度研究",
      description: "Research skill",
      category: "custom",
      license: "MIT",
      enabled: true,
      editable: true,
    };

    test("pre-checks a differentiated skill referenced by legacy slug", () => {
      skillsState.skills = [differentiatedSkill];
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["deep-research"],
      };
      render(<AgentEditPage />);
      expect(getSkillCheckbox("deep-research").checked).toBe(true);
    });

    test("pre-checks a differentiated skill referenced by legacy display name", () => {
      skillsState.skills = [differentiatedSkill];
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["深度研究"],
      };
      render(<AgentEditPage />);
      expect(getSkillCheckbox("deep-research").checked).toBe(true);
    });

    test("trims and case-folds legacy references when pre-checking", () => {
      skillsState.skills = [differentiatedSkill];
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["  DEEP-RESEARCH  "],
      };
      render(<AgentEditPage />);
      expect(getSkillCheckbox("deep-research").checked).toBe(true);
    });

    test("unchecking removes every equivalent reference; a leftover unknown ref blocks save until removed inline", async () => {
      skillsState.skills = [differentiatedSkill];
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["skill-deep-id", "deep-research", "深度研究", "unknown-skill"],
      };
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const checkbox = getSkillCheckbox("deep-research");
      expect(checkbox.checked).toBe(true);
      await user.click(checkbox);
      expect(checkbox.checked).toBe(false);

      // The leftover unknown reference is reported before submit instead of
      // riding along to a backend rejection.
      expect(screen.getByRole("alert")).toHaveTextContent("unknown-skill");
      expect(getSaveButton()).toBeDisabled();

      await user.click(
        within(screen.getByRole("alert")).getByRole("button", {
          name: "Remove",
        }),
      );
      await user.click(getSaveButton());
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              skills: [],
            }),
          }),
        );
      });
    });

    test("checking appends the canonical identity key; an unknown ref still blocks save until removed", async () => {
      skillsState.skills = [differentiatedSkill];
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["unknown-skill"],
      };
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const checkbox = getSkillCheckbox("deep-research");
      expect(checkbox.checked).toBe(false);
      await user.click(checkbox);
      expect(checkbox.checked).toBe(true);

      expect(screen.getByRole("alert")).toHaveTextContent("unknown-skill");
      expect(getSaveButton()).toBeDisabled();

      await user.click(
        within(screen.getByRole("alert")).getByRole("button", {
          name: "Remove",
        }),
      );
      await user.click(getSaveButton());
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              skills: ["skill-deep-id"],
            }),
          }),
        );
      });
    });

    test("blocks save and reports an unknown reference inline instead of sending it", async () => {
      skillsState.skills = [differentiatedSkill];
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["unknown-skill"],
      };
      render(<AgentEditPage />);

      expect(screen.getByRole("alert")).toHaveTextContent(
        'Skill reference "unknown-skill" does not match any available skill.',
      );
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });
  });

  // =========================================================================
  // Skill reference pre-validation and write-back normalization (ticket 41):
  // the frontend writes references back in the exact form the backend's
  // agent-draft resolution accepts (resource id / exact slug), and refuses to
  // submit references it cannot normalize.
  // =========================================================================
  describe("skill reference write-back normalization", () => {
    const deepResearchSkill = {
      resource_id: "skill-deep-id",
      slug: "deep-research",
      name: "深度研究",
      description: "Research skill",
      category: "custom",
      license: "MIT",
      enabled: true,
      editable: true,
      owner_id: "user-1",
    };

    test("normalizes a whitespace-padded legacy reference in the save payload", async () => {
      skillsState.skills = [deepResearchSkill];
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["  deep-research  "],
      };
      const user = userEvent.setup();
      render(<AgentEditPage />);

      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
      await user.click(getSaveButton());
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              skills: ["skill-deep-id"],
            }),
          }),
        );
      });
    });

    test("blocks a case-mismatched legacy reference because the backend slug lookup is case-sensitive", () => {
      skillsState.skills = [deepResearchSkill];
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["DEEP-RESEARCH"],
      };
      render(<AgentEditPage />);

      expect(screen.getByRole("alert")).toHaveTextContent(
        'Skill reference "DEEP-RESEARCH" does not match any available skill.',
      );
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });

    test("blocks a display-name reference because the backend never accepts display names", () => {
      skillsState.skills = [deepResearchSkill];
      agentState.agent = { ...DEFAULT_AGENT, skills: ["深度研究"] };
      render(<AgentEditPage />);

      expect(screen.getByRole("alert")).toHaveTextContent(
        'Skill reference "深度研究" does not match any available skill.',
      );
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });

    test("deduplicates references that resolve to the same skill", async () => {
      skillsState.skills = [deepResearchSkill];
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["skill-deep-id", "deep-research"],
      };
      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.click(getSaveButton());
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              skills: ["skill-deep-id"],
            }),
          }),
        );
      });
    });

    test("blocks save for a same-slug collision instead of binding the first match", () => {
      skillsState.skills = [
        {
          ...deepResearchSkill,
          resource_id: "skill-shared-a-id",
          slug: "shared-slug",
          name: "Shared Alpha",
          owner_id: "user-1",
        },
        {
          ...deepResearchSkill,
          resource_id: "skill-shared-b-id",
          slug: "shared-slug",
          name: "Shared Beta",
          owner_id: "user-2",
        },
      ];
      authState.user = { id: "user-9" };
      agentState.agent = { ...DEFAULT_AGENT, skills: ["shared-slug"] };
      render(<AgentEditPage />);

      expect(screen.getByRole("alert")).toHaveTextContent(
        'Skill reference "shared-slug" matches multiple available skills',
      );
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });

    test("resolves a same-slug collision to the current user's own skill", async () => {
      skillsState.skills = [
        {
          ...deepResearchSkill,
          resource_id: "skill-shared-a-id",
          slug: "shared-slug",
          name: "Shared Alpha",
          owner_id: "user-1",
        },
        {
          ...deepResearchSkill,
          resource_id: "skill-shared-b-id",
          slug: "shared-slug",
          name: "Shared Beta",
          owner_id: "user-2",
        },
      ];
      authState.user = { id: "user-2" };
      agentState.agent = { ...DEFAULT_AGENT, skills: ["shared-slug"] };
      const user = userEvent.setup();
      render(<AgentEditPage />);

      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
      await user.click(getSaveButton());
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              skills: ["skill-shared-b-id"],
            }),
          }),
        );
      });
    });

    test("blocks save for a display-name collision", () => {
      skillsState.skills = [
        {
          ...deepResearchSkill,
          resource_id: "skill-dup-a-id",
          slug: "dup-alpha",
          name: "Duplicate Name",
          owner_id: "user-1",
        },
        {
          ...deepResearchSkill,
          resource_id: "skill-dup-b-id",
          slug: "dup-beta",
          name: "Duplicate Name",
          owner_id: "user-2",
        },
      ];
      agentState.agent = { ...DEFAULT_AGENT, skills: ["Duplicate Name"] };
      render(<AgentEditPage />);

      expect(screen.getByRole("alert")).toHaveTextContent(
        'Skill reference "Duplicate Name" matches multiple available skills',
      );
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });

    test("blocks save for an empty reference and reports its position", () => {
      skillsState.skills = [deepResearchSkill];
      agentState.agent = { ...DEFAULT_AGENT, skills: [""] };
      render(<AgentEditPage />);

      expect(screen.getByRole("alert")).toHaveTextContent(
        "Skill reference #1 is empty.",
      );
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });

    test("reports every invalid reference instead of stopping at the first", () => {
      skillsState.skills = [deepResearchSkill];
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["ghost", "phantom"],
      };
      render(<AgentEditPage />);

      const alert = screen.getByRole("alert");
      expect(alert).toHaveTextContent('Skill reference "ghost"');
      expect(alert).toHaveTextContent('Skill reference "phantom"');
      expect(getSaveButton()).toBeDisabled();
    });

    test("disables save while the skill catalog is still loading", () => {
      skillsState.isLoading = true;
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["  deep-research  "],
      };
      render(<AgentEditPage />);

      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });

    test("disables save and reports the failure when the skill catalog failed to load", () => {
      // Fail-closed, mirroring the knowledge-dependency read error: a failed
      // catalog load must never submit references that cannot be validated.
      skillsState.error = new Error("catalog unavailable");
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["  DEEP-RESEARCH  "],
      };
      render(<AgentEditPage />);

      // A catalog failure renders the ticket-41 validation notice plus the
      // separate ticket-37 unavailable-list notice, so scope to the
      // validation message to keep the assertion unambiguous.
      expect(
        screen.getByText(
          "Skill catalog failed to load; skill references cannot be validated.",
        ),
      ).toBeInTheDocument();
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });
  });

  // =========================================================================
  // Form fields - Missing skill references (ticket 37)
  //
  // References stored on the agent but absent from the visible skill catalog
  // must be visible with their status, removable individually or in bulk,
  // and preserved by default on save (only explicit removal drops them).
  // =========================================================================
  describe("missing skill references", () => {
    test("does not render the missing list when every reference resolves", () => {
      render(<AgentEditPage />);
      expect(
        screen.queryByTestId("missing-skill-references"),
      ).not.toBeInTheDocument();
    });

    test("lists references missing from the catalog with the unavailable status", () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["web-search", "gone-skill"],
      };
      render(<AgentEditPage />);

      expect(
        screen.getByTestId("missing-skill-references"),
      ).toBeInTheDocument();
      const row = getMissingSkillReferenceRow("gone-skill");
      expect(row).toHaveTextContent("gone-skill");
      expect(row).toHaveTextContent("Unavailable");
      // The resolved reference stays a normal catalog checkbox, not a missing row.
      expect(getSkillCheckbox("web-search").checked).toBe(true);
    });

    test("marks a reference matching a non-enabled catalog skill as hidden", () => {
      skillsState.skills = [
        ...skillsState.defaults(),
        {
          name: "off-limits",
          description: "Disabled skill",
          category: "custom",
          license: "MIT",
          enabled: false,
        },
      ];
      agentState.agent = { ...DEFAULT_AGENT, skills: ["off-limits"] };
      render(<AgentEditPage />);

      const row = getMissingSkillReferenceRow("off-limits");
      expect(row).toHaveTextContent("Hidden");
    });

    test("marks blank references as unresolvable", () => {
      agentState.agent = { ...DEFAULT_AGENT, skills: ["", "gone-skill"] };
      render(<AgentEditPage />);

      expect(screen.getByText("Unresolvable")).toBeInTheDocument();
      expect(getMissingSkillReferenceRow("gone-skill")).toHaveTextContent(
        "Unavailable",
      );
    });

    test("removes a single missing reference when its checkbox is deselected", async () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["web-search", "gone-skill", "other-gone"],
      };
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const rowsBefore = screen.getAllByTestId("missing-skill-reference");
      expect(rowsBefore).toHaveLength(2);
      const checkbox = rowsBefore
        .find((row) => row.textContent?.includes("gone-skill"))!
        .querySelector<HTMLInputElement>('input[type="checkbox"]')!;
      expect(checkbox.checked).toBe(true);
      await user.click(checkbox);

      // The deselected row leaves the list; the other missing reference stays.
      const rowsAfter = screen.getAllByTestId("missing-skill-reference");
      expect(rowsAfter).toHaveLength(1);
      expect(rowsAfter[0]).toHaveTextContent("other-gone");

      // The remaining unmatched reference still fails the pre-submit gate,
      // so saving stays blocked until it is removed too (ticket 41 contract).
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });

    test("removes all unavailable references after confirmation", async () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["web-search", "gone-skill", "other-gone"],
      };
      const user = userEvent.setup();
      render(<AgentEditPage />);

      // The bulk cleanup is destructive: the trigger opens a confirmation
      // dialog and changes nothing until it is confirmed (PM decision A).
      await user.click(screen.getByTestId("clear-missing-skill-references"));
      expect(
        screen.getByText("Remove all unavailable references?"),
      ).toBeInTheDocument();
      expect(screen.getAllByTestId("missing-skill-reference")).toHaveLength(2);

      await user.click(
        screen.getByTestId("confirm-clear-missing-skill-references"),
      );
      expect(
        screen.queryByTestId("missing-skill-references"),
      ).not.toBeInTheDocument();

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              // The resolved reference is written back in its canonical form
              // (resource id) by the ticket-41 pre-submit normalization.
              skills: ["skill-web-search-id"],
            }),
          }),
        );
      });
    });

    test("keeps all references when the bulk cleanup confirmation is cancelled", async () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["web-search", "gone-skill", "other-gone"],
      };
      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.click(screen.getByTestId("clear-missing-skill-references"));
      await user.click(
        screen.getByTestId("cancel-clear-missing-skill-references"),
      );
      expect(
        screen.queryByText("Remove all unavailable references?"),
      ).not.toBeInTheDocument();
      expect(screen.getAllByTestId("missing-skill-reference")).toHaveLength(2);

      // Cancelling leaves every reference in the form; none is silently
      // dropped. The unmatched references still fail the pre-submit gate,
      // so saving stays blocked until they are removed (ticket 41 contract).
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });

    test("does not silently drop missing references: saving stays blocked until they are removed", () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["web-search", "gone-skill"],
      };
      render(<AgentEditPage />);

      // Never silently dropped or submitted: the unmatched reference fails
      // the pre-submit gate, so saving is blocked while the list is untouched.
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
      expect(
        screen.getByTestId("missing-skill-references"),
      ).toBeInTheDocument();
    });
  });

  // =========================================================================
  // Form fields - skill catalog load states (H-1 data-loss guard)
  //
  // While the catalog query is loading or has failed, the catalog is unknown:
  // no stored reference may be shown as missing, the cleanup controls must
  // not appear, and saving must still preserve the stored references.
  // =========================================================================
  describe("skill catalog load states", () => {
    test("hides the missing list and cleanup while the catalog is loading", () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["web-search", "gone-skill"],
      };
      skillsState.skills = [];
      skillsState.isLoading = true;

      render(<AgentEditPage />);

      // useSkills returns an empty catalog while loading: nothing may be
      // classified as missing yet, and no cleanup control may be offered.
      expect(
        screen.queryByTestId("missing-skill-references"),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByTestId("clear-missing-skill-references"),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByTestId("skills-catalog-load-error"),
      ).not.toBeInTheDocument();
    });

    test("shows a load failure notice and no cleanup when the catalog load failed", () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["web-search", "gone-skill"],
      };
      skillsState.skills = [];
      skillsState.error = new Error("catalog load failed");

      render(<AgentEditPage />);

      expect(
        screen.queryByTestId("missing-skill-references"),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByTestId("clear-missing-skill-references"),
      ).not.toBeInTheDocument();
      expect(
        screen.getByTestId("skills-catalog-load-error"),
      ).toBeInTheDocument();
    });

    test("blocks saving and preserves references when the catalog load failed", () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        description: "Updated description",
        skills: ["web-search", "gone-skill"],
      };
      skillsState.skills = [];
      skillsState.error = new Error("catalog load failed");

      render(<AgentEditPage />);

      // The catalog outage fails closed (ticket 41): nothing is submitted and
      // the stored references are preserved untouched in the form.
      expect(getSaveButton()).toBeDisabled();
      expect(mocks.mutateAsync).not.toHaveBeenCalled();
    });

    test("keeps every stored reference when the catalog recovers after a failed load", async () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        skills: ["web-search", "gone-skill"],
      };
      skillsState.skills = [];
      skillsState.error = new Error("catalog load failed");

      const { rerender } = render(<AgentEditPage />);
      // Failed load: nothing is listed and cleanup is unavailable.
      expect(
        screen.queryByTestId("missing-skill-references"),
      ).not.toBeInTheDocument();

      // The catalog recovers: web-search resolves, gone-skill is genuinely gone.
      skillsState.error = null;
      skillsState.skills = skillsState.defaults();
      rerender(<AgentEditPage />);

      // Only the genuinely missing reference is listed after recovery; the
      // resolved reference stays a checked catalog skill, and no reference
      // was dropped during the outage.
      expect(getSkillCheckbox("web-search").checked).toBe(true);
      const row = getMissingSkillReferenceRow("gone-skill");
      expect(row).toHaveTextContent("Unavailable");
      expect(
        screen.queryByTestId("skills-catalog-load-error"),
      ).not.toBeInTheDocument();

      // The genuinely missing reference fails the pre-submit gate, so saving
      // stays blocked until it is removed (ticket 41 contract). Removing it
      // through the confirmed cleanup lets the save proceed with the resolved
      // reference intact (written back as its canonical id).
      expect(getSaveButton()).toBeDisabled();
      const user = userEvent.setup();
      await user.click(screen.getByTestId("clear-missing-skill-references"));
      await user.click(
        screen.getByTestId("confirm-clear-missing-skill-references"),
      );
      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              skills: ["skill-web-search-id"],
            }),
          }),
        );
      });
    });
  });

  // =========================================================================
  // Form fields - SOUL.md
  // =========================================================================
  describe("SOUL.md field", () => {
    test("renders soul label", () => {
      render(<AgentEditPage />);
      expect(screen.getByText("SOUL.md")).toBeInTheDocument();
    });

    test("renders soul textarea with agent soul data", () => {
      render(<AgentEditPage />);
      const textarea = screen.getByPlaceholderText(/Agent Soul/);
      expect(textarea).toHaveValue("Be helpful");
    });

    test("renders soul hint text", () => {
      render(<AgentEditPage />);
      expect(
        screen.getByText(
          /The soul defines the agent.*personality and behavior/,
        ),
      ).toBeInTheDocument();
    });

    test("updates soul on change", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const textarea = screen.getByPlaceholderText(/Agent Soul/);
      await user.clear(textarea);
      await user.type(textarea, "You are a coding assistant");
      expect(textarea).toHaveValue("You are a coding assistant");
    });
  });

  // =========================================================================
  // Save handler - success path
  // =========================================================================
  describe("save handler - success", () => {
    test("calls mutateAsync with correct payload on save", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.click(screen.getByText("Save Changes"));
      expect(mocks.mutateAsync).toHaveBeenCalledTimes(1);
      expect(mocks.mutateAsync).toHaveBeenCalledWith({
        name: "test-agent",
        request: {
          description: "A test agent",
          // display_name 编辑视口自上游 agent settings dialog 移植（DU 裁决）。
          display_name: null,
          draft_revision: undefined,
          model: "gpt-4",
          tool_groups: ["bash", "web"],
          skills: ["skill-web-search-id", "skill-code-review-id"],
          soul: "Be helpful",
          // Model-behavior settings default to inheriting the runtime config.
          model_settings: null,
          thinking_enabled: null,
          reasoning_effort: null,
          allowed_subagents: null,
        },
      });
    });

    test("shows success toast on successful save", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.toastSuccess).toHaveBeenCalledWith(
          "Agent updated successfully",
        );
      });
    });

    test("navigates to agent detail page after successful save", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.push).toHaveBeenCalledWith("/workspace/agents/test-agent");
      });
    });
  });

  test("saves a selected logical knowledge base dependency", async () => {
    agentState.agent = { ...DEFAULT_AGENT, resource_id: "agent-1" };
    resourceMocks.listKnowledgeBases.mockResolvedValue([
      { id: "kb-1", slug: "docs", display_name: "Docs" },
    ]);

    const user = userEvent.setup();
    render(<AgentEditPage />);
    const checkbox = await screen.findByRole("checkbox", { name: /Docs/ });
    await user.click(checkbox);
    await user.click(screen.getByText("Save Changes"));

    await waitFor(() => {
      expect(mocks.mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({
          request: expect.objectContaining({
            knowledge_dependencies: [
              expect.objectContaining({
                resource_id: "kb-1",
                dependency_mode: "live",
              }),
            ],
          }),
        }),
      );
    });
  });

  // =========================================================================
  // Save handler - error path
  // =========================================================================
  describe("save handler - error", () => {
    test("shows error toast when mutateAsync throws an Error", async () => {
      mocks.mutateAsync.mockRejectedValue(new Error("Network failure"));
      vi.mocked(useUpdateAgent).mockImplementation(
        () =>
          ({
            mutateAsync: mocks.mutateAsync,
            isPending: false,
          }) as unknown as ReturnType<typeof useUpdateAgent>,
      );

      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.toastError).toHaveBeenCalledWith("Network failure");
      });
    });

    test("shows error toast for non-Error thrown values", async () => {
      mocks.mutateAsync.mockRejectedValue("string error");
      vi.mocked(useUpdateAgent).mockImplementation(
        () =>
          ({
            mutateAsync: mocks.mutateAsync,
            isPending: false,
          }) as unknown as ReturnType<typeof useUpdateAgent>,
      );

      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.toastError).toHaveBeenCalledWith("string error");
      });
    });

    test("does not navigate after error", async () => {
      mocks.mutateAsync.mockRejectedValue(new Error("fail"));
      vi.mocked(useUpdateAgent).mockImplementation(
        () =>
          ({
            mutateAsync: mocks.mutateAsync,
            isPending: false,
          }) as unknown as ReturnType<typeof useUpdateAgent>,
      );

      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.toastError).toHaveBeenCalled();
      });
      expect(mocks.push).not.toHaveBeenCalled();
    });

    test("shows error toast for object thrown values", async () => {
      mocks.mutateAsync.mockRejectedValue({
        code: 500,
        message: "server error",
      });
      vi.mocked(useUpdateAgent).mockImplementation(
        () =>
          ({
            mutateAsync: mocks.mutateAsync,
            isPending: false,
          }) as unknown as ReturnType<typeof useUpdateAgent>,
      );

      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.toastError).toHaveBeenCalledWith("[object Object]");
      });
    });
  });

  // =========================================================================
  // useEffect - form data initialization from agent
  // =========================================================================
  describe("form data initialization", () => {
    test("initializes form with agent data fields", async () => {
      render(<AgentEditPage />);
      expect(
        screen.getByPlaceholderText(/Describe what this agent does/),
      ).toHaveValue("A test agent");
      await waitFor(() => {
        expect(getModelSelect().value).toBe("gpt-4");
      });
      expect(screen.getByPlaceholderText(/Agent Soul/)).toHaveValue(
        "Be helpful",
      );
    });

    test("handles agent with null description", () => {
      agentState.agent = { ...DEFAULT_AGENT, description: null };

      render(<AgentEditPage />);
      expect(
        screen.getByPlaceholderText(/Describe what this agent does/),
      ).toHaveValue("");
    });

    test("handles agent with null model", async () => {
      agentState.agent = { ...DEFAULT_AGENT, model: null };

      render(<AgentEditPage />);
      const select = getModelSelect();
      await waitFor(() => {
        expect(select.value).toBe("");
      });
    });

    test("handles agent with null tool_groups", () => {
      agentState.agent = { ...DEFAULT_AGENT, tool_groups: null };

      render(<AgentEditPage />);
      const bashCheckbox = getCheckboxByLabel("Shell");
      expect(bashCheckbox.checked).toBe(false);
    });

    test("handles agent with null skills", () => {
      agentState.agent = { ...DEFAULT_AGENT, skills: null };

      render(<AgentEditPage />);
      const webSearchCheckbox = getSkillCheckbox("web-search");
      expect(webSearchCheckbox.checked).toBe(false);
    });

    test("handles agent with null soul", () => {
      agentState.agent = { ...DEFAULT_AGENT, soul: null };

      render(<AgentEditPage />);
      expect(screen.getByPlaceholderText(/Agent Soul/)).toHaveValue("");
    });

    test("handles agent with empty tool_groups array", () => {
      agentState.agent = { ...DEFAULT_AGENT, tool_groups: [] };

      render(<AgentEditPage />);
      const bashCheckbox = getCheckboxByLabel("Shell");
      expect(bashCheckbox.checked).toBe(false);
    });

    test("handles agent with empty skills array", () => {
      agentState.agent = { ...DEFAULT_AGENT, skills: [] };

      render(<AgentEditPage />);
      const webSearchCheckbox = getSkillCheckbox("web-search");
      expect(webSearchCheckbox.checked).toBe(false);
    });

    test("handles agent with all tool groups selected", () => {
      agentState.agent = {
        ...DEFAULT_AGENT,
        tool_groups: ["file:read", "file:write", "bash", "web", "enterprise"],
      };

      render(<AgentEditPage />);
      expect(getCheckboxByLabel("File reading").checked).toBe(true);
      expect(getCheckboxByLabel("File writing").checked).toBe(true);
      expect(getCheckboxByLabel("Shell").checked).toBe(true);
      expect(getCheckboxByLabel("Web").checked).toBe(true);
      expect(getCheckboxByLabel("Enterprise").checked).toBe(true);
    });
  });

  // =========================================================================
  // Save handler - sends updated form data after edits
  // =========================================================================
  describe("save with modified form data", () => {
    test("sends updated description after editing", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const textarea = screen.getByPlaceholderText(
        /Describe what this agent does/,
      );
      await user.clear(textarea);
      await user.type(textarea, "Updated description");

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              description: "Updated description",
            }),
          }),
        );
      });
    });

    test("sends updated soul after editing", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const textarea = screen.getByPlaceholderText(/Agent Soul/);
      await user.clear(textarea);
      await user.type(textarea, "New soul content");

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              soul: "New soul content",
            }),
          }),
        );
      });
    });

    test("sends updated model after changing select", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      const select = getModelSelect();
      await user.selectOptions(select, "claude-3");

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              model: "claude-3",
            }),
          }),
        );
      });
    });

    test("sends updated tool_groups after toggling", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      // Uncheck bash, check file:read
      await user.click(getCheckboxByLabel("Shell"));
      await user.click(getCheckboxByLabel("File reading"));

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              tool_groups: expect.arrayContaining(["web", "file:read"]),
            }),
          }),
        );
      });
    });

    test("sends updated skills after toggling", async () => {
      const user = userEvent.setup();
      render(<AgentEditPage />);

      // Uncheck web-search, check no-desc-skill
      await user.click(getSkillCheckbox("web-search"));
      await user.click(getSkillCheckbox("no-desc-skill"));

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            request: expect.objectContaining({
              skills: expect.arrayContaining([
                "skill-code-review-id",
                "skill-no-desc-id",
              ]),
            }),
          }),
        );
      });
    });
  });

  // =========================================================================
  // Edge cases - empty agent data
  // =========================================================================
  describe("edge cases", () => {
    test("renders correctly with agent that has undefined optional fields", () => {
      agentState.agent = {
        name: "test-agent",
        description: "",
        model: null,
        tool_groups: null,
        skills: null,
      };

      render(<AgentEditPage />);
      expect(screen.getByText("Edit Agent")).toBeInTheDocument();
      expect(screen.getByDisplayValue("test-agent")).toBeInTheDocument();
      expect(
        screen.getByPlaceholderText(/Describe what this agent does/),
      ).toHaveValue("");
      expect(screen.getByPlaceholderText(/Agent Soul/)).toHaveValue("");
    });

    test("save button sends correct payload for minimal agent", async () => {
      agentState.agent = {
        name: "test-agent",
        description: "",
        model: null,
        tool_groups: null,
        skills: null,
      };

      const user = userEvent.setup();
      render(<AgentEditPage />);

      await user.click(screen.getByText("Save Changes"));
      await waitFor(() => {
        expect(mocks.mutateAsync).toHaveBeenCalledWith({
          name: "test-agent",
          request: {
            description: "",
            display_name: null,
            draft_revision: undefined,
            model: null,
            tool_groups: [],
            skills: [],
            soul: "",
            model_settings: null,
            thinking_enabled: null,
            reasoning_effort: null,
            allowed_subagents: null,
          },
        });
      });
    });
  });
});
