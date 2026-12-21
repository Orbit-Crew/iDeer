import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

const {
  exportSkill,
  toastError,
  skillCategory,
  localeState,
  dialogState,
  createVisibilityApplication,
  changeResourceVisibility,
} = vi.hoisted(() => ({
  exportSkill: vi.fn(),
  toastError: vi.fn(),
  skillCategory: { value: "custom" as "custom" | "public" },
  localeState: { locale: "zh-CN" as "zh-CN" | "en-US" },
  dialogState: { props: null as Record<string, any> | null },
  createVisibilityApplication: vi.fn().mockResolvedValue({}),
  changeResourceVisibility: vi.fn().mockResolvedValue({}),
}));

const CURATED_TITLE = "学术论文审阅";
const CURATED_DESCRIPTION =
  "评审上传的论文 PDF，检查方法、贡献、文献定位并生成结构化审稿意见。";

vi.mock("next/navigation", () => ({
  useParams: () => ({ skill_id: "skill-1" }),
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
    locale: localeState.locale,
    t: {
      common: { loading: "Loading" },
      resources: { skills: "Skills" },
      settings: {
        skills: {
          notFound: "Not found",
          backToSkills: "Back",
          use: "Use",
          edit: "Edit",
          export: "Export",
          exportFailed: "Export failed",
          applyVisibility: "Apply",
          information: "Information",
          descriptionLabel: "Description",
          noDescription: "No description",
          usage: "Usage",
          command: "Command",
          input: "Input",
          output: "Output",
          inputDescription: "Input materials",
          outputDescription: "Output results",
          license: "License",
          allowedTools: "Tools",
          internet: "Internet",
          required: "Required",
          notRequired: "Not required",
          version: "Version",
          skillMd: "SKILL.md",
          notSpecified: "Not specified",
          readOnly: "Read only",
        },
      },
    },
  }),
}));
vi.mock("sonner", () => ({ toast: { error: toastError, success: vi.fn() } }));
vi.mock("@/core/skills", () => ({
  exportSkill,
  useSkill: () => ({
    skill: {
      resource_id: "skill-1",
      slug: "academic-paper-review",
      name: "学术论文评审",
      description: "Raw English description",
      description_zh: "完整的技能简介",
      category: skillCategory.value,
      license: "MIT",
      enabled: true,
      visibility: "private",
      can_modify: true,
      read_only: false,
      allowed_tools: [],
      requires_internet: false,
      latest_version: 1,
      skill_md: "---\nname: demo\ndescription: Demo\n---",
    },
    isLoading: false,
    error: null,
  }),
}));
vi.mock("@/components/workspace/workspace-breadcrumb", () => ({
  WorkspaceBreadcrumb: () => null,
}));
vi.mock("@/components/workspace/settings/skill-apply-dialog", () => ({
  SkillApplyDialog: (props: Record<string, any>) => {
    dialogState.props = props;
    return props.open && props.skill ? (
      <div data-testid="apply-dialog-open">{props.skill.name}</div>
    ) : null;
  },
}));
vi.mock("@/core/visibility-applications/api", () => ({
  createVisibilityApplication,
  changeResourceVisibility,
}));

import SkillDetailPage from "@/app/workspace/capabilities/skills/[skill_id]/page";

describe("SkillDetailPage export", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    skillCategory.value = "custom";
    localeState.locale = "zh-CN";
  });

  test("offers visibility application for custom skills", () => {
    render(<SkillDetailPage />);
    expect(screen.getByRole("button", { name: "Apply" })).toBeVisible();
  });

  test("keeps public skills read only for visibility applications", () => {
    skillCategory.value = "public";
    render(<SkillDetailPage />);
    expect(
      screen.queryByRole("button", { name: "Apply" }),
    ).not.toBeInTheDocument();
  });

  test("shows a localized error when export fails", async () => {
    exportSkill.mockRejectedValueOnce(new Error("network"));
    render(<SkillDetailPage />);

    await userEvent.click(screen.getByRole("button", { name: "Export" }));

    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith("Export failed"),
    );
  });

  test("custom zh-CN renders source title and a single description", () => {
    const { container } = render(<SkillDetailPage />);
    expect(screen.getByText("Information")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: "学术论文评审" }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("完整的技能简介")).toHaveLength(1);
    expect(screen.queryByText("Description")).not.toBeInTheDocument();
    expect(
      screen.queryByText("Raw English description"),
    ).not.toBeInTheDocument();
    expect(container.querySelector("[class*='lucide-code']")).not.toBeNull();
    expect(screen.getByText("Input materials")).toBeInTheDocument();
    expect(screen.getByText("Output results")).toBeInTheDocument();
    expect(screen.queryByText("License")).not.toBeInTheDocument();
    expect(screen.queryByText("Tools")).not.toBeInTheDocument();
    expect(screen.queryByText("Internet")).not.toBeInTheDocument();
    expect(screen.queryByText("Version")).not.toBeInTheDocument();
    expect(screen.queryByText("Skills")).not.toBeInTheDocument();
    expect(screen.queryByText("Private")).not.toBeInTheDocument();
    expect(screen.getByText("SKILL.md")).toBeInTheDocument();
  });

  test("public zh-CN renders curated title, description, and icon", () => {
    skillCategory.value = "public";
    const { container } = render(<SkillDetailPage />);

    expect(
      screen.getByRole("heading", { level: 1, name: CURATED_TITLE }),
    ).toBeInTheDocument();
    expect(screen.getAllByText(CURATED_DESCRIPTION)).toHaveLength(1);
    expect(screen.queryByText("完整的技能简介")).not.toBeInTheDocument();
    expect(screen.queryByText("Description")).not.toBeInTheDocument();
    expect(container.querySelector(".lucide-book-open")).not.toBeNull();
  });

  test("public en-US falls back to source copy while keeping the curated icon", () => {
    skillCategory.value = "public";
    localeState.locale = "en-US";
    const { container } = render(<SkillDetailPage />);

    expect(
      screen.getByRole("heading", { level: 1, name: "academic-paper-review" }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Raw English description")).toHaveLength(1);
    expect(screen.queryByText(CURATED_DESCRIPTION)).not.toBeInTheDocument();
    expect(screen.queryByText("完整的技能简介")).not.toBeInTheDocument();
    expect(screen.queryByText("学术论文评审")).not.toBeInTheDocument();
    expect(container.querySelector(".lucide-book-open")).not.toBeNull();
  });

  test("passes the original skill identity to the apply dialog and submission", async () => {
    render(<SkillDetailPage />);

    await userEvent.click(screen.getByRole("button", { name: "Apply" }));

    expect(dialogState.props?.open).toBe(true);
    expect(dialogState.props?.skill).toMatchObject({
      resource_id: "skill-1",
      slug: "academic-paper-review",
      name: "学术论文评审",
      category: "custom",
    });

    await dialogState.props?.onSubmit("department", "share with the team");
    expect(createVisibilityApplication).toHaveBeenCalledWith({
      resource_type: "skill",
      resource_id: "skill-1",
      target_visibility: "department",
      reason: "share with the team",
    });

    await dialogState.props?.onChange("private", false);
    expect(changeResourceVisibility).toHaveBeenCalledWith({
      resource_id: "skill-1",
      visibility: "private",
      cascade: false,
    });
  });

  test("keeps usage routing and actions on raw identity", () => {
    render(<SkillDetailPage />);
    expect(screen.getByText("/academic-paper-review")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Edit" })).toHaveAttribute(
      "href",
      "/workspace/capabilities/skills/skill-1/edit",
    );
    const useLink = screen
      .getAllByRole("link", { name: "Use" })
      .find((link) =>
        link
          .getAttribute("href")
          ?.includes(encodeURIComponent("/academic-paper-review ")),
      );
    expect(useLink).toBeDefined();
  });
});
