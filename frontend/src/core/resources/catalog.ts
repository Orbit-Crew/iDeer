import { extractError } from "@/core/api/errors";
import { fetch } from "@/core/api/fetcher";
import { getBackendBaseURL } from "@/core/config";

export const CATALOG_PAGE_SIZE = 200;

export type CatalogResourceType =
  | "skill"
  | "agent"
  | "workflow"
  | "knowledge_base";

export interface ListCatalogResourcesOptions {
  type: CatalogResourceType;
  /** Page size; defaults to CATALOG_PAGE_SIZE and must be an integer in 1..200. */
  limit?: number;
  /** Action label passed to extractError for non-2xx responses. */
  errorMessage: string;
}

export interface CatalogResourceList<T> {
  items: T[];
  total: number;
}

interface CatalogPage<T> {
  items?: T[];
  total?: unknown;
}

function resolveLimit(limit: number | undefined): number {
  const value = limit ?? CATALOG_PAGE_SIZE;
  if (!Number.isInteger(value) || value < 1 || value > CATALOG_PAGE_SIZE) {
    throw new RangeError(
      `Catalog page limit must be an integer between 1 and ${CATALOG_PAGE_SIZE}`,
    );
  }
  return value;
}

function itemId(item: unknown): string | undefined {
  if (typeof item !== "object" || item === null) return undefined;
  const id = (item as { id?: unknown }).id;
  return typeof id === "string" ? id : undefined;
}

/**
 * Load every page of `GET /api/resources` in server order.
 *
 * Owns offset advancement, termination, id deduplication, limit validation
 * and error extraction so each resource adapter stays a thin mapper.
 */
export async function listAllResources<T extends { id: string }>(
  options: ListCatalogResourcesOptions,
): Promise<CatalogResourceList<T>> {
  const { type, errorMessage } = options;
  const limit = resolveLimit(options.limit);
  const items: T[] = [];
  const seenIds = new Set<string>();
  let offset = 0;
  let total: number | undefined;

  for (;;) {
    const offsetQuery = offset > 0 ? `&offset=${offset}` : "";
    const res = await fetch(
      `${getBackendBaseURL()}/api/resources?type=${type}&limit=${limit}${offsetQuery}`,
    );
    if (!res.ok) {
      await extractError(res, errorMessage);
      throw new Error(errorMessage);
    }
    const data = (await res.json()) as CatalogPage<T>;
    const pageItems = data.items ?? [];
    if (typeof data.total === "number" && Number.isFinite(data.total)) {
      total = data.total;
    }
    if (pageItems.length === 0) break;

    const before = items.length;
    for (const item of pageItems) {
      const id = itemId(item);
      if (id !== undefined) {
        if (seenIds.has(id)) continue;
        seenIds.add(id);
      }
      items.push(item);
    }
    offset += pageItems.length;
    if (total !== undefined && items.length >= total) break;
    if (total === undefined && pageItems.length < limit) break;
    if (items.length === before) break;
  }

  return { items, total: total ?? items.length };
}
