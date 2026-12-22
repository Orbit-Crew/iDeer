import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  useAgent: vi.fn(),
  push: vi.fn(),
  replace: vi.fn(),
  exportAgent: vi.fn(),
  toastError: vi.fn(),
  locale: "zh-CN" as "zh-CN" | "en-US",
  skills: [{ slug: "code-review", name: "代码变更评审" }] as Array<
    Record<string, unknown>
  >,
}));

vi.mock("next/navigation", () => ({
  useParams: () => ({ agent_name: "fault-zeroing" }),
  useRouter: () => ({ push: mocks.push, replace: mocks.replace }),
}));
vi.mock("sonner", () => ({
  toast: { error: mocks.toastError, success: vi.fn() },
}));
vi.mock("@/core/agents", () => ({ useAgent: mocks.useAgent }));
vi.mock("@/core/skills", () => ({
  useSkills: () => ({
    skills: mocks.skills,
  }),
}));
vi.mock("@/core/agents/api", () => ({ exportAgent: mocks.exportAgent }));
vi.mock("@/core/visibility-applications/api", () => ({
  changeResourceVisibility: vi.fn(),
  createVisibilityApplication: vi.fn(),
}));
vi.mock("@/components/workspace/workspace-breadcrumb", () => ({
  WorkspaceBreadcrumb: () => <div data-testid="breadcrumb" />,
}));
vi.mock("@/components/workspace/resources/visibility-impact-panel", () => ({
  VisibilityImpactPanel: () => null,
}));
vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    locale: mocks.locale,
    t: {
      common: { loading: "Loading", cancel: "Cancel", edit: "Edit" },
      resources: { experts: "Experts" },
      agents: {
        startChatting: "Chat",
        detailChat: "Chat",
        applyVisibility: "Change visibility",
        changeVisibility: "Change visibility",
        edit: "Edit",
        export: "Export",
        notFound: "Expert not found",
        configuration: "Basic information",
        model: "Model",
        defaultModel: "Default model",
        toolGroups: "Tool groups",
        toolGroupLabels: {
          "file:read": "File reading",
          "file:write": "File writing",
          bash: "Shell",
          web: "Web",
          browser: "Browser",
          knowledge: "Knowledge base",
          document: "Documents",
          code: "Code evidence",
          telemetry: "Telemetry",
          "fault-zeroing": "Fault analysis",
          enterprise: "Enterprise",
        },
        skills: "Skills",
        source: "Source definition",
        notSpecified: "Not specified",
        exportFailed: "Export failed",
        visibility: "Visibility",
        visibilityPrivate: "Private",
        visibilityDepartment: "Department",
        visibilityPublic: "Public",
        applyVisibilityDescription: "Apply",
        targetVisibility: "Target",
        reason: "Reason",
        reasonPlaceholder: "Reason",
        submit: "Submit",
        confirm: "Confirm",
        downgradeConfirmTitle: "Confirm",
        downgradeConfirmDescription: "Confirm",
        visibilityReasonRequired: "Required",
        applicationSubmitted: "Submitted",
        visibilityUpdated: "Updated",
      },
    },
  }),
}));

import AgentDetailPage from "@/app/workspace/agents/[agent_name]/page";

const CURATED_DESCRIPTION =
  "根据资料建立故障树、评估底事件和证据链，生成可审查的归零报告。";

const agent = {
  resource_id: "agent-1",
  slug: "fault-zeroing",
  name: "fault-zeroing",
  display_name: "故障归零专家",
  description: "基于证据构建故障报告",
  model: "gpt-4",
  tool_groups: ["file:read"],
  skills: ["code-review"],
  soul: "Be evidence-led.",
  read_only: false,
  visibility: "private",
  provenance: "bundled",
};

describe("AgentDetailPage unified resource detail", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.locale = "zh-CN";
    mocks.skills = [{ slug: "code-review", name: "代码变更评审" }];
    mocks.useAgent.mockReturnValue({ agent, isLoading: false, error: null });
  });

  test("renders the shared resource identity and localized actions", () => {
    render(<AgentDetailPage />);
    expect(screen.getByText("故障归零专家")).toBeInTheDocument();
    expect(screen.queryByText("fault-zeroing")).not.toBeInTheDocument();
    expect(screen.getByText(CURATED_DESCRIPTION)).toBeInTheDocument();
    expect(screen.queryByText("基于证据构建故障报告")).not.toBeInTheDocument();
    expect(screen.queryByText("Experts")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Chat" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Chat" })).toHaveAttribute(
      "href",
      "/workspace/agents/fault-zeroing/chats/new",
    );
    expect(screen.getByRole("link", { name: "Edit" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export" })).toBeInTheDocument();
  });

  test("shows real configuration and source without placeholder statistics", () => {
    render(<AgentDetailPage />);
    expect(screen.getByText("Basic information")).toBeInTheDocument();
    expect(screen.getByText("代码变更评审")).toBeInTheDocument();
    expect(screen.queryByText("How to use")).not.toBeInTheDocument();
    expect(screen.getByText("Be evidence-led.")).toBeInTheDocument();
    expect(screen.queryByText("Conversations")).not.toBeInTheDocument();
    expect(screen.queryByText("--")).not.toBeInTheDocument();
  });

  test("hides modification actions for read-only experts but keeps export", () => {
    mocks.useAgent.mockReturnValue({
      agent: { ...agent, read_only: true },
      isLoading: false,
      error: null,
    });
    render(<AgentDetailPage />);
    expect(
      screen.queryByRole("link", { name: "Edit" }),
    ).not.toBeInTheDocument();
    // Export only needs read access, so it remains available.
    expect(screen.getByRole("button", { name: "Export" })).toBeInTheDocument();
  });

  test("keeps curated copy for bundled origin even when can_modify is true", () => {
    mocks.useAgent.mockReturnValue({
      agent: { ...agent, can_modify: true },
      isLoading: false,
      error: null,
    });
    render(<AgentDetailPage />);

    expect(screen.getByText(CURATED_DESCRIPTION)).toBeInTheDocument();
    expect(screen.queryByText("基于证据构建故障报告")).not.toBeInTheDocument();
  });

  test("does not apply curated copy to user-origin agents", () => {
    mocks.useAgent.mockReturnValue({
      agent: { ...agent, provenance: "user", can_modify: false },
      isLoading: false,
      error: null,
    });
    render(<AgentDetailPage />);

    expect(screen.getByText("基于证据构建故障报告")).toBeInTheDocument();
    expect(screen.queryByText(CURATED_DESCRIPTION)).not.toBeInTheDocument();
  });

  test("falls back to the source description for en-US", () => {
    mocks.locale = "en-US";
    render(<AgentDetailPage />);

    expect(screen.getByText("故障归零专家")).toBeInTheDocument();
    expect(screen.getByText("基于证据构建故障报告")).toBeInTheDocument();
    expect(screen.queryByText(CURATED_DESCRIPTION)).not.toBeInTheDocument();
    expect(screen.getByText("code-review")).toBeInTheDocument();
    expect(screen.queryByText("代码变更评审")).not.toBeInTheDocument();
  });

  test("renders skill badges through localized capability presentation", () => {
    mocks.skills = [
      {
        resource_id: "paper-id",
        slug: "academic-paper-review",
        name: "学术论文评审",
        category: "public",
      },
    ];
    mocks.useAgent.mockReturnValue({
      agent: { ...agent, skills: ["paper-id"] },
      isLoading: false,
      error: null,
    });

    const { unmount } = render(<AgentDetailPage />);
    expect(screen.getByText("学术论文审阅")).toBeInTheDocument();
    expect(screen.queryByText("学术论文评审")).not.toBeInTheDocument();
    unmount();

    mocks.locale = "en-US";
    render(<AgentDetailPage />);
    expect(screen.getByText("academic-paper-review")).toBeInTheDocument();
    expect(screen.queryByText("学术论文评审")).not.toBeInTheDocument();
    expect(screen.queryByText("学术论文审阅")).not.toBeInTheDocument();
  });

  test("uses the canonical resource id for export", async () => {
    mocks.exportAgent.mockResolvedValue(new Blob(["zip"]));
    render(<AgentDetailPage />);
    await userEvent.click(screen.getByRole("button", { name: "Export" }));
    expect(mocks.exportAgent).toHaveBeenCalledWith("agent-1");
  });

  test("renders tool groups with localized labels and hides unresolved references", () => {
    mocks.useAgent.mockReturnValue({
      agent: {
        ...agent,
        tool_groups: [
          "file:read",
          "fault-zeroing",
          "unregistered-group",
          "file:read",
        ],
        skills: ["code-review", "missing-skill-resource-id"],
      },
      isLoading: false,
      error: null,
    });
    render(<AgentDetailPage />);
    expect(
      screen.getByText("File reading, Fault analysis"),
    ).toBeInTheDocument();
    expect(screen.queryByText("file:read")).not.toBeInTheDocument();
    expect(screen.queryByText("unregistered-group")).not.toBeInTheDocument();
    expect(
      screen.queryByText("missing-skill-resource-id"),
    ).not.toBeInTheDocument();
    expect(screen.getByText("代码变更评审")).toBeInTheDocument();
  });

  test("resolves display-name references and trims/case-folds skill badges", () => {
    mocks.useAgent.mockReturnValue({
      agent: {
        ...agent,
        skills: ["代码变更评审", "  CODE-REVIEW  "],
      },
      isLoading: false,
      error: null,
    });
    render(<AgentDetailPage />);
    expect(screen.getAllByText("代码变更评审")).toHaveLength(1);
    expect(screen.queryByText("code-review")).not.toBeInTheDocument();
  });

  test("resolves conflicting skill references by identity field priority", () => {
    mocks.skills = [
      { resource_id: "name-match", slug: "name-match", name: "code-review" },
      {
        resource_id: "slug-match",
        slug: "code-review",
        name: "代码变更评审",
      },
    ];
    mocks.useAgent.mockReturnValue({
      agent: { ...agent, skills: ["code-review"] },
      isLoading: false,
      error: null,
    });
    render(<AgentDetailPage />);
    expect(screen.getByText("代码变更评审")).toBeInTheDocument();
    expect(screen.queryByText("code-review")).not.toBeInTheDocument();
  });

  test("falls back to not specified when no tool group or skill resolves", () => {
    mocks.useAgent.mockReturnValue({
      agent: {
        ...agent,
        tool_groups: ["unregistered-group"],
        skills: ["missing-skill-resource-id"],
      },
      isLoading: false,
      error: null,
    });
    render(<AgentDetailPage />);
    expect(screen.queryByText("unregistered-group")).not.toBeInTheDocument();
    expect(
      screen.queryByText("missing-skill-resource-id"),
    ).not.toBeInTheDocument();
    expect(screen.getAllByText("Not specified").length).toBeGreaterThanOrEqual(
      2,
    );
  });
});
