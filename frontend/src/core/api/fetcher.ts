import {
  ACCOUNT_DISABLED_LOGIN_URL,
  buildLoginUrl,
  currentReturnPath,
  parseAuthError,
} from "@/core/auth/types";
import { isStaticWebsiteOnly } from "@/core/static-mode";

import { UnauthorizedError } from "./errors";
import { staticApiResponse } from "./static-response";
/** HTTP methods that the gateway's CSRFMiddleware checks. */
export type StateChangingMethod = "POST" | "PUT" | "DELETE" | "PATCH";

export const STATE_CHANGING_METHODS: ReadonlySet<StateChangingMethod> = new Set(
  ["POST", "PUT", "DELETE", "PATCH"],
);

/** Mirror of the gateway's ``should_check_csrf`` decision. */
export function isStateChangingMethod(method: string): boolean {
  return (STATE_CHANGING_METHODS as ReadonlySet<string>).has(
    method.toUpperCase(),
  );
}

const CSRF_COOKIE_PREFIX = "csrf_token=";

/**
 * Read the ``csrf_token`` cookie set by the gateway at login.
 *
 * SSR-safe: returns ``null`` when ``document`` is undefined so the same
 * helper can be imported from server components without a guard.
 *
 * Uses `String.split` instead of a regex to side-step ESLint's
 * `prefer-regexp-exec` rule and the cookie value's reliable `; `
 * separator (set by the gateway, not the browser, so format is stable).
 */
export function readCsrfCookie(): string | null {
  if (typeof document === "undefined") return null;
  for (const pair of document.cookie.split("; ")) {
    if (pair.startsWith(CSRF_COOKIE_PREFIX)) {
      const value = pair.slice(CSRF_COOKIE_PREFIX.length);
      try {
        return decodeURIComponent(value);
      } catch {
        // Cookies are shared by every app on the same host. A value set or
        // truncated outside the gateway (or a stray `%` escape) is still a
        // string, and throwing here would break every API call — fall back
        // to the raw value, as `getLocaleFromCookie` does.
        return value;
      }
    }
  }
  return null;
}

export interface FetchOptions extends RequestInit {
  /** When false, skip the automatic 401 → login redirect. Default: true. */
  redirectOn401?: boolean;
  /**
   * Abort the request after this many milliseconds. Defaults to
   * {@link DEFAULT_FETCH_TIMEOUT_MS} when no caller signal is supplied;
   * `0` or `false` disables the timeout entirely (long-lived SSE /
   * upload callers). A caller-supplied `signal` with `timeoutMs`
   * omitted is kept untouched, so streaming/upload cancellation is
   * never cut off by the default.
   */
  timeoutMs?: number | false;
}

/** Default abortable timeout for requests without a caller signal. */
export const DEFAULT_FETCH_TIMEOUT_MS = 30_000;
/**
 * Fetch with credentials and automatic CSRF protection.
 *
 * Two centralized contracts every API call needs:
 *
 * 1. ``credentials: "include"`` so the HttpOnly access_token cookie
 *    accompanies cross-origin SSR-routed requests.
 * 2. ``X-CSRF-Token`` header on state-changing methods (POST/PUT/
 *    DELETE/PATCH), echoed from the ``csrf_token`` cookie. The gateway's
 *    CSRFMiddleware enforces Double Submit Cookie comparison and returns
 *    403 if the header is missing — silently breaking every call site
 *    that uses raw ``fetch()`` instead of this wrapper.
 *
 * Auto-redirects to ``/login`` on 401 (unless ``redirectOn401: false``).
 * Caller-supplied headers are preserved; the helper only ADDS the CSRF
 * header when it isn't already present, so explicit overrides win.
 */
export async function fetch(
  input: RequestInfo | string,
  init?: FetchOptions,
): Promise<Response> {
  const request = typeof input === "string" ? undefined : input;
  const url = typeof input === "string" ? input : input.url;
  const method = init?.method ?? request?.method ?? "GET";
  let headers = init?.headers ?? request?.headers;

  // Static demos have no Gateway. Resolve REST calls before credentials,
  // CSRF, or redirects; demo assets and explicit mock routes still use HTTP.
  if (isStaticWebsiteOnly()) {
    const response = await staticApiResponse(url, {
      ...init,
      method,
      headers,
      signal: init?.signal === undefined ? request?.signal : init.signal,
    });
    if (response) return response;
  }

  // Inject CSRF for state-changing methods. GET/HEAD/OPTIONS/TRACE skip
  // it to mirror the gateway's ``should_check_csrf`` logic exactly.
  if (isStateChangingMethod(method)) {
    const token = readCsrfCookie();
    if (token) {
      // Fresh Headers instance so we don't mutate caller-supplied objects.
      const merged = new Headers(headers);
      if (!merged.has("X-CSRF-Token")) {
        merged.set("X-CSRF-Token", token);
      }
      headers = merged;
    }
  }

  const { timeoutMs, ...restInit } = init ?? {};
  const callerSignal = init?.signal ?? request?.signal;
  // A caller signal with no explicit timeout keeps streaming/upload
  // cancellation untouched; an explicit timeout combines with it.
  // `0`/`false` (or a non-positive number) disables the timer.
  const timeoutEnabled =
    timeoutMs === undefined
      ? callerSignal === undefined
      : typeof timeoutMs === "number" && timeoutMs > 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let effectiveSignal: AbortSignal | undefined;
  if (timeoutEnabled) {
    const timeoutController = new AbortController();
    timer = setTimeout(
      () => timeoutController.abort(),
      typeof timeoutMs === "number" ? timeoutMs : DEFAULT_FETCH_TIMEOUT_MS,
    );
    effectiveSignal = callerSignal
      ? AbortSignal.any([callerSignal, timeoutController.signal])
      : timeoutController.signal;
  }
  const fetchInit: RequestInit = {
    ...restInit,
    headers,
    credentials: "include",
  };
  if (effectiveSignal !== undefined) {
    fetchInit.signal = effectiveSignal;
  }

  let res: Response;
  try {
    res = await globalThis.fetch(input, fetchInit);
  } finally {
    if (timer !== undefined) {
      clearTimeout(timer);
    }
  }

  if (res.status === 401 && init?.redirectOn401 !== false) {
    if (typeof window === "undefined") {
      // SSR/server context has no location to redirect: surface the 401
      // instead of throwing a ReferenceError (report 06-L4).
      throw new UnauthorizedError();
    }
    // An operator-disabled account (#4063 gap 3) gets a distinct code on the
    // session surface; it cannot sign back in, so skip the `next` round-trip
    // and land on a login page that states the reason. The JSON body is
    // consumed here and every branch exits by throwing UnauthorizedError.
    const code = await res
      .json()
      .then((data) => parseAuthError(data).code)
      .catch(() => null);
    if (code === "account_disabled") {
      window.location.href = ACCOUNT_DISABLED_LOGIN_URL;
      throw new UnauthorizedError();
    }
    // Include path, search and hash: deep-linked routes are otherwise
    // unrecoverable after login (report 06-L4).
    window.location.href = buildLoginUrl(currentReturnPath());
    throw new UnauthorizedError();
  }

  return res;
}

/**
 * Build headers for CSRF-protected requests.
 *
 * **Prefer :func:`fetchWithAuth`** for new code — it injects the header
 * automatically on state-changing methods. This helper exists for legacy
 * call sites that need to compose headers manually (e.g. inside
 * `next/server` route handlers that build their own ``Headers`` object).
 *
 * Per RFC-001: Double Submit Cookie pattern.
 */
export function getCsrfHeaders(): HeadersInit {
  const token = readCsrfCookie();
  return token ? { "X-CSRF-Token": token } : {};
}
