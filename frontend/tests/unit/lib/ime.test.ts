import type { KeyboardEvent as ReactKeyboardEvent } from "react";
import { describe, expect, it, test } from "vitest";

import {
  COMPOSITION_CONFIRM_ENTER_MS,
  isCompositionConfirmEnter,
  isIMEComposing,
} from "@/lib/ime";

/**
 * Helper to build a minimal React KeyboardEvent-like object.
 * Only the properties accessed by `isIMEComposing` are implemented.
 */
function makeEvent(
  overrides: { isComposing?: boolean; keyCode?: number } = {},
) {
  const { isComposing = false, keyCode = 0 } = overrides;
  return {
    nativeEvent: { isComposing },
    keyCode,
  } as unknown as Parameters<typeof isIMEComposing>[0];
}

describe("isIMEComposing", () => {
  // ------------------------------------------------------------------
  // Default parameter behaviour
  // ------------------------------------------------------------------

  test("returns false when no IME signal is present and isComposing defaults to false", () => {
    expect(isIMEComposing(makeEvent())).toBe(false);
  });

  // ------------------------------------------------------------------
  // isComposing parameter (first disjunct)
  // ------------------------------------------------------------------

  test("returns true when isComposing parameter is true", () => {
    expect(isIMEComposing(makeEvent(), true)).toBe(true);
  });

  test("returns true when isComposing parameter is true even if event signals are absent", () => {
    expect(
      isIMEComposing(makeEvent({ isComposing: false, keyCode: 0 }), true),
    ).toBe(true);
  });

  // ------------------------------------------------------------------
  // nativeEvent.isComposing (second disjunct)
  // ------------------------------------------------------------------

  test("returns true when nativeEvent.isComposing is true", () => {
    expect(isIMEComposing(makeEvent({ isComposing: true }))).toBe(true);
  });

  test("returns true when nativeEvent.isComposing is true and keyCode is 229", () => {
    expect(isIMEComposing(makeEvent({ isComposing: true, keyCode: 229 }))).toBe(
      true,
    );
  });

  // ------------------------------------------------------------------
  // keyCode === 229 (third disjunct)
  // ------------------------------------------------------------------

  test("returns true when keyCode is 229", () => {
    expect(isIMEComposing(makeEvent({ keyCode: 229 }))).toBe(true);
  });

  test("returns true when keyCode is 229 and nativeEvent.isComposing is false", () => {
    expect(
      isIMEComposing(makeEvent({ isComposing: false, keyCode: 229 })),
    ).toBe(true);
  });

  // ------------------------------------------------------------------
  // All three signals active at once
  // ------------------------------------------------------------------

  test("returns true when all three signals are active", () => {
    expect(
      isIMEComposing(makeEvent({ isComposing: true, keyCode: 229 }), true),
    ).toBe(true);
  });

  // ------------------------------------------------------------------
  // Boundary / negative keyCode values
  // ------------------------------------------------------------------

  test("returns false when keyCode is 228 (just below 229)", () => {
    expect(isIMEComposing(makeEvent({ keyCode: 228 }))).toBe(false);
  });

  test("returns false when keyCode is 230 (just above 229)", () => {
    expect(isIMEComposing(makeEvent({ keyCode: 230 }))).toBe(false);
  });

  test("returns false when keyCode is 0 and no other signal", () => {
    expect(isIMEComposing(makeEvent({ keyCode: 0 }))).toBe(false);
  });

  test("returns false when keyCode is negative", () => {
    expect(isIMEComposing(makeEvent({ keyCode: -1 }))).toBe(false);
  });

  // ------------------------------------------------------------------
  // explicit isComposing = false (edge case for the default param)
  // ------------------------------------------------------------------

  test("returns false when isComposing parameter is explicitly false", () => {
    expect(
      isIMEComposing(makeEvent({ isComposing: false, keyCode: 0 }), false),
    ).toBe(false);
  });
});

function enter(
  overrides: Partial<ReactKeyboardEvent<HTMLElement>> = {},
): ReactKeyboardEvent<HTMLElement> {
  return {
    key: "Enter",
    shiftKey: false,
    keyCode: 13,
    nativeEvent: { isComposing: false },
    ...overrides,
  } as ReactKeyboardEvent<HTMLElement>;
}

describe("isCompositionConfirmEnter", () => {
  const endedAt = 1_000;

  it("matches the Enter that arrives just after compositionend", () => {
    expect(isCompositionConfirmEnter(enter(), endedAt, endedAt)).toBe(true);
    expect(
      isCompositionConfirmEnter(
        enter(),
        endedAt,
        endedAt + COMPOSITION_CONFIRM_ENTER_MS - 1,
      ),
    ).toBe(true);
  });

  it("lets a later Enter through", () => {
    expect(
      isCompositionConfirmEnter(
        enter(),
        endedAt,
        endedAt + COMPOSITION_CONFIRM_ENTER_MS,
      ),
    ).toBe(false);
    expect(isCompositionConfirmEnter(enter(), 0, endedAt)).toBe(false);
  });

  it("does not claim Shift+Enter or a keydown that is still composing", () => {
    expect(
      isCompositionConfirmEnter(enter({ shiftKey: true }), endedAt, endedAt),
    ).toBe(false);
    expect(
      isCompositionConfirmEnter(enter({ keyCode: 229 }), endedAt, endedAt),
    ).toBe(false);
    expect(
      isCompositionConfirmEnter(
        enter({
          nativeEvent: {
            isComposing: true,
          } as unknown as ReactKeyboardEvent<HTMLElement>["nativeEvent"],
        }),
        endedAt,
        endedAt,
      ),
    ).toBe(false);
  });
});
