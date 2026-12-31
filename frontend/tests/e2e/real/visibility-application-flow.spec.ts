import { expect, test, type Page } from "@playwright/test";

import {
  expectVisibilityState,
  loginAsRealUser,
  requireRealE2EEnvironment,
  runScopedName,
  seedAgentResourceId,
} from "./real-e2e";

const emptyStorageState = { cookies: [], origins: [] };

async function submitApplication(
  page: Page,
  agentName: string,
  reason: string,
  targetVisibility: "department" | "public" = "department",
) {
  await page.goto(`/workspace/agents/${encodeURIComponent(agentName)}`);
  await page
    .getByRole("button", {
      name: /change.*visibility|apply.*visibility|更改可见性|申请.*可见性/i,
    })
    .click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("combobox").click();
  await page
    .getByRole("option", {
      name:
        targetVisibility === "department" ? /department|部门/i : /public|公开/i,
    })
    .click();
  await dialog.getByLabel(/reason|理由/i).fill(reason);
  await dialog.getByRole("button", { name: /submit|提交/i }).click();
  await expect(
    page.getByText(/application submitted|申请已提交/i),
  ).toBeVisible();
}

async function reviewApplication(
  page: Page,
  reason: string,
  action: "approved" | "rejected",
) {
  await page.goto("/workspace/admin/visibility-applications");
  await expect(page.getByTestId("visibility-applications-page")).toBeVisible();
  const application = page
    .locator('[data-slot="card"]')
    .filter({ hasText: reason });
  await expect(application).toBeVisible();
  await application.getByRole("button", { name: /review|审核/i }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", {
      name: action === "approved" ? /approve|通过/i : /reject|驳回/i,
    })
    .click();
  await expect(
    page.getByText(/no pending applications|无待处理申请/i),
  ).toBeVisible();
}

test.describe.serial("real visibility applications", () => {
  test.use({ storageState: emptyStorageState });
  test.beforeAll(requireRealE2EEnvironment);

  for (const [suffix, action, visibility] of [
    ["approve-agent", "approved", "department"],
    ["reject-agent", "rejected", "private"],
  ] as const) {
    test(`user ${action === "approved" ? "approves" : "rejects"} ${suffix}`, async ({
      page,
      context,
    }) => {
      const agentName = seedAgentResourceId(suffix);
      const reason = runScopedName(`${action}-reason`);
      await loginAsRealUser(page, "user@test.com");
      await submitApplication(page, agentName, reason);

      await context.clearCookies();
      const adminPage = await context.newPage();
      await loginAsRealUser(adminPage, "super_admin@test.com");
      await reviewApplication(adminPage, reason, action);
      await adminPage.close();
      expectVisibilityState({ agentName, reason, status: action, visibility });
    });
  }
});
