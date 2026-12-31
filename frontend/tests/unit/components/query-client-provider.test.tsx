import { useQueryClient } from "@tanstack/react-query";
import { render, screen, cleanup } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";

import {
  QueryClientProvider,
  shouldRetryQuery,
} from "@/components/query-client-provider";
import { UnauthorizedError } from "@/core/api/errors";

afterEach(() => {
  cleanup();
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
