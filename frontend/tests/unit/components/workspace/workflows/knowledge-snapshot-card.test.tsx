import { render, screen, cleanup } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

const enSnapshotT = {
  workflows: {
    knowledgeSnapshot: {
      title: "Knowledge used by this run",
      entry: (kb: string, no: number | string, hash: string) =>
        `KB ${kb} · v${no} · manifest ${hash}`,
      scopeMissing:
        "This historical run did not record a knowledge scope; knowledge retrieval was disabled.",
    },
  },
};

const state = vi.hoisted(() => ({
  t: undefined as unknown,
}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({ t: state.t }),
}));

const zhSnapshotT = {
  workflows: {
    knowledgeSnapshot: {
      title: "本次运行使用的知识",
      entry: (kb: string, no: number | string, hash: string) =>
        `知识库 ${kb} · v${no} · manifest ${hash}`,
      scopeMissing: "该历史 Run 未记录知识范围，检索能力已收起",
    },
  },
};

const snapshot = {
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
};

// ── Dynamic import ───────────────────────────────────────────────────────────

let KnowledgeSnapshotCard: typeof import("@/components/workspace/workflows/knowledge-snapshot-card").KnowledgeSnapshotCard;

beforeEach(async () => {
  vi.clearAllMocks();
  state.t = enSnapshotT;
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
    render(<KnowledgeSnapshotCard snapshot={snapshot} />);
    expect(screen.getByText("Knowledge used by this run")).toBeInTheDocument();
    expect(
      screen.getByText(/KB 6f1fbe1a · v1 · manifest a1b2c3d4e5f6/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/dataset/i)).not.toBeInTheDocument();
  });
});

describe("KnowledgeSnapshotCard zh-CN", () => {
  test("renders the localized title and entry format from the dictionary", () => {
    state.t = zhSnapshotT;
    render(<KnowledgeSnapshotCard snapshot={snapshot} />);

    expect(screen.getByText("本次运行使用的知识")).toBeInTheDocument();
    expect(
      screen.getByText(/知识库 6f1fbe1a · v1 · manifest a1b2c3d4e5f6/),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Knowledge used by this run"),
    ).not.toBeInTheDocument();
  });
});
