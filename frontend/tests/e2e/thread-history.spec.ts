import { expect, test, type Route } from "@playwright/test";

import {
  handleRunStream,
  mockLangGraphAPI,
  MOCK_THREAD_ID,
  MOCK_THREAD_ID_2,
} from "./utils/mock-api";

const THREADS = [
  {
    thread_id: MOCK_THREAD_ID,
    title: "First conversation",
    updated_at: "2025-06-01T12:00:00Z",
  },
  {
    thread_id: MOCK_THREAD_ID_2,
    title: "Second conversation",
    updated_at: "2025-06-02T12:00:00Z",
  },
];
const DEMO_THREAD_ID = "7cfa5f8f-a2f8-47ad-acbd-da7137baf990";
const SVG_PROMPT_THREAD_ID = "00000000-0000-0000-0000-000000000777";
const SVG_PROMPT_MARKER = "LEAK-STRICT-SVG-PROMPT-SHOULD-DISAPPEAR";
const OPTIMISTIC_PROMPT_MARKER = "LEAK-OPTIMISTIC-SVG-PROMPT-SHOULD-DISAPPEAR";

test.describe("Thread history", () => {
  test("sidebar shows existing threads", async ({ page }) => {
    mockLangGraphAPI(page, { threads: THREADS });

    await page.goto("/workspace/chats/new");

    // Both thread titles should appear in the sidebar thread list (the
    // workbench recent-summary section on this page repeats the titles).
    const threadList = page.getByTestId("thread-list");
    await expect(threadList.getByText("First conversation")).toBeVisible({
      timeout: 15_000,
    });
    await expect(threadList.getByText("Second conversation")).toBeVisible();
  });

  test("clicking a thread in sidebar navigates to it", async ({ page }) => {
    mockLangGraphAPI(page, { threads: THREADS });

    await page.goto("/workspace/chats/new");

    // Wait for sidebar to populate
    const firstThread = page
      .getByTestId("thread-list")
      .getByText("First conversation");
    await expect(firstThread).toBeVisible({ timeout: 15_000 });

    // Click on the first thread
    await firstThread.click();

    // Should navigate to that thread's URL
    await page.waitForURL(`**/workspace/chats/${MOCK_THREAD_ID}`);
    await expect(page).toHaveURL(new RegExp(MOCK_THREAD_ID));
  });

  test("clicking blank space in a sidebar thread row navigates to it", async ({
    page,
  }) => {
    mockLangGraphAPI(page, { threads: THREADS });

    await page.goto("/workspace/chats/new");

    const sidebar = page.locator("[data-sidebar='sidebar']");
    const firstThreadItem = sidebar
      .locator("[data-sidebar='menu-item']")
      .filter({ hasText: "First conversation" })
      .first();
    await expect(firstThreadItem).toBeVisible({ timeout: 15_000 });

    const firstThreadLink = firstThreadItem.getByRole("link");
    await expect(firstThreadLink).toBeVisible();

    const box = await firstThreadLink.boundingBox();
    expect(box).not.toBeNull();
    if (!box) {
      return;
    }

    await firstThreadLink.click({ position: { x: 4, y: box.height / 2 } });

    await page.waitForURL(`**/workspace/chats/${MOCK_THREAD_ID}`);
    await expect(page).toHaveURL(new RegExp(MOCK_THREAD_ID));
  });

  test("existing thread loads historical messages", async ({ page }) => {
    mockLangGraphAPI(page, { threads: THREADS });

    // Navigate directly to an existing thread
    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);

    // The historical AI response should be displayed
    await expect(
      page.getByText("Response in thread First conversation"),
    ).toBeVisible({ timeout: 15_000 });
  });

  test("shows the conversation outline only at the long-chat threshold", async ({
    page,
  }) => {
    const turns = (count: number, prefix: string) =>
      Array.from({ length: count }, (_, turn) => [
        {
          type: "human",
          id: `${prefix}-human-${turn}`,
          content: `${prefix} question ${turn}`,
        },
        {
          type: "ai",
          id: `${prefix}-ai-${turn}`,
          content: `${prefix} answer ${turn}`,
        },
      ]).flat();
    mockLangGraphAPI(page, {
      threads: [
        {
          thread_id: MOCK_THREAD_ID,
          title: "Four turns",
          messages: turns(4, "Short"),
        },
        {
          thread_id: MOCK_THREAD_ID_2,
          title: "Five turns",
          messages: turns(5, "Long"),
        },
      ],
    });

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);
    await expect(page.getByText("Short answer 3")).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByTestId("conversation-outline-trigger")).toBeHidden();

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID_2}`);
    await expect(page.getByText("Long answer 4")).toBeVisible({
      timeout: 15_000,
    });
    await expect(
      page.getByTestId("conversation-outline-trigger"),
    ).toBeVisible();
  });

  test("keeps a thousand-turn history DOM bounded while preserving navigation", async ({
    page,
  }) => {
    const messages = Array.from({ length: 1_000 }, (_, turn) => [
      {
        type: "human",
        id: `long-human-${turn}`,
        content: `Long history question ${turn}`,
      },
      {
        type: "ai",
        id: `long-ai-${turn}`,
        content: `Long history answer ${turn}`,
      },
    ]).flat();
    mockLangGraphAPI(page, {
      threads: [
        {
          thread_id: MOCK_THREAD_ID,
          title: "Virtualized long history",
          updated_at: "2025-06-03T12:00:00Z",
          messages,
        },
      ],
    });

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);
    await expect(page.getByText("Long history answer 999")).toBeVisible({
      timeout: 15_000,
    });

    const conversation = page.getByRole("log");
    await expect
      .poll(() => conversation.locator("[data-index]").count())
      .toBeLessThan(60);

    const outlineTrigger = page.getByTestId("conversation-outline-trigger");
    await expect(outlineTrigger).toBeVisible();
    await outlineTrigger.click();
    const outlineMenu = page.getByTestId("conversation-outline-menu");
    await outlineMenu
      .getByText("Long history question 0", { exact: true })
      .click();

    const targetQuestion = conversation.getByText("Long history question 0", {
      exact: true,
    });
    const targetAnswer = conversation.getByText("Long history answer 0", {
      exact: true,
    });
    await expect(targetQuestion).toBeVisible({ timeout: 15_000 });
    await expect
      .poll(async () => {
        const questionBox = await targetQuestion.boundingBox();
        const conversationBox = await conversation.boundingBox();
        if (!questionBox || !conversationBox) {
          return Number.POSITIVE_INFINITY;
        }
        return questionBox.y - conversationBox.y;
      })
      .toBeLessThan(200);
    const questionBox = await targetQuestion.boundingBox();
    const answerBox = await targetAnswer.boundingBox();
    expect(questionBox).not.toBeNull();
    expect(answerBox).not.toBeNull();
    expect(questionBox!.y).toBeLessThan(answerBox!.y);
    expect(await conversation.locator("[data-index]").count()).toBeLessThan(60);

    await expect(
      outlineMenu
        .getByText("Long history question 0", { exact: true })
        .locator(".."),
    ).toHaveAttribute("aria-current", "location");
  });

  test("keeps rendered messages ordered when the latest history page advances", async ({
    page,
  }) => {
    const originalPrompt = "/ppt-master Build the quarterly presentation";
    const followUpPrompt = "Continue with the approved default layout";
    const olderRows = Array.from({ length: 50 }, (_, index) => {
      const seq = index + 1;
      if (index === 0) {
        return {
          run_id: "run-initial",
          seq,
          content: {
            type: "human",
            id: "history-prompt",
            content: [{ type: "text", text: originalPrompt }],
          },
          metadata: { caller: "lead_agent" },
          created_at: "2025-06-03T12:00:00Z",
        };
      }
      if (index === 1) {
        return {
          run_id: "run-initial",
          seq,
          content: {
            type: "ai",
            id: "history-answer",
            content: "Initial design is ready",
          },
          metadata: { caller: "lead_agent" },
          created_at: "2025-06-03T12:00:01Z",
        };
      }
      return {
        run_id: "run-initial",
        seq,
        content: {
          type: "ai",
          id: `history-step-${seq}`,
          content: `Historical presentation step ${seq}`,
          ...(index === 49
            ? { additional_kwargs: { turn_duration: 704 } }
            : {}),
        },
        metadata: { caller: "lead_agent" },
        created_at: "2025-06-03T12:00:02Z",
      };
    });
    const initialRows = Array.from({ length: 50 }, (_, index) => {
      const seq = index + 51;
      return {
        run_id: "run-initial",
        seq,
        content: {
          type: "ai",
          id: `history-step-${seq}`,
          content: `Historical presentation step ${seq}`,
        },
        metadata: { caller: "lead_agent" },
        created_at: "2025-06-03T12:00:03Z",
      };
    });
    const followUpRow = {
      run_id: "run-shifted",
      seq: 149,
      content: {
        type: "human",
        id: "follow-up-prompt",
        content: [{ type: "text", text: followUpPrompt }],
      },
      metadata: { caller: "lead_agent" },
      created_at: "2025-06-03T12:02:00Z",
    };
    const followUpAnswerRow = {
      run_id: "run-shifted",
      seq: 150,
      content: {
        type: "ai",
        id: "follow-up-answer",
        content: "Follow-up response",
      },
      metadata: { caller: "lead_agent" },
      created_at: "2025-06-03T12:02:01Z",
    };
    const shiftedRows = [
      ...Array.from({ length: 48 }, (_, index) => {
        const seq = index + 101;
        return {
          run_id: "run-initial",
          seq,
          content: {
            type: "ai",
            id: `shifted-step-${seq}`,
            content: `New presentation step ${seq}`,
          },
          metadata: { caller: "lead_agent" },
          created_at: "2025-06-03T12:01:00Z",
        };
      }),
      followUpRow,
      followUpAnswerRow,
    ];
    let latestPageRequestCount = 0;
    let cursorPageRequestCount = 0;
    let submittedHuman: { id: string; text: string } | undefined;
    let streamedMessages: Array<{
      type?: string;
      id?: string;
      content?: unknown;
    }> = [];
    let latestHistoryRows: Array<{ id: string; seq: number; runId: string }> =
      [];
    let cursorHistoryRows: Array<{ id: string; seq: number; runId: string }> =
      [];

    mockLangGraphAPI(page, {
      threads: [
        {
          thread_id: MOCK_THREAD_ID,
          title: "Long presentation task",
          updated_at: "2025-06-03T12:00:00Z",
          // This scenario exercises persisted run-event pagination. Keep the
          // checkpoint empty so its generic mock messages do not interfere
          // with optimistic -> server reconciliation after the follow-up.
          messages: [],
        },
      ],
    });
    await page.route(
      `**/api/langgraph/threads/${MOCK_THREAD_ID}/runs/stream`,
      (route) => {
        const request = route.request().postDataJSON() as {
          input?: {
            messages?: Array<{
              type?: string;
              id?: string;
              content?: Array<{ type?: string; text?: string }>;
            }>;
          };
        };
        const requestHuman = request.input?.messages?.find(
          (message) => message.type === "human",
        );
        if (!requestHuman?.id) {
          throw new Error(
            "The follow-up stream did not submit a human identity",
          );
        }
        submittedHuman = {
          id: requestHuman.id,
          text:
            requestHuman.content
              ?.filter((part) => part.type === "text")
              .map((part) => part.text ?? "")
              .join("") ?? "",
        };
        followUpRow.content.id = requestHuman.id;
        return handleRunStream(route, {}, undefined, {
          runId: "run-shifted",
          streamedMessages: [
            {
              type: "human",
              id: requestHuman.id,
              content: [{ type: "text", text: followUpPrompt }],
            },
            {
              type: "ai",
              id: "follow-up-answer",
              content: "Follow-up response",
            },
          ],
        });
      },
    );
    await page.route(
      new RegExp(`/api/threads/${MOCK_THREAD_ID}/messages/page(?:\\?.*)?$`),
      async (route) => {
        if (route.request().method() !== "GET") {
          return route.fallback();
        }

        const beforeSeq = new URL(route.request().url()).searchParams.get(
          "before_seq",
        );
        const isLatestPage = beforeSeq === null;
        const rows = isLatestPage
          ? latestPageRequestCount === 0
            ? initialRows
            : shiftedRows
          : beforeSeq === "101"
            ? initialRows
            : olderRows;
        const capturedRows = rows.map((row) => ({
          id: row.content.id,
          seq: row.seq,
          runId: row.run_id,
        }));
        if (isLatestPage && latestPageRequestCount > 0) {
          latestHistoryRows = capturedRows;
        } else if (!isLatestPage) {
          cursorHistoryRows = capturedRows;
        }
        const hasMore = isLatestPage || beforeSeq === "101";
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            data: rows,
            has_more: hasMore,
            next_before_seq: hasMore ? (rows[0]?.seq ?? null) : null,
          }),
        });
        if (isLatestPage) {
          latestPageRequestCount += 1;
        } else {
          cursorPageRequestCount += 1;
        }
      },
    );

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);
    await expect
      .poll(() => cursorPageRequestCount, { timeout: 15_000 })
      .toBeGreaterThan(0);
    const conversation = page.getByRole("log");
    const scroller = conversation.locator(":scope > div").first();
    await scroller.dispatchEvent("wheel", { deltaY: -1_000 });
    await scroller.evaluate((element) => {
      element.scrollTop = 0;
      element.dispatchEvent(new Event("scroll"));
    });
    await expect(page.getByText(originalPrompt)).toBeVisible({
      timeout: 15_000,
    });
    await scroller.evaluate((element) => {
      element.scrollTop = element.scrollHeight;
      element.dispatchEvent(new Event("scroll"));
    });
    await expect(page.getByText("Took 11m 44s")).toBeVisible();

    const latestPageRequestsBeforeSubmit = latestPageRequestCount;
    const cursorPageRequestsBeforeSubmit = cursorPageRequestCount;
    const streamResponsePromise = page.waitForResponse((response) =>
      response
        .url()
        .includes(`/api/langgraph/threads/${MOCK_THREAD_ID}/runs/stream`),
    );
    const textarea = page.locator("textarea[name='message']");
    await textarea.fill(followUpPrompt);
    await textarea.press("Enter");
    const streamResponse = await streamResponsePromise;
    const streamText = await streamResponse.text();
    const valuesEvent = /event: values\ndata: (.+)\n/.exec(streamText);
    if (!valuesEvent?.[1]) {
      throw new Error("The follow-up stream did not return a values event");
    }
    streamedMessages = JSON.parse(valuesEvent[1]).messages;

    await expect
      .poll(() => latestPageRequestCount, { timeout: 15_000 })
      .toBeGreaterThan(latestPageRequestsBeforeSubmit);
    // The refreshed page extends the virtualized list after submission. Keep
    // positioning its measured tail until the follow-up enters the DOM.
    await expect
      .poll(async () => {
        await scroller.evaluate((element) => {
          element.scrollTop = element.scrollHeight;
          element.dispatchEvent(new Event("scroll"));
        });
        return page.getByText(followUpPrompt).isVisible();
      })
      .toBe(true);
    await expect(page.getByText(followUpPrompt)).toBeVisible();
    await expect
      .poll(() => cursorPageRequestCount)
      .toBeGreaterThan(cursorPageRequestsBeforeSubmit);
    await scroller.evaluate((element) => {
      element.scrollTop = element.scrollHeight;
      element.dispatchEvent(new Event("scroll"));
    });
    expect(submittedHuman).toEqual({
      id: followUpRow.content.id,
      text: followUpPrompt,
    });
    expect(submittedHuman?.id).toMatch(/^local-human-[0-9a-f-]+$/i);
    expect(latestHistoryRows).toHaveLength(50);
    expect(latestHistoryRows.slice(-2)).toEqual([
      {
        id: followUpRow.content.id,
        seq: 149,
        runId: "run-shifted",
      },
      {
        id: followUpAnswerRow.content.id,
        seq: 150,
        runId: "run-shifted",
      },
    ]);
    expect(latestHistoryRows).toContainEqual({
      id: followUpRow.content.id,
      seq: 149,
      runId: "run-shifted",
    });
    expect(latestHistoryRows).toContainEqual({
      id: followUpAnswerRow.content.id,
      seq: 150,
      runId: "run-shifted",
    });
    expect(cursorHistoryRows.length).toBeGreaterThan(0);
    expect(streamedMessages).toEqual([
      {
        type: "human",
        id: submittedHuman?.id,
        content: [{ type: "text", text: followUpPrompt }],
      },
      {
        type: "ai",
        id: "follow-up-answer",
        content: "Follow-up response",
      },
    ]);
    const visibleMessageText = await page
      .locator("[data-message-group-index]")
      .evaluateAll((groups) => groups.map((group) => group.textContent ?? ""));
    expect(visibleMessageText).toContain("Follow-up response");
    const responseGroupIndex = Number(
      await page
        .getByText("Follow-up response", { exact: true })
        .evaluate((element) =>
          element
            .closest("[data-message-group-index]")
            ?.getAttribute("data-message-group-index"),
        ),
    );
    const promptGroup = page.locator(
      `[data-message-group-index="${responseGroupIndex - 1}"]`,
    );
    await expect(promptGroup).toContainText(followUpPrompt);
    await expect(
      promptGroup.getByText(followUpPrompt, { exact: true }),
    ).toHaveCount(1);

    let preservedDurationFound = false;
    for (let step = 0; step <= 12; step += 1) {
      await scroller.evaluate((element, ratio) => {
        element.scrollTop =
          (element.scrollHeight - element.clientHeight) * ratio;
        element.dispatchEvent(new Event("scroll"));
      }, step / 12);
      if (await page.getByText("Took 11m 44s").isVisible()) {
        preservedDurationFound = true;
        break;
      }
    }
    expect(preservedDurationFound).toBe(true);

    await scroller.evaluate((element) => {
      element.scrollTop = 0;
      element.dispatchEvent(new Event("scroll"));
    });
    await expect(page.getByText(originalPrompt)).toBeVisible();
    await scroller.evaluate((element) => {
      element.scrollTop = element.scrollHeight;
      element.dispatchEvent(new Event("scroll"));
    });
    await expect(
      page.getByText("Follow-up response", { exact: true }),
    ).toBeVisible();
    await expect(page.getByText(followUpPrompt, { exact: true })).toHaveCount(
      1,
    );
    const finalPromptGroupIndex = await page
      .getByText(followUpPrompt, { exact: true })
      .evaluate((element) =>
        element
          .closest("[data-message-group-index]")
          ?.getAttribute("data-message-group-index"),
      );
    const finalResponseGroupIndex = await page
      .getByText("Follow-up response", { exact: true })
      .evaluate((element) =>
        element
          .closest("[data-message-group-index]")
          ?.getAttribute("data-message-group-index"),
      );
    expect(Number(finalPromptGroupIndex)).toBeLessThan(
      Number(finalResponseGroupIndex),
    );
  });

  test("shows a completed run duration once in the final reasoning header", async ({
    page,
  }) => {
    mockLangGraphAPI(page, {
      threads: [
        {
          thread_id: MOCK_THREAD_ID,
          title: "Multi-step duration",
          updated_at: "2025-06-03T12:00:00Z",
          messages: [
            {
              type: "human",
              id: "msg-human-duration",
              content: [{ type: "text", text: "Complete several steps" }],
            },
            {
              type: "ai",
              id: "msg-ai-duration-1",
              run_id: "run-duration",
              content: "Intermediate result",
              additional_kwargs: { turn_duration: 114 },
            },
            {
              type: "ai",
              id: "msg-ai-duration-2",
              run_id: "run-duration",
              content: "Final result",
              additional_kwargs: {
                turn_duration: 114,
                reasoning_content: "Final synthesis reasoning",
              },
            },
          ],
        },
      ],
    });

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);
    await expect(page.getByText("Final result")).toBeVisible({
      timeout: 15_000,
    });

    await expect(page.getByTestId("run-duration")).toHaveCount(1);
    await expect(page.getByText("Took 1m 54s")).toBeVisible();
    const disclosure = page.getByRole("button", {
      name: "Took 1m 54s Reasoning",
      exact: true,
    });
    await expect(disclosure).toBeVisible();
    await expect(disclosure).toHaveAttribute("aria-expanded", "false");
    await disclosure.click();
    await expect(page.getByText("Final synthesis reasoning")).toBeVisible();
    await disclosure.press("Enter");
    await expect(page.getByText("Final synthesis reasoning")).not.toBeVisible();
    const headerBox = await disclosure.boundingBox();
    const answerBox = await page
      .getByText("Final result", { exact: true })
      .boundingBox();
    expect(headerBox!.y + headerBox!.height).toBeLessThan(answerBox!.y);
    await expect(
      page.getByRole("button", { name: "Reasoning", exact: true }),
    ).toHaveCount(0);
  });

  test("input box recalls previous prompts with arrow keys", async ({
    page,
  }) => {
    const firstPrompt = "Summarize the latest quarterly report";
    const secondPrompt = "Turn the summary into an action plan";

    mockLangGraphAPI(page, {
      threads: [
        {
          thread_id: MOCK_THREAD_ID,
          title: "Prompt history conversation",
          updated_at: "2025-06-03T12:00:00Z",
          messages: [
            {
              type: "human",
              id: "msg-human-prompt-history-1",
              content: [{ type: "text", text: firstPrompt }],
            },
            {
              type: "ai",
              id: "msg-ai-prompt-history-1",
              content: "First answer",
            },
            {
              type: "human",
              id: "msg-human-prompt-history-2",
              content: [{ type: "text", text: secondPrompt }],
            },
            {
              type: "ai",
              id: "msg-ai-prompt-history-2",
              content: "Second answer",
            },
          ],
        },
      ],
    });

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);
    await expect(page.getByText("Second answer")).toBeVisible({
      timeout: 15_000,
    });

    const textarea = page.locator("textarea[name='message']");
    await expect(textarea).toBeVisible();

    await textarea.focus();
    await textarea.press("ArrowUp");
    await expect(textarea).toHaveValue(secondPrompt);

    await textarea.press("ArrowUp");
    await expect(textarea).toHaveValue(firstPrompt);

    await textarea.press("ArrowDown");
    await expect(textarea).toHaveValue(secondPrompt);

    await textarea.press("ArrowDown");
    await expect(textarea).toHaveValue("");

    await textarea.fill("draft should not be overwritten");
    await textarea.press("ArrowUp");
    await expect(textarea).toHaveValue("draft should not be overwritten");
  });

  test("deleting an inactive chat keeps the current chat open", async ({
    page,
  }) => {
    mockLangGraphAPI(page, { threads: THREADS });

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);
    await expect(
      page.getByText("Response in thread First conversation"),
    ).toBeVisible({ timeout: 15_000 });

    const sidebar = page.locator("[data-sidebar='sidebar']");
    const inactiveThreadItem = sidebar
      .locator("[data-sidebar='menu-item']")
      .filter({
        has: page.getByRole("button", { name: /more/i }),
        hasText: "Second conversation",
      })
      .first();
    await expect(inactiveThreadItem).toBeVisible();
    await inactiveThreadItem.hover();
    await inactiveThreadItem.getByRole("button", { name: /more/i }).click();
    await page.getByRole("menuitem", { name: /delete/i }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Delete", exact: true })
      .click();

    await expect(page).toHaveURL(new RegExp(MOCK_THREAD_ID));
    await expect(
      page.getByText("Response in thread First conversation"),
    ).toBeVisible();
    await expect(sidebar.getByText("Second conversation")).toHaveCount(0);
  });

  test("new chat does not show previous thread messages after client-side navigation", async ({
    page,
  }) => {
    mockLangGraphAPI(page, {
      threads: [
        {
          thread_id: SVG_PROMPT_THREAD_ID,
          title: "SVG artifact prompt",
          updated_at: "2025-06-03T12:00:00Z",
          messages: [
            {
              type: "human",
              id: "msg-human-svg-prompt",
              content: [
                {
                  type: "text",
                  text: `请严格执行：\n1. 使用 write_file 创建 /mnt/user-data/outputs/shared.svg，内容包含 ${SVG_PROMPT_MARKER}\n2. 最终回复只输出 Markdown 图片。`,
                },
              ],
            },
            {
              type: "ai",
              id: "msg-ai-svg-prompt",
              content: "![shared artifact](/mnt/user-data/outputs/shared.svg)",
            },
          ],
        },
      ],
    });

    await page.goto(`/workspace/chats/${SVG_PROMPT_THREAD_ID}`);
    await expect(page.getByText(SVG_PROMPT_MARKER)).toBeVisible({
      timeout: 15_000,
    });

    await page
      .locator("[data-sidebar='sidebar'] a[href='/workspace/chats/new']")
      .click();
    await page.waitForURL("**/workspace/chats/new");

    await expect(page.getByText(SVG_PROMPT_MARKER)).toBeHidden();
    await expect(page.getByPlaceholder(/how can i assist you/i)).toBeVisible();
  });

  test("new chat does not show previous optimistic user message after client-side navigation", async ({
    page,
  }) => {
    mockLangGraphAPI(page, {
      threads: [
        {
          thread_id: MOCK_THREAD_ID_2,
          title: "Destination conversation",
          updated_at: "2025-06-04T12:00:00Z",
        },
      ],
    });

    const metadataOnlyStream = async (route: Route) => {
      const body = [
        {
          event: "metadata",
          data: {
            run_id: "00000000-0000-0000-0000-000000000778",
            thread_id: MOCK_THREAD_ID,
          },
        },
        { event: "end", data: {} },
      ]
        .map((e) => `event: ${e.event}\ndata: ${JSON.stringify(e.data)}\n\n`)
        .join("");

      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body,
      });
    };

    await page.route("**/api/langgraph/runs/stream", metadataOnlyStream);
    await page.route(
      "**/api/langgraph/threads/*/runs/stream",
      metadataOnlyStream,
    );

    await page.goto("/workspace/chats/new");
    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await textarea.fill(
      `请严格执行：使用 write_file 创建 shared.svg，内容包含 ${OPTIMISTIC_PROMPT_MARKER}。`,
    );
    await textarea.press("Enter");

    await expect(page.getByText(OPTIMISTIC_PROMPT_MARKER)).toBeVisible();

    await page.getByText("Destination conversation").click();
    await page.waitForURL(`**/workspace/chats/${MOCK_THREAD_ID_2}`);
    await expect(page.getByText(OPTIMISTIC_PROMPT_MARKER)).toHaveCount(0);

    await page
      .locator("[data-sidebar='sidebar'] a[href='/workspace/chats/new']")
      .click();
    await page.waitForURL("**/workspace/chats/new");

    await expect(page.getByText(OPTIMISTIC_PROMPT_MARKER)).toHaveCount(0);
    await expect(page.getByPlaceholder(/how can i assist you/i)).toBeVisible();
  });

  test("new chat resets immediately after a history-only thread URL update", async ({
    page,
  }) => {
    mockLangGraphAPI(page);

    await page.goto("/workspace/chats/new");
    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await textarea.fill("Message that must disappear in the next new chat");
    await textarea.press("Enter");
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 15_000,
    });

    // A newly created chat changes the URL with history.replaceState so the
    // active stream is not remounted. Reproduce that history-only transition:
    // the canonical pathname becomes the UUID while useParams can stay "new".
    await page.evaluate((threadId) => {
      history.replaceState(null, "", `/workspace/chats/${threadId}`);
    }, MOCK_THREAD_ID);

    const newChatLink = page.locator(
      "[data-sidebar='sidebar'] a[href='/workspace/chats/new']",
    );
    await expect(page).toHaveURL(
      new RegExp(`/workspace/chats/${MOCK_THREAD_ID}$`),
    );
    await expect(newChatLink).toHaveAttribute("data-active", "false");

    // One click must reset the chat without a second click or unrelated UI
    // interaction forcing another render.
    await newChatLink.click();
    await expect(page).toHaveURL(/\/workspace\/chats\/new$/);
    await expect(page.getByText("Hello from iDeer!")).toHaveCount(0);
    await expect(textarea).toBeVisible();
  });

  // Upstream v2.1.0 retry semantics: the first cleanup attempt fails, the
  // dialog stays open with the streamed content until the user retries, and
  // the second attempt finishes the job. The merged dialog surfaces the
  // failure as the chats.deleteFailed toast (no server-detail text).
  test("retrying deletion of the active newly created chat returns to the new chat screen", async ({
    page,
  }) => {
    mockLangGraphAPI(page);
    let cleanupAttempts = 0;
    let deletedCheckpointRequests = 0;
    await page.route(
      new RegExp(`/threads/${MOCK_THREAD_ID}/history(?:\\?.*)?$`),
      (route) => {
        if (cleanupAttempts >= 2) {
          deletedCheckpointRequests++;
          return route.fulfill({
            status: 200,
            contentType: "application/json",
            body: "[]",
          });
        }
        return route.fallback();
      },
    );
    await page.route(/\/api\/threads\/[^/]+$/, (route) => {
      if (route.request().method() === "DELETE" && ++cleanupAttempts === 1) {
        return route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Local cleanup failed" }),
        });
      }
      return route.fallback();
    });

    await page.goto("/workspace/chats/new");
    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await textarea.fill("What should disappear after deletion?");
    await textarea.press("Enter");

    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 15_000,
    });

    const sidebar = page.locator("[data-sidebar='sidebar']");
    const recentThreadItem = sidebar
      .locator("[data-sidebar='menu-item']")
      .filter({
        has: page.getByRole("button", { name: /more/i }),
        hasText: "New Chat",
      })
      .first();
    await expect(recentThreadItem).toBeVisible();
    await recentThreadItem.hover();
    await recentThreadItem.getByRole("button", { name: /more/i }).click();
    await page.getByRole("menuitem", { name: /delete/i }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Delete", exact: true })
      .click();

    // The first attempt failed: keep the dialog and streamed content until
    // the user retries the remaining cleanup.
    await expect(
      page.getByText("Local cleanup failed", { exact: true }),
    ).toBeVisible();
    await expect(page.getByText("Hello from iDeer!")).toBeVisible();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Delete", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toBeHidden();
    expect(cleanupAttempts).toBe(2);

    await expect(page).toHaveURL(/\/workspace\/chats\/new$/);
    await expect(page.getByText("Previous question")).toHaveCount(0);
    await expect(page.getByText("Hello from iDeer!")).toHaveCount(0);
    await expect(page.getByPlaceholder(/how can i assist you/i)).toBeVisible();

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);
    await expect.poll(() => deletedCheckpointRequests).toBeGreaterThan(0);
    await page.waitForURL("**/workspace/chats/new");
    await expect(page.getByText("Hello from iDeer!")).toHaveCount(0);
    await expect(page.getByPlaceholder(/how can i assist you/i)).toBeVisible();
  });

  test("mock thread does not load real backend run history", async ({
    page,
  }) => {
    mockLangGraphAPI(page, {
      threads: [
        {
          thread_id: DEMO_THREAD_ID,
          title: "Forecasting 2026 Trends and Opportunities",
          updated_at: "2025-06-01T12:00:00Z",
          messages: [
            {
              type: "human",
              id: `run-human-${DEMO_THREAD_ID}`,
              content: [
                {
                  type: "text",
                  text: "This run-message endpoint should not be called.",
                },
              ],
            },
          ],
        },
      ],
    });
    const backendRunHistoryUrls: string[] = [];
    await page.route(
      /\/api\/langgraph\/threads\/[^/]+\/runs(?:\?|$)/,
      (route) => {
        if (
          route.request().method() === "GET" &&
          route
            .request()
            .url()
            .includes(`/api/langgraph/threads/${DEMO_THREAD_ID}/runs`)
        ) {
          backendRunHistoryUrls.push(route.request().url());
          return route.fulfill({
            status: 500,
            contentType: "application/json",
            body: JSON.stringify({
              error: "mock=true must not load real runs",
            }),
          });
        }
        return route.fallback();
      },
    );
    await page.route(
      /\/api\/threads\/[^/]+\/runs\/[^/]+\/messages(?:\?|$)/,
      (route) => {
        if (
          route.request().method() === "GET" &&
          route.request().url().includes(`/api/threads/${DEMO_THREAD_ID}/runs/`)
        ) {
          backendRunHistoryUrls.push(route.request().url());
          return route.fulfill({
            status: 500,
            contentType: "application/json",
            body: JSON.stringify({
              error: "mock=true must not load real run messages",
            }),
          });
        }
        return route.fallback();
      },
    );

    await page.goto(`/showcase/${DEMO_THREAD_ID}`);

    await expect(
      page.getByText("What might be the trends and opportunities in 2026?"),
    ).toBeVisible({ timeout: 15_000 });
    await expect(
      page.getByText("I've created a modern, minimalist website"),
    ).toBeVisible();
    expect(backendRunHistoryUrls).toEqual([]);
  });

  test("public showcase rejects unknown thread IDs", async ({ page }) => {
    const response = await page.goto("/showcase/not-a-bundled-demo");

    expect(response?.status()).toBe(404);
  });

  test("chats list page shows all threads", async ({ page }) => {
    mockLangGraphAPI(page, { threads: THREADS });
    await page.goto("/workspace/chats");

    // Scope the assertion to the chats page content; the sidebar intentionally
    // renders only its recent-thread subset.
    const chatsContent = page.locator("main");
    await expect(chatsContent.getByText("First conversation")).toBeVisible({
      timeout: 15_000,
    });
    await expect(chatsContent.getByText("Second conversation")).toBeVisible({
      timeout: 15_000,
    });
  });

  test("IM channel threads show their source in thread lists", async ({
    page,
  }) => {
    mockLangGraphAPI(page, {
      threads: [
        {
          thread_id: MOCK_THREAD_ID,
          title: "Feishu conversation",
          updated_at: "2025-06-03T12:00:00Z",
          metadata: {
            channel_source: {
              type: "im_channel",
              provider: "feishu",
              chat_id: "oc_mock",
            },
          },
        },
      ],
    });

    await page.goto("/workspace/chats/new");

    const sidebarThread = page
      .locator("[data-sidebar='sidebar']")
      .locator(`a[href='/workspace/chats/${MOCK_THREAD_ID}']`)
      .first();
    await expect(sidebarThread).toBeVisible({ timeout: 15_000 });
    await expect(
      sidebarThread.getByRole("img", { name: "From Feishu" }),
    ).toBeVisible();

    await page.goto("/workspace/chats");

    const mainThread = page
      .locator("main")
      .locator(`a[href='/workspace/chats/${MOCK_THREAD_ID}']`);
    await expect(mainThread.getByText("Feishu conversation")).toBeVisible({
      timeout: 15_000,
    });
    await expect(mainThread.getByText("Feishu", { exact: true })).toBeVisible();
    await expect(
      mainThread.getByRole("img", { name: "From Feishu" }),
    ).toBeVisible();
  });
});
