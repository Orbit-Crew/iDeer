import { afterEach, describe, expect, test, vi } from "vitest";

const { mockFetch, mockExtractError } = vi.hoisted(() => ({
  mockFetch: vi.fn(),
  mockExtractError: vi.fn(),
}));

vi.mock("@/core/api/fetcher", () => ({ fetch: mockFetch }));
vi.mock("@/core/config", () => ({
  getBackendBaseURL: () => "http://localhost:8000",
}));
vi.mock("@/core/api/errors", () => ({ extractError: mockExtractError }));

import {
  listKnowledgeBases,
  listKnowledgeBasesPreservingLoaded,
} from "@/core/resources/api";

function response(body: unknown, ok = true) {
  return { ok, json: vi.fn().mockResolvedValue(body) };
}

describe("resources api", () => {
  afterEach(() => {
    mockFetch.mockReset();
    mockExtractError.mockReset();
  });

  test("lists canonical KnowledgeBase resources from the first page", async () => {
    mockFetch.mockResolvedValueOnce(
      response({
        items: [
          {
            id: "kb-1",
            slug: "research",
            display_name: "Research",
          },
        ],
        total: 1,
      }),
    );

    await expect(listKnowledgeBases()).resolves.toEqual([
      { id: "kb-1", slug: "research", display_name: "Research" },
    ]);
    expect(mockFetch).toHaveBeenCalledTimes(1);
    expect(mockFetch).toHaveBeenCalledWith(
      "http://localhost:8000/api/resources?type=knowledge_base&limit=200",
    );
  });

  test("loads every canonical KnowledgeBase page", async () => {
    const firstPage = Array.from({ length: 200 }, (_, index) => ({
      id: `kb-${index}`,
      slug: `kb-${index}`,
      display_name: `KnowledgeBase ${index}`,
    }));
    const secondPage = {
      id: "kb-200",
      slug: "last-kb",
      display_name: "Last KnowledgeBase",
    };
    mockFetch
      .mockResolvedValueOnce(response({ items: firstPage, total: 201 }))
      .mockResolvedValueOnce(response({ items: [secondPage], total: 201 }));

    const result = await listKnowledgeBases();

    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(mockFetch).toHaveBeenNthCalledWith(
      1,
      "http://localhost:8000/api/resources?type=knowledge_base&limit=200",
    );
    expect(mockFetch).toHaveBeenNthCalledWith(
      2,
      "http://localhost:8000/api/resources?type=knowledge_base&limit=200&offset=200",
    );
    expect(result).toHaveLength(201);
    expect(result.at(-1)).toEqual(secondPage);
  });

  test("delegates non-ok responses to extractError with the KnowledgeBases message", async () => {
    const errorResponse = { ok: false };
    mockFetch.mockResolvedValue(errorResponse);
    mockExtractError.mockRejectedValue(new Error("Failed to load KBs"));

    await expect(listKnowledgeBases()).rejects.toThrow("Failed to load KBs");

    expect(mockExtractError).toHaveBeenCalledWith(
      errorResponse,
      "Failed to load KnowledgeBases",
    );
  });
});

describe("listKnowledgeBasesPreservingLoaded", () => {
  afterEach(() => {
    mockFetch.mockReset();
    mockExtractError.mockReset();
  });

  test("maps preserved KnowledgeBase items and passes pageError through", async () => {
    const firstPage = Array.from({ length: 200 }, (_, index) => ({
      id: `kb-${index}`,
      slug: `kb-${index}`,
      display_name: `KnowledgeBase ${index}`,
    }));
    const failedResponse = { ok: false };
    mockFetch
      .mockResolvedValueOnce(response({ items: firstPage, total: 201 }))
      .mockResolvedValueOnce(failedResponse);
    mockExtractError.mockRejectedValue(new Error("page two failed"));

    const result = await listKnowledgeBasesPreservingLoaded();

    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(mockFetch).toHaveBeenNthCalledWith(
      2,
      "http://localhost:8000/api/resources?type=knowledge_base&limit=200&offset=200",
    );
    expect(result.items).toHaveLength(200);
    expect(result.items[0]).toEqual({
      id: "kb-0",
      slug: "kb-0",
      display_name: "KnowledgeBase 0",
    });
    expect(result.total).toBe(201);
    expect(result.pageError?.message).toBe("page two failed");
  });

  test("rejects when the first page fails", async () => {
    mockFetch.mockResolvedValueOnce({ ok: false });
    mockExtractError.mockRejectedValue(new Error("Failed to load KBs"));

    await expect(listKnowledgeBasesPreservingLoaded()).rejects.toThrow(
      "Failed to load KBs",
    );
  });
});
