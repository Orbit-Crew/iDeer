import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";

import { mockLangGraphAPI } from "../utils/mock-api";

const MOCK_SKILLS = [
  {
    name: "deep-research",
    slug: "deep-research",
    display_name: "深度研究",
    description: "Multi-angle web research methodology",
    category: "public" as const,
    license: "requires_internet",
    enabled: true,
  },
  {
    name: "web-search",
    description: "Search the web for information",
    category: "public" as const,
    license: "requires_internet",
    enabled: true,
  },
  {
    name: "image-gen",
    description: "Generate images from text prompts",
    category: "public" as const,
    license: null,
    enabled: true,
  },
  ...[
    "officecli",
    "data-analysis",
    "code-documentation",
    "summarize",
    "ppt-generation",
  ].map((name) => ({
    name,
    description: `${name} skill`,
    category: "public" as const,
    license: null,
    enabled: true,
  })),
];

async function gotoChat(page: Page) {
  mockLangGraphAPI(page, { skills: MOCK_SKILLS });
  // Retry goto up to 3 times to tolerate transient SSR redirect race
  // (RSC prefetch may race with mock setup). Retries are cheap vs
  // misreporting as composer failure.
  let lastError: unknown;
  for (let attempt = 0; attempt < 3; attempt++) {
    await page.goto("/workspace/chats/new", { timeout: 60_000 });
    try {
      await expect(page).toHaveURL(/\/workspace\/chats\/new/, {
        timeout: 10_000,
      });
      const unavailable = page.getByText("Service temporarily unavailable");
      if (await unavailable.isVisible().catch(() => false)) {
        throw new Error(
          `[E2E] SSR gateway_unavailable on ${page.url()} — gateway unreachable and IDEER_AUTH_DISABLED bypass not active.`,
        );
      }
      await expect(composerInput(page)).toBeVisible({ timeout: 15_000 });
      return;
    } catch (e) {
      lastError = e;
      const url = page.url();
      const msg = e instanceof Error ? e.message : String(e);
      // Only retry on known transient SSR states
      if (
        msg.includes("SSR gateway_unavailable") ||
        msg.includes("SSR auth redirect") ||
        url.includes("/login") ||
        url.includes("/setup")
      ) {
        if (attempt < 2) {
          await page.waitForTimeout(800);
          continue;
        }
      }
      throw e;
    }
  }
  throw lastError;
}

function composerInput(page: Page) {
  return page.getByRole("textbox", { name: /how can i assist you/i });
}

function mentionPicker(page: Page) {
  return page.getByTestId("mention-picker");
}

function skillOption(page: Page, name: string) {
  return page.getByRole("option", { name: new RegExp(`^${name}\\b`, "i") });
}

/**
 * Read the box only after two consecutive measurements agree: the overlays
 * animate in, and a box captured mid-transition (likely when the machine is
 * loaded) would report shifted x/width.
 */
async function readSettledBox(locator: import("@playwright/test").Locator) {
  let previous = await locator.boundingBox();
  await expect
    .poll(
      async () => {
        const current = await locator.boundingBox();
        const stable =
          previous !== null &&
          current !== null &&
          Math.abs(current.x - previous.x) <= 1 &&
          Math.abs(current.width - previous.width) <= 1;
        previous = current;
        return stable;
      },
      { timeout: 5_000 },
    )
    .toBe(true);
  return previous;
}

test.describe("Slash skill invocation", () => {
  test("typing @ and clicking the Skill anchor open the same mention picker", async ({
    page,
  }) => {
    await gotoChat(page);

    const input = composerInput(page);
    const picker = mentionPicker(page);

    // Typing "@" surfaces the inline mention picker. Disable transitions so
    // box measurements below cannot race a mid-flight animation.
    await page.addStyleTag({
      content:
        "*, *::before, *::after { transition: none !important; animation: none !important; }",
    });
    await input.pressSequentially("@");
    await expect(picker).toBeVisible({ timeout: 8000 });

    await expect(skillOption(page, "deep-research")).toBeVisible();
    const mentionBox = await readSettledBox(picker);

    await input.press("Escape");
    await expect(picker).not.toBeVisible();

    // The mention toolbar button surfaces the same catalog picker.
    await page.getByTestId("mention-button").click();
    await expect(picker).toBeVisible({ timeout: 8000 });

    await expect(skillOption(page, "deep-research")).toBeVisible();
    const buttonBox = await readSettledBox(picker);
    const inputBox = await readSettledBox(input);

    expect(mentionBox).not.toBeNull();
    expect(buttonBox).not.toBeNull();
    // Both entry points anchor to the composer's edges (the converged
    // widgets are two surfaces with slightly different padding, so compare
    // with a small tolerance (the overlays inset by their wrapper padding)).
    for (const box of [mentionBox, buttonBox]) {
      expect(Math.abs(box!.x - inputBox!.x)).toBeLessThanOrEqual(16);
      expect(Math.abs(box!.width - inputBox!.width)).toBeLessThanOrEqual(24);
    }
  });

  test.describe("Mention picker", () => {
    test("typing @ shows skill suggestions picker", async ({ page }) => {
      await gotoChat(page);

      const input = composerInput(page);
      await input.pressSequentially("@");

      await expect(mentionPicker(page)).toBeVisible({ timeout: 8000 });
      await expect(skillOption(page, "deep-research")).toBeVisible();
      await expect(skillOption(page, "ppt-generation")).toBeVisible();
    });

    test("typing @res filters to matching skills", async ({ page }) => {
      await gotoChat(page);

      const input = composerInput(page);
      await input.fill("@res");

      await expect(mentionPicker(page)).toBeVisible({ timeout: 8000 });
      const option = skillOption(page, "deep-research");
      await expect(option).toBeVisible();
      await expect(option).toContainText("deep-research");
      await expect(skillOption(page, "web-search")).toBeHidden();
    });

    test("arrow keys navigate suggestions", async ({ page }) => {
      await gotoChat(page);

      const input = composerInput(page);
      await input.pressSequentially("@");

      await expect(mentionPicker(page)).toBeVisible({ timeout: 8000 });

      await input.press("ArrowDown");
      await input.press("ArrowUp");

      await expect(mentionPicker(page)).toBeVisible();
    });

    test("Enter selects skill and inserts an inline reference", async ({
      page,
    }) => {
      await gotoChat(page);

      const input = composerInput(page);
      await input.pressSequentially("@");

      await expect(mentionPicker(page)).toBeVisible({ timeout: 8000 });
      await input.press("Enter");

      // Selecting a skill inserts the inline @ reference token; the mention
      // picker closes once the reference is committed.
      await expect(page.getByTestId("inline-skill-reference")).toBeVisible();
      await expect(mentionPicker(page)).not.toBeVisible();
    });

    test("Escape closes picker without selection", async ({ page }) => {
      await gotoChat(page);

      const input = composerInput(page);
      await input.pressSequentially("@");

      await expect(mentionPicker(page)).toBeVisible({ timeout: 8000 });

      await input.press("Escape");

      await expect(mentionPicker(page)).not.toBeVisible();
      await expect(page.getByTestId("inline-skill-reference")).toBeHidden();
    });
  });

  test.describe("Skills toolbar button", () => {
    test("Skills button opens the anchored mention picker", async ({
      page,
    }) => {
      await gotoChat(page);

      await page.getByTestId("mention-button").click();

      await expect(mentionPicker(page)).toBeVisible({ timeout: 8000 });
    });

    test("clicking skill in the picker inserts an inline reference", async ({
      page,
    }) => {
      await gotoChat(page);

      await page.getByTestId("mention-button").click();

      await expect(mentionPicker(page)).toBeVisible({ timeout: 8000 });
      await skillOption(page, "deep-research").click();

      await expect(page.getByTestId("inline-skill-reference")).toBeVisible();
      await expect(mentionPicker(page)).not.toBeVisible();
    });

    test("keyboard and mouse selection use the same invocation and submit text", async ({
      page,
    }) => {
      const submittedMessages: string[] = [];
      page.on("request", (request) => {
        if (
          request.method() !== "POST" ||
          !request.url().endsWith("/runs/stream")
        ) {
          return;
        }
        const body = request.postDataJSON() as {
          input?: { messages?: Array<{ content?: unknown }> };
        };
        const content = body.input?.messages?.[0]?.content;
        submittedMessages.push(
          typeof content === "string"
            ? content
            : Array.isArray(content)
              ? content
                  .map((part) =>
                    typeof part === "object" &&
                    part !== null &&
                    "text" in part &&
                    typeof part.text === "string"
                      ? part.text
                      : "",
                  )
                  .join("")
              : "",
        );
      });

      await gotoChat(page);
      const input = composerInput(page);
      await input.pressSequentially("@");
      await expect(mentionPicker(page)).toBeVisible();
      await input.press("Enter");

      const skillReference = page.getByTestId("inline-skill-reference");
      await expect(skillReference).toBeVisible();
      await input.pressSequentially("compare available sources");
      const keyboardText = await input.textContent();
      const keyboardCaret = await input.evaluate((element) => {
        const selection = window.getSelection();
        return selection?.anchorNode === element.firstChild
          ? selection.anchorOffset
          : null;
      });
      await input.press("Enter");
      await expect
        .poll(() => submittedMessages.length, { timeout: 10_000 })
        .toBe(1);

      await gotoChat(page);
      await page.getByTestId("mention-button").click();
      await expect(mentionPicker(page)).toBeVisible();
      await skillOption(page, "deep-research").click();
      await expect(skillReference).toBeVisible();

      const mouseInput = composerInput(page);
      await mouseInput.pressSequentially("compare available sources");
      expect(await mouseInput.textContent()).toBe(keyboardText);
      expect(
        await mouseInput.evaluate((element) => {
          const selection = window.getSelection();
          return selection?.anchorNode === element.firstChild
            ? selection.anchorOffset
            : null;
        }),
      ).toBe(keyboardCaret);
      await mouseInput.press("Enter");
      await expect
        .poll(() => submittedMessages.length, { timeout: 10_000 })
        .toBe(2);

      expect(submittedMessages[1]).toBe(submittedMessages[0]);
      expect(submittedMessages[0]).toBe(
        "@deep-research compare available sources",
      );
    });

    test("skill changes keep the new-chat composer dimensions stable", async ({
      page,
    }) => {
      await gotoChat(page);
      await page.addStyleTag({
        content:
          "*, *::before, *::after { transition: none !important; animation: none !important; }",
      });
      const form = page.getByTestId("input-box").locator("form");
      const initial = await form.boundingBox();
      expect(initial).not.toBeNull();

      const expectStableDimensions = async () => {
        const current = await form.boundingBox();
        expect(current).not.toBeNull();
        expect(Math.abs(current!.width - initial!.width)).toBeLessThanOrEqual(
          1,
        );
        expect(Math.abs(current!.height - initial!.height)).toBeLessThanOrEqual(
          1,
        );
      };

      const input = composerInput(page);

      await input.fill(
        Array.from({ length: 10 }, (_, index) => `Line ${index + 1}`).join(
          "\n",
        ),
      );
      const multiline = await form.boundingBox();
      expect(multiline).not.toBeNull();
      expect(multiline!.height).toBeGreaterThan(initial!.height + 20);
      await input.fill("");

      await input.pressSequentially("@");
      await input.press("Enter");
      await expect(page.getByTestId("inline-skill-reference")).toBeVisible();
      await expectStableDimensions();

      await page.getByTestId("mention-button").click();
      await skillOption(page, "web-search").click();
      await expect(page.getByTestId("inline-skill-reference")).toHaveCount(2);
      await expectStableDimensions();

      await input.press("ControlOrMeta+A");
      await input.press("Backspace");
      await expect(page.getByTestId("inline-skill-reference")).toBeHidden();
      await expectStableDimensions();

      await page.getByTestId("mention-button").click();
      await skillOption(page, "deep-research").click();
      await expect(page.getByTestId("inline-skill-reference")).toBeVisible();
      await expectStableDimensions();
    });
  });
});
