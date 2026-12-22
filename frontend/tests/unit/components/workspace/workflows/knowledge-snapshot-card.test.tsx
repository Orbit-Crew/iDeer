import { render, screen, cleanup } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

const state = vi.hoisted(() => ({
  locale: "en-US" as "en-US" | "zh-CN",
}));

vi.mock("@/core/i18n/hooks", async () => {
  const { enUS } = await import("@/core/i18n/locales/en-US");
  const { zhCN } = await import("@/core/i18n/locales/zh-CN");
  return {
    useI18n: () => ({
      locale: state.locale,
      t: state.locale === "en-US" ? enUS : zhCN,
    }),
  };
});

// ── Dynamic import ───────────────────────────────────────────────────────────

let KnowledgeSnapshotCard: typeof import("@/components/workspace/workflows/knowledge-snapshot-card").KnowledgeSnapshotCard;

beforeEach(async () => {
  vi.clearAllMocks();
  state.locale = "en-US";
  const mod =
    await import("@/components/workspace/workflows/knowledge-snapshot-card");
  KnowledgeSnapshotCard = mod.KnowledgeSnapshotCard;
});

afterEach(() => {
  cleanup();
});

// ── Tests ────────────────────────────────────────────────────────────────────

describe("KnowledgeSnapshotCard", () => {
  test("renders nothing without a snapshot", () => {
    const { container } = render(<KnowledgeSnapshotCard />);
    expect(container).toBeEmptyDOMElement();
  });

  test("renders nothing when no knowledge revisions were frozen", () => {
    const { container } = render(
      <KnowledgeSnapshotCard
        snapshot={{ run_evidence: { knowledge_scope: { revisions: {} } } }}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  test("explains that retrieval was disabled for a historical run without a recorded scope", () => {
    render(<KnowledgeSnapshotCard snapshot={{}} />);

    expect(screen.getByTestId("knowledge-scope-missing")).toHaveTextContent(
      "This historical run did not record a knowledge scope; knowledge retrieval was disabled.",
    );
  });

  test("uses the explicit backend marker for legacy run snapshots", () => {
    render(
      <KnowledgeSnapshotCard
        snapshot={{ run_evidence: { knowledge_scope_missing: true } }}
      />,
    );

    expect(screen.getByTestId("knowledge-scope-missing")).toBeInTheDocument();
  });

  test("prefers the explicit missing-scope marker over inference", () => {
    const { rerender } = render(
      <KnowledgeSnapshotCard snapshot={{}} knowledgeScopeMissing={false} />,
    );
    expect(
      screen.queryByTestId("knowledge-scope-missing"),
    ).not.toBeInTheDocument();

    rerender(
      <KnowledgeSnapshotCard
        snapshot={{ run_evidence: { knowledge_scope: { revisions: {} } } }}
        knowledgeScopeMissing
      />,
    );
    expect(screen.getByTestId("knowledge-scope-missing")).toBeInTheDocument();
  });

  test("renders the frozen revision identities without provider identifiers", () => {
    render(
      <KnowledgeSnapshotCard
        snapshot={{
          run_evidence: {
            knowledge_scope: {
              revisions: {
                "6f1fbe1a-2b3c-4d5e-8f90-1a2b3c4d5e6f": {
                  revision_id: "rev-1",
                  revision_no: 1,
                  manifest_hash:
                    "a1b2c3d4e5f6a7b8a1b2c3d4e5f6a7b8a1b2c3d4e5f6a7b8a1b2c3d4e5f6a7b8",
                },
              },
            },
          },
        }}
      />,
    );
    expect(screen.getByText("Knowledge used by this run")).toBeInTheDocument();
    expect(screen.getByText(/KB 6f1fbe1a · v1 · manifest a1b2c3d4e5f6/));
    expect(screen.queryByText(/dataset/i)).not.toBeInTheDocument();
  });

  test("renders the title and revision entry from the zh-CN dictionary", () => {
    state.locale = "zh-CN";
    render(
      <KnowledgeSnapshotCard
        snapshot={{
          run_evidence: {
            knowledge_scope: {
              revisions: {
                "6f1fbe1a-2b3c-4d5e-8f90-1a2b3c4d5e6f": {
                  revision_id: "rev-1",
                  revision_no: 1,
                  manifest_hash:
                    "a1b2c3d4e5f6a7b8a1b2c3d4e5f6a7b8a1b2c3d4e5f6a7b8a1b2c3d4e5f6a7b8",
                },
              },
            },
          },
        }}
      />,
    );

    expect(screen.getByText("本次运行使用的知识")).toBeInTheDocument();
    expect(
      screen.getByText("知识库 6f1fbe1a · v1 · manifest a1b2c3d4e5f6"),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Knowledge used by this run"),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/^KB /)).not.toBeInTheDocument();
  });

  test("renders the missing-scope notice from the zh-CN dictionary", () => {
    state.locale = "zh-CN";
    render(<KnowledgeSnapshotCard snapshot={{}} />);

    expect(screen.getByTestId("knowledge-scope-missing")).toHaveTextContent(
      "该历史 Run 未记录知识范围，检索能力已收起",
    );
  });

  test("falls back to placeholder revision fields in the localized entry", () => {
    state.locale = "zh-CN";
    render(
      <KnowledgeSnapshotCard
        snapshot={{
          run_evidence: {
            knowledge_scope: {
              revisions: { "6f1fbe1a-2b3c-4d5e-8f90-1a2b3c4d5e6f": {} },
            },
          },
        }}
      />,
    );

    expect(
      screen.getByText(/知识库 6f1fbe1a · v\? · manifest/),
    ).toBeInTheDocument();
  });
});
