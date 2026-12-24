import { describe, expect, it, test, vi, beforeEach, afterEach } from "vitest";

import {
  ARTIFACT_PREVIEW_MAX_BYTES,
  loadArtifactContentFromToolCall,
} from "@/core/artifacts/loader";

vi.mock("@/env", () => ({
  env: {
    NEXT_PUBLIC_BACKEND_BASE_URL: "",
    NEXT_PUBLIC_STATIC_WEBSITE_ONLY: "false",
  },
}));

vi.mock("@/core/static-mode", () => ({
  isStaticWebsiteOnly: vi.fn(() => false),
}));

vi.mock("@/core/config", () => ({
  getBackendBaseURL: vi.fn(() => ""),
}));

vi.mock("@/core/artifacts/preview", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("@/core/artifacts/preview")>();
  return {
    ...actual,
    buildWriteFileDraftContent: vi.fn(),
  };
});

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

// The loader reads status/ok/headers/arrayBuffer from the fetch response
// (Content-Range previews, ETag fingerprints). Build a Response-like object.
function mockArtifactResponse(
  content: string,
  { ok = true, status = 200, headers = {} as Record<string, string> } = {},
) {
  const bytes = new TextEncoder().encode(content);
  return {
    ok,
    status,
    headers: new Headers(headers),
    arrayBuffer: () => bytes.buffer.slice(bytes.byteOffset, bytes.byteLength),
    text: () => Promise.resolve(content),
  };
}

describe("loadArtifactContent", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubGlobal("fetch", mockFetch);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    vi.stubGlobal("fetch", mockFetch);
  });

  test("fetches artifact content and returns text with url", async () => {
    const { loadArtifactContent } = await import("@/core/artifacts/loader");

    mockFetch.mockResolvedValueOnce(mockArtifactResponse("<html>hello</html>"));

    const result = await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/report.html",
      threadId: "thread-1",
    });

    expect(result.content).toBe("<html>hello</html>");
    expect(result.url).toContain(
      "/api/threads/thread-1/artifacts/mnt/user-data/outputs/report.html",
    );
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  test("appends /SKILL.md to .skill file paths", async () => {
    const { loadArtifactContent } = await import("@/core/artifacts/loader");

    mockFetch.mockResolvedValueOnce(mockArtifactResponse("# Skill content"));

    const result = await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/my-tool.skill",
      threadId: "thread-1",
    });

    expect(result.url).toContain("my-tool.skill/SKILL.md");
    expect(result.content).toBe("# Skill content");
  });

  test("does not modify non-.skill file paths", async () => {
    const { loadArtifactContent } = await import("@/core/artifacts/loader");

    mockFetch.mockResolvedValueOnce(mockArtifactResponse("file content"));

    await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/data.json",
      threadId: "thread-2",
    });

    const calledUrl = mockFetch.mock.calls[0]![0] as string;
    expect(calledUrl).toContain("data.json");
    expect(calledUrl).not.toContain("SKILL.md");
  });

  test("passes isMock flag through to URL generation", async () => {
    const { loadArtifactContent } = await import("@/core/artifacts/loader");

    mockFetch.mockResolvedValueOnce(mockArtifactResponse("mock content"));

    const result = await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/report.html",
      threadId: "thread-1",
      isMock: true,
    });

    expect(result.url).toContain("/mock/api/threads/thread-1/artifacts");
    expect(result.content).toBe("mock content");
  });

  test("propagates fetch errors", async () => {
    const { loadArtifactContent } = await import("@/core/artifacts/loader");

    mockFetch.mockRejectedValueOnce(new Error("Network error"));

    await expect(
      loadArtifactContent({
        filepath: "/mnt/user-data/outputs/report.html",
        threadId: "thread-1",
      }),
    ).rejects.toThrow("Network error");
  });

  test("rejects non-OK responses with a load error", async () => {
    const { loadArtifactContent } = await import("@/core/artifacts/loader");

    mockFetch.mockResolvedValueOnce(
      mockArtifactResponse("Not Found", { ok: false, status: 404 }),
    );

    await expect(
      loadArtifactContent({
        filepath: "/nonexistent/file.txt",
        threadId: "thread-1",
      }),
    ).rejects.toThrow("Failed to load artifact: 404");
  });

  test("normalizes paths without leading slash", async () => {
    const { loadArtifactContent } = await import("@/core/artifacts/loader");

    mockFetch.mockResolvedValueOnce(mockArtifactResponse("data"));

    await loadArtifactContent({
      filepath: "mnt/user-data/outputs/file.txt",
      threadId: "thread-1",
    });

    const calledUrl = mockFetch.mock.calls[0]![0] as string;
    expect(calledUrl).toContain(
      "/api/threads/thread-1/artifacts/mnt/user-data/outputs/file.txt",
    );
  });

  test("handles .skill file with nested path correctly", async () => {
    const { loadArtifactContent } = await import("@/core/artifacts/loader");

    mockFetch.mockResolvedValueOnce(mockArtifactResponse("skill md content"));

    const result = await loadArtifactContent({
      filepath: "/user-data/skills/analysis.skill",
      threadId: "thread-3",
    });

    expect(result.url).toContain("analysis.skill/SKILL.md");
    expect(result.content).toBe("skill md content");
  });
  it("uses the server content revision when available", async () => {
    mockFetch.mockResolvedValueOnce(
      new Response("content", {
        status: 200,
        headers: { ETag: `"${"a".repeat(64)}"` },
      }),
    );

    const { loadArtifactContent } = await import("@/core/artifacts/loader");
    const loaded = await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/report.md",
      threadId: "thread-1",
    });

    expect(loaded.sha256).toBe("a".repeat(64));
  });

  it("computes a revision for a complete response without a SHA-256 ETag", async () => {
    mockFetch.mockResolvedValueOnce(
      new Response("content", {
        status: 200,
        headers: { ETag: '"starlette-file-etag"' },
      }),
    );

    const { loadArtifactContent } = await import("@/core/artifacts/loader");
    const loaded = await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/page.html",
      threadId: "thread-1",
    });

    expect(loaded.sha256).toBe(
      "ed7002b439e9ac845f22357d822bac1444730fbdb6016d3ec9432297b9ec9f73",
    );
  });

  it("requests only the preview byte budget and reports truncation", async () => {
    const bytes = new TextEncoder().encode("preview");
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      expect(new Headers(init?.headers).get("Range")).toBe(
        `bytes=0-${ARTIFACT_PREVIEW_MAX_BYTES - 1}`,
      );
      expect(init?.credentials).toBe("include");
      return new Response(bytes, {
        status: 206,
        headers: {
          "Content-Range": `bytes 0-${bytes.length - 1}/2000000`,
        },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { loadArtifactContent } = await import("@/core/artifacts/loader");
    const result = await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/large.txt",
      threadId: "thread-1",
    });

    expect(result.content).toBe("preview");
    expect(result.truncated).toBe(true);
    expect(result.totalBytes).toBe(2_000_000);
    expect(result.sha256).toBeUndefined();
  });

  it("loads and revisions the full file only when explicitly requested", async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      expect(new Headers(init?.headers).has("Range")).toBe(false);
      return new Response("complete", {
        status: 200,
        headers: { "Content-Length": "8" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { loadArtifactContent } = await import("@/core/artifacts/loader");
    const result = await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/large.txt",
      threadId: "thread-1",
      full: true,
    });

    expect(result).toMatchObject({
      content: "complete",
      truncated: false,
      totalBytes: 8,
      sha256:
        "eebbf6457e46a7f63acdf9b97390f790ba443d60cfa44b607da7e5c40aa1cc1d",
    });
  });

  it("does not render a replacement character for a split UTF-8 code point", async () => {
    const emojiBytes = new TextEncoder().encode("abc😀");
    const partial = emojiBytes.slice(0, -2);
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(partial, {
            status: 206,
            headers: {
              "Content-Range": `bytes 0-${partial.length - 1}/${emojiBytes.length + 10}`,
            },
          }),
      ),
    );

    const { loadArtifactContent } = await import("@/core/artifacts/loader");
    const result = await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/unicode.txt",
      threadId: "thread-1",
    });

    expect(result.content).toBe("abc");
  });

  it("treats an unsatisfied range on an empty file as empty content", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(null, {
            status: 416,
            headers: { "Content-Range": "bytes */0" },
          }),
      ),
    );

    const { loadArtifactContent } = await import("@/core/artifacts/loader");
    const result = await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/empty.txt",
      threadId: "thread-1",
    });

    expect(result).toMatchObject({
      content: "",
      truncated: false,
      totalBytes: 0,
      sha256:
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    });
  });

  it("parses a weak (W/) SHA-256 ETag returned by a gzipped response", async () => {
    mockFetch.mockResolvedValueOnce(
      new Response("content", {
        status: 200,
        headers: { ETag: `W/"${"b".repeat(64)}"` },
      }),
    );

    const { loadArtifactContent } = await import("@/core/artifacts/loader");
    const loaded = await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/report.md",
      threadId: "thread-1",
    });

    expect(loaded.sha256).toBe("b".repeat(64));
  });

  it("resolves without throwing when crypto.subtle is unavailable (non-secure context)", async () => {
    vi.stubGlobal("crypto", { subtle: undefined } as unknown as Crypto);

    const bytes = new TextEncoder().encode("complete");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init?: RequestInit) => {
        expect(new Headers(init?.headers).has("Range")).toBe(false);
        return new Response(bytes, {
          status: 200,
          headers: { "Content-Length": String(bytes.length) },
        });
      }),
    );

    const { loadArtifactContent } = await import("@/core/artifacts/loader");
    const loaded = await loadArtifactContent({
      filepath: "/mnt/user-data/outputs/non-secure.html",
      threadId: "thread-1",
      full: true,
    });

    // FNV-1a fallback keeps preview working and returns a string; because it
    // is not a 64-hex digest the UI treats it as non-editable (no 422 on save).
    expect(typeof loaded.sha256).toBe("string");
    expect(loaded.sha256).toHaveLength(8);
  });
});

describe("loadArtifactContentFromToolCall", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  test("returns content from a matching tool call when message and tool call are found", async () => {
    const { loadArtifactContentFromToolCall } =
      await import("@/core/artifacts/loader");

    const mockThread = {
      messages: [
        {
          id: "msg-1",
          type: "ai",
          tool_calls: [
            {
              id: "tc-1",
              name: "write_file",
              args: { path: "/output/file.txt", content: "file content" },
            },
          ],
        },
      ],
    } as any;

    const result = loadArtifactContentFromToolCall({
      url: "write-file:/output/file.txt?message_id=msg-1&tool_call_id=tc-1",
      thread: mockThread,
    });

    expect(result).toBe("file content");
  });

  test("returns undefined when message_id does not match any message", async () => {
    const { loadArtifactContentFromToolCall } =
      await import("@/core/artifacts/loader");

    const mockThread = {
      messages: [
        {
          id: "msg-1",
          type: "ai",
          tool_calls: [
            {
              id: "tc-1",
              name: "write_file",
              args: { path: "/output/file.txt", content: "file content" },
            },
          ],
        },
      ],
    } as any;

    const result = loadArtifactContentFromToolCall({
      url: "write-file:/output/file.txt?message_id=nonexistent&tool_call_id=tc-1",
      thread: mockThread,
    });

    expect(result).toBeUndefined();
  });

  test("returns undefined when tool_call_id does not match any tool call", async () => {
    const { loadArtifactContentFromToolCall } =
      await import("@/core/artifacts/loader");

    const mockThread = {
      messages: [
        {
          id: "msg-1",
          type: "ai",
          tool_calls: [
            {
              id: "tc-1",
              name: "write_file",
              args: { path: "/output/file.txt", content: "file content" },
            },
          ],
        },
      ],
    } as any;

    const result = loadArtifactContentFromToolCall({
      url: "write-file:/output/file.txt?message_id=msg-1&tool_call_id=nonexistent",
      thread: mockThread,
    });

    expect(result).toBeUndefined();
  });

  test("returns undefined when message is not of type ai", async () => {
    const { loadArtifactContentFromToolCall } =
      await import("@/core/artifacts/loader");

    const mockThread = {
      messages: [
        {
          id: "msg-1",
          type: "human",
          tool_calls: [
            {
              id: "tc-1",
              name: "write_file",
              args: { path: "/output/file.txt", content: "file content" },
            },
          ],
        },
      ],
    } as any;

    const result = loadArtifactContentFromToolCall({
      url: "write-file:/output/file.txt?message_id=msg-1&tool_call_id=tc-1",
      thread: mockThread,
    });

    expect(result).toBeUndefined();
  });

  test("returns undefined when message has no tool_calls", async () => {
    const { loadArtifactContentFromToolCall } =
      await import("@/core/artifacts/loader");

    const mockThread = {
      messages: [
        {
          id: "msg-1",
          type: "ai",
        },
      ],
    } as any;

    const result = loadArtifactContentFromToolCall({
      url: "write-file:/output/file.txt?message_id=msg-1&tool_call_id=tc-1",
      thread: mockThread,
    });

    expect(result).toBeUndefined();
  });

  test("returns draft content from buildWriteFileDraftContent when available", async () => {
    const { buildWriteFileDraftContent } =
      await import("@/core/artifacts/preview");
    vi.mocked(buildWriteFileDraftContent).mockReturnValueOnce("draft content");

    const { loadArtifactContentFromToolCall } =
      await import("@/core/artifacts/loader");

    const mockThread = {
      messages: [],
    } as any;

    const result = loadArtifactContentFromToolCall({
      url: "write-file:/output/file.txt?message_id=msg-1&tool_call_id=tc-1",
      thread: mockThread,
    });

    expect(result).toBe("draft content");
    expect(buildWriteFileDraftContent).toHaveBeenCalled();
  });

  test("falls back to URL param parsing when buildWriteFileDraftContent returns undefined", async () => {
    const { buildWriteFileDraftContent } =
      await import("@/core/artifacts/preview");
    vi.mocked(buildWriteFileDraftContent).mockReturnValueOnce(undefined);

    const { loadArtifactContentFromToolCall } =
      await import("@/core/artifacts/loader");

    const mockThread = {
      messages: [
        {
          id: "msg-1",
          type: "ai",
          tool_calls: [
            {
              id: "tc-1",
              name: "write_file",
              args: { path: "/output/file.txt", content: "fallback content" },
            },
          ],
        },
      ],
    } as any;

    const result = loadArtifactContentFromToolCall({
      url: "write-file:/output/file.txt?message_id=msg-1&tool_call_id=tc-1",
      thread: mockThread,
    });

    expect(result).toBe("fallback content");
  });

  test("returns undefined when neither draft content nor tool call match is found", async () => {
    const { buildWriteFileDraftContent } =
      await import("@/core/artifacts/preview");
    vi.mocked(buildWriteFileDraftContent).mockReturnValueOnce(undefined);

    const { loadArtifactContentFromToolCall } =
      await import("@/core/artifacts/loader");

    const mockThread = {
      messages: [],
    } as any;

    const result = loadArtifactContentFromToolCall({
      url: "write-file:/output/file.txt?message_id=msg-1&tool_call_id=tc-1",
      thread: mockThread,
    });

    expect(result).toBeUndefined();
  });

  test("handles URL with encoded filepath by falling back to tool call lookup", async () => {
    const { buildWriteFileDraftContent } =
      await import("@/core/artifacts/preview");
    // buildWriteFileDraftContent returns undefined because encoded path won't match raw path
    vi.mocked(buildWriteFileDraftContent).mockReturnValueOnce(undefined);

    const { loadArtifactContentFromToolCall } =
      await import("@/core/artifacts/loader");

    const mockThread = {
      messages: [
        {
          id: "msg-1",
          type: "ai",
          tool_calls: [
            {
              id: "tc-1",
              name: "write_file",
              args: { path: "/output/my file.txt", content: "encoded content" },
            },
          ],
        },
      ],
    } as any;

    const result = loadArtifactContentFromToolCall({
      url: "write-file:/output/my%20file.txt?message_id=msg-1&tool_call_id=tc-1",
      thread: mockThread,
    });

    // Falls back to URL param lookup, which finds the tool call by id
    expect(result).toBe("encoded content");
  });

  test("handles missing query parameters gracefully", async () => {
    const { buildWriteFileDraftContent } =
      await import("@/core/artifacts/preview");
    vi.mocked(buildWriteFileDraftContent).mockReturnValueOnce(undefined);

    const { loadArtifactContentFromToolCall } =
      await import("@/core/artifacts/loader");

    const mockThread = {
      messages: [],
    } as any;

    const result = loadArtifactContentFromToolCall({
      url: "write-file:/output/file.txt",
      thread: mockThread,
    });

    expect(result).toBeUndefined();
  });
});

describe("loadArtifactContentFromToolCall", () => {
  type ToolCallThread = Parameters<
    typeof loadArtifactContentFromToolCall
  >[0]["thread"];

  const thread = {
    messages: [
      {
        type: "ai",
        id: "ai-1",
        tool_calls: [
          {
            id: "call-1",
            name: "str_replace",
            args: {
              path: "/mnt/user-data/outputs/report.md",
              content: "patched",
            },
          },
        ],
      },
    ],
  } as unknown as ToolCallThread;

  it("returns undefined instead of throwing for a malformed write-file URL", () => {
    expect(
      loadArtifactContentFromToolCall({ url: "write-file://[", thread }),
    ).toBeUndefined();
    expect(
      loadArtifactContentFromToolCall({ url: "write-file:%E0%A4%A", thread }),
    ).toBeUndefined();
  });

  it("reads non-write_file tool output through the parsed coordinates", () => {
    expect(
      loadArtifactContentFromToolCall({
        url: "write-file:/mnt/user-data/outputs/report.md?message_id=ai-1&tool_call_id=call-1",
        thread,
      }),
    ).toBe("patched");
  });
});
