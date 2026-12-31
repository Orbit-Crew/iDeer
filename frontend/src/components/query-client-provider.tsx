"use client";

import {
  QueryClient,
  QueryClientProvider as TanStackQueryClientProvider,
} from "@tanstack/react-query";
import { useContext, useEffect, useState } from "react";

import { UnauthorizedError } from "@/core/api/errors";
import { AuthQueryScopeContext } from "@/core/auth/query-scope";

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
