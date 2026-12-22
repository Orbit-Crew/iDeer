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
  CATALOG_PAGE_SIZE,
  listAllResources,
  listAllResourcesPreservingLoaded,
} from "@/core/resources/catalog";

type Item = { id: string; name?: string };

const BASE_URL = "http://localhost:8000/api/resources";

function response(body: unknown, ok = true) {
  return { ok, json: vi.fn().mockResolvedValue(body) };
}

function makeItems(count: number, prefix = "item", start = 0): Item[] {
  return Array.from({ length: count }, (_, index) => ({
    id: `${prefix}-${start + index}`,
    name: `${prefix} ${start + index}`,
  }));
}

describe("listAllResources", () => {
  afterEach(() => {
    mockFetch.mockReset();
    mockExtractError.mockReset();
  });

  test("fetches the first page with the default limit and no offset", async () => {
    const items = makeItems(2);
    mockFetch.mockResolvedValueOnce(response({ items, total: 2 }));

    const result = await listAllResources<Item>({
      type: "agent",
      errorMessage: "Failed to load canonical agents",
    });

    expect(CATALOG_PAGE_SIZE).toBe(200);
    expect(mockFetch).toHaveBeenCalledTimes(1);
    expect(mockFetch).toHaveBeenCalledWith(`${BASE_URL}?type=agent&limit=200`);
    expect(result).toEqual({ items, total: 2 });
  });

  test("loads every page in order and advances offset by the page size", async () => {
    const firstPage = makeItems(200, "a");
    const secondPage = makeItems(1, "b", 200);
    mockFetch
      .mockResolvedValueOnce(response({ items: firstPage, total: 201 }))
      .mockResolvedValueOnce(response({ items: secondPage, total: 201 }));

    const result = await listAllResources<Item>({
      type: "agent",
      errorMessage: "Failed to load canonical agents",
    });

    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(mockFetch).toHaveBeenNthCalledWith(
      1,
      `${BASE_URL}?type=agent&limit=200`,
    );
    expect(mockFetch).toHaveBeenNthCalledWith(
      2,
      `${BASE_URL}?type=agent&limit=200&offset=200`,
    );
    expect(result.items).toHaveLength(201);
    expect(result.items.map((item) => item.id)).toEqual(
      [...firstPage, ...secondPage].map((item) => item.id),
    );
    expect(result.total).toBe(201);
  });

  test("advances offset by the actual page length for custom limits", async () => {
    const pageOne = makeItems(2, "a");
    const pageTwo = makeItems(1, "b", 2);
    const pageThree = makeItems(1, "c", 3);
    mockFetch
      .mockResolvedValueOnce(response({ items: pageOne, total: 4 }))
      .mockResolvedValueOnce(response({ items: pageTwo, total: 4 }))
      .mockResolvedValueOnce(response({ items: pageThree, total: 4 }));

    const result = await listAllResources<Item>({
      type: "skill",
      limit: 2,
      errorMessage: "Failed to load canonical skills",
    });

    expect(mockFetch).toHaveBeenCalledTimes(3);
    expect(mockFetch).toHaveBeenNthCalledWith(
      1,
      `${BASE_URL}?type=skill&limit=2`,
    );
    expect(mockFetch).toHaveBeenNthCalledWith(
      2,
      `${BASE_URL}?type=skill&limit=2&offset=2`,
    );
    expect(mockFetch).toHaveBeenNthCalledWith(
      3,
      `${BASE_URL}?type=skill&limit=2&offset=3`,
    );
    expect(result.items.map((item) => item.id)).toEqual([
      "a-0",
      "a-1",
      "b-2",
      "c-3",
    ]);
    expect(result.total).toBe(4);
  });

  test("stops on an empty page even when total is stale", async () => {
    const items = makeItems(2, "a");
    mockFetch
      .mockResolvedValueOnce(response({ items, total: 100 }))
      .mockResolvedValueOnce(response({ items: [], total: 100 }));

    const result = await listAllResources<Item>({
      type: "workflow",
      limit: 2,
      errorMessage: "Failed to load workflows",
    });

    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(mockFetch).toHaveBeenNthCalledWith(
      2,
      `${BASE_URL}?type=workflow&limit=2&offset=2`,
    );
    expect(result).toEqual({ items, total: 100 });
  });

  test.each([
    ["undefined", undefined],
    ["null", null],
    ["NaN", Number.NaN],
    ["Infinity", Number.POSITIVE_INFINITY],
  ])("stops on a short page when total is %s", async (_label, total) => {
    const items = makeItems(2, "a");
    mockFetch.mockResolvedValueOnce(response({ items, total }));

    const result = await listAllResources<Item>({
      type: "knowledge_base",
      limit: 5,
      errorMessage: "Failed to load KnowledgeBases",
    });

    expect(mockFetch).toHaveBeenCalledTimes(1);
    expect(mockFetch).toHaveBeenCalledWith(
      `${BASE_URL}?type=knowledge_base&limit=5`,
    );
    expect(result).toEqual({ items, total: 2 });
  });

  test("handles a response without a total field", async () => {
    const items = makeItems(1, "a");
    mockFetch.mockResolvedValueOnce(response({ items }));

    const result = await listAllResources<Item>({
      type: "skill",
      errorMessage: "Failed to load canonical skills",
    });

    expect(mockFetch).toHaveBeenCalledTimes(1);
    expect(result).toEqual({ items, total: 1 });
  });

  test("keeps fetching while a page with no finite total is full", async () => {
    const firstPage = makeItems(2, "a");
    const secondPage = makeItems(1, "b", 2);
    mockFetch
      .mockResolvedValueOnce(response({ items: firstPage }))
      .mockResolvedValueOnce(response({ items: secondPage }));

    const result = await listAllResources<Item>({
      type: "agent",
      limit: 2,
      errorMessage: "Failed to load canonical agents",
    });

    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(mockFetch).toHaveBeenNthCalledWith(
      2,
      `${BASE_URL}?type=agent&limit=2&offset=2`,
    );
    expect(result).toEqual({
      items: [...firstPage, ...secondPage],
      total: 3,
    });
  });

  test("deduplicates repeated ids across pages keeping the first occurrence", async () => {
    mockFetch
      .mockResolvedValueOnce(
        response({
          items: [
            { id: "a", name: "first" },
            { id: "b", name: "second" },
          ],
          total: 4,
        }),
      )
      .mockResolvedValueOnce(
        response({
          items: [
            { id: "b", name: "duplicate" },
            { id: "c", name: "third" },
          ],
          total: 4,
        }),
      )
      .mockResolvedValueOnce(
        response({ items: [{ id: "d", name: "fourth" }], total: 4 }),
      );

    const result = await listAllResources<Item>({
      type: "agent",
      limit: 2,
      errorMessage: "Failed to load canonical agents",
    });

    expect(mockFetch).toHaveBeenCalledTimes(3);
    expect(mockFetch).toHaveBeenNthCalledWith(
      3,
      `${BASE_URL}?type=agent&limit=2&offset=4`,
    );
    expect(result.items).toEqual([
      { id: "a", name: "first" },
      { id: "b", name: "second" },
      { id: "c", name: "third" },
      { id: "d", name: "fourth" },
    ]);
    expect(result.total).toBe(4);
  });

  test("stops when a page adds no new unique items", async () => {
    const page = makeItems(2, "a");
    mockFetch
      .mockResolvedValueOnce(response({ items: page, total: 4 }))
      .mockResolvedValueOnce(response({ items: page, total: 4 }));

    const result = await listAllResources<Item>({
      type: "agent",
      limit: 2,
      errorMessage: "Failed to load canonical agents",
    });

    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(mockFetch).toHaveBeenNthCalledWith(
      2,
      `${BASE_URL}?type=agent&limit=2&offset=2`,
    );
    expect(result).toEqual({ items: page, total: 4 });
  });

  test("keeps items without an id as-is without deduplicating them", async () => {
    const responseItems = [
      { id: "a" },
      { name: "no-id" },
      { id: "a" },
      { name: "no-id" },
    ];
    mockFetch.mockResolvedValueOnce(response({ items: responseItems }));

    const result = await listAllResources<Item>({
      type: "agent",
      errorMessage: "Failed to load canonical agents",
    });

    expect(mockFetch).toHaveBeenCalledTimes(1);
    expect(result).toEqual({
      items: [{ id: "a" }, { name: "no-id" }, { name: "no-id" }],
      total: 3,
    });
  });

  test("returns the finite server total even when deduplication shrinks items", async () => {
    mockFetch
      .mockResolvedValueOnce(
        response({ items: [{ id: "a" }, { id: "a" }], total: 5 }),
      )
      .mockResolvedValueOnce(response({ items: [], total: 5 }));

    const result = await listAllResources<Item>({
      type: "agent",
      limit: 2,
      errorMessage: "Failed to load canonical agents",
    });

    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(result).toEqual({ items: [{ id: "a" }], total: 5 });
  });

  test.each([0, -1, 201, 1.5])(
    "rejects invalid limit %s without fetching",
    async (limit) => {
      await expect(
        listAllResources<Item>({
          type: "agent",
          limit,
          errorMessage: "Failed to load canonical agents",
        }),
      ).rejects.toThrow(RangeError);
      expect(mockFetch).not.toHaveBeenCalled();
    },
  );

  test.each([
    [1, "skill", `${BASE_URL}?type=skill&limit=1`],
    [200, "workflow", `${BASE_URL}?type=workflow&limit=200`],
  ] as const)(
    "builds the URL for boundary limit %s",
    async (limit, type, url) => {
      mockFetch.mockResolvedValueOnce(response({ items: [], total: 0 }));

      const result = await listAllResources<Item>({
        type,
        limit,
        errorMessage: "Failed to load resources",
      });

      expect(mockFetch).toHaveBeenCalledWith(url);
      expect(result).toEqual({ items: [], total: 0 });
    },
  );

  test("delegates first-page failures to extractError and rejects", async () => {
    const failedResponse = { ok: false };
    mockFetch.mockResolvedValueOnce(failedResponse);
    mockExtractError.mockRejectedValue(new Error("backend down"));

    await expect(
      listAllResources<Item>({
        type: "agent",
        errorMessage: "Failed to load canonical agents",
      }),
    ).rejects.toThrow("backend down");
    expect(mockExtractError).toHaveBeenCalledWith(
      failedResponse,
      "Failed to load canonical agents",
    );
  });

  test("rejects without partial results when a later page fails", async () => {
    const failedResponse = { ok: false };
    mockFetch
      .mockResolvedValueOnce(
        response({ items: makeItems(200, "a"), total: 201 }),
      )
      .mockResolvedValueOnce(failedResponse);
    mockExtractError.mockRejectedValue(new Error("page two failed"));

    await expect(
      listAllResources<Item>({
        type: "agent",
        errorMessage: "Failed to load canonical agents",
      }),
    ).rejects.toThrow("page two failed");
    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(mockFetch).toHaveBeenNthCalledWith(
      2,
      `${BASE_URL}?type=agent&limit=200&offset=200`,
    );
    expect(mockExtractError).toHaveBeenCalledWith(
      failedResponse,
      "Failed to load canonical agents",
    );
  });

  test("throws the fallback message when extractError resolves", async () => {
    const failedResponse = { ok: false };
    mockFetch.mockResolvedValueOnce(failedResponse);
    mockExtractError.mockResolvedValueOnce(undefined);

    await expect(
      listAllResources<Item>({
        type: "agent",
        errorMessage: "Failed to load canonical agents",
      }),
    ).rejects.toThrow("Failed to load canonical agents");
    expect(mockExtractError).toHaveBeenCalledWith(
      failedResponse,
      "Failed to load canonical agents",
    );
  });

  test("rejects with the original error when a later page request throws", async () => {
    const networkError = new TypeError("Failed to fetch");
    mockFetch
      .mockResolvedValueOnce(response({ items: makeItems(2, "a"), total: 3 }))
      .mockRejectedValueOnce(networkError);

    await expect(
      listAllResources<Item>({
        type: "agent",
        limit: 2,
        errorMessage: "Failed to load canonical agents",
      }),
    ).rejects.toBe(networkError);
  });
});

describe("listAllResourcesPreservingLoaded", () => {
  afterEach(() => {
    mockFetch.mockReset();
    mockExtractError.mockReset();
  });

  test("keeps loaded items and reports pageError when a later page fails", async () => {
    const firstPage = makeItems(200, "a");
    const failedResponse = { ok: false };
    mockFetch
      .mockResolvedValueOnce(response({ items: firstPage, total: 201 }))
      .mockResolvedValueOnce(failedResponse);
    mockExtractError.mockRejectedValue(new Error("page two failed"));

    const result = await listAllResourcesPreservingLoaded<Item>({
      type: "knowledge_base",
      errorMessage: "Failed to load KnowledgeBases",
    });

    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(mockExtractError).toHaveBeenCalledWith(
      failedResponse,
      "Failed to load KnowledgeBases",
    );
    expect(result.items).toEqual(firstPage);
    expect(result.total).toBe(201);
    expect(result.pageError).toBeInstanceOf(Error);
    expect(result.pageError?.message).toBe("page two failed");
  });

  test("still rejects when the first page fails", async () => {
    const failedResponse = { ok: false };
    mockFetch.mockResolvedValueOnce(failedResponse);
    mockExtractError.mockRejectedValue(new Error("backend down"));

    await expect(
      listAllResourcesPreservingLoaded<Item>({
        type: "agent",
        errorMessage: "Failed to load canonical agents",
      }),
    ).rejects.toThrow("backend down");
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  test("still rejects with the fallback message when the first page fails and extractError resolves", async () => {
    const failedResponse = { ok: false };
    mockFetch.mockResolvedValueOnce(failedResponse);
    mockExtractError.mockResolvedValueOnce(undefined);

    await expect(
      listAllResourcesPreservingLoaded<Item>({
        type: "agent",
        errorMessage: "Failed to load canonical agents",
      }),
    ).rejects.toThrow("Failed to load canonical agents");
  });

  test("resolves without pageError when every page loads", async () => {
    const firstPage = makeItems(2, "a");
    const secondPage = makeItems(1, "b", 2);
    mockFetch
      .mockResolvedValueOnce(response({ items: firstPage, total: 3 }))
      .mockResolvedValueOnce(response({ items: secondPage, total: 3 }));

    const result = await listAllResourcesPreservingLoaded<Item>({
      type: "agent",
      limit: 2,
      errorMessage: "Failed to load canonical agents",
    });

    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(result.items).toEqual([...firstPage, ...secondPage]);
    expect(result.total).toBe(3);
    expect(result.pageError).toBeUndefined();
  });

  test("preserves loaded items when a later page request throws", async () => {
    const firstPage = makeItems(200, "a");
    const networkError = new TypeError("Failed to fetch");
    mockFetch
      .mockResolvedValueOnce(response({ items: firstPage, total: 401 }))
      .mockRejectedValueOnce(networkError);

    const result = await listAllResourcesPreservingLoaded<Item>({
      type: "knowledge_base",
      errorMessage: "Failed to load KnowledgeBases",
    });

    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(result.items).toEqual(firstPage);
    expect(result.total).toBe(401);
    expect(result.pageError).toBe(networkError);
  });

  test("preserves loaded items when a later page body cannot be parsed", async () => {
    const firstPage = makeItems(2, "a");
    const parseError = new SyntaxError("Unexpected end of JSON input");
    mockFetch
      .mockResolvedValueOnce(response({ items: firstPage, total: 4 }))
      .mockResolvedValueOnce({
        ok: true,
        json: vi.fn().mockRejectedValue(parseError),
      });

    const result = await listAllResourcesPreservingLoaded<Item>({
      type: "knowledge_base",
      limit: 2,
      errorMessage: "Failed to load KnowledgeBases",
    });

    expect(mockFetch).toHaveBeenCalledTimes(2);
    expect(result.items).toEqual(firstPage);
    expect(result.total).toBe(4);
    expect(result.pageError).toBe(parseError);
  });

  test("still rejects when the first page request throws", async () => {
    const networkError = new TypeError("Failed to fetch");
    mockFetch.mockRejectedValueOnce(networkError);

    await expect(
      listAllResourcesPreservingLoaded<Item>({
        type: "agent",
        errorMessage: "Failed to load canonical agents",
      }),
    ).rejects.toBe(networkError);
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });
});
