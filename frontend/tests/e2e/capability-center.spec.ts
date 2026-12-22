import { mkdir } from "node:fs/promises";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { mockLangGraphAPI } from "./utils/mock-api";

function catalogSkill(slug: string, display_name: string, description: string) {
  return {
    name: slug,
    slug,
    display_name,
    description,
    category: "public" as const,
    enabled: true,
    license: "MIT",
  };
}

const skills = [
  catalogSkill(
    "deep-research",
    "深度研究",
    "Search, cross-check sources, and write a detailed research report.",
  ),
  catalogSkill(
    "data-analysis",
    "数据分析",
    "Analyze structured data and create charts.",
  ),
  catalogSkill(
    "academic-paper-review",
    // Canonical display name differs from the curated title (学术论文审阅), so
    // this card locks slug-based curated lookup.
    "学术论文评审",
    "Review research papers, methods, contributions, and limitations.",
  ),
  catalogSkill(
    "ppt-generation",
    "演示文稿",
    "Create presentations from ideas and reference materials.",
  ),
  catalogSkill(
    "frontend-design",
    "前端设计",
    "Build polished frontend interfaces.",
  ),
  catalogSkill(
    "image-generation",
    "图像创作",
    "Generate images from a written description.",
  ),
  catalogSkill(
    "podcast-generation",
    "播客制作",
    "Create podcast scripts and audio.",
  ),
  catalogSkill(
    "skill-creator",
    "技能创建",
    "Create reusable skills for new tasks.",
  ),
  catalogSkill(
    "skill-reviewer",
    "技能审阅",
    "Review skill quality and report potential issues.",
  ),
];

const CURATED_DEEP_RESEARCH_DESCRIPTION =
  "围绕一个问题开展多角度联网研究，整理高可信来源和证据链。";

async function mockCatalog(page: Page, catalog: typeof skills = skills) {
  mockLangGraphAPI(page, { skills: catalog, threads: [] });
  await page.route(/\/api\/resources\?.*/, (route) => {
    const url = new URL(route.request().url());
    if (
      route.request().method() !== "GET" ||
      url.pathname !== "/api/resources" ||
      url.searchParams.get("type") !== "skill"
    ) {
      return route.fallback();
    }
    const items = catalog.map((skill) => ({
      id: `00000000-0000-0000-0000-${skill.slug.slice(-12).padStart(12, "0")}`,
      type: "skill",
      slug: skill.slug,
      display_name: skill.display_name,
      description: skill.description,
      description_source: skill.description,
      description_zh: null,
      owner_id: "e2e-user",
      visibility: "public",
      scope_department_id: null,
      latest_version: 1,
      draft_revision: 1,
      system_owned: false,
      can_modify: false,
      // Catalog entries are official built-ins; the mapper derives the
      // display category from provenance, never from can_modify.
      provenance: "bundled",
    }));
    return route.fulfill({ json: { items, total: items.length } });
  });
  await page.route("**/api/mcp/config", (route) =>
    route.fulfill({
      json: {
        mcp_servers: {
          GitHub: {
            description:
              "搜索代码与仓库，查看 Issue 和 Pull Request，协助推进开发工作。",
            enabled: true,
            type: "http",
            url: "https://example.test/github",
          },
          Notion: {
            description: "搜索工作空间里的笔记和文档，整理资料，创建新的页面。",
            enabled: true,
            type: "http",
            url: "https://example.test/notion",
          },
          "Brave Search": {
            description: "搜索互联网上的信息，为研究、写作和决策补充最新资料。",
            enabled: true,
            command: "example-search",
          },
          Filesystem: {
            description: "访问已授权的文件夹，读取文件内容并整理本地工作资料。",
            enabled: true,
            command: "example-files",
          },
          PostgreSQL: {
            description: "查询数据库中的业务数据，探索表结构，辅助数据分析。",
            enabled: false,
            command: "example-database",
          },
        },
      },
    }),
  );
}

async function screenshot(page: Page, name: string) {
  const directory = process.env.CAPABILITY_SCREENSHOT_DIR;
  if (!directory) return;
  await mkdir(directory, { recursive: true });
  await page.screenshot({ path: path.join(directory, name), fullPage: true });
}

test("catalog navigation, search, details, and migrated settings", async ({
  page,
  baseURL,
}) => {
  test.setTimeout(90_000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.setViewportSize({ width: 1512, height: 1060 });
  await page
    .context()
    .addCookies([{ name: "locale", value: "zh-CN", url: baseURL! }]);
  await mockCatalog(page);
  await page.goto("/workspace/capabilities/connectors");
  await expect(
    page.getByRole("heading", { name: "资源", exact: true }),
  ).toBeVisible();
  await expect(page.locator("article")).toHaveCount(6);
  await expect(
    page.locator("a[href='/workspace/capabilities/agents']"),
  ).toBeVisible();
  await screenshot(page, "capability-center-plugins.png");

  await page
    .getByRole("textbox", { name: "搜索插件名称或用途" })
    .fill("Notion");
  await expect(page.locator("article")).toHaveCount(1);
  await page.getByRole("button", { name: "编辑 Notion", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "MCP 服务器 JSON 定义" }),
  ).toHaveValue(/example.test\/notion/);
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "技能", exact: true }).click();
  await expect(page.locator("article")).toHaveCount(9);
  await expect(
    page.getByRole("button", { name: "查看详情 深度研究", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "查看详情 学术论文审阅", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "查看详情 学术论文评审", exact: true }),
  ).toHaveCount(0);
  await page.setViewportSize({ width: 1512, height: 1270 });
  await screenshot(page, "capability-center-skills.png");
  await page
    .getByRole("button", { name: "查看详情 深度研究", exact: true })
    .click();
  const skillDialog = page.getByRole("dialog");
  await expect(
    skillDialog.getByText(CURATED_DEEP_RESEARCH_DESCRIPTION),
  ).toBeVisible();
  await expect(skillDialog.getByText(skills[0]!.description)).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "社区", exact: true }).click();
  await expect(page.getByText("从社区带来新的技能")).toBeVisible();

  await page.goto("/workspace/capabilities/agents?settings=appearance");
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  await expect(settings).toBeVisible();
  await expect(
    settings.getByRole("button", { name: "集成", exact: true }),
  ).toBeVisible();
  await settings.getByRole("button", { name: "工具", exact: true }).click();
  await expect(page).toHaveURL(/workspace\/capabilities\/connectors$/);
  await expect(
    page.getByRole("heading", { name: "资源", exact: true }),
  ).toBeVisible();
  await page.goto("/workspace/capabilities/agents?settings=appearance");
  await expect(settings).toBeVisible();
  await settings.getByRole("button", { name: "技能", exact: true }).click();
  await expect(page).toHaveURL(/workspace\/capabilities\/skills$/);
  expect(errors).toEqual([]);
});

test("unlisted skill slugs keep their canonical source copy", async ({
  page,
  baseURL,
}) => {
  test.setTimeout(90_000);
  await page.setViewportSize({ width: 1512, height: 1060 });
  await page
    .context()
    .addCookies([{ name: "locale", value: "zh-CN", url: baseURL! }]);
  const unlisted = catalogSkill(
    "unlisted-skill",
    "未收录技能",
    "Raw unlisted skill description.",
  );
  await mockCatalog(page, [unlisted]);
  await page.goto("/workspace/capabilities/skills");
  await expect(page.locator("article")).toHaveCount(1);
  await page
    .getByRole("button", { name: "查看详情 未收录技能", exact: true })
    .click();
  await expect(
    page
      .getByRole("dialog")
      .getByText("Raw unlisted skill description.", { exact: true }),
  ).toBeVisible();
});

test("en-US ignores zh-CN curated copy and keeps source copy", async ({
  page,
  baseURL,
}) => {
  test.setTimeout(90_000);
  await page.setViewportSize({ width: 1512, height: 1060 });
  await page
    .context()
    .addCookies([{ name: "locale", value: "en-US", url: baseURL! }]);
  await mockCatalog(page, [skills[0]!, skills[2]!]);
  await page.goto("/workspace/capabilities/skills");
  await expect(page.locator("article")).toHaveCount(2);
  await expect(
    page.getByRole("button", {
      name: "View details academic-paper-review",
      exact: true,
    }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "View details deep-research", exact: true })
    .click();
  const dialog = page.getByRole("dialog");
  await expect(
    dialog.getByText(skills[0]!.description, { exact: true }),
  ).toBeVisible();
  await expect(dialog.getByText(CURATED_DEEP_RESEARCH_DESCRIPTION)).toHaveCount(
    0,
  );
});

test("the skills catalog fits a mobile viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockCatalog(page);
  await page.goto("/workspace/capabilities/skills");
  await expect(page).toHaveURL(/workspace\/capabilities\/skills(?:\?.*)?$/);
  await expect(page.locator("article")).toHaveCount(9);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page
    .getByRole("button", { name: "Toggle Sidebar", exact: true })
    .click();
  await expect(
    page.getByRole("link", { name: "Capability Center" }),
  ).toBeVisible();
});

test("MCP access errors preserve the independently available Lark integration", async ({
  page,
}) => {
  await mockCatalog(page);
  await page.route("**/api/mcp/config", (route) =>
    route.fulfill({ status: 403, json: { detail: "Admin only" } }),
  );
  await page.goto("/workspace/capabilities/connectors");
  await expect(
    page.getByRole("alert").filter({ hasText: "Admin privileges" }),
  ).toBeVisible();
  await expect(
    page.locator("article").filter({ hasText: "Lark / Feishu" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Add MCP plugin" }),
  ).toHaveCount(0);
});

test("Community search gives feedback and clearing it restores import guidance", async ({
  page,
}) => {
  await mockCatalog(page);
  await page.goto("/workspace/capabilities/skills");
  await expect(page.locator("article")).toHaveCount(9);
  const search = page.getByRole("textbox", {
    name: "Search skills by name or purpose",
  });
  await search.fill("nonexistent-query");
  await expect(
    page.getByText("No matches found", { exact: true }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Community", exact: true }).click();
  await expect(search).toHaveValue("nonexistent-query");
  await expect(
    page.getByText("No matches found", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Bring a skill from the community", { exact: true }),
  ).toHaveCount(0);
  await search.fill("   ");
  await expect(
    page.getByText("Bring a skill from the community", { exact: true }),
  ).toBeVisible();
  await search.fill("");
  await page.getByRole("tab", { name: "Built-in", exact: true }).click();
  await expect(page.locator("article")).toHaveCount(9);
});

test("plugin filters remain usable after an MCP refetch fails", async ({
  page,
}) => {
  await mockCatalog(page);
  let failRead = false;
  await page.route("**/api/mcp/config", async (route) => {
    if (route.request().method() === "PATCH") {
      failRead = true;
      return route.fulfill({ json: { mcp_servers: {} } });
    }
    if (failRead)
      return route.fulfill({ status: 403, json: { detail: "Admin only" } });
    return route.fallback();
  });
  await page.goto("/workspace/capabilities/connectors");
  await expect(page.locator("article")).toHaveCount(6);
  const installed = page.getByRole("tab", { name: "Installed", exact: true });
  await installed.click();
  await expect(page.locator("article")).toHaveCount(5);
  await page
    .getByRole("switch", { name: "Enabled GitHub", exact: true })
    .click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Admin privileges" }),
  ).toBeVisible();
  await expect(installed).toHaveAttribute("aria-selected", "true");
  await expect(
    page.getByRole("button", { name: "Add MCP plugin" }),
  ).toHaveCount(0);
  await page.getByRole("tab", { name: "All plugins", exact: true }).click();
  await expect(
    page.locator("article").filter({ hasText: "Lark / Feishu" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Configure Lark / Feishu", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toBeVisible();
});
