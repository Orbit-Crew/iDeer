import { render, screen, cleanup } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

// ── Mocks ────────────────────────────────────────────────────────────────────

vi.mock("next/navigation", () => ({
  usePathname: () => "/workspace/resources",
  useRouter: () => ({ push: vi.fn() }),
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

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    t: {
      resources: {
        title: "Resources",
        description: "Manage your experts, skills, and connectors",
        experts: "Experts",
        skills: "Skills",
        connectors: "Connectors",
      },
      extensions: {
        title: "Extensions",
        search: "Search extensions",
      },
      // 工作树为能力中心接入搜索框，占位符复用 capabilities 键。
      capabilities: {
        searchSkills: "Search skills by name or purpose",
        searchPlugins: "Search plugins by name or purpose",
        plugins: "Plugins",
      },
    },
  }),
}));

vi.mock("@/components/ui/tabs", () => ({
  Tabs: ({
    children,
    defaultValue,
    value,
  }: {
    children: React.ReactNode;
    defaultValue?: string;
    value?: string;
  }) => (
    <div
      data-testid="tabs"
      data-default-value={defaultValue}
      data-value={value}
    >
      {children}
    </div>
  ),
  TabsList: ({ children }: { children: React.ReactNode }) => (
    <div data-testid="tabs-list">{children}</div>
  ),
  TabsTrigger: ({
    children,
    value,
  }: {
    children: React.ReactNode;
    value: string;
  }) => (
    <button data-testid="tabs-trigger" data-value={value}>
      {children}
    </button>
  ),
  TabsContent: ({
    children,
    value,
  }: {
    children: React.ReactNode;
    value: string;
  }) => (
    <div data-testid="tabs-content" data-value={value}>
      {children}
    </div>
  ),
}));

vi.mock("@/components/workspace/workspace-sidebar-trigger", () => ({
  WorkspaceSidebarTrigger: ({ className }: { className?: string }) => (
    <button aria-label="Toggle Sidebar" className={className} />
  ),
}));
vi.mock("@/components/workspace/capabilities/skill-diagnostics", () => ({
  SkillDiagnostics: () => <div data-testid="skill-diagnostics" />,
}));
vi.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({ user: { id: "u-admin", system_role: "super_admin" } }),
}));
vi.mock("@/env", () => ({
  env: { NEXT_PUBLIC_STATIC_WEBSITE_ONLY: "false" },
}));

vi.mock("@/components/workspace/resources/agent-list", () => ({
  AgentList: () => <div data-testid="agent-list">Agent List</div>,
}));

vi.mock("@/components/workspace/resources/skill-list", () => ({
  SkillList: () => <div data-testid="skill-list">Skill List</div>,
}));

vi.mock("@/components/workspace/resources/connector-list", () => ({
  ConnectorList: () => <div data-testid="connector-list">Connector List</div>,
}));

// 合并后 skills/connectors tab 真实挂载上游 PluginGallery/SkillGallery
//（台账裁决：上游组件必须挂进本地 [tab] 页）；二者内部走 react-query，
// 本测试只覆盖本页结构与本地列表，mock 之。
vi.mock("@/components/workspace/capabilities/plugin-gallery", () => ({
  PluginGallery: () => <div data-testid="plugin-gallery">Plugin Gallery</div>,
}));
vi.mock("@/components/workspace/capabilities/extension-gallery", () => ({
  ExtensionGallery: () => (
    <div data-testid="extension-gallery">Extension Gallery</div>
  ),
}));

// ── Dynamic import ───────────────────────────────────────────────────────────

let ResourceGallery: typeof import("@/components/workspace/resources/resource-gallery").ResourceGallery;

beforeEach(async () => {
  vi.clearAllMocks();
  const mod = await import("@/components/workspace/resources/resource-gallery");
  ResourceGallery = mod.ResourceGallery;
});

afterEach(() => {
  cleanup();
});

// ── Tests ────────────────────────────────────────────────────────────────────

describe("ResourceGallery", () => {
  test("renders page title and description", () => {
    render(<ResourceGallery />);
    expect(screen.getByText("Resources")).toBeInTheDocument();
    expect(
      screen.getByText("Manage your experts, skills, and connectors"),
    ).toBeInTheDocument();
  });

  test("renders the mobile sidebar trigger", () => {
    render(<ResourceGallery />);
    expect(
      screen.getByRole("button", { name: "Toggle Sidebar" }),
    ).toBeInTheDocument();
  });

  test("renders tabs for experts, skills, connectors, plugins, extensions", () => {
    render(<ResourceGallery />);
    expect(screen.getByTestId("tabs")).toBeInTheDocument();
    expect(screen.getByTestId("tabs-list")).toBeInTheDocument();
    expect(screen.getByText("Experts")).toBeInTheDocument();
    expect(screen.getByText("Skills")).toBeInTheDocument();
    expect(screen.getByText("Connectors")).toBeInTheDocument();
    expect(screen.getByText("Plugins")).toBeInTheDocument();
    expect(screen.getByText("Extensions")).toBeInTheDocument();
  });

  test("renders canonical tab content and admin diagnostics", () => {
    render(<ResourceGallery />);
    expect(screen.getByTestId("agent-list")).toBeInTheDocument();
    expect(screen.getByTestId("skill-list")).toBeInTheDocument();
    expect(screen.getByTestId("connector-list")).toBeInTheDocument();
    expect(screen.getByTestId("plugin-gallery")).toBeInTheDocument();
    expect(screen.getByTestId("extension-gallery")).toBeInTheDocument();
    expect(screen.getByTestId("skill-diagnostics")).toBeInTheDocument();
    expect(screen.queryByTestId("skill-gallery")).toBeNull();
  });

  test("uses the tab encoded by the route", () => {
    render(<ResourceGallery />);
    const tabs = screen.getByTestId("tabs");
    expect(tabs.getAttribute("data-value")).toBe("agents");
  });

  test("has correct tab trigger values", () => {
    render(<ResourceGallery />);
    const triggers = screen.getAllByTestId("tabs-trigger");
    expect(triggers.map((t) => t.getAttribute("data-value"))).toEqual([
      "agents",
      "skills",
      "connectors",
      "plugins",
      "extensions",
    ]);
  });
});
