import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

const state = vi.hoisted(() => ({
  locale: "zh-CN" as "zh-CN" | "en-US",
}));

// Real locale dictionaries via the shared helper, so the component tests
// bind to the actual zh-CN/en-US copy instead of a hand-copied fixture.
vi.mock("@/core/i18n/hooks", async () => {
  const { createI18nMock } = await import("../../../helpers/i18n");
  const en = createI18nMock("en-US");
  const zh = createI18nMock("zh-CN");
  return {
    useI18n: () => (state.locale === "zh-CN" ? zh.useI18n() : en.useI18n()),
  };
});

import { RetrievalReceiptCard } from "@/components/workspace/workflows/retrieval-receipt-card";

describe("RetrievalReceiptCard", () => {
  beforeEach(() => {
    state.locale = "en-US";
  });

  test("renders loading and error states without pretending evidence is empty", () => {
    const { rerender } = render(<RetrievalReceiptCard loading />);
    expect(screen.getByText("Loading retrieval evidence…")).toBeInTheDocument();

    rerender(<RetrievalReceiptCard error="Evidence unavailable" />);
    expect(screen.getByText("Evidence unavailable")).toBeInTheDocument();
    expect(screen.queryByText("No matching content.")).not.toBeInTheDocument();
  });

  test("renders bounded receipt content as text", () => {
    render(
      <RetrievalReceiptCard
        snapshot={{
          run_evidence: {
            retrieval_receipts: [
              {
                receipt_id: "rr-1",
                knowledge_base_id: "kb-12345678",
                revision_no: 2,
                result_status: "success",
                items: [
                  {
                    display_name: "Policy.pdf",
                    content: "<script>not executable</script>",
                    position: { page: 4 },
                  },
                ],
              },
            ],
          },
        }}
      />,
    );

    expect(screen.getByTestId("retrieval-receipts")).toBeInTheDocument();
    expect(screen.getByText(/KB kb-12345 · v2 · success/)).toBeInTheDocument();
    expect(
      screen.getByText("<script>not executable</script>"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Page 4/)).toBeInTheDocument();
  });

  test("renders an empty result without fabricating an item", () => {
    render(
      <RetrievalReceiptCard
        snapshot={{
          run_evidence: {
            retrieval_receipts: [
              { receipt_id: "rr-1", result_status: "empty_hit", items: [] },
            ],
          },
        }}
      />,
    );

    expect(screen.getByText("No matching content.")).toBeInTheDocument();
    expect(screen.queryByText("Unnamed document")).not.toBeInTheDocument();
  });

  test("a failed local source is shown as unavailable, never as no matching content", () => {
    render(
      <RetrievalReceiptCard
        snapshot={{
          run_evidence: {
            retrieval_receipts: [
              {
                receipt_id: "rr-2",
                knowledge_base_id: "kb-device-1",
                revision_no: 2,
                engine: "local_device",
                result_status: "source_unavailable",
                items: [],
              },
            ],
          },
        }}
      />,
    );

    expect(screen.getByTestId("retrieval-receipts")).toBeInTheDocument();
    expect(screen.getByTestId("retrieval-source-failure")).toHaveTextContent(
      /source unavailable/i,
    );
    expect(screen.queryByText("No matching content.")).not.toBeInTheDocument();
  });

  test("a local-required pause is shown as paused, never as no matching content", () => {
    render(
      <RetrievalReceiptCard
        snapshot={{
          run_evidence: {
            retrieval_receipts: [
              {
                receipt_id: "rr-3",
                knowledge_base_id: "kb-device-1",
                revision_no: 2,
                engine: "local_device",
                result_status: "paused_local_required",
                items: [],
              },
            ],
          },
        }}
      />,
    );

    expect(screen.getByTestId("retrieval-source-failure")).toHaveTextContent(
      /paused/i,
    );
    expect(screen.queryByText("No matching content.")).not.toBeInTheDocument();
  });

  test("receipts name the serving engine next to the KB identity", () => {
    render(
      <RetrievalReceiptCard
        snapshot={{
          run_evidence: {
            retrieval_receipts: [
              {
                receipt_id: "rr-4",
                knowledge_base_id: "kb-device-9",
                revision_no: 1,
                engine: "local_device",
                result_status: "success",
                items: [{ display_name: "guide.txt", content: "device line" }],
              },
              {
                receipt_id: "rr-5",
                knowledge_base_id: "kb-server-9",
                revision_no: 4,
                engine: "server_provider",
                result_status: "success",
                items: [{ display_name: "policy.txt", content: "server line" }],
              },
            ],
          },
        }}
      />,
    );

    expect(screen.getByText(/device retrieval/)).toBeInTheDocument();
    expect(screen.getByText(/server retrieval/)).toBeInTheDocument();
  });

  test("falls back to the localized unknown status when result_status is missing", () => {
    render(
      <RetrievalReceiptCard
        snapshot={{
          run_evidence: {
            retrieval_receipts: [
              {
                receipt_id: "rr-unknown",
                knowledge_base_id: "kb-unknown1",
                revision_no: 1,
                items: [],
              },
            ],
          },
        }}
      />,
    );

    expect(screen.getByText(/KB kb-unkno · v1 · unknown/)).toBeInTheDocument();
  });
});

describe("RetrievalReceiptCard zh-CN", () => {
  beforeEach(() => {
    state.locale = "zh-CN";
  });

  const snapshotWithItem = {
    run_evidence: {
      retrieval_receipts: [
        {
          receipt_id: "rr-zh",
          knowledge_base_id: "kb-zh-1234",
          revision_no: 3,
          engine: "local_device",
          result_status: "success",
          truncated: true,
          items: [
            {
              display_name: null,
              content: null,
              score: 0.87,
              position: { page: 2 },
            },
          ],
        },
      ],
    },
  };

  test("renders the localized title, engine, location, score and truncation", () => {
    render(<RetrievalReceiptCard snapshot={snapshotWithItem} />);

    expect(screen.getByText("检索证据")).toBeInTheDocument();
    expect(
      screen.getByText(/知识库 kb-zh-12 · v3 · 设备检索 · success/),
    ).toBeInTheDocument();
    expect(screen.getByText(/设备检索/)).toBeInTheDocument();
    expect(screen.getByText(/第 2 页/)).toBeInTheDocument();
    expect(screen.getByText(/未命名文档/)).toBeInTheDocument();
    expect(screen.getByText(/检索得分 0.87/)).toBeInTheDocument();
    expect(screen.getByText(/结果已截断/)).toBeInTheDocument();
    expect(screen.getByText(/摘要不可用/)).toBeInTheDocument();
  });

  test("renders the localized failure and empty-result copy", () => {
    const { rerender } = render(
      <RetrievalReceiptCard
        snapshot={{
          run_evidence: {
            retrieval_receipts: [
              {
                receipt_id: "rr-zh-fail",
                result_status: "paused_local_required",
                items: [],
              },
            ],
          },
        }}
      />,
    );
    expect(screen.getByTestId("retrieval-source-failure")).toHaveTextContent(
      /检索已暂停/,
    );

    rerender(
      <RetrievalReceiptCard
        snapshot={{
          run_evidence: {
            retrieval_receipts: [
              {
                receipt_id: "rr-zh-empty",
                result_status: "empty_hit",
                items: [],
              },
            ],
          },
        }}
      />,
    );
    expect(screen.getByText("没有匹配内容。")).toBeInTheDocument();
  });

  test("renders the localized loading state", () => {
    render(<RetrievalReceiptCard loading />);
    expect(screen.getByText("正在加载检索证据…")).toBeInTheDocument();
  });

  test("falls back to the localized unknown status when result_status is missing", () => {
    render(
      <RetrievalReceiptCard
        snapshot={{
          run_evidence: {
            retrieval_receipts: [
              {
                receipt_id: "rr-zh-unknown",
                knowledge_base_id: "kb-zh-1234",
                revision_no: 2,
                items: [],
              },
            ],
          },
        }}
      />,
    );

    expect(screen.getByText(/知识库 kb-zh-12 · v2 · 未知/)).toBeInTheDocument();
  });
});
