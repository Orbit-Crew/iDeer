import { render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

const state = vi.hoisted(() => ({
  t: undefined as unknown,
}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({ t: state.t }),
}));

const enCopy = {
  title: "Retrieval evidence",
  loading: "Loading retrieval evidence…",
  engineLocalDevice: "device retrieval",
  engineServerProvider: "server retrieval",
  sourceUnavailable:
    "Source unavailable — results from the remaining sources are incomplete.",
  pausedLocalRequired:
    "Retrieval paused — this task requires local knowledge that is currently unavailable.",
  unnamedDocument: "Unnamed document",
  noMatchingContent: "No matching content.",
  snippetUnavailable: "Snippet unavailable",
  truncated: "results truncated",
  score: "retrieval score",
  page: (page: string | number) => `Page ${page}`,
};

const zhCopy = {
  title: "检索证据",
  loading: "正在加载检索证据…",
  engineLocalDevice: "设备检索",
  engineServerProvider: "服务端检索",
  sourceUnavailable: "来源不可用——其余来源的结果不完整。",
  pausedLocalRequired: "检索已暂停——该任务需要当前不可用的本地知识。",
  unnamedDocument: "未命名文档",
  noMatchingContent: "没有匹配内容。",
  snippetUnavailable: "摘要不可用",
  truncated: "结果已截断",
  score: "检索得分",
  page: (page: string | number) => `第 ${page} 页`,
};

const enT = { workflows: { retrievalReceipt: enCopy } };
const zhT = { workflows: { retrievalReceipt: zhCopy } };

import { RetrievalReceiptCard } from "@/components/workspace/workflows/retrieval-receipt-card";

describe("RetrievalReceiptCard", () => {
  test("renders loading and error states without pretending evidence is empty", () => {
    state.t = enT;
    const { rerender } = render(<RetrievalReceiptCard loading />);
    expect(screen.getByText("Loading retrieval evidence…")).toBeInTheDocument();

    rerender(<RetrievalReceiptCard error="Evidence unavailable" />);
    expect(screen.getByText("Evidence unavailable")).toBeInTheDocument();
    expect(screen.queryByText("No matching content.")).not.toBeInTheDocument();
  });

  test("renders bounded receipt content as text", () => {
    state.t = enT;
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
    expect(
      screen.getByText("<script>not executable</script>"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Page 4/)).toBeInTheDocument();
  });

  test("renders an empty result without fabricating an item", () => {
    state.t = enT;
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
    state.t = enT;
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
    state.t = enT;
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
    state.t = enT;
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
});

describe("RetrievalReceiptCard zh-CN", () => {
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
    state.t = zhT;
    render(<RetrievalReceiptCard snapshot={snapshotWithItem} />);

    expect(screen.getByText("检索证据")).toBeInTheDocument();
    expect(screen.getByText(/设备检索/)).toBeInTheDocument();
    expect(screen.getByText(/第 2 页/)).toBeInTheDocument();
    expect(screen.getByText(/未命名文档/)).toBeInTheDocument();
    expect(screen.getByText(/检索得分 0.87/)).toBeInTheDocument();
    expect(screen.getByText(/结果已截断/)).toBeInTheDocument();
    expect(screen.getByText(/摘要不可用/)).toBeInTheDocument();
  });

  test("renders the localized failure and empty-result copy", () => {
    state.t = zhT;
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
    state.t = zhT;
    render(<RetrievalReceiptCard loading />);
    expect(screen.getByText("正在加载检索证据…")).toBeInTheDocument();
  });
});
