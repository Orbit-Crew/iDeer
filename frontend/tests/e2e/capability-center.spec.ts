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

async function mockCatalog(
  page: Page,
  localeOrCatalog: string | typeof skills = "en-US",
) {
  const catalog =
    typeof localeOrCatalog === "string" ? skills : localeOrCatalog;
  const locale =
    typeof localeOrCatalog === "string" ? localeOrCatalog : "en-US";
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
  await page.route("**/api/mcp/personal/config", (route) =>
    route.fulfill({
      json: {
        mcp_servers: {
          GitHub: {
            capability: {
              id: "fixture-github",
              plugin_id: "github",
              version: "1",
            },
            description:
              locale === "zh-CN"
                ? "搜索代码与仓库，查看 Issue 和 Pull Request，协助推进开发工作。"
                : "Search code and repositories, review issues, and work with pull requests.",
            enabled: true,
            type: "http",
            url: "https://example.test/github",
          },
          Notion: {
            capability: {
              id: "fixture-notion",
              plugin_id: "notion",
              version: "1",
            },
            description:
              locale === "zh-CN"
                ? "搜索工作空间里的笔记和文档，整理资料，创建新的页面。"
                : "Search workspace notes and documents, organize knowledge, and create pages.",
            enabled: true,
            type: "http",
            url: "https://example.test/notion",
          },
          "Brave Search": {
            capability: {
              id: "fixture-brave-search",
              plugin_id: "brave-search",
              version: "1",
            },
            description:
              locale === "zh-CN"
                ? "搜索互联网上的信息，为研究、写作和决策补充最新资料。"
                : "Search the web for information to support research, writing, and decisions.",
            enabled: true,
            command: "example-search",
          },
          Filesystem: {
            capability: {
              id: "fixture-filesystem",
              plugin_id: "filesystem",
              version: "1",
            },
            description:
              locale === "zh-CN"
                ? "访问已授权的文件夹，读取文件内容并整理本地工作资料。"
                : "Access authorized folders, read files, and organize local working documents.",
            enabled: true,
            command: "example-files",
          },
          PostgreSQL: {
            capability: {
              id: "fixture-postgres",
              plugin_id: "database",
              version: "1",
            },
            description:
              locale === "zh-CN"
                ? "查询数据库中的业务数据，探索表结构，辅助数据分析。"
                : "Query business data, explore database schemas, and support analysis.",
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
  await mockCatalog(page, "zh-CN");
  await page.goto("/workspace/capabilities/plugins");
  await expect(
    page.getByRole("heading", { name: "资源", exact: true }),
  ).toBeVisible();
  await expect(page.locator("article")).toHaveCount(17);
  await expect(page.locator("a[href='/workspace/capabilities']")).toBeVisible();
  await screenshot(page, "capability-center-plugins.png");

  await page
    .getByRole("textbox", { name: "搜索插件名称或用途" })
    .fill("Notion");
  await expect(page.locator("article")).toHaveCount(1);
  await page
    .getByRole("button", { name: "编辑 Notion (我的插件)", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "MCP 服务器 JSON 定义" }),
  ).toHaveValue(/example.test\/notion/);
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "技能", exact: true }).click();
  await expect(page).toHaveURL(/workspace\/capabilities\/skills/);
  await expect(page.locator('[data-slot="card"]')).toHaveCount(9);
  await expect(
    page.getByRole("link", { name: "深度研究", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "学术论文审阅", exact: true }),
  ).toBeVisible();
  await page.setViewportSize({ width: 1512, height: 1270 });
  await screenshot(page, "capability-center-skills.png");
  await page.getByRole("link", { name: "深度研究", exact: true }).click();
  await expect(page.getByText(CURATED_DEEP_RESEARCH_DESCRIPTION)).toBeVisible();
  await expect(page.getByText(skills[0]!.description)).toHaveCount(0);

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
  await expect(page.locator('[data-slot="card"]')).toHaveCount(1);
  await expect(
    page.getByRole("link", { name: "未收录技能", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Raw unlisted skill description.", { exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "未收录技能", exact: true }).click();
  await expect(
    page.getByText("Raw unlisted skill description.", { exact: true }),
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
  await expect(page.locator('[data-slot="card"]')).toHaveCount(2);
  await expect(
    page.getByRole("link", { name: "academic-paper-review", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText(skills[0]!.description, { exact: true }),
  ).toBeVisible();
  await expect(page.getByText(CURATED_DEEP_RESEARCH_DESCRIPTION)).toHaveCount(
    0,
  );
  await page.getByRole("link", { name: "deep-research", exact: true }).click();
  await expect(
    page.getByText(skills[0]!.description, { exact: true }),
  ).toBeVisible();
  await expect(page.getByText(CURATED_DEEP_RESEARCH_DESCRIPTION)).toHaveCount(
    0,
  );
});

test("the skills catalog fits a mobile viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockCatalog(page);
  await page.goto("/workspace/capabilities/skills");
  await expect(page).toHaveURL(/workspace\/capabilities\/skills(?:\?.*)?$/);
  await expect(page.locator('[data-slot="card"]')).toHaveCount(9);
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
  await page.route("**/api/mcp/personal/config", (route) =>
    route.fulfill({ status: 403, json: { detail: "Admin only" } }),
  );
  await page.goto("/workspace/capabilities/plugins");
  await expect(
    page.getByRole("alert").filter({ hasText: "Admin privileges" }),
  ).toBeVisible();
  await expect(
    page.locator("article").filter({ hasText: "Lark / Feishu" }),
  ).toBeVisible();
  await expect(
    page
      .getByRole("region", { name: "My plugins", exact: true })
      .getByRole("button", { name: "Add MCP plugin (My plugins)" }),
  ).toHaveCount(0);
});

test("skill search gives feedback and clearing it restores the catalog", async ({
  page,
}) => {
  await mockCatalog(page);
  await page.goto("/workspace/capabilities/skills");
  await expect(page.locator('[data-slot="card"]')).toHaveCount(9);
  const search = page.getByPlaceholder("Search skills...");
  await search.fill("nonexistent-query");
  await expect(
    page.getByText("No matching skills", { exact: true }),
  ).toBeVisible();
  await search.fill("   ");
  await expect(page.locator('[data-slot="card"]')).toHaveCount(0);
  await search.fill("");
  await expect(page.locator('[data-slot="card"]')).toHaveCount(9);
});

test("plugin filters remain usable after an MCP refetch fails", async ({
  page,
}) => {
  await mockCatalog(page);
  let failRead = false;
  await page.route("**/api/mcp/personal/config", async (route) => {
    if (route.request().method() === "PATCH") {
      failRead = true;
      return route.fulfill({ json: { mcp_servers: {} } });
    }
    if (failRead)
      return route.fulfill({ status: 403, json: { detail: "Admin only" } });
    return route.fallback();
  });
  await page.goto("/workspace/capabilities/plugins");
  await expect(page.locator("article")).toHaveCount(17);
  const installed = page.getByRole("tab", { name: "Installed", exact: true });
  await installed.click();
  await expect(page.locator("article")).toHaveCount(5);
  await page
    .getByRole("switch", { name: "Enabled GitHub (My plugins)", exact: true })
    .click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Admin privileges" }),
  ).toBeVisible();
  await expect(installed).toHaveAttribute("aria-selected", "true");
  await expect(
    page
      .getByRole("region", { name: "My plugins", exact: true })
      .getByRole("button", { name: "Add MCP plugin (My plugins)" }),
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

test("plugin categories, setup guides, and installed state remain distinct", async ({
  page,
  baseURL,
}) => {
  await page.setViewportSize({ width: 1512, height: 1700 });
  await page
    .context()
    .addCookies([{ name: "locale", value: "zh-CN", url: baseURL! }]);
  await mockCatalog(page, "zh-CN");
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/workspace/capabilities/plugins");
  await expect(page.locator("article")).toHaveCount(17);
  for (const name of [
    "办公协作",
    "文档与知识",
    "搜索与研究",
    "业务与数据",
    "研发与运维",
  ]) {
    await expect(
      page.getByRole("heading", { name, exact: true }).first(),
    ).toBeVisible();
  }
  await screenshot(page, "capability-catalog-zh.png");
  await page.getByRole("button", { name: "办公协作", exact: true }).click();
  await expect(page.locator("article")).toHaveCount(3);
  await expect(
    page.locator("article").filter({ hasText: "GitHub" }),
  ).toHaveCount(0);
  await page
    .getByRole("button", { name: "配置 企业微信群通知", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toContainText("企业微信");
  await expect(page.getByRole("dialog").getByRole("link")).toHaveAttribute(
    "href",
    "https://developer.work.weixin.qq.com/document/path/91770",
  );
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "全部分类", exact: true }).click();
  await page
    .getByRole("textbox", { name: "搜索插件名称或用途" })
    .fill("firecrawl");
  await expect(page.locator("article")).toHaveCount(1);
  await expect(page.locator("article")).toContainText("推荐接入");
  await page
    .getByRole("button", { name: "接入指南 Firecrawl", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toContainText("Firecrawl");
  await screenshot(page, "capability-catalog-detail-zh.png");
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "已安装", exact: true }).click();
  await expect(page.locator("article")).toHaveCount(0);
  await expect(
    page.getByText("没有找到匹配的内容", { exact: true }).first(),
  ).toBeVisible();
  await page.getByRole("textbox", { name: "搜索插件名称或用途" }).fill("");
  await expect(page.locator("article")).toHaveCount(5);
  await page.getByRole("tab", { name: "全部插件", exact: true }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await screenshot(page, "capability-catalog-mobile.png");
  expect(errors).toEqual([]);
});

test("English plugin catalog preview", async ({ page }) => {
  await page.setViewportSize({ width: 1512, height: 1850 });
  await mockCatalog(page);
  await page.goto("/workspace/capabilities/plugins");
  await expect(page.locator("article")).toHaveCount(17);
  await screenshot(page, "capability-catalog-en.png");
});

test("manifest installation saves through the adapter and refreshes the catalog", async ({
  page,
}) => {
  mockLangGraphAPI(page);
  let installed: Record<string, unknown> | null = null;
  let submission: Record<string, unknown> | null = null;
  await page.route("**/api/mcp/personal/config", (route) =>
    route.fulfill({
      json: { mcp_servers: installed ? { "team-code": installed } : {} },
    }),
  );
  await page.route("**/api/capabilities/installations", (route) => {
    submission = route.request().postDataJSON() as Record<string, unknown>;
    installed = {
      ...(submission.configuration as Record<string, unknown>),
      capability: { id: "stable-github", plugin_id: "github", version: "1" },
    };
    return route.fulfill({ json: { items: [], can_manage: true } });
  });
  await page.goto("/workspace/capabilities/plugins");
  await page
    .getByRole("textbox", { name: "Search plugins by name or purpose" })
    .fill("github");
  await page
    .getByRole("button", { name: "Configure GitHub", exact: true })
    .click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Connection name").fill("team-code");
  await dialog.getByLabel("Server URL").fill("https://example.test/mcp");
  await dialog
    .getByLabel("Authorization header (optional)")
    .fill("Bearer fixture-only");
  await dialog.getByRole("button", { name: "Save configuration" }).click();
  await expect(dialog).toHaveCount(0);
  expect(submission).toMatchObject({
    plugin_id: "github",
    name: "team-code",
    configuration: {
      type: "http",
      headers: { Authorization: "Bearer fixture-only" },
    },
  });
  await page
    .getByRole("textbox", { name: "Search plugins by name or purpose" })
    .fill("");
  await expect(
    page.getByRole("button", {
      name: "Edit team-code (My plugins)",
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.locator("article").filter({ hasText: "team-code" }),
  ).toHaveCount(1);
  await page.reload();
  await expect(
    page.getByRole("button", {
      name: "Edit team-code (My plugins)",
      exact: true,
    }),
  ).toBeVisible();
});
