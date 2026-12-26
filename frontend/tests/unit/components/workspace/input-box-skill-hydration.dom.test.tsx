import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";

import { PromptInputProvider } from "@/components/ai-elements/prompt-input";
import { InputBox } from "@/components/workspace/input-box";
import { ThreadContext } from "@/components/workspace/messages/context";
import { AuthProvider } from "@/core/auth/AuthProvider";
import { DEFAULT_LOCALE } from "@/core/i18n";
import { I18nProvider } from "@/core/i18n/context";
import type { Skill } from "@/core/skills/type";
import { buildComposerDraftKey } from "@/core/threads/composer-draft";

import { makeTurnSubmitTestController } from "./turn-submit-test-stub";

const skillState = rs.hoisted(() => ({
  skills: [
    {
      name: "research",
      description: "Research a topic",
      category: "general",
      license: "MIT",
      enabled: true,
      editable: false,
    },
  ],
  isLoading: false,
}));

rs.mock("next/navigation", () => ({
  useRouter: () => ({ push: rs.fn(), replace: rs.fn(), refresh: rs.fn() }),
  usePathname: () => "/workspace",
  useSearchParams: () => new URLSearchParams(),
}));

rs.mock("@/core/models/hooks", () => ({
  useModels: () => ({
    models: [],
    tokenUsageEnabled: false,
    isLoading: false,
    isFetching: false,
    error: null,
    refetch: rs.fn(),
  }),
}));

rs.mock("@/core/skills/hooks", () => ({
  useSkills: () => ({
    skills: skillState.skills,
    isLoading: skillState.isLoading,
    error: null,
  }),
}));

const draftKey = buildComposerDraftKey({
  userId: "user-1",
  agentName: "researcher",
  threadId: "thread-1",
});

const RESEARCH_SKILL: Skill = {
  name: "research",
  description: "Research a topic",
  category: "general",
  license: "MIT",
  enabled: true,
  editable: false,
};

const DEEP_RESEARCH_ID = "11111111-1111-5111-8111-111111111111";

function deepResearchSkill(overrides: Partial<Skill> = {}): Skill {
  return {
    resource_id: DEEP_RESEARCH_ID,
    slug: "deep-research",
    name: "深度研究",
    description: "Research a topic",
    category: "general",
    license: "MIT",
    enabled: true,
    editable: false,
    ...overrides,
  };
}

function renderComposer(
  allowedSkillNames?: readonly string[],
  extra: {
    agentSkillNames?: string[] | null;
    agentSkillsLoading?: boolean;
  } = {},
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <I18nProvider initialLocale={DEFAULT_LOCALE}>
      <QueryClientProvider client={queryClient}>
        <AuthProvider
          initialUser={{
            id: "user-1",
            email: "user@example.test",
            system_role: "user",
            needs_setup: false,
            oauth_provider: null,
          }}
        >
          <ThreadContext.Provider
            value={{ thread: { messages: [] } as never, isMock: true }}
          >
            <PromptInputProvider>
              <InputBox
                threadId="thread-1"
                draftAgentName="researcher"
                allowedSkillNames={allowedSkillNames}
                agentSkillNames={extra.agentSkillNames}
                agentSkillsLoading={extra.agentSkillsLoading}
                context={{ mode: "flash" } as never}
                turnSubmit={makeTurnSubmitTestController().controller}
              />
            </PromptInputProvider>
          </ThreadContext.Provider>
        </AuthProvider>
      </QueryClientProvider>
    </I18nProvider>,
  );
}

afterEach(() => {
  rs.restoreAllMocks();
  window.sessionStorage.clear();
  skillState.skills = [RESEARCH_SKILL];
  skillState.isLoading = false;
  cleanup();
});

describe("InputBox skill draft hydration", () => {
  it("waits for the skill catalog before restoring a saved skill as an inline reference", async () => {
    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({ version: 1, text: "topic", skillName: "research" }),
    );
    skillState.isLoading = true;

    const view = renderComposer(["research"]);

    expect(screen.queryByTestId("inline-skill-reference")).toBeNull();
    expect(window.sessionStorage.getItem(draftKey)).toContain(
      '"skillName":"research"',
    );

    skillState.isLoading = false;
    view.rerender(
      <I18nProvider initialLocale={DEFAULT_LOCALE}>
        <QueryClientProvider
          client={
            new QueryClient({
              defaultOptions: {
                queries: { retry: false },
                mutations: { retry: false },
              },
            })
          }
        >
          <AuthProvider
            initialUser={{
              id: "user-1",
              email: "user@example.test",
              system_role: "user",
              needs_setup: false,
              oauth_provider: null,
            }}
          >
            <ThreadContext.Provider
              value={{ thread: { messages: [] } as never, isMock: true }}
            >
              <PromptInputProvider>
                <InputBox
                  threadId="thread-1"
                  draftAgentName="researcher"
                  allowedSkillNames={["research"]}
                  context={{ mode: "flash" } as never}
                  turnSubmit={makeTurnSubmitTestController().controller}
                />
              </PromptInputProvider>
            </ThreadContext.Provider>
          </AuthProvider>
        </QueryClientProvider>
      </I18nProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("inline-skill-reference")).toBeTruthy();
    });
    expect(screen.getByRole("textbox").textContent).toBe("✦research topic");
  });

  it("preserves inherit semantics when no allowlist is set", async () => {
    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({ version: 1, text: "topic", skillName: "research" }),
    );

    renderComposer(undefined);

    await waitFor(() => {
      expect(screen.getByTestId("inline-skill-reference")).toBeTruthy();
    });
  });

  it("folds the saved skill back into editable text when it is not offerable", async () => {
    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({ version: 1, text: "topic", skillName: "research" }),
    );

    renderComposer(["other-skill"]);

    await waitFor(() => {
      expect(screen.getByRole("textbox").textContent).toBe("/research topic");
    });
    expect(screen.queryByTestId("inline-skill-reference")).toBeNull();
  });

  it("restores a saved skill by its enabled name as an inline reference", async () => {
    skillState.skills = [
      deepResearchSkill({ name: "research", slug: "research" }),
    ];
    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({ version: 1, text: "topic", skillName: "research" }),
    );

    renderComposer();

    await waitFor(() => {
      expect(screen.getByTestId("inline-skill-reference")).toBeTruthy();
    });
    expect(screen.getByRole("textbox").textContent).toBe("✦research topic");
  });

  it("restores enabled slug draft selections and degrades legacy resource-id drafts to slash text", async () => {
    skillState.skills = [deepResearchSkill()];

    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({ version: 1, text: "topic", skillName: "deep-research" }),
    );
    renderComposer();
    await waitFor(() => {
      expect(screen.getByTestId("inline-skill-reference")).toBeTruthy();
    });
    expect(screen.getByRole("textbox").textContent).toBe(
      "✦deep-research topic",
    );
    cleanup();

    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({
        version: 1,
        text: "topic",
        skillName: DEEP_RESEARCH_ID,
      }),
    );
    renderComposer();
    await waitFor(() => {
      expect(screen.getByRole("textbox").textContent).toBe(
        `/${DEEP_RESEARCH_ID} topic`,
      );
    });
    expect(screen.queryByTestId("inline-skill-reference")).toBeNull();
  });

  it("degrades a disabled saved skill using the saved reference", async () => {
    skillState.skills = [deepResearchSkill({ enabled: false })];
    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({ version: 1, text: "topic", skillName: "深度研究" }),
    );

    renderComposer();

    await waitFor(() => {
      expect(screen.getByRole("textbox").textContent).toBe("/深度研究 topic");
    });
    expect(screen.queryByTestId("inline-skill-reference")).toBeNull();
  });

  it("degrades an unofferable saved slug using the saved reference", async () => {
    skillState.skills = [deepResearchSkill()];
    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({ version: 1, text: "topic", skillName: "deep-research" }),
    );

    renderComposer(["other-skill"]);

    await waitFor(() => {
      expect(screen.getByRole("textbox").textContent).toBe(
        "/deep-research topic",
      );
    });
    expect(screen.queryByTestId("inline-skill-reference")).toBeNull();
  });
});

describe("InputBox agent skill draft hydration", () => {
  it("waits for the agent scope before restoring a legacy selection as an inline reference", async () => {
    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({ version: 1, text: "topic", skillName: "research" }),
    );

    const view = renderComposer(undefined, {
      agentSkillsLoading: true,
      agentSkillNames: undefined,
    });

    expect(screen.queryByRole("button", { name: "Remove skill" })).toBeNull();
    expect(window.sessionStorage.getItem(draftKey)).toContain(
      '"skillName":"research"',
    );

    view.rerender(
      <I18nProvider initialLocale={DEFAULT_LOCALE}>
        <QueryClientProvider
          client={
            new QueryClient({
              defaultOptions: {
                queries: { retry: false },
                mutations: { retry: false },
              },
            })
          }
        >
          <AuthProvider
            initialUser={{
              id: "user-1",
              email: "user@example.test",
              system_role: "user",
              needs_setup: false,
              oauth_provider: null,
            }}
          >
            <ThreadContext.Provider
              value={{ thread: { messages: [] } as never, isMock: true }}
            >
              <PromptInputProvider>
                <InputBox
                  threadId="thread-1"
                  draftAgentName="researcher"
                  agentSkillNames={["research"]}
                  agentSkillsLoading={false}
                  context={{ mode: "flash" } as never}
                  turnSubmit={makeTurnSubmitTestController().controller}
                />
              </PromptInputProvider>
            </ThreadContext.Provider>
          </AuthProvider>
        </QueryClientProvider>
      </I18nProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("inline-skill-reference")).toBeTruthy();
    });
    expect(screen.getByRole("textbox").textContent).toBe("✦research topic");
  });

  it("preserves inherit semantics when an agent fetch fails", async () => {
    window.sessionStorage.setItem(
      draftKey,
      JSON.stringify({ version: 1, text: "topic", skillName: "research" }),
    );

    renderComposer(undefined, {
      agentSkillsLoading: false,
      agentSkillNames: undefined,
    });

    await waitFor(() => {
      expect(screen.getByTestId("inline-skill-reference")).toBeTruthy();
    });
  });
});
