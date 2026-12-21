import { render, screen, cleanup } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

// ── Mocks ────────────────────────────────────────────────────────────────────

let mockPathname = "/workspace";

vi.mock("next/navigation", () => ({
  usePathname: () => mockPathname,
}));

vi.mock("next/link", () => ({
  default: ({
    children,
    href,
    ...props
  }: {
    children: React.ReactNode;
    href: string;
    [key: string]: unknown;
  }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

const mockT = {
  breadcrumb: {
    workspace: "Workspace",
    chats: "Chats",
    workflows: "Workflows",
    edit: "Edit",
    runs: "Runs",
  },
  sidebar: {
    agents: "Agents",
    capabilities: "Capabilities",
    library: "Library",
  },
  library: {
    quality: { title: "Revisions & evaluation" },
  },
  resources: { experts: "Experts", skills: "Skills", connectors: "Connectors" },
  workspace: {
    adminPanel: "Admin",
    userManagement: "Users",
    departmentManagement: "Departments",
  },
  common: {
    edit: "Edit",
  },
  pages: {
    untitled: "Untitled",
  },
};

const i18nState = vi.hoisted(() => ({
  locale: "zh-CN" as "zh-CN" | "en-US",
}));

const agentState = vi.hoisted(() => ({
  agent: {
    slug: "fault-zeroing",
    name: "fault-zeroing",
    display_name: "中文专家",
    description: "",
  },
}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({ t: mockT, locale: i18nState.locale }),
}));

vi.mock("@/core/agents", () => ({
  useAgent: () => ({ agent: agentState.agent }),
}));

// Mock breadcrumb components
vi.mock("@/components/ui/breadcrumb", () => ({
  Breadcrumb: ({
    children,
    className,
  }: {
    children: React.ReactNode;
    className?: string;
  }) => (
    <nav data-testid="breadcrumb" className={className}>
      {children}
    </nav>
  ),
  BreadcrumbList: ({ children }: { children: React.ReactNode }) => (
    <ol data-testid="breadcrumb-list">{children}</ol>
  ),
  BreadcrumbItem: ({ children }: { children: React.ReactNode }) => (
    <li data-testid="breadcrumb-item">{children}</li>
  ),
  BreadcrumbLink: ({
    children,
    asChild,
  }: {
    children: React.ReactNode;
    asChild?: boolean;
  }) => <span data-testid="breadcrumb-link">{children}</span>,
  BreadcrumbPage: ({ children }: { children: React.ReactNode }) => (
    <span data-testid="breadcrumb-page">{children}</span>
  ),
  BreadcrumbSeparator: () => <li data-testid="breadcrumb-separator">/</li>,
}));

// ── Dynamic import ───────────────────────────────────────────────────────────

let WorkspaceBreadcrumb: typeof import("@/components/workspace/workspace-breadcrumb").WorkspaceBreadcrumb;

beforeEach(async () => {
  vi.clearAllMocks();
  mockPathname = "/workspace";
  i18nState.locale = "zh-CN";
  agentState.agent = {
    slug: "fault-zeroing",
    name: "fault-zeroing",
    display_name: "中文专家",
    description: "",
  };
  const mod = await import("@/components/workspace/workspace-breadcrumb");
  WorkspaceBreadcrumb = mod.WorkspaceBreadcrumb;
});

afterEach(() => {
  cleanup();
});

// ── Tests ────────────────────────────────────────────────────────────────────

describe("WorkspaceBreadcrumb", () => {
  test("returns null for root workspace path", () => {
    mockPathname = "/workspace";
    const { container } = render(<WorkspaceBreadcrumb />);
    expect(container.innerHTML).toBe("");
  });

  test("renders breadcrumb for chats path", () => {
    mockPathname = "/workspace/chats";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByTestId("breadcrumb")).toBeInTheDocument();
    expect(screen.getByText("Workspace")).toBeInTheDocument();
    expect(screen.getByText("Chats")).toBeInTheDocument();
  });

  test("renders breadcrumb for agents path", () => {
    mockPathname = "/workspace/agents";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Workspace")).toBeInTheDocument();
    expect(screen.getByText("Experts")).toBeInTheDocument();
  });

  test("renders agent detail breadcrumb", () => {
    mockPathname = "/workspace/agents/my-agent";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Workspace")).toBeInTheDocument();
    expect(screen.getByText("Capabilities")).toBeInTheDocument();
    expect(screen.getByText("中文专家")).toBeInTheDocument();
  });

  test("renders skill name instead of the resource id", () => {
    mockPathname = "/workspace/capabilities/skills/skill-uuid";
    render(
      <WorkspaceBreadcrumb
        skill={{
          name: "文档整理",
          description: "",
          category: "public",
          license: "",
          enabled: true,
          editable: true,
        }}
      />,
    );
    expect(screen.getByText("文档整理")).toBeInTheDocument();
    expect(screen.queryByText("skill-uuid")).not.toBeInTheDocument();
  });

  test("falls back to the agent name when display_name is blank", () => {
    mockPathname = "/workspace/agents/fault-zeroing";
    agentState.agent = {
      slug: "fault-zeroing",
      name: "fault-zeroing",
      display_name: "   ",
      description: "",
    };
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("fault-zeroing")).toBeInTheDocument();
  });

  test("uses the passed agent prop over the fetched agent", () => {
    mockPathname = "/workspace/agents/my-agent";
    render(
      <WorkspaceBreadcrumb
        agent={{
          name: "fault-zeroing",
          slug: "fault-zeroing",
          display_name: "传入专家",
          description: "",
          model: null,
          tool_groups: null,
          skills: null,
        }}
      />,
    );
    expect(screen.getByText("传入专家")).toBeInTheDocument();
    expect(screen.queryByText("中文专家")).not.toBeInTheDocument();
  });

  test("uses the presented skill title in the skills breadcrumb", () => {
    mockPathname = "/workspace/capabilities/skills/skill-uuid";
    const skill = {
      name: "学术论文评审",
      slug: "academic-paper-review",
      description: "",
      category: "public",
      license: "",
      enabled: true,
      editable: true,
    };
    const { unmount } = render(<WorkspaceBreadcrumb skill={skill} />);
    expect(screen.getByText("学术论文审阅")).toBeInTheDocument();
    expect(screen.queryByText("学术论文评审")).not.toBeInTheDocument();
    unmount();

    i18nState.locale = "en-US";
    render(<WorkspaceBreadcrumb skill={skill} />);
    expect(screen.getByText("academic-paper-review")).toBeInTheDocument();
    expect(screen.queryByText("学术论文评审")).not.toBeInTheDocument();
    expect(screen.queryByText("学术论文审阅")).not.toBeInTheDocument();
  });

  test("renders agent edit breadcrumb", () => {
    mockPathname = "/workspace/agents/my-agent/edit";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Edit")).toBeInTheDocument();
  });

  test("renders agent chats breadcrumb", () => {
    mockPathname = "/workspace/agents/my-agent/chats";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Chats")).toBeInTheDocument();
  });

  test("renders agent chats with thread breadcrumb", () => {
    mockPathname = "/workspace/agents/my-agent/chats/thread-123";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Untitled")).toBeInTheDocument();
  });

  test("does not render Untitled for new chat", () => {
    mockPathname = "/workspace/agents/my-agent/chats/new";
    render(<WorkspaceBreadcrumb />);
    expect(screen.queryByText("Untitled")).not.toBeInTheDocument();
  });

  test("renders workflows breadcrumb", () => {
    mockPathname = "/workspace/workflows";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Workspace")).toBeInTheDocument();
    expect(screen.getByText("Workflows")).toBeInTheDocument();
  });

  test("renders workflow detail breadcrumb", () => {
    mockPathname = "/workspace/workflows/my-workflow";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("my-workflow")).toBeInTheDocument();
  });

  test("renders workflow edit breadcrumb", () => {
    mockPathname = "/workspace/workflows/my-workflow/edit";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Edit")).toBeInTheDocument();
  });

  test("renders workflow runs breadcrumb", () => {
    mockPathname = "/workspace/workflows/my-workflow/runs";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Runs")).toBeInTheDocument();
  });

  test("renders library breadcrumb", () => {
    mockPathname = "/workspace/library";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Workspace")).toBeInTheDocument();
    expect(screen.getByText("Library")).toBeInTheDocument();
  });

  test("renders library quality breadcrumb", () => {
    mockPathname = "/workspace/library/quality";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Library")).toBeInTheDocument();
    expect(screen.getByText("Revisions & evaluation")).toBeInTheDocument();
  });

  test("renders admin breadcrumb", () => {
    mockPathname = "/workspace/admin";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Admin")).toBeInTheDocument();
  });

  test("renders admin users breadcrumb", () => {
    mockPathname = "/workspace/admin/users";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Users")).toBeInTheDocument();
  });

  test("renders admin agents (departments) breadcrumb", () => {
    mockPathname = "/workspace/admin/agents";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Departments")).toBeInTheDocument();
  });

  test("renders chats with thread breadcrumb", () => {
    mockPathname = "/workspace/chats/thread-abc";
    render(<WorkspaceBreadcrumb />);
    expect(screen.getByText("Untitled")).toBeInTheDocument();
  });

  test("does not render Untitled for new chat in chats", () => {
    mockPathname = "/workspace/chats/new";
    render(<WorkspaceBreadcrumb />);
    expect(screen.queryByText("Untitled")).not.toBeInTheDocument();
  });

  test("renders separators between items", () => {
    mockPathname = "/workspace/chats";
    render(<WorkspaceBreadcrumb />);
    const separators = screen.getAllByTestId("breadcrumb-separator");
    expect(separators.length).toBeGreaterThan(0);
    const list = screen.getByTestId("breadcrumb-list");
    expect(list.children).toHaveLength(3);
    expect(Array.from(list.children).map((child) => child.tagName)).toEqual([
      "LI",
      "LI",
      "LI",
    ]);
  });

  test("returns null for non-workspace paths", () => {
    mockPathname = "/other/path";
    const { container } = render(<WorkspaceBreadcrumb />);
    expect(container.innerHTML).toBe("");
  });
});
