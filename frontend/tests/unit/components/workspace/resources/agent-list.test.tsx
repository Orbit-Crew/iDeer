import { render, screen, cleanup, fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

// ── Mocks ────────────────────────────────────────────────────────────────────

type MockAgent = {
  slug: string;
  name: string;
  display_name: string;
  description: string;
  is_favorited: boolean;
  can_modify?: boolean;
  provenance?: string;
};

const i18nState = vi.hoisted(() => ({
  locale: "zh-CN" as "zh-CN" | "en-US",
}));

const defaultAgents: MockAgent[] = [
  {
    slug: "fault-zeroing",
    name: "fault-zeroing",
    display_name: "故障归零专家",
    description: "Agent 1 raw description",
    is_favorited: false,
    can_modify: false,
    provenance: "bundled",
  },
  {
    slug: "summarize",
    name: "summarize",
    display_name: "智能摘要专家",
    description: "Agent 2 raw description",
    is_favorited: true,
    can_modify: true,
    provenance: "user",
  },
];
let mockAgents: MockAgent[] = defaultAgents;

vi.mock("@/core/agents", () => ({
  useAgents: () => ({
    agents: mockAgents,
    isLoading: false,
    refetch: vi.fn(),
  }),
}));

vi.mock("@/components/workspace/agents/agent-card", () => ({
  AgentCard: ({ agent }: { agent: { name: string } }) => (
    <div data-testid="agent-card">{agent.name}</div>
  ),
}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    locale: i18nState.locale,
    t: {
      agents: {
        newAgent: "New Agent",
        title: "Experts",
        importSuccess: "Imported",
        emptyTitle: "No experts",
        emptyDescription: "Create one",
      },
      common: {
        loading: "Loading",
        showAll: "Show all",
        favoritesOnly: "Favorites",
        import: "Import",
      },
      settings: { skills: { noResults: "No results" } },
    },
  }),
}));

// ── Dynamic import ───────────────────────────────────────────────────────────

let AgentList: typeof import("@/components/workspace/resources/agent-list").AgentList;

beforeEach(async () => {
  vi.clearAllMocks();
  i18nState.locale = "zh-CN";
  mockAgents = defaultAgents.map((agent) => ({ ...agent }));
  const mod = await import("@/components/workspace/resources/agent-list");
  AgentList = mod.AgentList;
});

afterEach(() => {
  cleanup();
});

// ── Tests ────────────────────────────────────────────────────────────────────

describe("AgentList", () => {
  test("displays list of experts (agents)", () => {
    render(<AgentList />);
    expect(screen.getByText("fault-zeroing")).toBeInTheDocument();
    expect(screen.getByText("summarize")).toBeInTheDocument();
  });

  test("renders agent cards in catalog order", () => {
    render(<AgentList />);
    const cards = screen.getAllByTestId("agent-card");
    expect(cards.map((card) => card.textContent)).toEqual([
      "fault-zeroing",
      "summarize",
    ]);
  });

  test("keeps the new-agent action available for an empty catalog", () => {
    mockAgents = [];

    render(<AgentList />);

    const newAgentLink = screen.getAllByRole("link", { name: "New Agent" })[0];
    expect(newAgentLink).toHaveAttribute("href", "/workspace/agents/new");
  });

  test("keeps favorites-only filtering", () => {
    render(<AgentList />);
    fireEvent.click(screen.getByRole("button", { name: "Favorites" }));

    expect(screen.getAllByTestId("agent-card")).toHaveLength(1);
    expect(screen.getByText("summarize")).toBeInTheDocument();
    expect(screen.queryByText("fault-zeroing")).not.toBeInTheDocument();
  });
});

describe("AgentList presentation-aware search", () => {
  const CURATED_DESCRIPTION =
    "根据资料建立故障树、评估底事件和证据链，生成可审查的归零报告。";

  function searchFor(query: string) {
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: query } });
  }

  test("matches presented display_name, curated zh-CN description and identity", () => {
    render(<AgentList />);

    searchFor("故障归零专家");
    expect(screen.getAllByTestId("agent-card")).toHaveLength(1);
    expect(screen.getByText("fault-zeroing")).toBeInTheDocument();

    searchFor("证据链");
    expect(screen.getAllByTestId("agent-card")).toHaveLength(1);
    expect(screen.getByText("fault-zeroing")).toBeInTheDocument();

    searchFor("summarize");
    expect(screen.getAllByTestId("agent-card")).toHaveLength(1);
    expect(screen.getByText("summarize")).toBeInTheDocument();
  });

  test("does not match the raw description replaced by curated zh-CN copy", () => {
    render(<AgentList />);

    searchFor("Agent 1 raw description");

    expect(screen.queryAllByTestId("agent-card")).toHaveLength(0);
    expect(screen.getByText("No results")).toBeInTheDocument();
    expect(screen.queryByText(CURATED_DESCRIPTION)).not.toBeInTheDocument();
  });

  test("keeps the raw description for custom agents when can_modify is true", () => {
    render(<AgentList />);

    searchFor("Agent 2 raw description");

    expect(screen.getAllByTestId("agent-card")).toHaveLength(1);
    expect(screen.getByText("summarize")).toBeInTheDocument();
  });

  test("falls back to the raw description for en-US and ignores zh-CN curated copy", () => {
    i18nState.locale = "en-US";
    render(<AgentList />);

    searchFor("Agent 1 raw description");
    expect(screen.getAllByTestId("agent-card")).toHaveLength(1);
    expect(screen.getByText("fault-zeroing")).toBeInTheDocument();

    searchFor("证据链");
    expect(screen.queryAllByTestId("agent-card")).toHaveLength(0);
  });
});
