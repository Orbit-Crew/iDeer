import { test as base, type ConsoleMessage } from "@playwright/test";

export type ErrorMatcher = string | RegExp;

export type CapturedRuntimeError = {
  kind: "pageerror" | "console.error";
  message: string;
  location?: string;
};

export type ZeroSilenceOptions = {
  /** Exact strings or RegExp patterns allowed for console.error in this test. */
  allowConsoleError: ErrorMatcher[];
  /** Exact strings or RegExp patterns allowed for pageerror in this test. */
  allowPageError: ErrorMatcher[];
};

type ZeroSilenceFixtures = {
  _zeroSilenceGuard: void;
};

/**
 * Rejects empty or whitespace-only string matchers and empty RegExp patterns
 * so an allowlist entry can never silently swallow every error.
 */
export function validateErrorMatchers(
  matchers: readonly ErrorMatcher[],
  optionName: string,
): void {
  for (const matcher of matchers) {
    if (typeof matcher === "string") {
      if (matcher.trim().length === 0) {
        throw new Error(
          `${optionName} must not contain empty or whitespace-only string matchers.`,
        );
      }
      continue;
    }

    if (matcher.source === "" || matcher.source === "(?:)") {
      throw new Error(`${optionName} must not contain empty RegExp patterns.`);
    }
  }
}

export function isAllowedError(
  message: string,
  allowlist: readonly ErrorMatcher[],
): boolean {
  return allowlist.some((matcher) => {
    if (typeof matcher === "string") {
      return message === matcher;
    }

    const regex =
      matcher.global || matcher.sticky
        ? new RegExp(matcher.source, matcher.flags)
        : matcher;
    return regex.test(message);
  });
}

export function filterUnexpectedErrors(
  errors: readonly CapturedRuntimeError[],
  options: ZeroSilenceOptions,
): CapturedRuntimeError[] {
  return errors.filter((error) => {
    const allowlist =
      error.kind === "console.error"
        ? options.allowConsoleError
        : options.allowPageError;
    return !isAllowedError(error.message, allowlist);
  });
}

export function formatZeroSilenceErrors(
  errors: readonly CapturedRuntimeError[],
): string {
  const lines = errors.map((error, index) => {
    const locationSuffix = error.location ? ` (${error.location})` : "";
    return `${index + 1}. [${error.kind}] ${error.message}${locationSuffix}`;
  });
  return `Detected ${errors.length} unexpected browser runtime error(s):\n${lines.join("\n")}`;
}

export const test = base.extend<ZeroSilenceFixtures & ZeroSilenceOptions>({
  allowConsoleError: [[], { option: true }],
  allowPageError: [[], { option: true }],
  _zeroSilenceGuard: [
    async ({ page, allowConsoleError, allowPageError }, use) => {
      validateErrorMatchers(allowConsoleError, "allowConsoleError");
      validateErrorMatchers(allowPageError, "allowPageError");

      const captured: CapturedRuntimeError[] = [];

      const onPageError = (error: Error) => {
        captured.push({
          kind: "pageerror",
          message: error.message || String(error),
        });
      };

      const onConsole = (message: ConsoleMessage) => {
        if (message.type() !== "error") return;
        const loc = message.location();
        const location = loc?.url
          ? `${loc.url}:${loc.lineNumber}:${loc.columnNumber}`
          : undefined;
        captured.push({
          kind: "console.error",
          message: message.text(),
          ...(location ? { location } : {}),
        });
      };

      page.on("pageerror", onPageError);
      page.on("console", onConsole);

      try {
        await use();
      } finally {
        page.off("pageerror", onPageError);
        page.off("console", onConsole);
      }

      const unexpected = filterUnexpectedErrors(captured, {
        allowConsoleError,
        allowPageError,
      });
      if (unexpected.length > 0) {
        throw new Error(formatZeroSilenceErrors(unexpected));
      }
    },
    { auto: true },
  ],
});

export { expect } from "@playwright/test";
