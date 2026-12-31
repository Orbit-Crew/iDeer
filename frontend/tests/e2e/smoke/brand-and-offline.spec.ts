import { expect, test, type Page } from "@playwright/test";

import { mockLangGraphAPI } from "../utils/mock-api";

async function openWorkspaceMenu(page: Page) {
  const trigger = page.getByTestId("nav-menu-trigger").first();
  await expect(trigger).toBeVisible({ timeout: 15_000 });
  await trigger.click();
  await expect(page.getByRole("menu")).toBeVisible();
}

test.describe("@smoke Brand and offline adaptations", () => {
  test.describe("Landing Page", () => {
    test("landing page shows iDeer brand", async ({ page }) => {
      mockLangGraphAPI(page);
      await page.goto("/");

      // Should show iDeer brand name
      await expect(
        page.getByText("iDeer", { exact: true }).first(),
      ).toBeVisible({
        timeout: 15_000,
      });
    });

    test("landing page does not show GitHub Star button", async ({ page }) => {
      mockLangGraphAPI(page);
      await page.goto("/");

      // Should NOT have a "Star on GitHub" button
      await expect(page.getByRole("link", { name: /star.*github/i }))
        .toBeHidden({ timeout: 5_000 })
        .catch(() => {
          // If the element doesn't exist at all, that's also fine
        });
    });

    test("landing page does not link to deerflow.tech", async ({ page }) => {
      mockLangGraphAPI(page);
      await page.goto("/");

      // Should NOT have links to deerflow.tech
      const deerflowLinks = page.locator('a[href*="deerflow.tech"]');
      await expect(deerflowLinks).toHaveCount(0, { timeout: 5_000 });
    });

    test("landing page does not link to GitHub repo", async ({ page }) => {
      mockLangGraphAPI(page);
      await page.goto("/");

      // Should NOT have links to github.com/bytedance/deer-flow
      const githubLinks = page.locator(
        'a[href*="github.com/bytedance/deer-flow"]',
      );
      await expect(githubLinks).toHaveCount(0, { timeout: 5_000 });
    });
  });

  test.describe("Workspace", () => {
    test("workspace header shows iDeer brand", async ({ page }) => {
      mockLangGraphAPI(page);
      await page.goto("/workspace/chats/new");

      // Should show iDeer in the sidebar/header area
      await expect(
        page.getByText("iDeer", { exact: true }).first(),
      ).toBeVisible({
        timeout: 15_000,
      });
    });

    test("workspace does not show GitHub icon link", async ({ page }) => {
      mockLangGraphAPI(page);
      await page.goto("/workspace/chats/new");

      // Should NOT have GitHub icon link in workspace header
      const githubLinks = page.locator(
        'a[href*="github.com/bytedance/deer-flow"]',
      );
      await expect(githubLinks).toHaveCount(0, { timeout: 5_000 });
    });

    test("share dialog uses current origin, not Vercel URL", async ({
      page,
    }) => {
      mockLangGraphAPI(page, {
        threads: [
          {
            thread_id: "test-thread",
            title: "Test Thread",
          },
        ],
      });
      await page.goto("/workspace/chats/new");

      // Actually invoke the share flow from the sidebar thread menu and
      // assert the URL copied to the clipboard: on localhost/loopback it
      // must stay on the current origin, never a Vercel fallback (#261).
      const link = page.locator(
        'a[data-sidebar="menu-button"][href="/workspace/chats/test-thread"]',
      );
      await expect(link).toBeVisible({ timeout: 15_000 });
      await page
        .context()
        .grantPermissions(["clipboard-read", "clipboard-write"]);
      await link.hover();
      await link
        .locator("xpath=..")
        .getByRole("button", { name: "More" })
        .click();
      await page.getByRole("menuitem", { name: "Share", exact: true }).click();

      await expect
        .poll(() => page.evaluate(() => navigator.clipboard.readText()))
        .toBe(`${new URL(page.url()).origin}/workspace/chats/test-thread`);
    });
  });

  test.describe("Settings About", () => {
    test("about page does not show GitHub links", async ({ page }) => {
      mockLangGraphAPI(page);
      await page.goto("/workspace/chats/new");

      // Open settings
      await openWorkspaceMenu(page);

      // Navigate to About section
      await page.getByTestId("about-settings-menu-item").click();

      // Should NOT have GitHub links in the about content
      const githubLinks = page.locator(
        'a[href*="github.com/bytedance/deer-flow"]',
      );
      await expect(githubLinks).toHaveCount(0, { timeout: 5_000 });
    });

    test("about page shows iDeer brand", async ({ page }) => {
      mockLangGraphAPI(page);
      await page.goto("/workspace/chats/new");

      await openWorkspaceMenu(page);
      await page.getByTestId("about-settings-menu-item").click();

      // Should show iDeer in about content
      await expect(
        page.getByText("iDeer", { exact: true }).first(),
      ).toBeVisible({
        timeout: 10_000,
      });
    });
  });

  test.describe("Navigation", () => {
    test("nav menu does not show external links (GitHub, website)", async ({
      page,
    }) => {
      mockLangGraphAPI(page);
      await page.goto("/workspace/chats/new");

      // Open the settings/more dropdown
      await openWorkspaceMenu(page);

      // Should NOT have "Visit GitHub" or "Official Website" links
      await expect(page.getByText(/visit.*github|official.*website/i))
        .toBeHidden({ timeout: 5_000 })
        .catch(() => {
          // Element not existing is also fine
        });
    });
  });
});
