import {
  render,
  screen,
  cleanup,
  fireEvent,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import type { Agent } from "@/core/agents";

// ── Mocks ────────────────────────────────────────────────────────────────────

const mockPush = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
}));

const mockToastSuccess = vi.fn();
const mockToastError = vi.fn();
vi.mock("sonner", () => ({
  toast: {
    success: (...args: unknown[]) => mockToastSuccess(...args),
    error: (...args: unknown[]) => mockToastError(...args),
  },
}));

const mockMutateAsync = vi.fn();
const mockToggleMutateAsync = vi.fn();
let mockDeletePending = false;
const mockUseAgent = vi.fn((_name?: string | null) => ({
  agent: null,
  isLoading: false,
  error: null,
}));
vi.mock("@/core/agents", () => ({
  useAgent: (name: string | null | undefined) => mockUseAgent(name),
  useDeleteAgent: () => ({
    mutateAsync: mockMutateAsync,
    get isPending() {
      return mockDeletePending;
    },
  }),
  useToggleAgentFavorite: () => ({
    mutateAsync: mockToggleMutateAsync,
  }),
}));

const mockExportAgent = vi.fn();
vi.mock("@/core/agents/api", () => ({
  exportAgent: (...args: unknown[]) => mockExportAgent(...args),
}));

type MockSkillOption = {
  resource_id?: string;
  slug?: string;
  name: string;
  category?: string;
  description?: string;
  enabled?: boolean;
};
let mockSkillsCatalog: MockSkillOption[] = [];
vi.mock("@/core/skills/hooks", () => ({
  useSkills: () => ({
    skills: mockSkillsCatalog,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
}));

const i18nState = vi.hoisted(() => ({
  locale: "en-US" as "en-US" | "zh-CN",
}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    locale: i18nState.locale,
    t: {
      agents: {
        chat: "Chat",
        delete: "Delete",
        deleteConfirm: "Are you sure?",
        deleteSuccess: "Agent deleted",
        readOnly: "Read-only",
        exportSuccess: "Agent exported",
        favoriteAdded: "Added to favorites",
        favoriteRemoved: "Removed from favorites",
        visibilityPublic: "Public",
        visibilityDepartment: "Department",
        visibilityPrivate: "Private",
        toolGroupLabels: {
          web: "Web",
          code: "Code evidence",
          bash: "Shell",
          document: "Documents",
          "file:read": "File reading",
          "file:write": "File writing",
          telemetry: "Telemetry",
          "fault-zeroing": "Fault analysis",
        },
      },
      common: {
        cancel: "Cancel",
        delete: "Delete",
        loading: "Loading...",
        export: "Export",
      },
    },
    changeLocale: vi.fn(),
  }),
}));

// ── Helpers ──────────────────────────────────────────────────────────────────

function makeAgent(overrides: Partial<Agent> = {}): Agent {
  return {
    name: "test-agent",
    description: "A test agent",
    model: "gpt-4",
    tool_groups: ["web", "code"],
    skills: ["summarize"],
    read_only: false,
    visibility: "public",
    owner_id: null,
    department_id: null,
    ...overrides,
  };
}

// ── Dynamic import (after mocks) ─────────────────────────────────────────────

let AgentCard: (props: { agent: Agent }) => React.JSX.Element;

beforeEach(async () => {
  vi.clearAllMocks();
  i18nState.locale = "en-US";
  mockDeletePending = false;
  mockSkillsCatalog = [
    { resource_id: "skill-summarize", slug: "summarize", name: "summarize" },
    { resource_id: "skill-translate", slug: "translate", name: "translate" },
    {
      resource_id: "skill-data-analysis",
      slug: "data-analysis",
      name: "data-analysis",
    },
    { resource_id: "skill-1", slug: "skill1", name: "skill1" },
    { resource_id: "skill-2", slug: "skill2", name: "skill2" },
    { resource_id: "skill-3", slug: "skill3", name: "skill3" },
    {
      resource_id: "f258c030-0aa2-5ca4-9072-c28fa9fdadbd",
      slug: "fault-zeroing",
      name: "故障归零",
    },
  ];
  const mod = await import("@/components/workspace/agents/agent-card");
  AgentCard = mod.AgentCard;
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

// ── Tests ────────────────────────────────────────────────────────────────────

describe("AgentCard", () => {
  // ── Rendering ────────────────────────────────────────────────────────────

  test("renders the card with agent name", () => {
    render(<AgentCard agent={makeAgent()} />);
    expect(screen.getByTestId("agent-card")).toBeInTheDocument();
    expect(screen.getByText("test-agent")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "test-agent" })).toHaveAttribute(
      "href",
      "/workspace/agents/test-agent",
    );
  });

  test("does not render a visibility badge", () => {
    render(<AgentCard agent={makeAgent({ visibility: "public" })} />);
    expect(screen.queryByText("Public")).not.toBeInTheDocument();
    expect(screen.getByText("gpt-4")).toBeInTheDocument();
    expect(screen.getByText("summarize")).toBeInTheDocument();
  });

  test("renders the description when provided", () => {
    render(<AgentCard agent={makeAgent({ description: "Hello world" })} />);
    expect(screen.getByText("Hello world")).toBeInTheDocument();
  });

  test("does not render description when description is empty string", () => {
    const { container } = render(
      <AgentCard agent={makeAgent({ description: "" })} />,
    );
    const desc = container.querySelector(".line-clamp-2");
    expect(desc).toBeNull();
  });

  test("does not render description when description is falsy", () => {
    const { container } = render(
      <AgentCard
        agent={makeAgent({ description: undefined as unknown as string })}
      />,
    );
    const desc = container.querySelector(".line-clamp-2");
    expect(desc).toBeNull();
  });

  test("renders model badge when model is provided", () => {
    render(<AgentCard agent={makeAgent({ model: "gpt-4" })} />);
    expect(screen.getByText("gpt-4")).toBeInTheDocument();
  });

  test("does not render model badge when model is null", () => {
    render(<AgentCard agent={makeAgent({ model: null })} />);
    expect(screen.queryByText("gpt-4")).not.toBeInTheDocument();
  });

  test("renders read-only badge when read_only is true", () => {
    render(<AgentCard agent={makeAgent({ read_only: true })} />);
    expect(screen.getByText("Read-only")).toBeInTheDocument();
  });

  test("does not render read-only badge when read_only is false", () => {
    render(<AgentCard agent={makeAgent({ read_only: false })} />);
    expect(screen.queryByText("Read-only")).not.toBeInTheDocument();
  });

  // ── Tool groups & skills badges ──────────────────────────────────────────

  test("renders localized tool_group badges without raw identifiers", () => {
    render(
      <AgentCard
        agent={makeAgent({ tool_groups: ["web", "code"], skills: null })}
      />,
    );
    expect(screen.getByText("Web")).toBeInTheDocument();
    expect(screen.getByText("Code evidence")).toBeInTheDocument();
    expect(screen.queryByText("web")).not.toBeInTheDocument();
    expect(screen.queryByText("code")).not.toBeInTheDocument();
  });

  test("renders skill badges", () => {
    render(
      <AgentCard
        agent={makeAgent({ tool_groups: null, skills: ["summarize"] })}
      />,
    );
    expect(screen.getByText("summarize")).toBeInTheDocument();
  });

  test("renders both tool_groups and skills badges together", () => {
    render(
      <AgentCard
        agent={makeAgent({ tool_groups: ["web"], skills: ["translate"] })}
      />,
    );
    expect(screen.getByText("Web")).toBeInTheDocument();
    expect(screen.getByText("translate")).toBeInTheDocument();
  });

  test("renders badges from list summary without fetching published detail", () => {
    const listAgent = makeAgent({
      resource_id: "11111111-1111-1111-1111-111111111111",
      display_name: "Listed name",
      tool_groups: ["web"],
      skills: ["data-analysis"],
      read_only: true,
    });

    render(<AgentCard agent={listAgent} />);

    expect(screen.getByText("data-analysis")).toBeInTheDocument();
    expect(screen.getByText("Web")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Listed name" })).toHaveAttribute(
      "href",
      "/workspace/agents/11111111-1111-1111-1111-111111111111",
    );
    expect(screen.getByText("Read-only")).toBeInTheDocument();
    expect(mockUseAgent).not.toHaveBeenCalled();
  });

  test("resolves bundled skill UUIDs to skill names and hides unknown references", () => {
    render(
      <AgentCard
        agent={makeAgent({
          name: "fault-zeroing",
          resource_id: "56e2423d-37c3-52cb-a05f-d32677e6abcb",
          tool_groups: [
            "file:read",
            "file:write",
            "document",
            "web",
            "fault-zeroing",
            "code",
            "telemetry",
            "unregistered-group",
          ],
          skills: [
            "f258c030-0aa2-5ca4-9072-c28fa9fdadbd",
            "missing-skill-resource-id",
          ],
          read_only: true,
        })}
      />,
    );

    expect(
      screen.getByText("fault-zeroing", { selector: "[data-slot='badge']" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("故障归零")).not.toBeInTheDocument();
    expect(screen.getByText("File reading")).toBeInTheDocument();
    expect(screen.getByText("Fault analysis")).toBeInTheDocument();
    expect(
      screen.queryByText("f258c030-0aa2-5ca4-9072-c28fa9fdadbd"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText("missing-skill-resource-id"),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("file:read")).not.toBeInTheDocument();
    expect(screen.queryByText("unregistered-group")).not.toBeInTheDocument();
  });

  test("resolves legacy display-name skill references and hides unknown ones", () => {
    render(
      <AgentCard
        agent={makeAgent({
          tool_groups: null,
          skills: ["故障归零", "missing-skill-resource-id"],
        })}
      />,
    );

    expect(screen.getByText("fault-zeroing")).toBeInTheDocument();
    expect(screen.queryByText("故障归零")).not.toBeInTheDocument();
    expect(
      screen.queryByText("missing-skill-resource-id"),
    ).not.toBeInTheDocument();
  });

  test("trims and case-folds skill references", () => {
    render(
      <AgentCard
        agent={makeAgent({
          tool_groups: null,
          skills: [
            "  FAULT-ZEROING  ",
            "  F258C030-0AA2-5CA4-9072-C28FA9FDADBD  ",
          ],
        })}
      />,
    );

    expect(screen.getAllByText("fault-zeroing")).toHaveLength(1);
  });

  test("resolves conflicting skill references by identity field priority", () => {
    mockSkillsCatalog = [
      { resource_id: "name-match", slug: "name-match", name: "deep-research" },
      {
        resource_id: "slug-match",
        slug: "deep-research",
        name: "深度研究",
      },
    ];

    render(
      <AgentCard
        agent={makeAgent({ tool_groups: null, skills: ["deep-research"] })}
      />,
    );

    expect(screen.getByText("deep-research")).toBeInTheDocument();
    expect(screen.queryByText("深度研究")).not.toBeInTheDocument();
  });

  test("deduplicates localized skill labels for distinct identities", () => {
    mockSkillsCatalog = [
      { resource_id: "skill-a", slug: "deep-research", name: "深度研究" },
      { resource_id: "skill-b", slug: "deep-research-alt", name: "深度研究" },
    ];
    const agent = makeAgent({
      tool_groups: null,
      skills: [
        "skill-a",
        "deep-research",
        "深度研究",
        "  DEEP-RESEARCH  ",
        "skill-b",
      ],
    });

    render(<AgentCard agent={agent} />);

    expect(screen.getAllByText("deep-research")).toHaveLength(1);
    expect(screen.getByText("deep-research-alt")).toBeInTheDocument();
    expect(screen.queryByText("深度研究")).not.toBeInTheDocument();
    cleanup();

    i18nState.locale = "zh-CN";
    render(<AgentCard agent={agent} />);
    expect(screen.getAllByText("深度研究")).toHaveLength(1);
  });

  test("keeps disabled skills visible by default and drops unknown references", () => {
    mockSkillsCatalog = [
      {
        resource_id: "disabled-skill-id",
        slug: "disabled-skill",
        name: "停用技能",
        enabled: false,
      },
    ];

    render(
      <AgentCard
        agent={makeAgent({
          tool_groups: null,
          skills: ["disabled-skill-id", "missing-skill-resource-id"],
        })}
      />,
    );

    expect(screen.getByText("disabled-skill")).toBeInTheDocument();
    expect(screen.queryByText("停用技能")).not.toBeInTheDocument();
    expect(
      screen.queryByText("missing-skill-resource-id"),
    ).not.toBeInTheDocument();
  });

  test("renders localized skill badges from capability presentation", () => {
    mockSkillsCatalog = [
      {
        resource_id: "paper-id",
        slug: "academic-paper-review",
        name: "学术论文评审",
        category: "public",
      },
      {
        resource_id: "summarize-id",
        slug: "summarize",
        name: "智能摘要",
        category: "public",
      },
    ];
    const agent = makeAgent({
      tool_groups: null,
      skills: ["paper-id", "summarize-id"],
    });

    i18nState.locale = "zh-CN";
    render(<AgentCard agent={agent} />);
    expect(screen.getByText("学术论文审阅")).toBeInTheDocument();
    expect(screen.getByText("智能摘要")).toBeInTheDocument();
    expect(screen.queryByText("学术论文评审")).not.toBeInTheDocument();
    cleanup();

    i18nState.locale = "en-US";
    render(<AgentCard agent={agent} />);
    expect(screen.getByText("academic-paper-review")).toBeInTheDocument();
    expect(screen.getByText("summarize")).toBeInTheDocument();
    expect(screen.queryByText("学术论文评审")).not.toBeInTheDocument();
    expect(screen.queryByText("学术论文审阅")).not.toBeInTheDocument();
    expect(screen.queryByText("智能摘要")).not.toBeInTheDocument();
  });

  test("hides the badge block when every reference is unresolved", () => {
    const { container } = render(
      <AgentCard
        agent={makeAgent({
          tool_groups: ["unregistered-group"],
          skills: ["missing-skill-resource-id"],
        })}
      />,
    );
    expect(container.querySelector('[data-slot="card-content"]')).toBeNull();
  });

  test("does not render badges section when both tool_groups and skills are null", () => {
    render(
      <AgentCard agent={makeAgent({ tool_groups: null, skills: null })} />,
    );
    expect(screen.queryByText("Web")).not.toBeInTheDocument();
    expect(screen.queryByText("summarize")).not.toBeInTheDocument();
  });

  test("does not render badges section when both tool_groups and skills are empty arrays", () => {
    render(<AgentCard agent={makeAgent({ tool_groups: [], skills: [] })} />);
    expect(screen.queryByText("Web")).not.toBeInTheDocument();
    expect(screen.queryByText("summarize")).not.toBeInTheDocument();
  });

  // ── Chat button ──────────────────────────────────────────────────────────

  test("renders chat button", () => {
    render(<AgentCard agent={makeAgent()} />);
    expect(screen.getByTestId("agent-chat-button")).toBeInTheDocument();
    expect(screen.getByText("Chat")).toBeInTheDocument();
  });

  test("chat button opens the expert's chat page", () => {
    render(
      <AgentCard agent={makeAgent({ name: "My Agent", slug: "my-agent" })} />,
    );
    fireEvent.click(screen.getByTestId("agent-chat-button"));
    expect(mockPush).toHaveBeenCalledWith(
      "/workspace/agents/my-agent/chats/new",
    );
  });

  test("chat navigation prefers the slug while resource actions use the UUID", async () => {
    render(
      <AgentCard
        agent={makeAgent({
          name: "Shared Agent",
          resource_id: "11111111-1111-1111-1111-111111111111",
          read_only: true,
        })}
      />,
    );
    fireEvent.click(screen.getByTestId("agent-chat-button"));
    expect(mockPush).toHaveBeenCalledWith(
      "/workspace/agents/Shared%20Agent/chats/new",
    );
    fireEvent.click(screen.getByTestId("agent-export-button"));
    await waitFor(() => {
      expect(mockExportAgent).toHaveBeenCalledWith(
        "11111111-1111-1111-1111-111111111111",
      );
    });
    expect(screen.getByTestId("agent-favorite-button")).toBeInTheDocument();
    expect(screen.getByTestId("agent-export-button")).toBeInTheDocument();
  });

  test("favorite button adds agent to favorites", async () => {
    mockToggleMutateAsync.mockResolvedValue(undefined);
    render(<AgentCard agent={makeAgent({ is_favorited: false })} />);

    fireEvent.click(screen.getByTestId("agent-favorite-button"));

    await waitFor(() => {
      expect(mockToggleMutateAsync).toHaveBeenCalledWith("test-agent");
    });
    expect(mockToastSuccess).toHaveBeenCalledWith("Added to favorites");
  });

  test("favorite button removes agent from favorites", async () => {
    mockToggleMutateAsync.mockResolvedValue(undefined);
    render(<AgentCard agent={makeAgent({ is_favorited: true })} />);

    fireEvent.click(screen.getByTestId("agent-favorite-button"));

    await waitFor(() => {
      expect(mockToastSuccess).toHaveBeenCalledWith("Removed from favorites");
    });
  });

  test("favorite failure shows error toast", async () => {
    mockToggleMutateAsync.mockRejectedValue("favorite failed");
    render(<AgentCard agent={makeAgent()} />);

    fireEvent.click(screen.getByTestId("agent-favorite-button"));

    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("favorite failed");
    });
  });

  // ── Export button ────────────────────────────────────────────────────────

  test("renders export button", () => {
    render(<AgentCard agent={makeAgent()} />);
    expect(screen.getByTestId("agent-export-button")).toBeInTheDocument();
  });

  test("export button has correct title attribute", () => {
    render(<AgentCard agent={makeAgent()} />);
    expect(screen.getByTestId("agent-export-button")).toHaveAttribute(
      "title",
      "Export",
    );
  });

  test("export button triggers exportAgent and shows success toast", async () => {
    const mockBlob = new Blob(["zip-data"], { type: "application/zip" });
    mockExportAgent.mockResolvedValue(mockBlob);

    render(<AgentCard agent={makeAgent({ name: "export-me" })} />);
    fireEvent.click(screen.getByTestId("agent-export-button"));

    await waitFor(() => {
      expect(mockExportAgent).toHaveBeenCalledWith("export-me");
    });
    await waitFor(() => {
      expect(mockToastSuccess).toHaveBeenCalledWith("Agent exported");
    });
  });

  test("export button shows error toast on failure", async () => {
    mockExportAgent.mockRejectedValue(new Error("Network error"));

    render(<AgentCard agent={makeAgent()} />);
    fireEvent.click(screen.getByTestId("agent-export-button"));

    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("Network error");
    });
  });

  test("export button shows string error when non-Error thrown", async () => {
    mockExportAgent.mockRejectedValue("unknown failure");

    render(<AgentCard agent={makeAgent()} />);
    fireEvent.click(screen.getByTestId("agent-export-button"));

    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("unknown failure");
    });
  });

  // ── Delete button visibility ─────────────────────────────────────────────

  test("renders delete button for non-read-only agent", () => {
    render(<AgentCard agent={makeAgent({ read_only: false })} />);
    expect(screen.getByTestId("agent-delete-button")).toBeInTheDocument();
  });

  test("does not render delete button for read-only agent", () => {
    render(<AgentCard agent={makeAgent({ read_only: true })} />);
    expect(screen.queryByTestId("agent-delete-button")).not.toBeInTheDocument();
  });

  test("delete button has correct title attribute", () => {
    render(<AgentCard agent={makeAgent()} />);
    expect(screen.getByTestId("agent-delete-button")).toHaveAttribute(
      "title",
      "Delete",
    );
  });

  // ── Delete dialog flow ───────────────────────────────────────────────────

  test("clicking delete button opens the delete confirmation dialog", async () => {
    render(<AgentCard agent={makeAgent()} />);
    fireEvent.click(screen.getByTestId("agent-delete-button"));

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });
    expect(screen.getByText("Are you sure?")).toBeInTheDocument();
  });

  test("delete dialog shows cancel and confirm buttons", async () => {
    render(<AgentCard agent={makeAgent()} />);
    fireEvent.click(screen.getByTestId("agent-delete-button"));

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });
    expect(screen.getByText("Cancel")).toBeInTheDocument();
    const deleteBtns = screen.getAllByText("Delete");
    expect(deleteBtns.length).toBeGreaterThanOrEqual(2);
  });

  test("clicking cancel closes the delete dialog", async () => {
    render(<AgentCard agent={makeAgent()} />);
    fireEvent.click(screen.getByTestId("agent-delete-button"));

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText("Cancel"));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  test("confirming delete calls mutateAsync with agent name", async () => {
    mockMutateAsync.mockResolvedValue(undefined);

    render(<AgentCard agent={makeAgent({ name: "delete-me" })} />);
    fireEvent.click(screen.getByTestId("agent-delete-button"));

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });

    const dialog = screen.getByRole("dialog");
    const confirmBtn =
      dialog.querySelector('[data-variant="destructive"]') ??
      screen.getAllByText("Delete").pop();
    fireEvent.click(confirmBtn!);

    await waitFor(() => {
      expect(mockMutateAsync).toHaveBeenCalledWith("delete-me");
    });
  });

  test("successful delete shows success toast and closes dialog", async () => {
    mockMutateAsync.mockResolvedValue(undefined);

    render(<AgentCard agent={makeAgent({ name: "del-ok" })} />);
    fireEvent.click(screen.getByTestId("agent-delete-button"));

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });

    const dialog = screen.getByRole("dialog");
    const confirmBtn =
      dialog.querySelector('[data-variant="destructive"]') ??
      screen.getAllByText("Delete").pop();
    fireEvent.click(confirmBtn!);

    await waitFor(() => {
      expect(mockToastSuccess).toHaveBeenCalledWith("Agent deleted");
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  test("delete failure shows error toast", async () => {
    mockMutateAsync.mockRejectedValue(new Error("Cannot delete"));

    render(<AgentCard agent={makeAgent()} />);
    fireEvent.click(screen.getByTestId("agent-delete-button"));

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });

    const dialog = screen.getByRole("dialog");
    const confirmBtn =
      dialog.querySelector('[data-variant="destructive"]') ??
      screen.getAllByText("Delete").pop();
    fireEvent.click(confirmBtn!);

    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("Cannot delete");
    });
  });

  test("delete failure with non-Error value shows string toast", async () => {
    mockMutateAsync.mockRejectedValue("string error");

    render(<AgentCard agent={makeAgent()} />);
    fireEvent.click(screen.getByTestId("agent-delete-button"));

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });

    const dialog = screen.getByRole("dialog");
    const confirmBtn =
      dialog.querySelector('[data-variant="destructive"]') ??
      screen.getAllByText("Delete").pop();
    fireEvent.click(confirmBtn!);

    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("string error");
    });
  });

  // ── Pending state ───────────────────────────────────────────────────────

  test("shows loading text on confirm button when delete is pending", async () => {
    mockDeletePending = true;

    render(<AgentCard agent={makeAgent()} />);
    fireEvent.click(screen.getByTestId("agent-delete-button"));

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });

    expect(screen.getByText("Loading...")).toBeInTheDocument();
  });

  test("cancel button is disabled when delete is pending", async () => {
    mockDeletePending = true;

    render(<AgentCard agent={makeAgent()} />);
    fireEvent.click(screen.getByTestId("agent-delete-button"));

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });

    const cancelBtn = screen.getByText("Cancel");
    expect(cancelBtn).toBeDisabled();
  });

  test("confirm button is disabled when delete is pending", async () => {
    mockDeletePending = true;

    render(<AgentCard agent={makeAgent()} />);
    fireEvent.click(screen.getByTestId("agent-delete-button"));

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });

    const loadingBtn = screen.getByText("Loading...");
    expect(loadingBtn).toBeDisabled();
  });

  // ── Edge cases ───────────────────────────────────────────────────────────

  test("agent with no optional fields renders basic card", () => {
    render(
      <AgentCard
        agent={makeAgent({
          description: "",
          model: null,
          tool_groups: null,
          skills: null,
          read_only: false,
        })}
      />,
    );
    expect(screen.getByTestId("agent-card")).toBeInTheDocument();
    expect(screen.getByText("test-agent")).toBeInTheDocument();
    expect(screen.getByTestId("agent-chat-button")).toBeInTheDocument();
    expect(screen.getByTestId("agent-export-button")).toBeInTheDocument();
    expect(screen.getByTestId("agent-delete-button")).toBeInTheDocument();
  });

  test("renders with many tool groups and skills", () => {
    const agent = makeAgent({
      tool_groups: ["bash", "web", "code", "document", "telemetry"],
      skills: ["skill1", "skill2", "skill3"],
    });
    render(<AgentCard agent={agent} />);
    expect(screen.getByText("Shell")).toBeInTheDocument();
    expect(screen.getByText("Telemetry")).toBeInTheDocument();
    expect(screen.getByText("skill1")).toBeInTheDocument();
    expect(screen.getByText("skill3")).toBeInTheDocument();
  });
});

describe("AgentCard presentation", () => {
  const CURATED_DESCRIPTION =
    "根据资料建立故障树、评估底事件和证据链，生成可审查的归零报告。";
  const canonicalAgent = () =>
    makeAgent({
      slug: "fault-zeroing",
      name: "fault-zeroing",
      display_name: "故障归零专家",
      description: "Raw agent description",
      provenance: "bundled",
    });

  test("uses display_name title and curated zh-CN description keyed by slug", () => {
    i18nState.locale = "zh-CN";
    render(<AgentCard agent={canonicalAgent()} />);

    expect(screen.getByRole("link", { name: "故障归零专家" })).toHaveAttribute(
      "href",
      "/workspace/agents/fault-zeroing",
    );
    expect(screen.getByText(CURATED_DESCRIPTION)).toBeInTheDocument();
    expect(screen.queryByText("Raw agent description")).not.toBeInTheDocument();
  });

  test("keeps curated copy for bundled origin even when can_modify is true", () => {
    i18nState.locale = "zh-CN";
    render(<AgentCard agent={canonicalAgent()} />);
    expect(screen.getByText(CURATED_DESCRIPTION)).toBeInTheDocument();

    cleanup();
    i18nState.locale = "zh-CN";
    render(<AgentCard agent={{ ...canonicalAgent(), can_modify: true }} />);
    expect(screen.getByText(CURATED_DESCRIPTION)).toBeInTheDocument();
    expect(screen.queryByText("Raw agent description")).not.toBeInTheDocument();
  });

  test("does not apply curated copy to user-origin agents", () => {
    i18nState.locale = "zh-CN";
    render(
      <AgentCard
        agent={{ ...canonicalAgent(), provenance: "user", can_modify: false }}
      />,
    );
    expect(screen.getByText("Raw agent description")).toBeInTheDocument();
    expect(screen.queryByText(CURATED_DESCRIPTION)).not.toBeInTheDocument();
  });

  test("falls back to the source description for en-US", () => {
    i18nState.locale = "en-US";
    render(<AgentCard agent={canonicalAgent()} />);

    expect(screen.getByText("Raw agent description")).toBeInTheDocument();
    expect(screen.queryByText(CURATED_DESCRIPTION)).not.toBeInTheDocument();
  });

  test("falls back to name for a blank display_name and omits a blank description", () => {
    i18nState.locale = "zh-CN";
    const { container } = render(
      <AgentCard
        agent={makeAgent({
          slug: "blank-agent",
          name: "blank-agent",
          display_name: "   ",
          description: "   ",
          can_modify: true,
        })}
      />,
    );

    expect(screen.getByText("blank-agent")).toBeInTheDocument();
    expect(container.querySelector(".line-clamp-2")).toBeNull();
  });
});
