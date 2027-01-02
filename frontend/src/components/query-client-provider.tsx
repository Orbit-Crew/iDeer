"use client";

import {
  CancelledError,
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider as TanStackQueryClientProvider,
} from "@tanstack/react-query";
import { useContext, useEffect, useState } from "react";
import { toast } from "sonner";

import { UnauthorizedError } from "@/core/api/errors";
import { AuthQueryScopeContext } from "@/core/auth/query-scope";

function getHttpStatus(error: unknown): unknown {
  if (typeof error !== "object" || error === null) return undefined;
  const candidate = error as {
    status?: unknown;
    response?: { status?: unknown };
  };
  return candidate.status ?? candidate.response?.status;
}

function isSkippableError(error: unknown): boolean {
  // UnauthorizedError already triggers the 401 login redirect in api-client.
  // In the browser, api-client.ts translates that redirect into a synthetic 401
  // response so the LangGraph SDK raises HTTPError(401) instead of retrying;
  // redirectOn401: false is only used by AuthProvider outside TanStack Query.
  if (error instanceof UnauthorizedError || getHttpStatus(error) === 401) {
    return true;
  }
  // TanStack's CancelledError does not override Error.name (it stays "Error"),
  // so check instanceof rather than error.name.
  if (error instanceof CancelledError) return true;
  if (typeof error !== "object" || error === null) return false;
  // DOMException (fetch abort / timeout).
  return (error as { name?: unknown }).name === "AbortError";
}

function notifyQueryError(
  error: unknown,
  meta: Record<string, unknown> | undefined,
): void {
  if (isSkippableError(error)) return;
  if (meta?.silentError === true) return;
  const message =
    (error instanceof Error ? error.message : String(error)).trim() ||
    "Request failed";
  toast.error(message);
}

export function shouldRetryQuery(
  failureCount: number,
  error: unknown,
): boolean {
  if (error instanceof UnauthorizedError) return false;

  const status = getHttpStatus(error);
  if (typeof status === "number" && status >= 400 && status < 500) {
    return false;
  }
  return failureCount < 2;
}

export function QueryClientProvider({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const owner = useContext(AuthQueryScopeContext);
  // A confirmed logout must not start fresh reads with the old cookie while
  // the logout POST is still pending. Public/unknown-auth routes still render.
  if (owner === null) return null;

  // Remount consumers as well as the client, so no observer/local state can
  // retain an old account's data for the new account's first render.
  return (
    <ScopedQueryClientProvider key={owner}>
      {children}
    </ScopedQueryClientProvider>
  );
}

function ScopedQueryClientProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        queryCache: new QueryCache({
          onError: (error, query) => {
            notifyQueryError(error, query.options.meta);
          },
        }),
        mutationCache: new MutationCache({
          onError: (error, _variables, _context, mutation) => {
            // Opt-in only: mutation.options.onError cannot see per-call
            // mutate(vars, { onError }) handlers (20 call sites) or local
            // mutateAsync catch+toast blocks (27 call sites) in query-core v5.
            if (mutation.options.meta?.notifyError !== true) return;
            // A hook-level onError already surfaces the failure; avoid a duplicate.
            if (mutation.options.onError) return;
            notifyQueryError(error, mutation.options.meta);
          },
        }),
        defaultOptions: {
          queries: { retry: shouldRetryQuery },
        },
      }),
  );
  useEffect(() => () => queryClient.clear(), [queryClient]);

  return (
    <TanStackQueryClientProvider client={queryClient}>
      {children}
    </TanStackQueryClientProvider>
  );
}
