import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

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

import { RetrievalReceiptCard } from "@/components/workspace/workflows/retrieval-receipt-card";

beforeEach(() => {
  state.locale = "en-US";
});

describe("RetrievalReceiptCard", () => {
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

  test("renders retrieval evidence copy in zh-CN", () => {
    state.locale = "zh-CN";
    render(
      <RetrievalReceiptCard
        snapshot={{
          run_evidence: {
            retrieval_receipts: [
              {
                receipt_id: "rr-zh",
                knowledge_base_id: "kb-zh-1",
                revision_no: 3,
                engine: "local_device",
                result_status: "success",
                truncated: true,
                items: [
                  {
                    display_name: "政策.pdf",
                    position: { page: 4 },
                    score: 0.9,
                  },
                ],
              },
              {
                receipt_id: "rr-zh-miss",
                knowledge_base_id: "kb-zh-2",
                revision_no: 2,
                engine: "server_provider",
                result_status: "empty_hit",
                items: [],
              },
              {
                receipt_id: "rr-zh-fail",
                knowledge_base_id: "kb-zh-3",
                revision_no: 1,
                engine: "server_provider",
                result_status: "source_unavailable",
                items: [],
              },
            ],
          },
        }}
      />,
    );

    expect(
      screen.getByRole("heading", { name: "检索证据" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/知识库 kb-zh-1 · v3/)).toHaveTextContent(
      /本机检索/,
    );
    expect(screen.getByText(/知识库 kb-zh-1 · v3/)).toHaveTextContent(
      /结果已截断/,
    );
    expect(screen.getByText(/第 4 页/)).toBeInTheDocument();
    expect(screen.getByText(/检索得分 0.9/)).toBeInTheDocument();
    expect(screen.getByText("没有匹配内容。")).toBeInTheDocument();
    expect(screen.getByTestId("retrieval-source-failure")).toHaveTextContent(
      "来源不可用",
    );
    expect(screen.queryByText("Retrieval evidence")).not.toBeInTheDocument();
    expect(screen.queryByText("No matching content.")).not.toBeInTheDocument();
  });
});
