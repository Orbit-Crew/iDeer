import {
  fireEvent,
  render,
  screen,
  cleanup,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

// ── Mocks ────────────────────────────────────────────────────────────────────

const state = vi.hoisted(() => ({
  locale: "zh-CN" as "zh-CN" | "en-US",
  skills: [] as Array<Record<string, unknown>>,
}));
const mocks = vi.hoisted(() => ({
  importSkill: vi.fn(),
  refetch: vi.fn(),
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
}));

class MockSkillRequestError extends Error {
  readonly status: number;
  readonly findings: Array<Record<string, unknown>>;
  constructor(
    status: number,
    message: string,
    options: { findings?: Array<Record<string, unknown>> } = {},
  ) {
    super(message);
    this.name = "SkillRequestError";
    this.status = status;
    this.findings = options.findings ?? [];
  }
  get isAdminRequired(): boolean {
    return this.status === 403;
  }
}

const CURATED_TITLE = "学术论文审阅";
const CURATED_DESCRIPTION =
  "评审上传的论文 PDF，检查方法、贡献、文献定位并生成结构化审稿意见。";

const defaultSkills = [
  {
    resource_id: "skill-1-id",
    slug: "academic-paper-review",
    name: "学术论文评审",
    description: "Raw paper description",
    category: "public",
  },
  {
    resource_id: "skill-2-id",
    slug: "skill-2",
    name: "技能二",
    description: "Skill 2 description",
    description_zh: "技能二中文简介",
    category: "custom",
  },
];

vi.mock("@/core/skills", () => ({
  useSkills: () => ({
    skills: state.skills,
    isLoading: false,
    refetch: mocks.refetch,
  }),
  archiveSkill: vi.fn(),
  exportSkill: vi.fn(),
  importSkill: mocks.importSkill,
  toggleSkillFavorite: vi.fn(),
  MAX_SKILL_ARCHIVE_UPLOAD_BYTES: 100 * 1024 * 1024,
  SkillRequestError: MockSkillRequestError,
  formatSkillSecurityFindings: (findings: Array<Record<string, unknown>>) =>
    findings
      .map(
        (f) =>
          `${f.severity} ${f.rule_id} · ${f.file ?? "archive"}: ${f.message}`,
      )
      .join("\n"),
}));

vi.mock("sonner", () => ({
  toast: { success: mocks.toastSuccess, error: mocks.toastError },
}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    locale: state.locale,
    t: {
      common: {
        loading: "Loading...",
        favoritesOnly: "Favorites",
        showAll: "Show all",
        import: "Import",
        export: "Export",
      },
      settings: {
        skills: {
          importSuccess: "Skill imported",
          installAdminRequired: "Admin required",
          invalidArchive: "Invalid archive",
          archiveTooLarge: "Archive too large",
          installFailed: "Install failed",
          archiveSuccess: "Skill archived",
          searchPlaceholder: "Search skills...",
          createSkill: "Create skill",
          details: "Details",
          use: "Use",
          noResults: "No matching skills",
        },
      },
    },
  }),
}));

// ── Dynamic import ───────────────────────────────────────────────────────────

let SkillList: typeof import("@/components/workspace/resources/skill-list").SkillList;

beforeEach(async () => {
  vi.clearAllMocks();
  state.locale = "zh-CN";
  state.skills = defaultSkills.map((skill) => ({ ...skill }));
  const mod = await import("@/components/workspace/resources/skill-list");
  SkillList = mod.SkillList;
});

afterEach(() => {
  cleanup();
});

// ── Tests ────────────────────────────────────────────────────────────────────

describe("SkillList", () => {
  test("offers create and import when the skill library is empty", () => {
    state.skills = [];
    render(<SkillList />);

    expect(screen.getByText("No skills found")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Create skill" })).toHaveAttribute(
      "href",
      `/workspace/chats/new?prompt=${encodeURIComponent("请使用 skill-creator 帮我创建一个新技能。")}`,
    );
  });

  test("zh-CN renders presented titles, descriptions, and icons", () => {
    const { container } = render(<SkillList />);

    expect(screen.getByText(CURATED_TITLE)).toBeInTheDocument();
    expect(screen.getByText(CURATED_DESCRIPTION)).toBeInTheDocument();
    expect(screen.getByText("技能二")).toBeInTheDocument();
    expect(screen.getByText("技能二中文简介")).toBeInTheDocument();
    expect(screen.queryByText("Raw paper description")).not.toBeInTheDocument();

    const cards = container.querySelectorAll(".workbench-resource-card");
    expect(cards[0]!.querySelector(".lucide-book-open")).not.toBeNull();
    expect(cards[1]!.querySelector("[class*='lucide-code']")).not.toBeNull();
  });

  test("en-US uses source title/description and keeps the curated icon", () => {
    state.locale = "en-US";
    render(<SkillList />);

    expect(screen.getByText("academic-paper-review")).toBeInTheDocument();
    expect(screen.getByText("Raw paper description")).toBeInTheDocument();
    expect(screen.getByText("skill-2")).toBeInTheDocument();
    expect(screen.getByText("Skill 2 description")).toBeInTheDocument();
    expect(screen.queryByText(CURATED_TITLE)).not.toBeInTheDocument();
    expect(screen.queryByText(CURATED_DESCRIPTION)).not.toBeInTheDocument();
    expect(screen.queryByText("学术论文评审")).not.toBeInTheDocument();
    expect(screen.queryByText("技能二")).not.toBeInTheDocument();
    expect(screen.queryByText("技能二中文简介")).not.toBeInTheDocument();
  });

  test("keeps the title detail link and starts a prefilled skill conversation", () => {
    render(<SkillList />);

    expect(screen.getByRole("link", { name: CURATED_TITLE })).toHaveAttribute(
      "href",
      "/workspace/capabilities/skills/skill-1-id",
    );
    expect(
      screen.queryByRole("link", { name: "Details" }),
    ).not.toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Use" })[0]).toHaveAttribute(
      "href",
      "/workspace/chats/new?prompt=%2Facademic-paper-review%20",
    );
    expect(screen.getAllByRole("link", { name: "Use" })[1]).toHaveAttribute(
      "href",
      "/workspace/chats/new?prompt=%2Fskill-2%20",
    );
  });

  test("encodes reserved characters in the title detail link href", () => {
    // The detail link interpolates the raw identity; like lines 133/191 it
    // must be URL-encoded or reserved characters mangle the URL (report 07-L4).
    state.skills = [
      {
        resource_id: "weird/id?id=1",
        slug: "weird",
        name: "weird",
        description: "Weird identity skill",
        category: "custom",
      },
    ];
    render(<SkillList />);

    expect(screen.getByRole("link", { name: "weird" })).toHaveAttribute(
      "href",
      `/workspace/capabilities/skills/${encodeURIComponent("weird/id?id=1")}`,
    );
  });

  test("en-US search matches authored descriptions and ignores description_zh", async () => {
    state.locale = "en-US";
    const user = userEvent.setup();
    render(<SkillList />);
    const search = screen.getByPlaceholderText("Search skills...");

    expect(screen.getByText("Skill 2 description")).toBeInTheDocument();
    expect(screen.getByText("academic-paper-review")).toBeInTheDocument();
    expect(screen.queryByText("技能二中文简介")).not.toBeInTheDocument();

    await user.type(search, "Skill 2 description");
    expect(screen.getByText("skill-2")).toBeInTheDocument();
    expect(screen.queryByText("academic-paper-review")).not.toBeInTheDocument();

    await user.clear(search);
    await user.type(search, "技能二中文简介");
    expect(screen.queryByText("skill-2")).not.toBeInTheDocument();
    expect(screen.getByText("No matching skills")).toBeInTheDocument();
  });

  test("zh-CN search matches description_zh and ignores the authored description", async () => {
    const user = userEvent.setup();
    render(<SkillList />);
    const search = screen.getByPlaceholderText("Search skills...");

    await user.type(search, "技能二中文简介");
    expect(screen.getByText("技能二")).toBeInTheDocument();
    expect(screen.queryByText(CURATED_TITLE)).not.toBeInTheDocument();

    await user.clear(search);
    await user.type(search, "Skill 2 description");
    expect(screen.queryByText("技能二")).not.toBeInTheDocument();
    expect(screen.getByText("No matching skills")).toBeInTheDocument();
  });

  test("search uses presented copy and identity without hidden raw descriptions", async () => {
    const user = userEvent.setup();
    render(<SkillList />);
    const search = screen.getByPlaceholderText("Search skills...");

    await user.type(search, CURATED_TITLE);
    expect(screen.getByText(CURATED_TITLE)).toBeInTheDocument();
    expect(screen.queryByText("技能二")).not.toBeInTheDocument();

    await user.clear(search);
    await user.type(search, "文献定位");
    expect(screen.getByText(CURATED_TITLE)).toBeInTheDocument();
    expect(screen.queryByText("技能二")).not.toBeInTheDocument();

    await user.clear(search);
    await user.type(search, "skill-2");
    expect(screen.getByText("技能二")).toBeInTheDocument();
    expect(screen.queryByText(CURATED_TITLE)).not.toBeInTheDocument();

    await user.clear(search);
    await user.type(search, "学术论文评审");
    expect(screen.getByText(CURATED_TITLE)).toBeInTheDocument();
    expect(screen.queryByText("技能二")).not.toBeInTheDocument();

    await user.clear(search);
    await user.type(search, "Raw paper description");
    expect(screen.queryByText(CURATED_TITLE)).not.toBeInTheDocument();
    expect(screen.getByText("No matching skills")).toBeInTheDocument();
  });

  test("matches the expert toolbar icon affordances", () => {
    render(<SkillList />);

    expect(screen.getByPlaceholderText("Search skills...")).toHaveClass("pl-8");
    const favoritesButtons = screen.getAllByRole("button", {
      name: "Favorites",
    });
    expect(favoritesButtons[0]).toContainElement(
      favoritesButtons[0]!.querySelector("svg"),
    );
  });

  test("clamps card descriptions to two lines while retaining full detail link", () => {
    render(<SkillList />);
    expect(screen.getByText(CURATED_DESCRIPTION)).toHaveClass(
      "line-clamp-2",
      "min-h-[3rem]",
    );
  });

  test("rejects an oversized .skill archive before calling importSkill", async () => {
    const { container } = render(<SkillList />);
    const file = new File(["x"], "big.skill");
    Object.defineProperty(file, "size", { value: 100 * 1024 * 1024 + 1 });
    const input =
      container.querySelector<HTMLInputElement>('input[type="file"]')!;
    fireEvent.change(input, { target: { files: [file] } });
    await waitFor(() =>
      expect(mocks.toastError).toHaveBeenCalledWith("Archive too large"),
    );
    expect(mocks.importSkill).not.toHaveBeenCalled();
    expect(mocks.refetch).not.toHaveBeenCalled();
  });

  test("rejects a non-.skill file before calling importSkill", async () => {
    const { container } = render(<SkillList />);
    const file = new File(["x"], "notes.txt");
    const input =
      container.querySelector<HTMLInputElement>('input[type="file"]')!;
    fireEvent.change(input, { target: { files: [file] } });
    await waitFor(() =>
      expect(mocks.toastError).toHaveBeenCalledWith("Invalid archive"),
    );
    expect(mocks.importSkill).not.toHaveBeenCalled();
  });

  test("shows security findings and keeps the original skills on import failure", async () => {
    mocks.importSkill.mockRejectedValueOnce(
      new MockSkillRequestError(400, "Skill rejected", {
        findings: [
          {
            rule_id: "script-execution",
            severity: "high",
            file: "run.sh",
            line: 3,
            message: "Executes arbitrary script",
          },
        ],
      }),
    );
    const { container } = render(<SkillList />);
    const input =
      container.querySelector<HTMLInputElement>('input[type="file"]')!;
    fireEvent.change(input, {
      target: { files: [new File(["x"], "evil.skill")] },
    });
    await waitFor(() =>
      expect(mocks.toastError).toHaveBeenCalledWith(
        "Skill rejected\nhigh script-execution · run.sh: Executes arbitrary script",
      ),
    );
    expect(mocks.refetch).not.toHaveBeenCalled();
    // Original skills remain rendered (no optimistic state was dropped).
    expect(screen.getByText(CURATED_TITLE)).toBeInTheDocument();
  });

  test("maps admin-required and 413 import errors to localized toasts", async () => {
    const { container } = render(<SkillList />);
    const input =
      container.querySelector<HTMLInputElement>('input[type="file"]')!;
    mocks.importSkill.mockRejectedValueOnce(
      new MockSkillRequestError(403, "Forbidden"),
    );
    fireEvent.change(input, {
      target: { files: [new File(["x"], "a.skill")] },
    });
    await waitFor(() =>
      expect(mocks.toastError).toHaveBeenCalledWith("Admin required"),
    );
    mocks.importSkill.mockRejectedValueOnce(
      new MockSkillRequestError(413, "Payload too large"),
    );
    fireEvent.change(input, {
      target: { files: [new File(["x"], "b.skill")] },
    });
    await waitFor(() =>
      expect(mocks.toastError).toHaveBeenCalledWith("Archive too large"),
    );
    expect(mocks.refetch).not.toHaveBeenCalled();
  });

  test("refetches and toasts success after a successful import", async () => {
    mocks.importSkill.mockResolvedValueOnce(undefined);
    const { container } = render(<SkillList />);
    const input =
      container.querySelector<HTMLInputElement>('input[type="file"]')!;
    fireEvent.change(input, {
      target: { files: [new File(["x"], "ok.skill")] },
    });
    await waitFor(() =>
      expect(mocks.toastSuccess).toHaveBeenCalledWith("Skill imported"),
    );
    expect(mocks.importSkill).toHaveBeenCalledTimes(1);
    expect(mocks.refetch).toHaveBeenCalledTimes(1);
  });
});
