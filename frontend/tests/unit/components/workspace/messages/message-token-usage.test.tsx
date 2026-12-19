import { render, screen, cleanup } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

// ── Mocks ────────────────────────────────────────────────────────────────────

vi.mock("@/core/i18n/hooks", async () => {
  const { createI18nMock } = await import("../../../helpers/i18n");
  return createI18nMock();
});

vi.mock("@/components/ui/badge", () => ({
  Badge: ({
    children,
    variant,
    className,
  }: {
    children: React.ReactNode;
    variant?: string;
    className?: string;
  }) => (
    <span data-testid="badge" data-variant={variant} className={className}>
      {children}
    </span>
  ),
}));

// ── Dynamic import ───────────────────────────────────────────────────────────

let MessageTokenUsageList: typeof import("@/components/workspace/messages/message-token-usage").MessageTokenUsageList;
let MessageTokenUsageDebugList: typeof import("@/components/workspace/messages/message-token-usage").MessageTokenUsageDebugList;

beforeEach(async () => {
  vi.clearAllMocks();
  const mod =
    await import("@/components/workspace/messages/message-token-usage");
  MessageTokenUsageList = mod.MessageTokenUsageList;
  MessageTokenUsageDebugList = mod.MessageTokenUsageDebugList;
});

afterEach(() => {
  cleanup();
});

// ── Tests ────────────────────────────────────────────────────────────────────

describe("MessageTokenUsageList", () => {
  test("returns null when not enabled", () => {
    const { container } = render(
      <MessageTokenUsageList enabled={false} messages={[]} />,
    );
    expect(container.innerHTML).toBe("");
  });

  test("returns null when no AI messages", () => {
    const { container } = render(
      <MessageTokenUsageList
        enabled={true}
        messages={[{ type: "human", content: "hello" } as never]}
      />,
    );
    expect(container.innerHTML).toBe("");
  });

  test("renders token usage summary when enabled with AI messages", () => {
    render(
      <MessageTokenUsageList
        enabled={true}
        messages={
          [
            {
              id: "ai-1",
              type: "ai",
              content: "response",
              usage_metadata: {
                input_tokens: 100,
                output_tokens: 50,
                total_tokens: 150,
              },
            },
          ] as never
        }
      />,
    );
    expect(screen.getByText("Tokens")).toBeInTheDocument();
    expect(screen.getByText("Input: 100")).toBeInTheDocument();
    expect(screen.getByText("Output: 50")).toBeInTheDocument();
    expect(screen.getByText("Total: 150")).toBeInTheDocument();
  });

  test("applies custom className", () => {
    const { container } = render(
      <MessageTokenUsageList
        enabled={true}
        className="my-class"
        messages={
          [
            {
              id: "ai-1",
              type: "ai",
              content: "response",
              usage_metadata: {
                input_tokens: 100,
                output_tokens: 50,
                total_tokens: 150,
              },
            },
          ] as never
        }
      />,
    );
    const wrapper = container.firstElementChild;
    expect(wrapper?.getAttribute("class")).toContain("my-class");
  });
});

describe("MessageTokenUsageDebugList", () => {
  test("returns null when not enabled", () => {
    const { container } = render(
      <MessageTokenUsageDebugList enabled={false} steps={[]} />,
    );
    expect(container.innerHTML).toBe("");
  });

  test("returns null when loading", () => {
    const { container } = render(
      <MessageTokenUsageDebugList enabled={true} isLoading={true} steps={[]} />,
    );
    expect(container.innerHTML).toBe("");
  });

  test("returns null when steps is empty", () => {
    const { container } = render(
      <MessageTokenUsageDebugList enabled={true} steps={[]} />,
    );
    expect(container.innerHTML).toBe("");
  });

  test("renders debug steps when enabled with steps", () => {
    render(
      <MessageTokenUsageDebugList
        enabled={true}
        steps={[
          {
            id: "step-1",
            messageId: "msg-1",
            label: "LLM Call",
            usage: {
              inputTokens: 100,
              outputTokens: 50,
              totalTokens: 150,
            },
            secondaryLabels: ["gpt-4"],
            sharedAttribution: false,
          },
        ]}
      />,
    );
    expect(screen.getByText("LLM Call")).toBeInTheDocument();
    expect(screen.getByText("gpt-4")).toBeInTheDocument();
  });

  test("renders unavailable when no usage data", () => {
    render(
      <MessageTokenUsageDebugList
        enabled={true}
        steps={[
          {
            id: "step-1",
            messageId: "msg-1",
            label: "Tool Call",
            usage: null,
            secondaryLabels: [],
            sharedAttribution: false,
          },
        ]}
      />,
    );
    expect(screen.getByText("Tool Call")).toBeInTheDocument();
    const naElements = screen.getAllByText("No usage returned");
    expect(naElements.length).toBeGreaterThan(0);
  });

  test("renders shared attribution text", () => {
    render(
      <MessageTokenUsageDebugList
        enabled={true}
        steps={[
          {
            id: "step-1",
            messageId: "msg-1",
            label: "Shared Step",
            usage: {
              inputTokens: 10,
              outputTokens: 5,
              totalTokens: 15,
            },
            secondaryLabels: [],
            sharedAttribution: true,
          },
        ]}
      />,
    );
    expect(
      screen.getByText("Shared across multiple actions in this step"),
    ).toBeInTheDocument();
  });

  test("renders multiple steps", () => {
    render(
      <MessageTokenUsageDebugList
        enabled={true}
        steps={[
          {
            id: "step-1",
            messageId: "msg-1",
            label: "Step 1",
            usage: {
              inputTokens: 10,
              outputTokens: 5,
              totalTokens: 15,
            },
            secondaryLabels: [],
            sharedAttribution: false,
          },
          {
            id: "step-2",
            messageId: "msg-2",
            label: "Step 2",
            usage: {
              inputTokens: 20,
              outputTokens: 10,
              totalTokens: 30,
            },
            secondaryLabels: ["tag1"],
            sharedAttribution: false,
          },
        ]}
      />,
    );
    expect(screen.getByText("Step 1")).toBeInTheDocument();
    expect(screen.getByText("Step 2")).toBeInTheDocument();
  });

  test("applies custom className", () => {
    const { container } = render(
      <MessageTokenUsageDebugList
        enabled={true}
        className="debug-class"
        steps={[
          {
            id: "step-1",
            messageId: "msg-1",
            label: "Step",
            usage: null,
            secondaryLabels: [],
            sharedAttribution: false,
          },
        ]}
      />,
    );
    const wrapper = container.firstElementChild;
    expect(wrapper?.getAttribute("class")).toContain("debug-class");
  });
});

describe("Token usage output speed", () => {
  test("renders per-turn output speed from model timing metadata", () => {
    render(
      <MessageTokenUsageList
        enabled={true}
        messages={
          [
            {
              id: "ai-1",
              type: "ai",
              content: "response",
              additional_kwargs: {
                llm_response_timing: {
                  version: 1,
                  duration_ms: 2000,
                  output_tokens: 85,
                },
              },
              usage_metadata: {
                input_tokens: 100,
                output_tokens: 85,
                total_tokens: 185,
              },
            },
          ] as never
        }
      />,
    );
    const speed = screen.getByText("Output speed: 42.5 tok/s");
    expect(speed).toBeInTheDocument();
    expect(speed).toHaveAttribute(
      "title",
      "Average model output speed for this call, including time to first token.",
    );
  });

  test("omits per-turn output speed when timing metadata is absent", () => {
    render(
      <MessageTokenUsageList
        enabled={true}
        messages={
          [
            {
              id: "ai-1",
              type: "ai",
              content: "response",
              usage_metadata: {
                input_tokens: 100,
                output_tokens: 85,
                total_tokens: 185,
              },
            },
          ] as never
        }
      />,
    );
    expect(screen.queryByText(/Output speed/)).not.toBeInTheDocument();
  });

  test("renders debug step output speed when timing is present", () => {
    render(
      <MessageTokenUsageDebugList
        enabled={true}
        steps={[
          {
            id: "step-1",
            messageId: "msg-1",
            label: "Final answer",
            usage: {
              inputTokens: 100,
              outputTokens: 85,
              totalTokens: 185,
            },
            secondaryLabels: [],
            sharedAttribution: false,
            tokensPerSecond: 42.5,
          },
        ]}
      />,
    );
    const speed = screen.getByText("Output speed: 42.5 tok/s");
    expect(speed).toBeInTheDocument();
    expect(speed).toHaveAttribute(
      "title",
      "Average model output speed for this call, including time to first token.",
    );
  });

  test("omits debug step output speed when the step has no timing", () => {
    render(
      <MessageTokenUsageDebugList
        enabled={true}
        steps={[
          {
            id: "step-1",
            messageId: "msg-1",
            label: "Final answer",
            usage: {
              inputTokens: 100,
              outputTokens: 85,
              totalTokens: 185,
            },
            secondaryLabels: [],
            sharedAttribution: false,
          },
        ]}
      />,
    );
    expect(screen.queryByText(/Output speed/)).not.toBeInTheDocument();
  });
});
