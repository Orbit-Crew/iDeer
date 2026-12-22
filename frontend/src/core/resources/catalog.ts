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

/**
 * Result of a load that preserves items across a failed follow-up page.
 * `pageError` is set only when a page after the first failed and the walk
 * stopped early; `items` then holds everything loaded so far so callers can
 * keep showing it and offer a retry instead of clearing.
 */
export interface PreservingCatalogResourceList<
  T,
> extends CatalogResourceList<T> {
  pageError?: Error;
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
  return loadCatalogPages<T>(options, false);
}

/**
 * Like {@link listAllResources}, but a failure on a page after the first
 * resolves with the items loaded so far plus `pageError` instead of
 * rejecting, so callers can keep showing loaded data and offer a retry.
 * A "failure" includes non-2xx responses as well as request and body-parse
 * errors (offline, timeout, truncated or non-JSON responses).
 * The first page still rejects, because there is nothing to preserve.
 */
export async function listAllResourcesPreservingLoaded<
  T extends { id: string },
>(
  options: ListCatalogResourcesOptions,
): Promise<PreservingCatalogResourceList<T>> {
  return loadCatalogPages<T>(options, true);
}

async function loadCatalogPages<T extends { id: string }>(
  options: ListCatalogResourcesOptions,
  preserveOnPageError: boolean,
): Promise<CatalogResourceList<T> & { pageError?: Error }> {
  const { type, errorMessage } = options;
  const limit = resolveLimit(options.limit);
  const items: T[] = [];
  const seenIds = new Set<string>();
  let offset = 0;
  let total: number | undefined;

  // A failure on the first page always propagates (there is nothing to
  // preserve); a failure on a later page either propagates (strict contract)
  // or stops the walk with everything loaded so far.
  const failPage = (error: unknown) => {
    if (!preserveOnPageError || offset === 0) throw error;
    return {
      items,
      total: total ?? items.length,
      pageError: error instanceof Error ? error : new Error(errorMessage),
    };
  };

  for (;;) {
    const offsetQuery = offset > 0 ? `&offset=${offset}` : "";
    let res: Response;
    try {
      res = await fetch(
        `${getBackendBaseURL()}/api/resources?type=${type}&limit=${limit}${offsetQuery}`,
      );
    } catch (err) {
      // The request itself failed (offline, timeout, proxy reset).
      return failPage(err);
    }
    if (!res.ok) {
      let failure: Error | undefined;
      try {
        await extractError(res, errorMessage);
      } catch (err) {
        failure = err instanceof Error ? err : new Error(errorMessage);
      }
      return failPage(failure ?? new Error(errorMessage));
    }
    let data: CatalogPage<T>;
    try {
      data = (await res.json()) as CatalogPage<T>;
    } catch (err) {
      // The response arrived but its body could not be read or parsed
      // (interrupted connection, truncated or non-JSON payload).
      return failPage(err);
    }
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
