import { render, screen, cleanup } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach, afterEach } from "vitest";

const mockLocaleState = vi.hoisted(() => ({
  locale: "zh-CN" as "zh-CN" | "en-US",
  skills: [] as Array<Record<string, unknown>>,
  t: undefined as
    | { scenarios?: { chips?: Record<string, string> } }
    | undefined,
}));

const defaultSkills = [
  {
    slug: "deep-research",
    name: "深度研究",
    description: "Raw deep research description",
    category: "public",
  },
  {
    slug: "translate",
    name: "翻译润色",
    description: "Translate description",
    category: "public",
  },
  {
    slug: "en-fallback",
    name: "英文回退",
    description: "",
    description_zh: "中文回退",
    category: "public",
  },
  {
    slug: "blank-skill",
    name: "空白技能",
    description: "   ",
    category: "public",
  },
];

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    t: mockLocaleState.t ?? {},
    locale: mockLocaleState.locale,
  }),
}));

vi.mock("@/core/skills/hooks", () => ({
  useSkills: () => ({
    skills: mockLocaleState.skills,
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

import { TaskChipBar } from "@/components/workspace/scenario/task-chip-bar";
import type { TaskChip } from "@/core/scenarios/types";

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  vi.clearAllMocks();
  mockLocaleState.locale = "zh-CN";
  mockLocaleState.t = undefined;
  mockLocaleState.skills = defaultSkills.map((skill) => ({ ...skill }));
});

const chips: TaskChip[] = [
  {
    taskId: "task-1",
    label: "Chip One",
    skillName: "skill-1",
    promptTemplate: "tpl1",
  },
  {
    taskId: "task-2",
    label: "Chip Two",
    skillName: "skill-2",
    promptTemplate: "tpl2",
  },
  {
    taskId: "task-3",
    label: "Chip Three",
    skillName: "skill-3",
    promptTemplate: "tpl3",
  },
];

describe("TaskChipBar", () => {
  it("chips=[] → returns null", () => {
    const { container } = render(
      <TaskChipBar chips={[]} selectedTaskId={null} onSelect={vi.fn()} />,
    );
    expect(screen.queryByTestId("task-chip-bar")).not.toBeInTheDocument();
    expect(container.innerHTML).toBe("");
  });

  it("renders correct number of chips", () => {
    render(
      <TaskChipBar chips={chips} selectedTaskId={null} onSelect={vi.fn()} />,
    );
    expect(screen.getAllByRole("tab")).toHaveLength(3);
  });

  it("keeps the chip row centered while allowing an overflowing row to scroll", () => {
    render(
      <TaskChipBar chips={chips} selectedTaskId={null} onSelect={vi.fn()} />,
    );
    expect(screen.getByTestId("task-chip-bar")).toHaveClass(
      "w-max",
      "min-w-full",
      "justify-center",
      "overflow-x-auto",
    );
  });

  it("keeps same-skill tasks distinct without a duplicate-key warning", () => {
    const onSelect = vi.fn();
    const consoleError = vi
      .spyOn(console, "error")
      .mockImplementation(() => undefined);

    render(
      <TaskChipBar
        chips={[
          {
            taskId: "document-summary",
            label: "文档摘要",
            skillName: "summarize",
            promptTemplate: "document template",
          },
          {
            taskId: "meeting-minutes",
            label: "会议纪要",
            skillName: "summarize",
            promptTemplate: "meeting template",
          },
        ]}
        selectedTaskId={null}
        onSelect={onSelect}
      />,
    );

    expect(screen.getAllByRole("tab")).toHaveLength(2);
    expect(consoleError).not.toHaveBeenCalledWith(
      expect.stringContaining('unique "key"'),
    );
    consoleError.mockRestore();
  });

  it("selected chip has aria-selected=true", () => {
    render(
      <TaskChipBar chips={chips} selectedTaskId="task-2" onSelect={vi.fn()} />,
    );
    const tab2 = screen.getByRole("tab", { name: "Chip Two" });
    expect(tab2).toHaveAttribute("aria-selected", "true");
    expect(tab2).toHaveAttribute("data-state", "active");

    const tab1 = screen.getByRole("tab", { name: "Chip One" });
    expect(tab1).toHaveAttribute("aria-selected", "false");
  });

  it("clicks chip → onSelect(taskId) called", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <TaskChipBar chips={chips} selectedTaskId={null} onSelect={onSelect} />,
    );

    await user.click(screen.getByRole("tab", { name: "Chip Two" }));
    expect(onSelect).toHaveBeenCalledWith("task-2");
  });

  it("ArrowRight cycles to next chip", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <TaskChipBar chips={chips} selectedTaskId="task-1" onSelect={onSelect} />,
    );

    const tab = screen.getByRole("tab", { name: "Chip One" });
    tab.focus();
    await user.keyboard("{ArrowRight}");
    expect(onSelect).toHaveBeenCalledWith("task-2");
  });

  it("ArrowLeft cycles to previous chip", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <TaskChipBar chips={chips} selectedTaskId="task-1" onSelect={onSelect} />,
    );

    const tab = screen.getByRole("tab", { name: "Chip One" });
    tab.focus();
    await user.keyboard("{ArrowLeft}");
    expect(onSelect).toHaveBeenCalledWith("task-3");
  });

  it("clicks already selected chip → toggle off (onSelect called with taskId again)", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <TaskChipBar chips={chips} selectedTaskId="task-1" onSelect={onSelect} />,
    );

    await user.click(screen.getByRole("tab", { name: "Chip One" }));
    expect(onSelect).toHaveBeenCalledWith("task-1");
  });
});

describe("TaskChipBar descriptions", () => {
  const describedChips: TaskChip[] = [
    {
      taskId: "task-deep-research",
      label: "深度研究",
      skillName: "deep-research",
      promptTemplate: "tpl",
    },
    {
      taskId: "task-translate",
      label: "翻译润色",
      skillName: "translate",
      promptTemplate: "tpl",
    },
    {
      taskId: "task-en-fallback",
      label: "英文回退",
      skillName: "en-fallback",
      promptTemplate: "tpl",
    },
    {
      taskId: "task-unknown",
      label: "未知技能",
      skillName: "no-such-skill",
      promptTemplate: "tpl",
    },
  ];

  const contents = () =>
    screen.getAllByTestId("tooltip-content").map((node) => node.textContent);

  it("zh-CN uses curated descriptions and falls back to description_zh", () => {
    mockLocaleState.locale = "zh-CN";
    render(
      <TaskChipBar
        chips={describedChips}
        selectedTaskId={null}
        onSelect={vi.fn()}
      />,
    );

    const titles = contents();
    expect(titles).toEqual([
      "围绕一个问题开展多角度联网研究，整理高可信来源和证据链。",
      "翻译并润色多语言文本，保持术语、格式、占位符和语气稳定。",
      "中文回退",
    ]);
    expect(titles).not.toContain("Raw deep research description");
    expect(titles).not.toContain("Translate description");
    expect(screen.getAllByTestId("tooltip")).toHaveLength(3);
  });

  it("en-US uses source descriptions and falls back to description_zh", () => {
    mockLocaleState.locale = "en-US";
    render(
      <TaskChipBar
        chips={describedChips}
        selectedTaskId={null}
        onSelect={vi.fn()}
      />,
    );

    expect(contents()).toEqual([
      "Raw deep research description",
      "Translate description",
      "中文回退",
    ]);
  });

  it("does not apply curated descriptions to non-public skills", () => {
    mockLocaleState.locale = "zh-CN";
    mockLocaleState.skills = [
      {
        slug: "deep-research",
        name: "自定义深度研究",
        description: "Custom raw description",
        category: "custom",
      },
    ];
    render(
      <TaskChipBar
        chips={[describedChips[0]!]}
        selectedTaskId={null}
        onSelect={vi.fn()}
      />,
    );

    expect(contents()).toEqual(["Custom raw description"]);
  });

  it("renders no tooltip for blank descriptions", () => {
    render(
      <TaskChipBar
        chips={[
          {
            taskId: "task-blank",
            label: "空白技能",
            skillName: "blank-skill",
            promptTemplate: "tpl",
          },
        ]}
        selectedTaskId={null}
        onSelect={vi.fn()}
      />,
    );

    expect(screen.getByRole("tab", { name: "空白技能" })).toBeInTheDocument();
    expect(screen.queryAllByTestId("tooltip")).toHaveLength(0);
  });

  it("renders unmatched skills with no tooltip", () => {
    mockLocaleState.locale = "zh-CN";
    render(
      <TaskChipBar
        chips={describedChips}
        selectedTaskId={null}
        onSelect={vi.fn()}
      />,
    );

    expect(screen.getAllByTestId("tooltip")).toHaveLength(3);
    expect(screen.getByRole("tab", { name: "未知技能" })).toBeInTheDocument();
  });

  it("matches chips by display name and by trimmed case-insensitive slug", () => {
    mockLocaleState.locale = "zh-CN";
    render(
      <TaskChipBar
        chips={[
          {
            taskId: "task-display-name",
            label: "显示名引用",
            skillName: "深度研究",
            promptTemplate: "tpl",
          },
          {
            taskId: "task-padded-slug",
            label: "大写带空白 slug 引用",
            skillName: "  DEEP-RESEARCH  ",
            promptTemplate: "tpl",
          },
        ]}
        selectedTaskId={null}
        onSelect={vi.fn()}
      />,
    );

    expect(contents()).toEqual([
      "围绕一个问题开展多角度联网研究，整理高可信来源和证据链。",
      "围绕一个问题开展多角度联网研究，整理高可信来源和证据链。",
    ]);
  });

  it("resolves a name collision to the later slug match", () => {
    mockLocaleState.locale = "en-US";
    mockLocaleState.skills = [
      {
        slug: "name-hit-skill",
        name: "deep-research",
        description: "Name hit description",
        category: "custom",
      },
      {
        slug: "deep-research",
        name: "其他技能",
        description: "Slug hit description",
        category: "custom",
      },
    ];
    render(
      <TaskChipBar
        chips={[describedChips[0]!]}
        selectedTaskId={null}
        onSelect={vi.fn()}
      />,
    );

    expect(contents()).toEqual(["Slug hit description"]);
  });

  it("uses the first catalog match within the same field layer", () => {
    mockLocaleState.locale = "en-US";
    mockLocaleState.skills = [
      {
        slug: "first-skill",
        name: "同名技能",
        description: "First catalog description",
        category: "custom",
      },
      {
        slug: "second-skill",
        name: "同名技能",
        description: "Second catalog description",
        category: "custom",
      },
    ];
    render(
      <TaskChipBar
        chips={[
          {
            taskId: "task-duplicate-name",
            label: "同名技能",
            skillName: "同名技能",
            promptTemplate: "tpl",
          },
        ]}
        selectedTaskId={null}
        onSelect={vi.fn()}
      />,
    );

    expect(contents()).toEqual(["First catalog description"]);
  });

  it("still resolves disabled skills because chip lookup does not filter enabled", () => {
    mockLocaleState.locale = "zh-CN";
    mockLocaleState.skills = [
      {
        slug: "disabled-skill",
        name: "停用技能",
        description: "Disabled raw description",
        category: "custom",
        enabled: false,
      },
    ];
    render(
      <TaskChipBar
        chips={[
          {
            taskId: "task-disabled",
            label: "停用技能",
            skillName: "disabled-skill",
            promptTemplate: "tpl",
          },
        ]}
        selectedTaskId={null}
        onSelect={vi.fn()}
      />,
    );

    expect(contents()).toEqual(["Disabled raw description"]);
  });
});

describe("TaskChipBar dictionary labels", () => {
  it("prefers the taskId-keyed entry so shared-skill chips stay distinct", () => {
    mockLocaleState.t = {
      scenarios: {
        chips: {
          summarize: "Shared skill name",
          "meeting-minutes": "Dedicated minutes",
        },
      },
    };
    render(
      <TaskChipBar
        chips={[
          {
            taskId: "document-summary",
            label: "Configured one",
            skillName: "summarize",
            promptTemplate: "doc template",
          },
          {
            taskId: "meeting-minutes",
            label: "Configured two",
            skillName: "summarize",
            promptTemplate: "meeting template",
          },
        ]}
        selectedTaskId={null}
        onSelect={vi.fn()}
      />,
    );

    // The shared skill resolves to its skillName entry; the chip with a
    // taskId entry keeps its own label instead of the shared one.
    expect(
      screen.getByRole("tab", { name: "Shared skill name" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("tab", { name: "Dedicated minutes" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("tab", { name: "Configured one" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("tab", { name: "Configured two" }),
    ).not.toBeInTheDocument();
  });

  it("falls back to the skillName-keyed entry when no taskId entry exists", () => {
    mockLocaleState.t = {
      scenarios: { chips: { "skill-2": "Skill Two localized" } },
    };
    render(
      <TaskChipBar chips={chips} selectedTaskId={null} onSelect={vi.fn()} />,
    );

    expect(
      screen.getByRole("tab", { name: "Skill Two localized" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Chip One" })).toBeInTheDocument();
  });

  it("falls back to configured labels when the dictionary is absent", () => {
    render(
      <TaskChipBar chips={chips} selectedTaskId={null} onSelect={vi.fn()} />,
    );

    expect(screen.getByRole("tab", { name: "Chip One" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Chip Two" })).toBeInTheDocument();
  });
});
