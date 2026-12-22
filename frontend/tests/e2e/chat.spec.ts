import { expect, test, type Page, type Route } from "@playwright/test";

import {
  handleRunStream,
  MOCK_RUN_ID,
  MOCK_THREAD_ID,
  MOCK_THREAD_ID_2,
  mockLangGraphAPI,
  type MockThread,
} from "./utils/mock-api";

// ── Upstream v2.1.0: project-scoped submit staleness regressions ──
test.describe("Project-scoped submit staleness", () => {
  test.beforeEach(async ({ page }) => {
    // A settled conversation to switch to mid-submit. Seeded at setup (not
    // created during the test): opening a session-created thread page in the
    // mock races the empty-thread redirect, while a setup-seeded thread is
    // the stable pattern other specs rely on.
    mockLangGraphAPI(page, {
      threads: [
        {
          thread_id: MOCK_THREAD_ID,
          title: "Settled chat",
          updated_at: "2025-06-01T12:00:00Z",
        },
      ],
    });
  });

  function holdThreadCreate(page: Page) {
    let releaseCreate!: () => void;
    let markIntercepted!: () => void;
    const intercepted = new Promise<void>((resolve) => {
      markIntercepted = resolve;
    });
    const createHeld = new Promise<void>((resolve) => {
      releaseCreate = resolve;
    });
    void page.route("**/api/threads", async (route) => {
      if (route.request().method() === "POST") {
        markIntercepted();
        await createHeld;
      }
      return route.fallback();
    });
    return { intercepted, releaseCreate };
  }

  test("switching conversations during goal preparation drops the stale continuation", async ({
    page,
  }) => {
    // Regression: the goal PUT registers its AbortController only after the
    // project pre-create resolves, so the thread-change cleanup cannot abort
    // an in-flight prepare. Navigating away while preparation is pending
    // must drop the continuation — no goal save, composer clear, or
    // abandoned run may touch the newly opened conversation.
    const textarea = page.getByPlaceholder(/how can i assist you/i);
    const settledChat = page.getByRole("link", {
      name: "Settled chat",
      exact: true,
    });

    const goalPuts: string[] = [];
    const runStreams: string[] = [];
    page.on("request", (request) => {
      const url = request.url();
      if (
        request.method() === "PUT" &&
        /\/api\/threads\/[^/]+\/goal$/.test(url)
      ) {
        goalPuts.push(url);
      }
      if (request.method() === "POST" && url.includes("/runs/stream")) {
        runStreams.push(url);
      }
    });
    const { intercepted, releaseCreate } = holdThreadCreate(page);

    await page.goto("/workspace/chats/new?project=proj-1");
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await textarea.fill("/goal finish all tests");
    await textarea.press("Enter");
    // The project pre-create must actually be in flight before we navigate:
    // releasing a request that was never intercepted would make the
    // assertions pass without exercising the stale continuation at all.
    await intercepted;

    // Switch conversations while the project pre-create is held.
    await settledChat.click();
    await expect(page).toHaveURL(new RegExp(`/chats/${MOCK_THREAD_ID}$`));
    releaseCreate();
    // Let any stale continuation run to completion before asserting: a goal
    // PUT that fires late must still be caught. The poll samples at the
    // window edge, so the guard covers the same span the fixed sleep did.
    await expect
      .poll(() => goalPuts.length, { timeout: 1_500, intervals: [1_500] })
      .toBe(0);
    await expect(page.getByText("finish all tests")).toBeHidden();
    await expect.poll(() => runStreams.length).toBe(0);
    await expect(page).toHaveURL(new RegExp(`/chats/${MOCK_THREAD_ID}$`));
  });

  test("dropping the project scope mid-submission resets the thread identity", async ({
    page,
  }) => {
    // Regression: the sidebar "New chat" link leaves /new?project=… for
    // plain /new without a pathname change, so the thread identity and the
    // submission fences keyed on `threadId` survive the navigation. The
    // abandoned submission must not start a run against the previous
    // scope's pre-created thread or rewrite the URL to it.
    const textarea = page.getByPlaceholder(/how can i assist you/i);
    const runStreams: string[] = [];
    page.on("request", (request) => {
      if (
        request.method() === "POST" &&
        request.url().includes("/runs/stream")
      ) {
        runStreams.push(request.url());
      }
    });
    const { intercepted, releaseCreate } = holdThreadCreate(page);

    await page.goto("/workspace/chats/new?project=proj-1");
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await textarea.fill("run inside the project");
    await textarea.press("Enter");
    // The project pre-create must be in flight before navigating away.
    await intercepted;

    await page.getByRole("link", { name: "New chat", exact: true }).click();
    await expect(page).toHaveURL(/\/workspace\/chats\/new$/);
    releaseCreate();

    // The stale submission must not start a run for the previous scope's
    // identity, nor rewrite the URL to it. The poll samples at the window
    // edge, so the guard covers the same span the fixed sleep did.
    await expect
      .poll(() => runStreams.length, { timeout: 1_500, intervals: [1_500] })
      .toBe(0);
    await expect(page).toHaveURL(/\/workspace\/chats\/new$/);
  });
});

function textFromMessageContent(content: unknown) {
  if (typeof content === "string") {
    return content;
  }
  if (!Array.isArray(content)) {
    return undefined;
  }
  return content
    .map((block) =>
      typeof block === "object" &&
      block !== null &&
      "text" in block &&
      typeof block.text === "string"
        ? block.text
        : "",
    )
    .join("");
}

test.describe("Streaming message actions", () => {
  test("edits and reruns only the latest question in a regular chat", async ({
    page,
  }) => {
    const firstHuman = {
      type: "human",
      id: "edit-chat-human-1",
      content: [{ type: "text", text: "Earlier question" }],
    };
    const firstAI = {
      type: "ai",
      id: "edit-chat-ai-1",
      content: "Earlier answer",
    };
    const latestHuman = {
      type: "human",
      id: "edit-chat-human-2",
      content: [{ type: "text", text: "Original latest question" }],
    };
    const latestAI = {
      type: "ai",
      id: "edit-chat-ai-2",
      content: "Latest answer",
    };
    const replacementHuman = {
      type: "human",
      id: "edit-chat-human-2-replacement",
      content: [{ type: "text", text: "Edited latest question" }],
    };
    const thread = {
      thread_id: MOCK_THREAD_ID,
      title: "Editable conversation",
      messages: [firstHuman, firstAI, latestHuman, latestAI],
    };
    mockLangGraphAPI(page, { threads: [thread] });
    let historyRows = [firstHuman, firstAI, latestHuman, latestAI].map(
      (content) => ({ run_id: `run-${MOCK_THREAD_ID}`, content }),
    );
    await page.route(
      `**/api/threads/${MOCK_THREAD_ID}/messages/page`,
      (route) =>
        route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            data: historyRows.map((row, index) => ({
              run_id: row.run_id,
              seq: index + 1,
              content: row.content,
              metadata: { caller: "lead_agent" },
              created_at: `2025-01-01T00:00:${String(index).padStart(2, "0")}Z`,
            })),
            has_more: false,
            next_before_seq: null,
          }),
        }),
    );

    let prepareBody:
      | { human_message_id?: string; replacement_text?: string }
      | undefined;
    let replayStreamDelivered = false;
    await page.route(
      `**/api/threads/${MOCK_THREAD_ID}/runs/edit-regenerate/prepare`,
      (route) => {
        prepareBody = route.request().postDataJSON() as {
          human_message_id?: string;
          replacement_text?: string;
        };
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            input: { messages: [replacementHuman] },
            checkpoint: {
              checkpoint_id: "checkpoint-before-latest-human",
              checkpoint_ns: "",
              checkpoint_map: null,
            },
            metadata: {
              replay_kind: "edit",
              regenerate_from_message_id: latestAI.id,
              regenerate_from_run_id: `run-${MOCK_THREAD_ID}`,
              regenerate_checkpoint_id: "checkpoint-before-latest-human",
              edit_from_message_id: latestHuman.id,
              edit_message_id: replacementHuman.id,
              edit_version_group_id: latestHuman.id,
            },
            target_run_id: `run-${MOCK_THREAD_ID}`,
            replacement_human_message_id: replacementHuman.id,
            source_message_ids: [latestHuman.id, latestAI.id],
          }),
        });
      },
    );
    await page.route(
      `**/api/langgraph/threads/${MOCK_THREAD_ID}/runs/stream`,
      (route) => {
        replayStreamDelivered = true;
        const rerunAnswer = {
          type: "ai",
          id: "edit-chat-ai-rerun",
          content: "Answer to edited question",
        };
        thread.messages = [firstHuman, firstAI, replacementHuman, rerunAnswer];
        historyRows = [
          { run_id: `run-${MOCK_THREAD_ID}`, content: firstHuman },
          { run_id: `run-${MOCK_THREAD_ID}`, content: firstAI },
          { run_id: MOCK_RUN_ID, content: replacementHuman },
          { run_id: MOCK_RUN_ID, content: rerunAnswer },
        ];
        return handleRunStream(route, {}, undefined, {
          streamedMessages: [replacementHuman, rerunAnswer],
        });
      },
    );

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);
    await expect(page.getByText("Original latest question")).toBeVisible({
      timeout: 15_000,
    });

    const earlierQuestion = page.getByText("Earlier question");
    const earlierMessage = earlierQuestion.locator(
      "xpath=ancestor::*[contains(@class, 'group/conversation-message')]",
    );
    await earlierQuestion.hover();
    await expect(
      earlierMessage.getByRole("button", { name: "Edit and rerun" }),
    ).toHaveCount(0);

    const latestQuestion = page.getByText("Original latest question");
    await latestQuestion.hover();
    await page.getByRole("button", { name: "Edit and rerun" }).click();
    const editor = page.locator("textarea").first();
    await expect(editor).toHaveValue("Original latest question");
    await expect(
      page.getByText(
        "Rerunning restores conversation state only. Files, memory, and external actions are not undone.",
      ),
    ).toBeVisible();
    await editor.fill("Edited latest question");
    await page.getByRole("button", { name: "Update and rerun" }).click();

    await expect
      .poll(() => prepareBody)
      .toEqual({
        human_message_id: latestHuman.id,
        replacement_text: "Edited latest question",
      });
    await expect.poll(() => replayStreamDelivered).toBe(true);
    await expect(
      page.getByText("Earlier answer", { exact: true }),
    ).toBeVisible();
    await expect(
      page.getByText("Edited latest question", { exact: true }),
    ).toHaveCount(1);
    await expect(
      page.getByText("Original latest question", { exact: true }),
    ).toHaveCount(0);
    await expect(
      page.getByText("Answer to edited question", { exact: true }),
    ).toHaveCount(1);
  });

  test("keeps a completed answer copyable while the next turn starts", async ({
    page,
  }) => {
    let streamCalls = 0;
    let releaseSecondStream!: () => void;
    const secondStreamHeld = new Promise<void>((resolve) => {
      releaseSecondStream = resolve;
    });

    const handleCopyRegressionStream = async (route: Route) => {
      streamCalls += 1;
      if (streamCalls === 2) {
        await secondStreamHeld;
      }
      return handleRunStream(route, {}, undefined, {
        responseMessage: {
          type: "ai",
          id: `copy-regression-ai-${streamCalls}`,
          content:
            streamCalls === 1 ? "First completed answer" : "Second answer",
        },
        messageMetadata: {
          langgraph_node: "agent",
          langgraph_step: streamCalls,
        },
      });
    };
    mockLangGraphAPI(page, {
      createdThreadMessages: [
        {
          type: "human",
          id: "copy-regression-human-1",
          content: "First question",
        },
        {
          type: "ai",
          id: "copy-regression-ai-1",
          content: "First completed answer",
        },
      ],
      runStreamHandler: handleCopyRegressionStream,
    });

    try {
      await page.goto("/workspace/chats/new");
      const textarea = page.getByPlaceholder(/how can i assist you/i);
      await expect(textarea).toBeVisible({ timeout: 15_000 });

      await textarea.fill("First question");
      await textarea.press("Enter");
      await expect.poll(() => streamCalls).toBe(1);
      await expect(page.getByText("First completed answer")).toBeVisible({
        timeout: 10_000,
      });

      await textarea.fill("Second question");
      await textarea.press("Enter");
      await expect.poll(() => streamCalls).toBe(2);

      const completedTurn = page
        .locator('[data-assistant-turn=""]')
        .filter({ hasText: "First completed answer" });
      await completedTurn.hover();
      await expect(
        completedTurn.getByRole("button", { name: "Copy to clipboard" }),
      ).toBeVisible();
    } finally {
      releaseSecondStream();
    }
  });
});

test.describe("Chat workspace", () => {
  test.beforeEach(async ({ page }) => {
    mockLangGraphAPI(page);
  });

  test("new chat page loads with input box", async ({ page }) => {
    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole("button", { name: /load more/i })).toBeHidden();
  });

  test("new chat keeps scenario quick entries without static composer prompts", async ({
    page,
  }) => {
    await page.goto("/workspace/chats/new", { waitUntil: "domcontentloaded" });

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await expect(
      page.getByTestId("input-box").getByTestId("suggestions"),
    ).toHaveCount(0);

    const scenarioTab = page
      .getByTestId("scenario-tabs")
      .getByRole("tab")
      .first();
    await expect(scenarioTab).toBeVisible();
    await scenarioTab.click();

    const agentEntry = page
      .getByTestId("agent-pill-bar")
      .getByRole("tab")
      .first();
    await expect(agentEntry).toBeVisible();
    await agentEntry.click();

    const taskEntry = page
      .getByTestId("task-chip-bar")
      .getByRole("tab")
      .first();
    await expect(taskEntry).toBeVisible();
    await taskEntry.click();
    await expect(textarea).toHaveValue(/请处理以下 Word 文档/);
  });

  test("shows the localized AI disclaimer", async ({ page }) => {
    await page.goto("/workspace/chats/new");
    await page.evaluate(() => {
      document.cookie = "locale=zh-CN; path=/; SameSite=Lax";
    });
    await page.reload();

    await expect(
      page.getByText("内容由AI生成，重要信息请务必核查", { exact: true }),
    ).toBeVisible({ timeout: 15_000 });
  });

  test("keeps the welcome disclaimer at the bottom on a tall viewport", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 1200 });
    await page.goto("/workspace/chats/new");
    await page.evaluate(() => {
      document.cookie = "locale=zh-CN; path=/; SameSite=Lax";
    });
    await page.reload();

    const disclaimer = page.getByText("内容由AI生成，重要信息请务必核查", {
      exact: true,
    });
    await expect(disclaimer).toBeVisible({ timeout: 15_000 });
    const bounds = await disclaimer.boundingBox();

    expect(bounds).not.toBeNull();
    expect(1200 - (bounds!.y + bounds!.height)).toBeLessThan(48);
  });

  test("can type a message in the input box", async ({ page }) => {
    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("Hello, DeerFlow!");
    await expect(textarea).toHaveValue("Hello, DeerFlow!");
  });

  test("restores a draft after reload and clears it after sending", async ({
    page,
  }) => {
    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await textarea.fill("Keep this unfinished draft");

    await page.reload();

    const restoredTextarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(restoredTextarea).toHaveValue("Keep this unfinished draft");
    await restoredTextarea.press("Enter");
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 10_000,
    });

    await page.reload();
    await expect(page.getByPlaceholder(/how can i assist you/i)).toHaveValue(
      "",
    );
  });

  test("restores a repeated draft that matches the last sent prompt", async ({
    page,
  }) => {
    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await textarea.fill("Repeat this request");
    await textarea.press("Enter");
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 10_000,
    });
    await expect(textarea).toHaveValue("");

    await textarea.fill("Repeat this request");
    await expect
      .poll(() =>
        page.evaluate(() => Object.values(window.sessionStorage).join("\n")),
      )
      .toContain("Repeat this request");

    await page.reload();
    await expect(page.getByPlaceholder(/how can i assist you/i)).toHaveValue(
      "Repeat this request",
    );
  });

  test("restores a selected slash skill draft after reload", async ({
    page,
  }) => {
    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await textarea.fill("/dat");
    await textarea.press("Enter");

    await expect(page.getByText("/data-analysis")).toBeVisible();
    const skillInput = page.getByRole("textbox", {
      name: /how can i assist you/i,
    });
    await skillInput.fill("Analyze the latest results");
    await expect
      .poll(() =>
        page.evaluate(() => Object.values(window.sessionStorage).join("\n")),
      )
      .toContain("Analyze the latest results");

    await page.reload();

    await expect(page.getByText("/data-analysis")).toBeVisible();
    await expect(
      page.getByRole("textbox", {
        name: /how can i assist you/i,
      }),
    ).toHaveText("Analyze the latest results");
  });

  test("keeps text and selected skill isolated while switching conversations", async ({
    page,
  }) => {
    const conversationB: MockThread = {
      thread_id: MOCK_THREAD_ID_2,
      title: "Draft conversation B",
    };
    mockLangGraphAPI(page, {
      threads: [
        { thread_id: MOCK_THREAD_ID, title: "Draft conversation A" },
        conversationB,
      ],
      runStreamHandler: (route) => {
        const request = route.request().postDataJSON() as {
          input?: {
            messages?: Array<{
              type?: string;
              id?: string;
              content?: unknown;
            }>;
          };
        };
        const submittedHuman = request.input?.messages?.find(
          (message) => message.type === "human",
        );
        if (!submittedHuman?.id) {
          throw new Error(
            "The B conversation stream omitted its human message",
          );
        }
        const streamedMessages = [
          {
            type: "human",
            id: submittedHuman.id,
            content: submittedHuman.content,
          },
          { type: "ai", id: "msg-ai-1", content: "Hello from iDeer!" },
        ];
        conversationB.messages = streamedMessages;
        return handleRunStream(route, undefined, undefined, {
          streamedMessages,
        });
      },
    });

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);
    const threadList = page.getByTestId("thread-list");
    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await textarea.fill("/dat");
    await textarea.press("Enter");
    await expect(page.getByText("/data-analysis")).toBeVisible();
    await page
      .getByRole("textbox", { name: /how can i assist you/i })
      .fill("Draft for A");

    await threadList.getByText("Draft conversation B").click();
    await expect(page).toHaveURL(new RegExp(MOCK_THREAD_ID_2));
    await expect(page.getByPlaceholder(/how can i assist you/i)).toHaveValue(
      "",
    );
    await page.getByPlaceholder(/how can i assist you/i).fill("Draft for B");

    await threadList.getByText("Draft conversation A").click();
    await expect(page).toHaveURL(new RegExp(MOCK_THREAD_ID));
    await expect(page.getByText("/data-analysis")).toBeVisible();
    await expect(
      page.getByRole("textbox", { name: /how can i assist you/i }),
    ).toHaveText("Draft for A");

    await threadList.getByText("Draft conversation B").click();
    await expect(page).toHaveURL(new RegExp(MOCK_THREAD_ID_2));
    await expect(page.getByPlaceholder(/how can i assist you/i)).toHaveValue(
      "Draft for B",
    );
    await page.getByPlaceholder(/how can i assist you/i).press("Enter");
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 10_000,
    });

    await threadList.getByText("Draft conversation A").click();
    await expect(page.getByText("/data-analysis")).toBeVisible();
    await threadList.getByText("Draft conversation B").click();
    await expect(page.getByPlaceholder(/how can i assist you/i)).toHaveValue(
      "",
    );
  });

  test("keeps a conversation draft when sending fails", async ({ page }) => {
    mockLangGraphAPI(page);
    await page.route(/\/api\/langgraph\/threads$/, (route) =>
      route.request().method() === "POST"
        ? route.fulfill({ status: 503, body: "Service unavailable" })
        : route.fallback(),
    );

    await page.goto("/workspace/chats/new");
    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await textarea.fill("Keep this if delivery fails");

    const failedSend = page.waitForResponse(
      (response) =>
        response.url().endsWith("/api/langgraph/threads") &&
        response.request().method() === "POST" &&
        response.status() === 503,
    );
    await textarea.press("Enter");
    await failedSend;
    await expect
      .poll(() =>
        page.evaluate(() =>
          Object.entries(window.sessionStorage)
            .filter(([key]) => key.startsWith("deerflow:composer-draft:v1:"))
            .map(([, value]) => value)
            .join("\n"),
        ),
      )
      .toContain("Keep this if delivery fails");
    await page.reload();

    await expect(page.getByPlaceholder(/how can i assist you/i)).toHaveValue(
      "Keep this if delivery fails",
    );
  });

  test("a failed stream does not erase another conversation's new draft", async ({
    page,
  }) => {
    mockLangGraphAPI(page, {
      threads: [
        { thread_id: MOCK_THREAD_ID, title: "Failed conversation A" },
        { thread_id: MOCK_THREAD_ID_2, title: "Active conversation B" },
      ],
    });
    await page.route("**/runs/stream", (route) =>
      route.fulfill({ status: 503, body: "Service unavailable" }),
    );

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);
    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await textarea.fill("Keep A after the failed stream");
    const failedSend = page.waitForResponse(
      (response) =>
        response.url().includes("/runs/stream") && response.status() === 503,
    );
    await textarea.press("Enter");
    await failedSend;

    const threadList = page.getByTestId("thread-list");
    await threadList.getByText("Active conversation B").click();
    await expect(page).toHaveURL(new RegExp(MOCK_THREAD_ID_2));
    await page
      .getByPlaceholder(/how can i assist you/i)
      .fill("New draft for B");
    await expect
      .poll(() =>
        page.evaluate(() =>
          Object.entries(window.sessionStorage)
            .filter(([key]) => key.startsWith("deerflow:composer-draft:v1:"))
            .map(([, value]) => value)
            .join("\n"),
        ),
      )
      .toContain("New draft for B");

    await threadList.getByText("Failed conversation A").click();
    await expect(page.getByPlaceholder(/how can i assist you/i)).toHaveValue(
      "Keep A after the failed stream",
    );
    await threadList.getByText("Active conversation B").click();
    await expect(page.getByPlaceholder(/how can i assist you/i)).toHaveValue(
      "New draft for B",
    );
  });

  test("continues without draft persistence when sessionStorage is blocked", async ({
    page,
  }) => {
    let submittedText: string | undefined;
    await page.addInitScript(() => {
      const realSessionStorage = window.sessionStorage;
      Reflect.set(window, "__blockComposerDraftStorage", false);
      Object.defineProperty(window, "sessionStorage", {
        configurable: true,
        get() {
          if (Reflect.get(window, "__blockComposerDraftStorage") === true) {
            throw new DOMException("Blocked", "SecurityError");
          }
          return realSessionStorage;
        },
      });
    });
    await page.route("**/runs/stream", (route) => {
      const body = route.request().postDataJSON() as {
        input?: { messages?: Array<{ content?: unknown }> };
      };
      const content = body.input?.messages?.at(-1)?.content;
      submittedText = textFromMessageContent(content);
      return handleRunStream(route);
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await page.evaluate(() => {
      Reflect.set(window, "__blockComposerDraftStorage", true);
    });
    await textarea.fill("Send while storage is blocked");
    await textarea.press("Enter");

    await expect
      .poll(() => submittedText, { timeout: 10_000 })
      .toBe("Send while storage is blocked");
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 10_000,
    });
  });

  test("does not rewrite an accepted attachment draft from a stale debounce", async ({
    page,
  }) => {
    let releaseUpload!: () => void;
    const uploadHeld = new Promise<void>((resolve) => {
      releaseUpload = resolve;
    });
    let submittedText: string | undefined;

    await page.route("**/api/threads/*/uploads", async (route) => {
      await uploadHeld;
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          message: "Uploaded",
          files: [
            {
              filename: "notes.txt",
              size: 12,
              path: "notes.txt",
              virtual_path: "/mnt/user-data/uploads/notes.txt",
              artifact_url: "/api/threads/test/uploads/notes.txt",
              extension: ".txt",
            },
          ],
        }),
      });
    });
    await page.route("**/runs/stream", (route) => {
      const body = route.request().postDataJSON() as {
        input?: { messages?: Array<{ content?: unknown }> };
      };
      const content = body.input?.messages?.at(-1)?.content;
      submittedText = textFromMessageContent(content);
      return handleRunStream(route);
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    await page.getByLabel("Upload files").setInputFiles({
      name: "notes.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("fake notes"),
    });
    await textarea.fill("Send this immediately");
    await textarea.press("Enter");

    // Negative window: the draft must never be re-persisted after send;
    // sample at the window edge instead of sleeping a fixed 500ms.
    await expect
      .poll(
        () =>
          page.evaluate(() => Object.values(window.sessionStorage).join("\n")),
        { timeout: 500, intervals: [500] },
      )
      .not.toContain("Send this immediately");

    releaseUpload();
    await expect
      .poll(() => submittedText, { timeout: 10_000 })
      .toBe("Send this immediately");
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 10_000,
    });

    await page.reload();
    await expect(page.getByPlaceholder(/how can i assist you/i)).toHaveValue(
      "",
    );
  });

  test("polishes draft input before sending", async ({ page }) => {
    let polishRequest: { text?: string; model_name?: string } | undefined;
    let submittedText: string | undefined;
    let finishPolish!: () => void;
    const polishCanFinish = new Promise<void>((resolve) => {
      finishPolish = resolve;
    });

    await page.route("**/api/input-polish", async (route) => {
      polishRequest = route.request().postDataJSON() as {
        text?: string;
        model_name?: string;
      };
      await polishCanFinish;
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          rewritten_text: "Please summarize the uploaded report clearly.",
          changed: true,
        }),
      });
    });
    await page.route("**/runs/stream", (route) => {
      const body = route.request().postDataJSON() as {
        input?: { messages?: Array<{ content?: unknown }> };
      };
      const content = body.input?.messages?.at(-1)?.content;
      if (typeof content === "string") {
        submittedText = content;
      } else if (Array.isArray(content)) {
        submittedText = content
          .map((block) =>
            typeof block === "object" &&
            block !== null &&
            "text" in block &&
            typeof block.text === "string"
              ? block.text
              : "",
          )
          .join("");
      }
      return handleRunStream(route);
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("summarize report");
    await page.getByTestId("polish-input-button").click();

    await expect
      .poll(() => polishRequest?.text, { timeout: 10_000 })
      .toBe("summarize report");
    expect(polishRequest?.model_name).toBeUndefined();
    await expect(textarea).toBeDisabled();
    await expect(page.getByText("Polishing input...")).toBeVisible();

    finishPolish();

    await expect(textarea).toHaveValue(
      "Please summarize the uploaded report clearly.",
    );
    await expect(textarea).toBeEnabled();
    await expect(page.getByTestId("polish-input-button")).toHaveAccessibleName(
      "Undo polish",
    );

    await textarea.press("Enter");

    await expect
      .poll(() => submittedText, { timeout: 10_000 })
      .toBe("Please summarize the uploaded report clearly.");
  });

  test("undoes polished draft from the polish button", async ({ page }) => {
    await page.route("**/api/input-polish", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          rewritten_text: "Please summarize the uploaded report clearly.",
          changed: true,
        }),
      }),
    );

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("summarize report");
    await page.getByTestId("polish-input-button").click();

    await expect(textarea).toHaveValue(
      "Please summarize the uploaded report clearly.",
    );

    const polishButton = page.getByTestId("polish-input-button");
    await expect(polishButton).toHaveAccessibleName("Undo polish");
    await polishButton.click();

    await expect(textarea).toHaveValue("summarize report");
    await expect(polishButton).toHaveAccessibleName("Polish input");
  });

  test("cancels an in-flight polish request", async ({ page }) => {
    // Hold the polish response open so the request stays in flight while we
    // exercise the cancel affordance.
    let releasePolish!: () => void;
    const polishHeld = new Promise<void>((resolve) => {
      releasePolish = resolve;
    });
    await page.route("**/api/input-polish", async (route) => {
      await polishHeld;
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          rewritten_text: "Please summarize the uploaded report clearly.",
          changed: true,
        }),
      });
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("summarize report");
    await page.getByTestId("polish-input-button").click();

    await expect(page.getByText("Polishing input...")).toBeVisible();
    await expect(textarea).toBeDisabled();

    await page.getByTestId("cancel-polish-input-button").click();

    // Cancelling aborts the request, re-enables the composer, and leaves the
    // original draft untouched (no rewrite applied).
    await expect(page.getByText("Polishing input...")).toBeHidden();
    await expect(textarea).toBeEnabled();
    await expect(textarea).toHaveValue("summarize report");
    await expect(page.getByTestId("polish-input-button")).toHaveAccessibleName(
      "Polish input",
    );

    releasePolish();
  });

  test("suggests matching skills after a leading slash", async ({ page }) => {
    let submittedText: string | undefined;
    await page.route("**/runs/stream", (route) => {
      const body = route.request().postDataJSON() as {
        input?: { messages?: Array<{ content?: unknown }> };
      };
      const content = body.input?.messages?.at(-1)?.content;
      if (typeof content === "string") {
        submittedText = content;
      } else if (Array.isArray(content)) {
        submittedText = content
          .map((block) =>
            typeof block === "object" &&
            block !== null &&
            "text" in block &&
            typeof block.text === "string"
              ? block.text
              : "",
          )
          .join("");
      }
      return handleRunStream(route);
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("/dat");
    await expect(
      page.getByRole("option", { name: /data-analysis/i }),
    ).toBeVisible();
    await expect(
      page.getByRole("option", { name: /disabled-skill/i }),
    ).toBeHidden();

    await textarea.press("Enter");

    await expect(page.getByText("/data-analysis")).toBeVisible();
    const skillInput = page.getByRole("textbox", {
      name: /how can i assist you/i,
    });
    await expect(skillInput).toBeVisible();

    await skillInput.fill("summarize this dataset");
    await skillInput.press("Enter");

    await expect
      .poll(() => submittedText)
      .toBe("/data-analysis summarize this dataset");
  });

  test("keeps differentiated display names on the invocation slug across slash flows", async ({
    page,
  }) => {
    const skills = [
      {
        name: "data-analysis",
        slug: "data-analysis",
        display_name: "数据分析",
        description: "Analyze structured data and produce charts.",
        category: "public" as const,
        license: null,
        enabled: true,
      },
      {
        name: "disabled-skill",
        slug: "disabled-skill",
        display_name: "已停用技能",
        description: "Hidden from slash autocomplete.",
        category: "public" as const,
        license: null,
        enabled: false,
      },
    ];
    const skillThread: MockThread = {
      thread_id: MOCK_THREAD_ID,
      title: "Slash skill history",
      messages: [
        {
          type: "human",
          id: "slash-history-human-1",
          content: "/data-analysis analyze uploads/foo.csv",
        },
        {
          type: "ai",
          id: "slash-history-ai-1",
          content: "Analysis complete",
        },
        {
          type: "human",
          id: "slash-history-human-2",
          content: "/数据分析 review report.pdf",
        },
        {
          type: "ai",
          id: "slash-history-ai-2",
          content: "Legacy command is plain text",
        },
      ],
    };
    mockLangGraphAPI(page, { skills, threads: [skillThread] });

    let submittedText: string | undefined;
    await page.route("**/runs/stream", (route) => {
      const body = route.request().postDataJSON() as {
        input?: { messages?: Array<{ content?: unknown }> };
      };
      submittedText = textFromMessageContent(
        body.input?.messages?.at(-1)?.content,
      );
      return handleRunStream(route);
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("/dat");
    const suggestion = page.getByTestId("slash-option-data-analysis");
    await expect(suggestion).toBeVisible();
    await expect(
      suggestion.getByText("/data-analysis", { exact: true }),
    ).toBeVisible();
    await expect(
      suggestion.getByText("/数据分析", { exact: true }),
    ).toHaveCount(0);
    await expect(page.getByTestId("slash-option-数据分析")).toHaveCount(0);
    await expect(page.getByTestId("slash-option-disabled-skill")).toHaveCount(
      0,
    );

    await textarea.press("Enter");

    await expect(
      page.getByRole("button", { name: "Remove /data-analysis" }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Remove /数据分析" }),
    ).toHaveCount(0);

    const skillInput = page.getByRole("textbox", {
      name: /how can i assist you/i,
    });
    await expect(skillInput).toBeVisible();
    await skillInput.fill("summarize this dataset");
    await skillInput.press("Enter");

    await expect
      .poll(() => submittedText, { timeout: 10_000 })
      .toBe("/data-analysis summarize this dataset");

    await page.goto(`/workspace/chats/${MOCK_THREAD_ID}`);

    // A `/slug` transcript message renders as a slash chip with its task text.
    await expect(page.getByText("/data-analysis", { exact: true })).toBeVisible(
      { timeout: 10_000 },
    );
    await expect(page.getByText("analyze uploads/foo.csv")).toBeVisible();
    // Legacy non-ASCII display-name text stays plain text, without a chip.
    await expect(page.getByText("/数据分析 review report.pdf")).toBeVisible();
    await expect(page.getByText("/数据分析", { exact: true })).toHaveCount(0);
  });

  test("reopens the skill list with a slash after a skill is selected", async ({
    page,
  }) => {
    let submittedText: string | undefined;
    await page.route("**/runs/stream", (route) => {
      const body = route.request().postDataJSON() as {
        input?: { messages?: Array<{ content?: unknown }> };
      };
      submittedText = textFromMessageContent(
        body.input?.messages?.at(-1)?.content,
      );
      return handleRunStream(route);
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("/dat");
    await expect(
      page.getByRole("option", { name: /data-analysis/i }),
    ).toBeVisible();
    await textarea.press("Enter");
    await expect(page.getByText("/data-analysis")).toBeVisible();

    const skillInput = page.getByRole("textbox", {
      name: /how can i assist you/i,
    });
    await expect(skillInput).toBeVisible();

    await skillInput.pressSequentially("/");

    const dataAnalysis = page.getByRole("option", { name: /data-analysis/i });
    const frontendDesign = page.getByRole("option", {
      name: /frontend-design/i,
    });
    await expect(dataAnalysis).toBeVisible();
    await expect(frontendDesign).toBeVisible();
    // Builtin commands own the whole composer line, so they stay out of the
    // list while a skill is selected even though an empty query matches them.
    await expect(page.getByRole("option", { name: /goal/i })).toBeHidden();

    await skillInput.pressSequentially("fro");
    await expect(frontendDesign).toHaveAttribute("aria-selected", "true");

    await skillInput.press("Enter");

    await expect(page.getByText("/frontend-design")).toBeVisible();
    await expect(page.getByText("/data-analysis")).toBeHidden();

    await skillInput.pressSequentially("polish the composer");
    await skillInput.press("Enter");

    await expect
      .poll(() => submittedText)
      .toBe("/frontend-design polish the composer");
  });

  test("does not offer a skill whose name a slash command owns", async ({
    page,
  }) => {
    // Registered after the shared mock, so it wins: nothing rejects these
    // names when the skill is created. The composer loads skills from the
    // canonical resource catalog, so serve the same list there.
    const slashSkillSeeds = [
      {
        name: "data-analysis",
        description: "Analyze structured data and produce charts.",
        category: "public" as const,
        enabled: true,
      },
      {
        name: "compact",
        description: "A custom skill named after a builtin command.",
        category: "custom" as const,
        enabled: true,
      },
      {
        name: "status",
        description: "A custom skill named after a reserved command.",
        category: "custom" as const,
        enabled: true,
      },
    ];
    await page.route(/\/api\/resources\?.*type=skill/, (route) => {
      const items = slashSkillSeeds.map((skill) => ({
        id: `00000000-0000-0000-0000-${`skill-${skill.name}`.slice(-12).padStart(12, "0")}`,
        type: "skill",
        slug: skill.name,
        display_name: skill.name,
        description: skill.description,
        owner_id: "e2e-user",
        visibility: "public",
        scope_department_id: null,
        latest_version: 1,
        draft_revision: 1,
        system_owned: false,
        can_modify: skill.category === "custom",
        provenance: skill.category === "custom" ? "user" : "bundled",
      }));
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items, total: items.length }),
      });
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("/comp");
    // Reserved outside chip mode: the builtin is offered, the skill is not.
    await expect(
      page.getByRole("option", { name: /compact/i }),
    ).toHaveAccessibleName(/Compact earlier context/i);

    // A contract-reserved name has no builtin standing in for it, so the list
    // is empty rather than showing a skill both slash parsers would refuse.
    await textarea.fill("/stat");
    await expect(page.getByRole("option", { name: /status/i })).toBeHidden();

    await textarea.fill("/dat");
    await expect(
      page.getByRole("option", { name: /data-analysis/i }),
    ).toBeVisible();
    await textarea.press("Enter");
    await expect(page.getByText("/data-analysis")).toBeVisible();

    const skillInput = page.getByRole("textbox", {
      name: /how can i assist you/i,
    });
    await skillInput.pressSequentially("/comp");

    // Reserved in chip mode too. Selecting it would set a `/compact` chip that
    // `parseCompactCommand` intercepts on submit, so context compaction would
    // run instead of the skill.
    await expect(page.getByRole("option", { name: /compact/i })).toBeHidden();

    await skillInput.fill("/stat");
    await expect(page.getByRole("option", { name: /status/i })).toBeHidden();
  });

  test("goal command sets a goal and starts an agent run", async ({ page }) => {
    let streamCalls = 0;
    let releaseStream!: () => void;
    let markStreamStarted!: () => void;
    const streamStarted = new Promise<void>((resolve) => {
      markStreamStarted = resolve;
    });
    const streamGate = new Promise<void>((resolve) => {
      releaseStream = resolve;
    });
    mockLangGraphAPI(page);
    await page.addInitScript((threadId) => {
      sessionStorage.setItem("deerflow:new-thread-id:v1", threadId);
    }, MOCK_THREAD_ID);
    await page.goto("/workspace/chats/new");
    await page.route("**/runs/stream", async (route) => {
      streamCalls += 1;
      markStreamStarted();
      await streamGate;
      await route.fallback();
    });

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("/go");
    await expect(page.getByRole("option", { name: /goal/i })).toBeVisible();

    await textarea.fill("/goal finish all tests");
    await textarea.press("Enter");

    await streamStarted;
    const goal = page.locator("span.font-medium", {
      hasText: "finish all tests",
    });
    try {
      await expect(goal).toBeVisible({ timeout: 15_000 });
    } finally {
      releaseStream();
    }
    await expect.poll(() => streamCalls).toBe(1);
    await expect(page.getByText("Hello from iDeer!")).toBeVisible();
    await expect(goal).toBeVisible();
  });

  // ── Upstream v2.1.0: project assignment must precede the goal save ──
  test("goal command assigns the project before saving the goal", async ({
    page,
  }) => {
    // Regression: the goal PUT endpoint materializes a missing thread row
    // itself, so the project-scoped thread create must land first — an
    // unassigned row would make the later idempotent createThread return it
    // without assigning the requested project.
    const events: string[] = [];
    let createProjectId: string | null = null;
    let createdThreadId: string | null = null;
    let activeGoalState: Record<string, unknown> | undefined;
    let goalPutStatus: number | undefined;
    let savedGoalObjective: string | undefined;
    const sdkCreatedThreadIds: string[] = [];
    const streamRequests: Array<{
      method: string;
      path: string;
      pathThreadId?: string;
      contextThreadId?: string;
    }> = [];
    page.on("request", (request) => {
      const url = request.url();
      if (request.method() === "POST" && url.endsWith("/api/threads")) {
        events.push("create-thread");
        const body = request.postDataJSON() as {
          thread_id?: string;
          project_id?: string;
        } | null;
        createProjectId = body?.project_id ?? null;
        createdThreadId = body?.thread_id ?? null;
      }
      if (
        request.method() === "POST" &&
        url.endsWith("/api/langgraph/threads")
      ) {
        const body = request.postDataJSON() as { thread_id?: string } | null;
        sdkCreatedThreadIds.push(body?.thread_id ?? "");
      }
      if (
        request.method() === "PUT" &&
        /\/api\/threads\/[^/]+\/goal$/.test(url)
      ) {
        events.push("save-goal");
        const body = request.postDataJSON() as { objective?: string } | null;
        savedGoalObjective = body?.objective;
        const now = new Date().toISOString();
        activeGoalState = {
          objective: body?.objective ?? "",
          status: "active",
          created_at: now,
          updated_at: now,
          continuation_count: 0,
          max_continuations: 3,
          no_progress_count: 0,
          max_no_progress_continuations: 2,
        };
      }
      const path = new URL(url).pathname;
      if (path.endsWith("/runs/stream")) {
        const body = request.postDataJSON() as {
          context?: { thread_id?: string };
        } | null;
        streamRequests.push({
          method: request.method(),
          path,
          pathThreadId:
            /\/api\/langgraph\/threads\/([^/]+)\/runs\/stream$/.exec(path)?.[1],
          contextThreadId: body?.context?.thread_id,
        });
      }
    });
    page.on("response", (response) => {
      if (
        response.request().method() === "PUT" &&
        /\/api\/threads\/[^/]+\/goal$/.test(response.url())
      ) {
        goalPutStatus = response.status();
      }
    });
    // The shared mock's generic create route is for sidecars and always
    // returns MOCK_SIDECAR_THREAD_ID. This project-scoped case models the
    // native create contract: preserve the requested thread and project.
    await page.route("**/api/threads", (route) => {
      if (route.request().method() !== "POST") {
        return route.fallback();
      }
      const body = route.request().postDataJSON() as {
        thread_id?: string;
        project_id?: string;
      };
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          thread_id: body.thread_id,
          metadata: { project_id: body.project_id },
          status: "idle",
          values: { title: "Project-scoped chat" },
        }),
      });
    });
    // The SDK create is a distinct endpoint from the project pre-create. Its
    // create response must honor the supplied ID so the stream uses the same
    // thread whose project and goal were just stored.
    await page.route("**/api/langgraph/threads", (route) => {
      if (route.request().method() !== "POST") {
        return route.fallback();
      }
      const body = route.request().postDataJSON() as { thread_id?: string };
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          thread_id: body.thread_id,
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          metadata: { project_id: createProjectId },
          status: "idle",
          values: { title: "Project-scoped chat" },
        }),
      });
    });
    await page.route(/\/api\/langgraph\/threads\/([^/]+)$/, (route) => {
      const threadId = decodeURIComponent(
        new URL(route.request().url()).pathname.split("/").at(-1) ?? "",
      );
      if (
        route.request().method() !== "GET" ||
        !createdThreadId ||
        threadId !== createdThreadId
      ) {
        return route.fallback();
      }
      const now = new Date().toISOString();
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          thread_id: threadId,
          created_at: now,
          updated_at: now,
          metadata: { project_id: createProjectId },
          status: "idle",
          values: {
            title: "Project-scoped chat",
            ...(activeGoalState ? { goal: activeGoalState } : {}),
          },
        }),
      });
    });

    await page.goto("/workspace/chats/new?project=proj-1");
    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("/goal finish all tests");
    await textarea.press("Enter");

    // Capture the request contract and the thread/stream state that feeds the
    // visible GoalStatus.
    await expect.poll(() => goalPutStatus).toBe(200);
    await expect(
      page.locator("span.font-medium", { hasText: "finish all tests" }),
    ).toBeVisible();
    expect(createProjectId).toBe("proj-1");
    expect(createdThreadId).toBeTruthy();
    expect(savedGoalObjective).toBe("finish all tests");
    expect(events.slice(0, 2)).toEqual(["create-thread", "save-goal"]);
    expect(sdkCreatedThreadIds).toEqual([createdThreadId]);
    await expect.poll(() => streamRequests.length).toBe(1);
    expect(streamRequests).toEqual([
      {
        method: "POST",
        path: `/api/langgraph/threads/${createdThreadId}/runs/stream`,
        pathThreadId: createdThreadId,
        contextThreadId: createdThreadId,
      },
    ]);
  });

  test("goal command keeps the welcome header clear of the goal status", async ({
    page,
  }) => {
    let releaseStream!: () => void;
    let markStreamStarted!: () => void;
    const streamStarted = new Promise<void>((resolve) => {
      markStreamStarted = resolve;
    });
    const streamGate = new Promise<void>((resolve) => {
      releaseStream = resolve;
    });
    await page.addInitScript((threadId) => {
      sessionStorage.setItem("deerflow:new-thread-id:v1", threadId);
    }, MOCK_THREAD_ID);
    await page.goto("/workspace/chats/new");
    await page.route("**/runs/stream", async (route) => {
      markStreamStarted();
      await streamGate;
      await route.fallback();
    });

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill(
      "/goal finish a small repo check and report the result",
    );
    await textarea.press("Enter");
    await streamStarted;

    const goal = page.locator("span.font-medium", {
      hasText: "finish a small repo check",
    });
    try {
      await expect(goal).toBeVisible();
    } finally {
      releaseStream();
    }
    await expect(page.getByText("Hello from iDeer!")).toBeVisible();
    await expect(goal).toBeVisible();
    await expect(page.getByText(/welcome to/i)).toBeHidden();

    const overlaps = await page.evaluate(() => {
      const welcome = [...document.querySelectorAll("p")].find((el) =>
        el.textContent?.toLowerCase().includes("welcome to"),
      );
      const goal = [...document.querySelectorAll("span")].find((el) =>
        el.textContent?.includes(
          "finish a small repo check and report the result",
        ),
      );
      if (!welcome || !goal) {
        return false;
      }
      const welcomeRect = welcome.getBoundingClientRect();
      const goalRect = goal.getBoundingClientRect();
      return !(
        welcomeRect.right < goalRect.left ||
        goalRect.right < welcomeRect.left ||
        welcomeRect.bottom < goalRect.top ||
        goalRect.bottom < welcomeRect.top
      );
    });
    expect(overlaps).toBe(false);
  });

  test("uses arrow keys to navigate skill suggestions before prompt history", async ({
    page,
  }) => {
    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("/");

    const dataAnalysis = page.getByRole("option", {
      name: /data-analysis/i,
    });
    const frontendDesign = page.getByRole("option", {
      name: /frontend-design/i,
    });
    await expect(dataAnalysis).toBeVisible();
    await expect(frontendDesign).toBeVisible();
    await expect(dataAnalysis).toHaveAttribute("aria-selected", "true");

    await textarea.press("ArrowDown");

    await expect(textarea).toHaveValue("/");
    await expect(dataAnalysis).toHaveAttribute("aria-selected", "false");
    await expect(frontendDesign).toHaveAttribute("aria-selected", "true");

    await textarea.press("ArrowUp");

    await expect(textarea).toHaveValue("/");
    await expect(dataAnalysis).toHaveAttribute("aria-selected", "true");
    await expect(frontendDesign).toHaveAttribute("aria-selected", "false");

    await textarea.press("ArrowDown");
    await textarea.press("Enter");

    await expect(page.getByText("/frontend-design")).toBeVisible();
    await expect(
      page.getByRole("textbox", { name: /how can i assist you/i }),
    ).toBeVisible();
  });

  test("keeps Shift+Enter as newline while skill suggestions are visible", async ({
    page,
  }) => {
    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("/dat");
    await expect(
      page.getByRole("option", { name: /data-analysis/i }),
    ).toBeVisible();

    await textarea.press("Shift+Enter");

    await expect(textarea).toHaveValue("/dat\n");
    await expect(
      page.getByRole("option", { name: /data-analysis/i }),
    ).toBeHidden();
  });

  test("does not suggest skills for slash text away from the prompt start", async ({
    page,
  }) => {
    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("please /dat");

    await expect(
      page.getByRole("option", { name: /data-analysis/i }),
    ).toBeHidden();
  });

  test("sending a message triggers API call and shows response", async ({
    page,
  }) => {
    let streamCalled = false;
    await page.route("**/runs/stream", (route) => {
      streamCalled = true;
      return handleRunStream(route);
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("Hello");
    await textarea.press("Enter");

    await expect.poll(() => streamCalled, { timeout: 10_000 }).toBeTruthy();

    // The AI response should appear in the chat
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 10_000,
    });
  });

  test("blocks unresolved composer template placeholders until replaced", async ({
    page,
  }) => {
    let streamCalled = false;
    let submittedText: string | undefined;
    await page.route("**/runs/stream", (route) => {
      streamCalled = true;
      const body = route.request().postDataJSON() as {
        input?: { messages?: Array<{ content?: unknown }> };
      };
      const content = body.input?.messages?.at(-1)?.content;
      if (typeof content === "string") {
        submittedText = content;
      } else if (Array.isArray(content)) {
        submittedText = content
          .map((block) =>
            typeof block === "object" &&
            block !== null &&
            "text" in block &&
            typeof block.text === "string"
              ? block.text
              : "",
          )
          .join("");
      }
      return handleRunStream(route);
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill(
      "Conduct a deep dive research on [topic], and summarize the findings.",
    );
    await expect(textarea).toHaveValue(
      "Conduct a deep dive research on [topic], and summarize the findings.",
    );

    await textarea.press("Enter");
    // Negative window: a deep-dive prompt must not stream directly; sample
    // at the window edge instead of sleeping a fixed 500ms.
    await expect
      .poll(() => streamCalled, { timeout: 500, intervals: [500] })
      .toBe(false);
    await expect(textarea).toHaveValue(
      "Conduct a deep dive research on [topic], and summarize the findings.",
    );
    await expect
      .poll(
        () =>
          textarea.evaluate((element) => {
            const input = element as HTMLTextAreaElement;
            return input.value.slice(input.selectionStart, input.selectionEnd);
          }),
        { timeout: 5_000 },
      )
      .toBe("[topic]");

    await textarea.pressSequentially("AI agents");
    await expect(textarea).toHaveValue(
      "Conduct a deep dive research on AI agents, and summarize the findings.",
    );

    await textarea.press("Enter");

    await expect.poll(() => streamCalled, { timeout: 10_000 }).toBeTruthy();
    await expect
      .poll(() => submittedText, { timeout: 10_000 })
      .toBe(
        "Conduct a deep dive research on AI agents, and summarize the findings.",
      );
  });

  test("slash skill command is submitted as normal chat text", async ({
    page,
  }) => {
    const slashCommand = "/data-analysis analyze uploads/foo.csv";
    let submittedText: string | undefined;
    await page.route("**/runs/stream", (route) => {
      const body = route.request().postDataJSON() as {
        input?: { messages?: Array<{ content?: unknown }> };
      };
      const content = body.input?.messages?.at(-1)?.content;
      if (typeof content === "string") {
        submittedText = content;
      } else if (Array.isArray(content)) {
        submittedText = content
          .map((block) =>
            typeof block === "object" &&
            block !== null &&
            "text" in block &&
            typeof block.text === "string"
              ? block.text
              : "",
          )
          .join("");
      }
      return handleRunStream(route);
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill(slashCommand);
    await textarea.press("Enter");

    await expect
      .poll(() => submittedText, { timeout: 10_000 })
      .toBe(slashCommand);
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 10_000,
    });
  });

  test("slash skill command with attachment preserves command text and file metadata", async ({
    page,
  }) => {
    const slashCommand = "/data-analysis analyze report.docx";
    let uploadCalled = false;
    let submittedText: string | undefined;
    let submittedFiles:
      | Array<{ filename?: string; path?: string; status?: string }>
      | undefined;

    await page.route("**/api/threads/*/uploads", async (route) => {
      uploadCalled = true;
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          message: "Uploaded",
          files: [
            {
              filename: "report.docx",
              size: 12,
              path: "report.docx",
              virtual_path: "/mnt/user-data/uploads/report.docx",
              artifact_url: "/api/threads/test/uploads/report.docx",
              extension: ".docx",
            },
          ],
        }),
      });
    });

    await page.route("**/runs/stream", (route) => {
      const body = route.request().postDataJSON() as {
        input?: {
          messages?: Array<{
            content?: unknown;
            additional_kwargs?: {
              files?: Array<{
                filename?: string;
                path?: string;
                status?: string;
              }>;
            };
          }>;
        };
      };
      const message = body.input?.messages?.at(-1);
      const content = message?.content;
      if (typeof content === "string") {
        submittedText = content;
      } else if (Array.isArray(content)) {
        submittedText = content
          .map((block) =>
            typeof block === "object" &&
            block !== null &&
            "text" in block &&
            typeof block.text === "string"
              ? block.text
              : "",
          )
          .join("");
      }
      submittedFiles = message?.additional_kwargs?.files;
      return handleRunStream(route);
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await page.getByLabel("Upload files").setInputFiles({
      name: "report.docx",
      mimeType:
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      buffer: Buffer.from("fake docx"),
    });

    await textarea.fill(slashCommand);
    await textarea.press("Enter");

    await expect.poll(() => uploadCalled, { timeout: 10_000 }).toBeTruthy();
    await expect
      .poll(() => submittedText, { timeout: 10_000 })
      .toBe(slashCommand);
    await expect
      .poll(() => submittedFiles, { timeout: 10_000 })
      .toEqual([
        {
          filename: "report.docx",
          size: 12,
          path: "/mnt/user-data/uploads/report.docx",
          status: "uploaded",
        },
      ]);
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 10_000,
    });
  });

  test("shows gateway upload limits on the attachment entry point", async ({
    page,
  }) => {
    await page.goto("/workspace/chats/new");

    const addAttachments = page.getByTestId("add-attachments-button");
    await expect(addAttachments).toBeVisible({ timeout: 15_000 });
    await addAttachments.hover();

    await expect(page.getByRole("tooltip")).toContainText("50 MiB");
    await expect(page.getByRole("tooltip")).toContainText("100 MiB");
  });

  test("shows structured upload errors as readable messages", async ({
    page,
  }) => {
    await page.route("**/api/threads/*/uploads", (route) =>
      route.fulfill({
        status: 422,
        contentType: "application/json",
        body: JSON.stringify({
          detail: [
            {
              type: "missing",
              loc: ["body", "files"],
              msg: "Field required",
              input: null,
            },
          ],
        }),
      }),
    );

    await page.goto("/workspace/chats/new");
    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await page.getByLabel("Upload files").setInputFiles({
      name: "report.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("report"),
    });
    await textarea.fill("Summarize this report");
    await textarea.press("Enter");

    const errorToast = page
      .locator("[data-sonner-toast]")
      .filter({ hasText: "body.files: Field required" });
    await expect(errorToast).toBeVisible();
    await expect(errorToast).not.toContainText("[object Object]");
    expect(
      await page.evaluate(() =>
        Object.values(window.sessionStorage).join("\n"),
      ),
    ).toContain("Summarize this report");
  });

  test("rejects an oversized attachment before upload", async ({ page }) => {
    let uploadCalled = false;
    await page.route("**/api/threads/*/uploads", (route) => {
      if (route.request().method() === "POST") {
        uploadCalled = true;
      }
      return route.fallback();
    });
    await page.route("**/api/threads/*/uploads/limits", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          max_files: 10,
          max_file_size: 5,
          max_total_size: 20,
        }),
      }),
    );

    await page.goto("/workspace/chats/new");
    const addAttachments = page.getByTestId("add-attachments-button");
    await addAttachments.hover();
    await expect(page.getByRole("tooltip")).toContainText("5 B");

    await page.getByLabel("Upload files").setInputFiles({
      name: "too-large.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("123456"),
    });

    await expect(
      page.locator("[data-sonner-toast]").filter({ hasText: "too-large.txt" }),
    ).toBeVisible();
    await expect(page.locator("form").getByText("too-large.txt")).toBeHidden();

    const textarea = page.locator('textarea[name="message"]');
    await textarea.fill("Continue without the rejected attachment");
    await textarea.press("Enter");
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 10_000,
    });
    expect(uploadCalled).toBe(false);
  });

  test("keeps valid attachments in order when the total limit is exceeded", async ({
    page,
  }) => {
    await page.route("**/api/threads/*/uploads/limits", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          max_files: 3,
          max_file_size: 10,
          max_total_size: 5,
        }),
      }),
    );

    await page.goto("/workspace/chats/new");
    const addAttachments = page.getByTestId("add-attachments-button");
    await addAttachments.hover();
    await expect(page.getByRole("tooltip")).toContainText("5 B");

    await page.getByLabel("Upload files").setInputFiles([
      {
        name: "first.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("1234"),
      },
      {
        name: "over-total.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("12"),
      },
      {
        name: "second.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("1"),
      },
    ]);

    const promptForm = page.locator("form").filter({
      has: page.locator('textarea[name="message"]'),
    });
    await expect(promptForm.getByText("first.txt")).toBeVisible();
    await expect(promptForm.getByText("second.txt")).toBeVisible();
    await expect(promptForm.getByText("over-total.txt")).toBeHidden();
    await expect(
      page.locator("[data-sonner-toast]").filter({ hasText: "5 B" }),
    ).toBeVisible();
  });

  test("keeps attachments visible while upload submit is pending", async ({
    page,
  }) => {
    let releaseUpload!: () => void;
    const uploadCanFinish = new Promise<void>((resolve) => {
      releaseUpload = resolve;
    });
    let uploadStarted!: () => void;
    const uploadStartedPromise = new Promise<void>((resolve) => {
      uploadStarted = resolve;
    });

    await page.route("**/api/threads/*/uploads", async (route) => {
      uploadStarted();
      await uploadCanFinish;
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          message: "Uploaded",
          files: [
            {
              filename: "report.docx",
              size: 12,
              path: "report.docx",
              virtual_path: "/mnt/user-data/uploads/report.docx",
              artifact_url: "/api/threads/test/uploads/report.docx",
              extension: ".docx",
            },
          ],
        }),
      });
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });
    const promptForm = page.locator("form").filter({ has: textarea });

    await page.getByLabel("Upload files").setInputFiles({
      name: "report.docx",
      mimeType:
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      buffer: Buffer.from("fake docx"),
    });
    await expect(promptForm.getByText("report.docx")).toBeVisible();

    await textarea.fill("Summarize this document");
    await textarea.press("Enter");

    await uploadStartedPromise;
    await expect(promptForm.getByText("report.docx")).toBeVisible();

    releaseUpload();
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 10_000,
    });
    await expect(promptForm.getByText("report.docx")).toBeHidden();
  });

  test("does not fetch follow-up suggestions when disabled in config", async ({
    page,
  }) => {
    await page.route("**/api/suggestions/config", (route) => {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ enabled: false }),
      });
    });

    let suggestionsFetched = false;
    await page.route("**/api/threads/*/suggestions", (route) => {
      suggestionsFetched = true;
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ suggestions: [] }),
      });
    });

    let streamCalled = false;
    await page.route("**/runs/stream", (route) => {
      streamCalled = true;
      return handleRunStream(route);
    });

    await page.goto("/workspace/chats/new");

    const textarea = page.getByPlaceholder(/how can i assist you/i);
    await expect(textarea).toBeVisible({ timeout: 15_000 });

    await textarea.fill("Hello");
    await textarea.press("Enter");

    await expect.poll(() => streamCalled, { timeout: 10_000 }).toBeTruthy();
    await expect(page.getByText("Hello from iDeer!")).toBeVisible({
      timeout: 10_000,
    });
    // Negative window: followup suggestions must not be fetched eagerly
    // after the reply; sample at the window edge instead of a fixed 1s sleep.
    await expect
      .poll(() => suggestionsFetched, { timeout: 1_000, intervals: [1_000] })
      .toBe(false);
  });
});
