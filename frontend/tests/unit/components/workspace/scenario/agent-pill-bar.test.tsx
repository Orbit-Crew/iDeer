import { render, screen, cleanup } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach, afterEach } from "vitest";

type MockAgent = {
  slug: string;
  name: string;
  display_name?: string | null;
  description?: string;
  can_modify?: boolean;
  provenance?: string;
};

const state = vi.hoisted(() => ({
  locale: "zh-CN" as "zh-CN" | "en-US",
  agents: [] as MockAgent[],
}));

const defaultAgents: MockAgent[] = [
  {
    slug: "fault-zeroing",
    name: "fault-zeroing",
    display_name: "故障归零专家",
    description: "Full description",
    can_modify: false,
    provenance: "bundled",
  },
  {
    slug: "summarize",
    name: "summarize",
    display_name: "智能摘要专家",
    description: "Description only",
    provenance: "bundled",
  },
];

const FAULT_ZEROING_CURATED =
  "根据资料建立故障树、评估底事件和证据链，生成可审查的归零报告。";
const SUMMARIZE_CURATED =
  "把长文档或对话压缩成重点、结论、行动项和便于复查的结构化摘要。";

vi.mock("@/core/i18n/hooks", async () => {
  const { enUS } = await import("@/core/i18n/locales/en-US");
  const { zhCN } = await import("@/core/i18n/locales/zh-CN");
  return {
    useI18n: () => ({
      locale: state.locale,
      t: state.locale === "zh-CN" ? zhCN : enUS,
    }),
  };
});

vi.mock("@/core/agents/hooks", () => ({
  useAgents: () => ({
    agents: state.agents,
  }),
}));

vi.mock("@/components/workspace/tooltip", () => ({
  Tooltip: ({
    children,
    content,
  }: {
    children: React.ReactNode;
    content?: React.ReactNode;
  }) => (
    <div data-testid="tooltip">
      {children}
      <div data-testid="tooltip-content">{content}</div>
    </div>
  ),
}));

import { AgentPillBar } from "@/components/workspace/scenario/agent-pill-bar";
import { getPillsByScenario } from "@/core/scenarios/config";
import type { AgentPill } from "@/core/scenarios/types";

afterEach(() => {
  cleanup();
});

const pills: AgentPill[] = [
  { agentSlug: "agent-a", label: "Agent A", chips: [] },
  { agentSlug: "agent-b", label: "Agent B", chips: [] },
  { agentSlug: "agent-c", label: "Agent C", chips: [] },
];

describe("AgentPillBar", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    state.locale = "zh-CN";
    state.agents = defaultAgents.map((agent) => ({ ...agent }));
  });

  it("pills=[] → returns null", () => {
    const { container } = render(
      <AgentPillBar pills={[]} selectedSlug={null} onSelect={vi.fn()} />,
    );
    expect(screen.queryByTestId("agent-pill-bar")).not.toBeInTheDocument();
    expect(container.innerHTML).toBe("");
  });

  it("renders correct number of pills", () => {
    render(
      <AgentPillBar pills={pills} selectedSlug={null} onSelect={vi.fn()} />,
    );
    expect(screen.getAllByRole("tab")).toHaveLength(3);
  });

  it("selected pill has aria-selected=true", () => {
    render(
      <AgentPillBar pills={pills} selectedSlug="agent-b" onSelect={vi.fn()} />,
    );
    const tabB = screen.getByRole("tab", { name: "Agent B" });
    expect(tabB).toHaveAttribute("aria-selected", "true");
    expect(tabB).toHaveAttribute("data-state", "active");

    const tabA = screen.getByRole("tab", { name: "Agent A" });
    expect(tabA).toHaveAttribute("aria-selected", "false");
  });

  it("clicks pill → onSelect(agentSlug) called", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <AgentPillBar pills={pills} selectedSlug={null} onSelect={onSelect} />,
    );

    await user.click(screen.getByRole("tab", { name: "Agent B" }));
    expect(onSelect).toHaveBeenCalledWith("agent-b");
  });

  it("ArrowRight cycles to next pill", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <AgentPillBar pills={pills} selectedSlug="agent-a" onSelect={onSelect} />,
    );

    const tab = screen.getByRole("tab", { name: "Agent A" });
    tab.focus();
    await user.keyboard("{ArrowRight}");
    expect(onSelect).toHaveBeenCalledWith("agent-b");
  });

  it("ArrowLeft cycles to previous pill", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <AgentPillBar pills={pills} selectedSlug="agent-a" onSelect={onSelect} />,
    );

    const tab = screen.getByRole("tab", { name: "Agent A" });
    tab.focus();
    await user.keyboard("{ArrowLeft}");
    expect(onSelect).toHaveBeenCalledWith("agent-c");
  });

  it("clicks already selected pill → toggle off (onSelect called with slug again)", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <AgentPillBar pills={pills} selectedSlug="agent-a" onSelect={onSelect} />,
    );

    await user.click(screen.getByRole("tab", { name: "Agent A" }));
    expect(onSelect).toHaveBeenCalledWith("agent-a");
  });
});

describe("AgentPillBar descriptions", () => {
  const describedPills: AgentPill[] = [
    { agentSlug: "fault-zeroing", label: "故障归零" },
    { agentSlug: "summarize", label: "智能摘要" },
    { agentSlug: "unknown-agent", label: "未知专家" },
  ];

  const contents = () =>
    screen.getAllByTestId("tooltip-content").map((node) => node.textContent);

  beforeEach(() => {
    vi.clearAllMocks();
    state.locale = "zh-CN";
    state.agents = defaultAgents.map((agent) => ({ ...agent }));
  });

  it("uses curated zh-CN copy for the tooltip while keeping the pill label", () => {
    render(
      <AgentPillBar
        pills={describedPills}
        selectedSlug={null}
        onSelect={vi.fn()}
      />,
    );

    expect(contents()).toEqual([FAULT_ZEROING_CURATED, SUMMARIZE_CURATED]);
    expect(screen.queryByText("Full description")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "故障归零" })).toBeInTheDocument();
  });

  it("keeps curated copy for bundled origin even when can_modify is true", () => {
    state.agents = defaultAgents.map((agent, index) =>
      index === 0 ? { ...agent, can_modify: true } : { ...agent },
    );
    render(
      <AgentPillBar
        pills={describedPills}
        selectedSlug={null}
        onSelect={vi.fn()}
      />,
    );

    expect(contents()).toContain(FAULT_ZEROING_CURATED);
    expect(contents()).not.toContain("Full description");
  });

  it("does not apply curated copy to user-origin agents", () => {
    state.agents = defaultAgents.map((agent, index) =>
      index === 0
        ? { ...agent, provenance: "user", can_modify: false }
        : { ...agent },
    );
    render(
      <AgentPillBar
        pills={describedPills}
        selectedSlug={null}
        onSelect={vi.fn()}
      />,
    );

    expect(contents()).toContain("Full description");
    expect(contents()).not.toContain(FAULT_ZEROING_CURATED);
  });

  it("falls back to the agent description for en-US", () => {
    state.locale = "en-US";
    render(
      <AgentPillBar
        pills={describedPills}
        selectedSlug={null}
        onSelect={vi.fn()}
      />,
    );

    expect(contents()).toEqual(["Full description", "Description only"]);
  });

  it("renders unmatched agents with no tooltip", () => {
    render(
      <AgentPillBar
        pills={describedPills}
        selectedSlug={null}
        onSelect={vi.fn()}
      />,
    );

    expect(screen.getAllByTestId("tooltip")).toHaveLength(2);
    expect(screen.getByRole("tab", { name: "未知专家" })).toBeInTheDocument();
  });

  it("renders localized pill labels from the active locale dictionary", () => {
    const professional = getPillsByScenario("professional");
    state.locale = "en-US";
    render(
      <AgentPillBar
        pills={professional}
        selectedSlug={null}
        onSelect={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("tab", { name: "Paper Review" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("tab", { name: "Fault Zeroing" }),
    ).toBeInTheDocument();
    cleanup();

    state.locale = "zh-CN";
    render(
      <AgentPillBar
        pills={professional}
        selectedSlug={null}
        onSelect={vi.fn()}
      />,
    );
    expect(screen.getByRole("tab", { name: "论文评审" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "故障归零" })).toBeInTheDocument();
  });

  it("renders no tooltip when the presented description is blank", () => {
    state.locale = "en-US";
    state.agents = [
      {
        slug: "blank-agent",
        name: "blank-agent",
        display_name: "空白专家",
        description: "   ",
        can_modify: true,
      },
    ];
    render(
      <AgentPillBar
        pills={[{ agentSlug: "blank-agent", label: "空白专家" }]}
        selectedSlug={null}
        onSelect={vi.fn()}
      />,
    );

    expect(screen.queryByTestId("tooltip")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "空白专家" })).toBeInTheDocument();
  });
});
