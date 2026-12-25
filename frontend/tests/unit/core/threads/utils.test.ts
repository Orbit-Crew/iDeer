import type { Message } from "@langchain/langgraph-sdk";
import { describe, expect, test } from "vitest";

import type { AgentThread } from "@/core/threads/types";
import {
  channelSourceOfThread,
  isThreadPinned,
  pathOfThread,
  sortPinnedThreads,
  textOfMessage,
  THREAD_PINNED_METADATA_KEY,
  titleOfThread,
} from "@/core/threads/utils";

function makeThread(
  threadId: string,
  metadata: Record<string, unknown> = {},
): AgentThread {
  return {
    thread_id: threadId,
    metadata,
    values: { title: threadId },
  } as unknown as AgentThread;
}

// ---------------------------------------------------------------------------
// pathOfThread
// ---------------------------------------------------------------------------

describe("pathOfThread", () => {
  test("string thread ID with no context returns standard chat path", () => {
    expect(pathOfThread("thread-123")).toBe("/workspace/chats/thread-123");
  });

  test("string thread ID with context having agent_name returns agent chat path", () => {
    expect(pathOfThread("thread-123", { agent_name: "researcher" })).toBe(
      "/workspace/agents/researcher/chats/thread-123",
    );
  });

  test("object thread with thread_id and context.agent_name uses context.agent_name", () => {
    expect(
      pathOfThread({
        thread_id: "thread-123",
        context: { agent_name: "analyst" },
      }),
    ).toBe("/workspace/agents/analyst/chats/thread-123");
  });

  test("object thread with no context but metadata.agent_name uses metadata.agent_name", () => {
    expect(
      pathOfThread({
        thread_id: "thread-456",
        metadata: { agent_name: "coder" },
      }),
    ).toBe("/workspace/agents/coder/chats/thread-456");
  });

  test("object thread with context.agent_name and metadata.agent_name prefers context.agent_name", () => {
    expect(
      pathOfThread({
        thread_id: "thread-789",
        context: { agent_name: "from-context" },
        metadata: { agent_name: "from-metadata" },
      }),
    ).toBe("/workspace/agents/from-context/chats/thread-789");
  });

  test("agent name with special characters is URL-encoded", () => {
    expect(pathOfThread("thread-abc", { agent_name: "ops agent" })).toBe(
      "/workspace/agents/ops%20agent/chats/thread-abc",
    );
  });

  test("routes an IM-selected thread to its custom agent from search metadata", () => {
    expect(
      pathOfThread({
        thread_id: "thread-456",
        // Thread-search results do not include run context. The channel manager
        // persists both its restart key and the canonical routing key; the
        // router reads metadata.agent_name (channel_agent_name stays as the
        // channel-side restart key only).
        metadata: {
          channel_source: { type: "im_channel", provider: "telegram" },
          channel_agent_name: "coder",
          agent_name: "coder",
        },
      }),
    ).toBe("/workspace/agents/coder/chats/thread-456");
  });

  test("object thread with no agent context returns standard chat path", () => {
    expect(pathOfThread({ thread_id: "thread-no-agent" })).toBe(
      "/workspace/chats/thread-no-agent",
    );
  });

  test("metadata.agent_name with non-string value is ignored", () => {
    expect(
      pathOfThread({
        thread_id: "thread-100",
        metadata: { agent_name: 42 },
      } as any),
    ).toBe("/workspace/chats/thread-100");
  });
});

// ---------------------------------------------------------------------------
// textOfMessage
// ---------------------------------------------------------------------------

describe("textOfMessage", () => {
  test("message with string content returns the string", () => {
    const message = { content: "hello world" } as any;
    expect(textOfMessage(message)).toBe("hello world");
  });

  test("message with array content containing text parts returns first text part", () => {
    const message = {
      content: [
        { type: "image_url", image_url: { url: "http://example.com/img.png" } },
        { type: "text", text: "describe this" },
      ],
    } as any;
    expect(textOfMessage(message)).toBe("describe this");
  });

  test("message with array content with no text parts returns null", () => {
    const message = {
      content: [
        { type: "image_url", image_url: { url: "http://example.com/img.png" } },
      ],
    } as any;
    expect(textOfMessage(message)).toBeNull();
  });

  test("message with empty string content returns the empty string", () => {
    const message = { content: "" } as any;
    expect(textOfMessage(message)).toBe("");
  });

  test("message with null content returns null", () => {
    const message = { content: null } as any;
    expect(textOfMessage(message)).toBeNull();
  });

  test("message with multiple text parts concatenates them flat", () => {
    const message = {
      content: [
        { type: "text", text: "first" },
        { type: "text", text: "second" },
      ],
    } as any;
    expect(textOfMessage(message)).toBe("firstsecond");
  });

  test("message with empty array content returns null", () => {
    const message = { content: [] } as any;
    expect(textOfMessage(message)).toBeNull();
  });

  test("message with non-string non-array content returns null", () => {
    const message = { content: 123 } as any;
    expect(textOfMessage(message)).toBeNull();
  });
});

// ---------------------------------------------------------------------------
// titleOfThread
// ---------------------------------------------------------------------------

describe("titleOfThread", () => {
  test("thread with values.title returns title", () => {
    const thread = { values: { title: "My Thread" } } as any;
    expect(titleOfThread(thread)).toBe("My Thread");
  });

  test("thread without values.title returns Untitled", () => {
    const thread = { values: {} } as any;
    expect(titleOfThread(thread)).toBe("Untitled");
  });

  test("thread with values but no title returns Untitled", () => {
    const thread = {} as any;
    expect(titleOfThread(thread)).toBe("Untitled");
  });
});

test("encodes thread ids in standard chat routes", () => {
  expect(pathOfThread("thread#1?draft")).toBe(
    "/workspace/chats/thread%231%3Fdraft",
  );
});

test("encodes thread ids in agent chat routes", () => {
  expect(pathOfThread("thread#1?draft", { agent_name: "researcher" })).toBe(
    "/workspace/agents/researcher/chats/thread%231%3Fdraft",
  );
});

test("reads pinned thread metadata strictly from the pinned metadata key", () => {
  expect(
    isThreadPinned(
      makeThread("pinned", { [THREAD_PINNED_METADATA_KEY]: true }),
    ),
  ).toBe(true);
  expect(
    isThreadPinned(
      makeThread("false", { [THREAD_PINNED_METADATA_KEY]: false }),
    ),
  ).toBe(false);
  expect(
    isThreadPinned(
      makeThread("truthy", { [THREAD_PINNED_METADATA_KEY]: "true" }),
    ),
  ).toBe(false);
  expect(isThreadPinned(makeThread("legacy-bare-key", { pinned: true }))).toBe(
    false,
  );
  expect(isThreadPinned(makeThread("missing"))).toBe(false);
});

test("sortPinnedThreads keeps pinned threads first without reordering groups", () => {
  const threads = [
    makeThread("recent-1"),
    makeThread("pinned-1", { [THREAD_PINNED_METADATA_KEY]: true }),
    makeThread("recent-2"),
    makeThread("pinned-2", { [THREAD_PINNED_METADATA_KEY]: true }),
  ];

  expect(sortPinnedThreads(threads).map((thread) => thread.thread_id)).toEqual([
    "pinned-1",
    "pinned-2",
    "recent-1",
    "recent-2",
  ]);
});

test("reads IM channel source metadata", () => {
  expect(
    channelSourceOfThread({
      metadata: {
        channel_source: {
          type: "im_channel",
          provider: "feishu",
          chat_id: "oc_123",
        },
      },
    }),
  ).toEqual({
    type: "im_channel",
    provider: "feishu",
    label: "Feishu",
  });
});

test("formats the Buzz channel source label", () => {
  expect(
    channelSourceOfThread({
      metadata: {
        channel_source: {
          type: "im_channel",
          provider: "buzz",
        },
      },
    }),
  ).toEqual({
    type: "im_channel",
    provider: "buzz",
    label: "Buzz",
  });
});

test("formats the QQ channel source label", () => {
  expect(
    channelSourceOfThread({
      metadata: { channel_source: { type: "im_channel", provider: "qq" } },
    }),
  ).toMatchObject({ provider: "qq", label: "QQ" });
});

test("ignores threads without valid IM channel source metadata", () => {
  expect(channelSourceOfThread({ metadata: {} })).toBeNull();
  expect(
    channelSourceOfThread({
      metadata: { channel_source: { provider: "" } },
    }),
  ).toBeNull();
  expect(
    channelSourceOfThread({
      metadata: {
        channel_source: {
          type: "other",
          provider: "feishu",
        },
      },
    }),
  ).toBeNull();
});

test("textOfMessage concatenates object and bare-string content parts", () => {
  // Gemini's finalized shape: first signed {type:text} block + bare-string
  // continuation. textOfMessage joins flat ("") for single-line consumers.
  const message = {
    id: "ai-1",
    type: "ai",
    content: [
      {
        type: "text",
        text: "First block.",
        extras: { signature: "abc123" },
        index: 0,
      },
      " Continuation as a bare string.",
    ],
  } as unknown as Message;

  expect(textOfMessage(message)).toBe(
    "First block. Continuation as a bare string.",
  );
});

test("textOfMessage returns null when array content has no text", () => {
  const message = {
    id: "ai-1",
    type: "ai",
    content: [{ type: "image_url", image_url: "https://example.com/x.png" }],
  } as unknown as Message;

  expect(textOfMessage(message)).toBeNull();
});

test("titleOfThread falls back to the given label for an untitled thread", () => {
  const untitled = {
    thread_id: "t",
    metadata: {},
    values: {},
  } as unknown as AgentThread;
  expect(titleOfThread(untitled, "未命名")).toBe("未命名");
  // Export filenames keep the English default.
  expect(titleOfThread(untitled)).toBe("Untitled");
  expect(titleOfThread(makeThread("Weekly report"), "未命名")).toBe(
    "Weekly report",
  );
});
