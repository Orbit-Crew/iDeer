import { afterEach, describe, expect, it, rs } from "@rstest/core";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { toast } from "sonner";

import AgentEditPage from "@/app/workspace/agents/[agent_name]/edit/page";
import { AgentWelcome } from "@/components/workspace/agent-welcome";
import type { Agent } from "@/core/agents";
import { enUS } from "@/core/i18n/locales/en-US";

const { mutateAsync, push } = rs.hoisted(() => ({
  mutateAsync: rs.fn().mockResolvedValue({}),
  push: rs.fn(),
}));

const agent: Agent = {
  name: "reviewer",
  display_name: "代码审查助手",
  description: "",
  model: null,
  tool_groups: null,
  skills: null,
};

rs.mock("next/navigation", () => ({
  useParams: () => ({ agent_name: "reviewer" }),
  useRouter: () => ({ push, replace: rs.fn() }),
}));
rs.mock("@/core/agents", () => ({
  useAgent: () => ({ agent, isLoading: false }),
  useUpdateAgent: () => ({ mutateAsync, isPending: false }),
}));
rs.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({ user: null }),
}));
rs.mock("@/core/models/hooks", () => ({
  useModels: () => ({ models: [] }),
}));
rs.mock("@/core/skills/hooks", () => ({
  useSkills: () => ({ skills: [], isLoading: false, error: null }),
}));
rs.mock("@/core/subagents", () => ({
  useSubagents: () => ({ subagents: [] }),
}));
rs.mock("@/core/resources/api", () => ({
  getResourceDependencies: rs.fn().mockResolvedValue([]),
  listKnowledgeBases: rs.fn().mockResolvedValue([]),
}));
rs.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({ locale: "en-US", t: enUS }),
}));
rs.mock("@/components/workspace/workspace-breadcrumb", () => ({
  WorkspaceBreadcrumb: () => null,
}));
rs.mock(
  "@/components/workspace/capabilities/knowledge-dependency-selector",
  () => ({
    KnowledgeDependencySelector: () => null,
  }),
);
rs.mock("sonner", () => ({
  toast: { success: rs.fn(), error: rs.fn() },
}));

afterEach(() => {
  cleanup();
  mutateAsync.mockClear();
  push.mockClear();
  rs.mocked(toast.error).mockClear();
  rs.mocked(toast.success).mockClear();
});

describe("custom agent display names", () => {
  it("accepts 100 astral code points without an HTML code-unit limit", async () => {
    render(<AgentEditPage />);
    const input = screen.getByLabelText(enUS.agents.settingsDisplayName);
    expect(input.hasAttribute("maxlength")).toBe(false);
    fireEvent.change(input, { target: { value: "🦌".repeat(100) } });
    fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));
    await waitFor(() =>
      expect(mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "reviewer",
          request: expect.objectContaining({ display_name: "🦌".repeat(100) }),
        }),
      ),
    );
  });

  it("rejects 101 astral code points before saving", () => {
    render(<AgentEditPage />);
    const input = screen.getByLabelText(enUS.agents.settingsDisplayName);
    fireEvent.change(input, { target: { value: "🦌".repeat(101) } });
    fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));
    expect(mutateAsync).not.toHaveBeenCalled();
    expect(toast.error).toHaveBeenCalledWith(
      enUS.agents.settingsDisplayNameTooLong,
    );
  });

  it("saves a display name using the stable identifier", async () => {
    render(<AgentEditPage />);
    const input = screen.getByLabelText(enUS.agents.settingsDisplayName);
    fireEvent.change(input, { target: { value: "审查员 🦌" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));
    await waitFor(() =>
      expect(mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "reviewer",
          request: expect.objectContaining({ display_name: "审查员 🦌" }),
        }),
      ),
    );
  });

  it("clears a blank name without renaming the agent", async () => {
    render(<AgentEditPage />);
    const input = screen.getByLabelText(enUS.agents.settingsDisplayName);
    fireEvent.change(input, { target: { value: "  " } });
    fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));
    await waitFor(() =>
      expect(mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "reviewer",
          request: expect.objectContaining({ display_name: null }),
        }),
      ),
    );
  });

  it("shows Unicode names and falls back for legacy or cleared names", () => {
    const { rerender } = render(
      <AgentWelcome agent={agent} agentName="reviewer" />,
    );
    expect(screen.getByText("代码审查助手")).toBeTruthy();
    for (const display_name of [undefined, null, ""]) {
      rerender(
        <AgentWelcome
          agent={{ ...agent, display_name }}
          agentName="reviewer"
        />,
      );
      expect(screen.getByText("reviewer")).toBeTruthy();
    }
  });
});
