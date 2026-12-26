import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, cleanup } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

const state = vi.hoisted(() => ({
  locale: "zh-CN" as "zh-CN" | "en-US",
  enableSkill: vi.fn(),
  importSkill: vi.fn(),
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
  skills: [] as Array<Record<string, unknown>>,
}));

const defaultSkills = [
  {
    resource_id: "res-academic",
    slug: "academic-paper-review",
    name: "学术论文评审",
    description: "Raw trigger description",
    category: "public",
    license: "MIT",
    enabled: true,
    can_modify: true,
  },
  {
    resource_id: "res-unlisted",
    slug: "unlisted-skill",
    name: "未收录技能",
    description: "Unlisted description",
    category: "public",
    license: "MIT",
    enabled: false,
    can_modify: true,
  },
  {
    resource_id: "res-custom",
    slug: "deep-research",
    name: "自定义深度研究",
    description: "Custom raw description",
    category: "custom",
    license: "MIT",
    enabled: true,
    can_modify: true,
  },
];

const CURATED_TITLE = "学术论文审阅";
const CURATED_DESCRIPTION =
  "评审上传的论文 PDF，检查方法、贡献、文献定位并生成结构化审稿意见。";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("next/dynamic", () => ({
  default: () => () => null,
}));

vi.mock("sonner", () => ({
  toast: { error: state.toastError, success: state.toastSuccess },
}));

vi.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({ user: { id: "user-1", system_role: "super_admin" } }),
}));

vi.mock("@/core/skills/api", () => ({
  MAX_SKILL_ARCHIVE_UPLOAD_BYTES: 100 * 1024 * 1024,
  formatSkillSecurityFindings: (
    findings: Array<{
      rule_id: string;
      file?: string | null;
      line?: number | null;
      message: string;
    }>,
  ) =>
    findings
      .map(
        (f) =>
          `${f.rule_id} · ${f.file ?? "archive"}${f.line == null ? "" : `:${f.line}`}: ${f.message}`,
      )
      .join("\n"),
  importSkill: state.importSkill,
  reloadSkills: vi.fn(),
  SkillRequestError: class SkillRequestError extends Error {
    status: number;
    findings: Array<{
      rule_id: string;
      file?: string | null;
      line?: number | null;
      message: string;
    }>;
    constructor(
      status: number,
      message: string,
      options: {
        findings?: Array<{
          rule_id: string;
          file?: string | null;
          line?: number | null;
          message: string;
        }>;
      } = {},
    ) {
      super(message);
      this.name = "SkillRequestError";
      this.status = status;
      this.findings = options.findings ?? [];
    }
    get isAdminRequired() {
      return this.status === 403;
    }
  },
}));

vi.mock("@/core/skills/hooks", () => ({
  useSkills: () => ({
    skills: state.skills,
    isLoading: false,
    error: null,
  }),
  useEnableSkill: () => ({
    mutate: state.enableSkill,
    isPending: false,
  }),
}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    locale: state.locale,
    t: {
      common: { loading: "Loading...", error: "Error" },
      capabilities: {
        builtin: "Built-in",
        custom: "Custom",
        integrationSkills: "Integration skills",
        sharedSkills: "Shared skills",
        availableSkills: "Available skills",
        skillHint: "Skill hint",
        community: "Community",
        allSkills: "All skills",
        noResults: "No matching skills",
        communityTitle: "Community skills",
        communityDescription: "No community skills yet",
        enabled: "Enabled",
        disabled: "Disabled",
        details: "Details",
        skillEnabled: "Skill enabled",
      },
      settings: {
        skills: {
          adminRequired: "Admin required",
          installingArchive: "Installing archive",
          installFromFile: "Install from file",
          createSkill: "Create skill",
          exportSkill: "Export skill",
          invalidArchive: "Invalid archive",
          importSuccess: "Skill imported",
          installAdminRequired: "Admin required",
          archiveTooLarge: "Archive too large",
          installFailed: "Install failed",
          emptyTitle: "No skills yet",
          emptyDescription: "Create or install a skill",
          emptyButton: "Create",
        },
      },
    },
  }),
}));

import { SkillGallery } from "@/components/workspace/capabilities/skill-gallery";

function renderGallery(props: { query?: string } = {}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const ui: ReactElement = (
    <QueryClientProvider client={client}>
      <SkillGallery {...props} />
    </QueryClientProvider>
  );
  return render(ui);
}

beforeEach(() => {
  vi.clearAllMocks();
  state.locale = "zh-CN";
  state.skills = [...defaultSkills];
});

afterEach(() => {
  cleanup();
});

describe("SkillGallery presentation", () => {
  test("zh-CN renders curated title/description/icon for curated slugs even when name is a display name", () => {
    const { container } = renderGallery();

    expect(screen.getByText(CURATED_TITLE)).toBeInTheDocument();
    expect(screen.getByText(CURATED_DESCRIPTION)).toBeInTheDocument();
    expect(screen.getByText("未收录技能")).toBeInTheDocument();
    expect(screen.getByText("Unlisted description")).toBeInTheDocument();
    expect(
      screen.queryByText("Raw trigger description"),
    ).not.toBeInTheDocument();

    const cards = container.querySelectorAll(
      ".workbench-resource-card, article",
    );
    const academicCard = [...cards].find((card) =>
      card.textContent?.includes(CURATED_TITLE),
    );
    const unlistedCard = [...cards].find((card) =>
      card.textContent?.includes("未收录技能"),
    );
    expect(academicCard?.querySelector(".lucide-book-open")).not.toBeNull();
    expect(unlistedCard?.querySelector(".lucide-sparkles")).not.toBeNull();
  });

  test("custom skills with a curated slug are not shadowed by curated copy", async () => {
    const user = userEvent.setup();
    const { container } = renderGallery();

    await user.click(screen.getByRole("tab", { name: "All skills" }));
    const cards = container.querySelectorAll("article");
    const customCard = [...cards].find((card) =>
      card.textContent?.includes("自定义深度研究"),
    );
    expect(customCard).toBeDefined();
    expect(customCard?.querySelector(".lucide-book-open")).toBeNull();
    expect(customCard?.querySelector(".lucide-sparkles")).not.toBeNull();
  });

  test("dialog body uses the same presented title and description as the card", async () => {
    const user = userEvent.setup();
    renderGallery();

    await user.click(
      screen.getByRole("button", { name: `Details ${CURATED_TITLE}` }),
    );

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getAllByText(CURATED_TITLE).length).toBeGreaterThanOrEqual(2);
    expect(
      screen.getAllByText(CURATED_DESCRIPTION).length,
    ).toBeGreaterThanOrEqual(2);
    expect(
      screen.queryByText("Raw trigger description"),
    ).not.toBeInTheDocument();
    expect(
      document.querySelectorAll(".lucide-book-open").length,
    ).toBeGreaterThanOrEqual(2);
  });

  test("en-US falls back to source copy while keeping the curated icon", () => {
    state.locale = "en-US";
    const { container } = renderGallery();

    expect(screen.getByText("academic-paper-review")).toBeInTheDocument();
    expect(screen.getByText("Raw trigger description")).toBeInTheDocument();
    expect(screen.getByText("unlisted-skill")).toBeInTheDocument();
    expect(screen.queryByText("学术论文评审")).not.toBeInTheDocument();
    expect(screen.queryByText("未收录技能")).not.toBeInTheDocument();
    expect(screen.queryByText(CURATED_TITLE)).not.toBeInTheDocument();
    expect(screen.queryByText(CURATED_DESCRIPTION)).not.toBeInTheDocument();
    const curatedCard = [...container.querySelectorAll("article")].find(
      (card) => card.textContent?.includes("academic-paper-review"),
    );
    expect(curatedCard?.querySelector(".lucide-book-open")).not.toBeNull();
  });

  test("search matches presented title, presented description, and identity fields", () => {
    const byTitle = renderGallery({ query: CURATED_TITLE });
    expect(screen.getByText(CURATED_TITLE)).toBeInTheDocument();
    expect(screen.queryByText("未收录技能")).not.toBeInTheDocument();
    byTitle.unmount();

    const byDescription = renderGallery({ query: "文献定位" });
    expect(screen.getByText(CURATED_TITLE)).toBeInTheDocument();
    expect(screen.queryByText("未收录技能")).not.toBeInTheDocument();
    byDescription.unmount();

    const bySlug = renderGallery({ query: "unlisted-skill" });
    expect(screen.getByText("未收录技能")).toBeInTheDocument();
    expect(screen.queryByText(CURATED_TITLE)).not.toBeInTheDocument();
    bySlug.unmount();

    renderGallery({ query: "学术论文评审" });
    expect(screen.getByText(CURATED_TITLE)).toBeInTheDocument();
    expect(screen.queryByText("未收录技能")).not.toBeInTheDocument();
  });

  test("search does not match the hidden raw description overridden by curated copy", () => {
    state.skills = [defaultSkills[0]!];
    renderGallery({ query: "Raw trigger description" });

    expect(screen.queryByText(CURATED_TITLE)).not.toBeInTheDocument();
    expect(screen.getByText("No matching skills")).toBeInTheDocument();
  });

  test("keeps filter tabs and gallery order unchanged", async () => {
    const user = userEvent.setup();
    renderGallery();

    expect(screen.queryByText("自定义深度研究")).not.toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Custom" }));
    expect(screen.getByText("自定义深度研究")).toBeInTheDocument();
    expect(screen.queryByText(CURATED_TITLE)).not.toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "All skills" }));
    const titles = screen
      .getAllByRole("button", { name: /Details / })
      .map((button) => button.getAttribute("aria-label"));
    expect(titles).toEqual([
      `Details ${CURATED_TITLE}`,
      "Details 未收录技能",
      "Details 自定义深度研究",
    ]);
  });

  test("localizes the switch aria label while keeping raw skill identity for enable mutations", async () => {
    const user = userEvent.setup();
    renderGallery();

    const toggle = screen.getByRole("switch", {
      name: "Skill enabled 学术论文审阅",
    });
    expect(
      screen.queryByRole("switch", { name: /学术论文评审/ }),
    ).not.toBeInTheDocument();
    await user.click(toggle);

    expect(state.enableSkill).toHaveBeenCalledWith(
      { skillName: "学术论文评审", enabled: false },
      expect.objectContaining({ onError: expect.any(Function) }),
    );
  });

  test("uses the non-Chinese presented title for en-US aria labels", async () => {
    state.locale = "en-US";
    const user = userEvent.setup();
    renderGallery();

    const toggle = screen.getByRole("switch", {
      name: "Skill enabled academic-paper-review",
    });
    await user.click(toggle);

    expect(state.enableSkill).toHaveBeenCalledWith(
      { skillName: "学术论文评审", enabled: false },
      expect.objectContaining({ onError: expect.any(Function) }),
    );
  });

  // M1: the gallery export gate is a permission condition (can_modify), not
  // the origin-derived category. An owner-admin exporting a bundled skill
  // must keep the gallery entry, consistent with the detail page.
  test("shows export in the dialog for admins who can modify a bundled skill", async () => {
    const user = userEvent.setup();
    state.skills = [
      {
        resource_id: "res-bundled",
        slug: "academic-paper-review",
        name: "学术论文评审",
        description: "Raw trigger description",
        category: "public",
        provenance: "bundled",
        license: "MIT",
        enabled: true,
        can_modify: true,
      },
    ];
    renderGallery();

    await user.click(
      screen.getByRole("button", { name: `Details ${CURATED_TITLE}` }),
    );

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export skill" })).toBeVisible();
  });

  test("hides export in the dialog for skills the admin cannot modify", async () => {
    const user = userEvent.setup();
    state.skills = [
      {
        resource_id: "res-shared-custom",
        slug: "deep-research",
        name: "自定义深度研究",
        description: "Custom raw description",
        category: "custom",
        provenance: "user",
        license: "MIT",
        enabled: true,
        can_modify: false,
      },
    ];
    renderGallery();

    await user.click(screen.getByRole("tab", { name: "Custom" }));
    await user.click(
      screen.getByRole("button", { name: "Details 自定义深度研究" }),
    );

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Export skill" }),
    ).not.toBeInTheDocument();
  });

  test("rejects archives larger than 100 MiB before uploading", async () => {
    const user = userEvent.setup();
    renderGallery();
    const input =
      document.querySelector<HTMLInputElement>('input[type="file"]')!;
    const huge = new File(["x"], "huge.skill", {
      type: "application/octet-stream",
    });
    Object.defineProperty(huge, "size", { value: 100 * 1024 * 1024 + 1 });

    await user.upload(input, huge);

    expect(state.importSkill).not.toHaveBeenCalled();
    expect(state.toastError).toHaveBeenCalledWith("Archive too large");
  });

  test("displays formatted security findings when importSkill throws SkillRequestError", async () => {
    const { SkillRequestError } = await import("@/core/skills/api");
    state.importSkill.mockRejectedValueOnce(
      new SkillRequestError(400, "Blocked by scan", {
        findings: [
          {
            rule_id: "shell-exec",
            severity: "HIGH",
            file: "scripts/run.py",
            line: 3,
            message: "Uses shell.",
            remediation: null,
          },
        ],
      }),
    );
    const user = userEvent.setup();
    renderGallery();
    const input =
      document.querySelector<HTMLInputElement>('input[type="file"]')!;

    await user.upload(
      input,
      new File(["x"], "bad.skill", { type: "application/octet-stream" }),
    );

    expect(state.importSkill).toHaveBeenCalledTimes(1);
    expect(state.toastError).toHaveBeenCalledWith(
      expect.stringContaining("shell-exec · scripts/run.py:3: Uses shell."),
    );
  });
});
