import {
  CancelledError,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { render, screen, cleanup, waitFor, act } from "@testing-library/react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import {
  QueryClientProvider,
  shouldRetryQuery,
} from "@/components/query-client-provider";
import { UnauthorizedError } from "@/core/api/errors";

vi.mock("sonner", () => ({
  toast: {
    error: vi.fn(),
  },
}));

const toastError = vi.mocked(toast.error);

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  toastError.mockClear();
});

describe("QueryClientProvider", () => {
  test("renders children", () => {
    render(
      <QueryClientProvider>
        <span>child content</span>
      </QueryClientProvider>,
    );
    expect(screen.getByText("child content")).toBeInTheDocument();
  });

  test("wires shouldRetryQuery as the query retry policy and keeps mutations non-retrying", () => {
    let capturedClient: ReturnType<typeof useQueryClient> | undefined;
    function Capture() {
      capturedClient = useQueryClient();
      return null;
    }
    render(
      <QueryClientProvider>
        <Capture />
      </QueryClientProvider>,
    );

    expect(capturedClient).toBeDefined();
    expect(capturedClient?.getDefaultOptions().queries?.retry).toBe(
      shouldRetryQuery,
    );
    expect(capturedClient?.getDefaultOptions().mutations?.retry).toBe(
      undefined,
    );
  });
});

function FailingQueryProbe({
  name,
  error,
  meta,
  onAttempt,
}: {
  name: string;
  error: unknown;
  meta?: Record<string, unknown>;
  onAttempt?: () => void;
}) {
  const result = useQuery({
    queryKey: ["global-error-toast", name],
    queryFn: () => {
      onAttempt?.();
      throw error;
    },
    retryDelay: 0,
    ...(meta ? { meta } : {}),
  });
  return <output data-testid="query-status">{result.status}</output>;
}

function FailingMutationProbe({
  error,
  meta,
  onError,
  callOnError,
}: {
  error: unknown;
  meta?: Record<string, unknown>;
  onError?: (...args: unknown[]) => unknown;
  callOnError?: (...args: unknown[]) => unknown;
}) {
  const mutation = useMutation<unknown, unknown, void, unknown>({
    mutationFn: async () => {
      throw error;
    },
    ...(meta ? { meta } : {}),
    ...(onError ? { onError } : {}),
  });
  return (
    <button
      type="button"
      onClick={() =>
        mutation.mutate(
          undefined,
          callOnError ? { onError: callOnError } : undefined,
        )
      }
    >
      run mutation
    </button>
  );
}

async function runMutation() {
  await act(async () => {
    screen.getByRole("button", { name: "run mutation" }).click();
  });
}

const SKIPPED_ERROR_CASES: Array<
  [string, unknown, Record<string, unknown> | undefined]
> = [
  ["UnauthorizedError", new UnauthorizedError(), undefined],
  [
    "401 status error",
    Object.assign(new Error("Unauthorized"), { status: 401 }),
    undefined,
  ],
  [
    "401 response status error",
    Object.assign(new Error("Unauthorized"), { response: { status: 401 } }),
    undefined,
  ],
  ["AbortError", new DOMException("aborted", "AbortError"), undefined],
  ["CancelledError", new CancelledError(), undefined],
  ["silentError", new Error("silent"), { silentError: true }],
];

describe("global onError toast", () => {
  test("toasts once for a query after retries are exhausted", async () => {
    let attempts = 0;
    render(
      <QueryClientProvider>
        <FailingQueryProbe
          name="retry-exhausted"
          error={Object.assign(new Error("boom"), { status: 500 })}
          onAttempt={() => {
            attempts += 1;
          }}
        />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(toastError).toHaveBeenCalledTimes(1));
    expect(toastError).toHaveBeenCalledWith("boom");
    expect(attempts).toBe(3);
  });

  test("falls back to a generic message when an error message is empty", async () => {
    render(
      <QueryClientProvider>
        <FailingQueryProbe
          name="empty-message"
          error={Object.assign(new Error(""), { status: 500 })}
        />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(toastError).toHaveBeenCalledTimes(1));
    expect(toastError).toHaveBeenCalledWith("Request failed");
  });

  test.each(SKIPPED_ERROR_CASES)(
    "does not toast for a %s query",
    async (name, error, meta) => {
      render(
        <QueryClientProvider>
          <FailingQueryProbe name={name} error={error} meta={meta} />
        </QueryClientProvider>,
      );
      await waitFor(() =>
        expect(screen.getByTestId("query-status").textContent).toBe("error"),
      );
      expect(toastError).not.toHaveBeenCalled();
    },
  );

  test("does not toast by default for a failing mutation without notifyError opt-in", async () => {
    render(
      <QueryClientProvider>
        <FailingMutationProbe error={new Error("mutation boom")} />
      </QueryClientProvider>,
    );
    await runMutation();
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(toastError).not.toHaveBeenCalled();
  });

  test("does not double toast when mutate(vars, { onError }) handles the error", async () => {
    const localOnError = vi.fn();
    render(
      <QueryClientProvider>
        <FailingMutationProbe
          error={new Error("handled per call")}
          callOnError={localOnError}
        />
      </QueryClientProvider>,
    );
    await runMutation();
    await waitFor(() => expect(localOnError).toHaveBeenCalledTimes(1));
    expect(toastError).not.toHaveBeenCalled();
  });

  test("toasts for a failing mutation when meta.notifyError is true", async () => {
    render(
      <QueryClientProvider>
        <FailingMutationProbe
          error={new Error("mutation boom")}
          meta={{ notifyError: true }}
        />
      </QueryClientProvider>,
    );
    await runMutation();
    await waitFor(() => expect(toastError).toHaveBeenCalledTimes(1));
    expect(toastError).toHaveBeenCalledWith("mutation boom");
  });

  test("does not toast when a notifyError mutation already handles hook-level onError", async () => {
    const localOnError = vi.fn();
    render(
      <QueryClientProvider>
        <FailingMutationProbe
          error={new Error("handled")}
          meta={{ notifyError: true }}
          onError={localOnError}
        />
      </QueryClientProvider>,
    );
    await runMutation();
    await waitFor(() => expect(localOnError).toHaveBeenCalledTimes(1));
    expect(toastError).not.toHaveBeenCalled();
  });

  test.each(SKIPPED_ERROR_CASES)(
    "does not toast for a %s mutation even with notifyError",
    async (_name, error, meta) => {
      render(
        <QueryClientProvider>
          <FailingMutationProbe
            error={error}
            meta={{ notifyError: true, ...meta }}
          />
        </QueryClientProvider>,
      );
      await runMutation();
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 0));
      });
      expect(toastError).not.toHaveBeenCalled();
    },
  );
});

describe("shouldRetryQuery", () => {
  test.each([401, 403, 404, 409, 422])(
    "does not retry %s responses",
    (status) => {
      expect(shouldRetryQuery(0, { status })).toBe(false);
      expect(shouldRetryQuery(1, { status })).toBe(false);
    },
  );

  test("does not retry UnauthorizedError", () => {
    expect(shouldRetryQuery(0, new UnauthorizedError())).toBe(false);
    expect(shouldRetryQuery(1, new UnauthorizedError())).toBe(false);
  });

  test("does not retry 4xx status nested under response", () => {
    expect(shouldRetryQuery(0, { response: { status: 404 } })).toBe(false);
    expect(shouldRetryQuery(0, { response: { status: 401 } })).toBe(false);
  });

  test.each([500, 502, 503])("retries %s responses up to 2 times", (status) => {
    expect(shouldRetryQuery(0, { status })).toBe(true);
    expect(shouldRetryQuery(1, { status })).toBe(true);
    expect(shouldRetryQuery(2, { status })).toBe(false);
    expect(shouldRetryQuery(3, { status })).toBe(false);
  });

  test("retries 5xx status nested under response up to 2 times", () => {
    expect(shouldRetryQuery(0, { response: { status: 500 } })).toBe(true);
    expect(shouldRetryQuery(2, { response: { status: 500 } })).toBe(false);
  });

  test("retries transient network errors up to 2 times", () => {
    expect(shouldRetryQuery(0, new Error("network down"))).toBe(true);
    expect(shouldRetryQuery(1, new Error("network down"))).toBe(true);
    expect(shouldRetryQuery(2, new Error("network down"))).toBe(false);
  });

  test("retries non-object errors up to 2 times", () => {
    expect(shouldRetryQuery(0, undefined)).toBe(true);
    expect(shouldRetryQuery(0, null)).toBe(true);
    expect(shouldRetryQuery(0, "boom")).toBe(true);
    expect(shouldRetryQuery(2, undefined)).toBe(false);
  });

  test("ignores non-numeric status values", () => {
    expect(shouldRetryQuery(0, { status: "404" })).toBe(true);
    expect(shouldRetryQuery(0, { response: { status: "500" } })).toBe(true);
  });
});
