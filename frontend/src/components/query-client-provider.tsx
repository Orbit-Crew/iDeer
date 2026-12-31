"use client";

import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider as TanStackQueryClientProvider,
} from "@tanstack/react-query";
import { useContext, useEffect, useState } from "react";
import { toast } from "sonner";

import { UnauthorizedError } from "@/core/api/errors";
import { AuthQueryScopeContext } from "@/core/auth/query-scope";

function isSkippableError(error: unknown): boolean {
  // UnauthorizedError already triggers the 401 login redirect in api-client.
  if (error instanceof UnauthorizedError) return true;
  if (typeof error !== "object" || error === null) return false;
  const name = (error as { name?: unknown }).name;
  // DOMException (fetch abort / timeout) and TanStack's CancelledError.
  return name === "AbortError" || name === "CancelledError";
}

export function shouldRetryQuery(
  failureCount: number,
  error: unknown,
): boolean {
  if (error instanceof UnauthorizedError) return false;

  let status: unknown;
  if (typeof error === "object" && error !== null) {
    const candidate = error as {
      status?: unknown;
      response?: { status?: unknown };
    };
    status = candidate.status ?? candidate.response?.status;
  }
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
            if (isSkippableError(error)) return;
            if (query.options.meta?.silentError === true) return;
            toast.error(error instanceof Error ? error.message : String(error));
          },
        }),
        mutationCache: new MutationCache({
          onError: (error, _variables, _context, mutation) => {
            if (isSkippableError(error)) return;
            if (mutation.options.meta?.silentError === true) return;
            // A local onError already surfaces the failure; avoid a duplicate.
            if (mutation.options.onError) return;
            toast.error(error instanceof Error ? error.message : String(error));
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
