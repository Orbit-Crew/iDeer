import { describe, expect, test } from "@rstest/core";

import {
  type CapturedRuntimeError,
  filterUnexpectedErrors,
  formatZeroSilenceErrors,
  isAllowedError,
  validateErrorMatchers,
} from "../../e2e/fixtures/zero-silence";

describe("validateErrorMatchers", () => {
  test("accepts non-empty strings and non-empty RegExp patterns", () => {
    expect(() =>
      validateErrorMatchers(
        ["Expected warning message", /^Failed to fetch \/api\/probe$/],
        "allowConsoleError",
      ),
    ).not.toThrow();
  });

  test("rejects empty strings", () => {
    expect(() => validateErrorMatchers([""], "allowConsoleError")).toThrow(
      /allowConsoleError.*empty/i,
    );
  });

  test("rejects whitespace-only strings", () => {
    expect(() =>
      validateErrorMatchers(["   \t\n  "], "allowPageError"),
    ).toThrow(/allowPageError.*empty/i);
  });

  test("rejects empty RegExp patterns", () => {
    expect(() =>
      validateErrorMatchers([new RegExp("")], "allowConsoleError"),
    ).toThrow(/allowConsoleError.*empty/i);
    expect(() => validateErrorMatchers([/(?:)/], "allowPageError")).toThrow(
      /allowPageError.*empty/i,
    );
  });
});

describe("isAllowedError", () => {
  test("returns false when allowlist is empty", () => {
    expect(isAllowedError("Boom", [])).toBe(false);
  });

  test("allows exact string matches only and rejects substrings", () => {
    const allowlist = ["Expected probe failure"];
    expect(isAllowedError("Expected probe failure", allowlist)).toBe(true);
    expect(
      isAllowedError(
        "Expected probe failure: 500 Internal Server Error",
        allowlist,
      ),
    ).toBe(false);
    expect(isAllowedError("Expected", allowlist)).toBe(false);
  });

  test("matches RegExp patterns without stateful lastIndex drift", () => {
    const globalRegex = /Expected probe \d+/g;
    expect(isAllowedError("Expected probe 1", [globalRegex])).toBe(true);
    expect(isAllowedError("Expected probe 2", [globalRegex])).toBe(true);
    expect(
      isAllowedError("Hydration failed because the server rendered HTML", [
        globalRegex,
      ]),
    ).toBe(false);
  });
});

describe("filterUnexpectedErrors", () => {
  test("scopes allowlists strictly by error kind", () => {
    const captured: CapturedRuntimeError[] = [
      { kind: "console.error", message: "Allowed console error" },
      { kind: "pageerror", message: "Allowed console error" },
      { kind: "console.error", message: "Unexpected 500 error" },
      { kind: "pageerror", message: "Allowed page error" },
    ];

    const unexpected = filterUnexpectedErrors(captured, {
      allowConsoleError: ["Allowed console error"],
      allowPageError: ["Allowed page error"],
    });

    expect(unexpected).toEqual([
      { kind: "pageerror", message: "Allowed console error" },
      { kind: "console.error", message: "Unexpected 500 error" },
    ]);
  });
});

describe("formatZeroSilenceErrors", () => {
  test("prints count, kind, message, and optional location", () => {
    const output = formatZeroSilenceErrors([
      {
        kind: "console.error",
        message: "Failed to load resource: 500",
        location: "http://localhost:3000/api/models:1:0",
      },
      {
        kind: "pageerror",
        message: "Cannot read properties of undefined",
      },
    ]);

    expect(output).toContain("2 unexpected browser runtime error(s)");
    expect(output).toContain(
      "1. [console.error] Failed to load resource: 500 (http://localhost:3000/api/models:1:0)",
    );
    expect(output).toContain(
      "2. [pageerror] Cannot read properties of undefined",
    );
  });
});
