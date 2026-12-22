import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { CitationLink } from "@/components/workspace/citations/citation-link";
import { fetch } from "@/core/api/fetcher";
import { enUS } from "@/core/i18n/locales/en-US";
import { zhCN } from "@/core/i18n/locales/zh-CN";

const state = rs.hoisted(() => ({
  locale: "en-US" as "en-US" | "zh-CN",
}));

rs.mock("@/core/api/fetcher", () => ({ fetch: rs.fn() }));
rs.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    locale: state.locale,
    t: state.locale === "zh-CN" ? zhCN : enUS,
  }),
}));

afterEach(() => {
  cleanup();
  rs.clearAllMocks();
  state.locale = "en-US";
});

describe("Evidence citation interaction", () => {
  it("opens from the keyboard, reads the matching item, and restores focus", async () => {
    const user = userEvent.setup();
    rs.mocked(fetch).mockResolvedValue({
      ok: true,
      json: async () => ({
        receipts: [
          {
            items: [
              {
                evidence_id: "rr_test_i1",
                display_name: "Policies.pdf",
                content: "Keep the policy fragment visible.",
                position: { page: 4 },
                score: 0.91,
              },
            ],
          },
        ],
      }),
    } as Response);

    render(
      <CitationLink href="evidence://rr_test_i1" runId="run-1">
        Policies.pdf — Page 4
      </CitationLink>,
    );

    const trigger = screen.getByRole("button", {
      name: "Open Policies.pdf — Page 4",
    });
    trigger.focus();
    await user.keyboard("{Enter}");

    expect(await screen.findByTestId("evidence-panel")).toBeInTheDocument();
    expect(rs.mocked(fetch).mock.calls[0]?.[0]).toContain(
      "evidence_id=rr_test_i1",
    );
    expect(
      await screen.findByText("Keep the policy fragment visible."),
    ).toBeInTheDocument();
    expect(screen.getByText("Retrieval score: 0.91")).toBeInTheDocument();

    await user.keyboard("{Escape}");
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it("shows unavailable for an evidence ID absent from the run", async () => {
    const user = userEvent.setup();
    rs.mocked(fetch).mockResolvedValue({
      ok: true,
      json: async () => ({ receipts: [] }),
    } as Response);

    render(
      <CitationLink href="evidence://rr_missing_i1" runId="run-1">
        Missing evidence
      </CitationLink>,
    );

    await user.click(
      screen.getByRole("button", { name: "Open Missing evidence" }),
    );
    expect(
      await screen.findByText("This knowledge evidence is unavailable."),
    ).toBeInTheDocument();
  });

  it("shows a generic restricted state without rendering receipt metadata", async () => {
    const user = userEvent.setup();
    rs.mocked(fetch).mockResolvedValue({
      ok: true,
      json: async () => ({
        receipts: [{ result_status: "access_restricted", items: [] }],
      }),
    } as Response);

    render(
      <CitationLink href="evidence://rr_private_i1" runId="run-1">
        Restricted evidence
      </CitationLink>,
    );

    await user.click(
      screen.getByRole("button", { name: "Open Restricted evidence" }),
    );
    expect(
      await screen.findByText("This knowledge evidence is restricted."),
    ).toBeInTheDocument();
  });

  it("renders the complete zh-CN evidence dialog copy", async () => {
    state.locale = "zh-CN";
    const user = userEvent.setup();
    rs.mocked(fetch).mockResolvedValue({
      ok: true,
      json: async () => ({
        receipts: [
          {
            items: [
              {
                evidence_id: "rr_zh_i1",
                display_name: "政策.pdf",
                content: null,
                position: { page: 4 },
                score: 0.91,
              },
            ],
          },
        ],
      }),
    } as Response);

    render(
      <CitationLink href="evidence://rr_zh_i1" runId="run-1">
        政策引用
      </CitationLink>,
    );

    await user.click(screen.getByRole("button", { name: "打开 政策引用" }));
    expect(await screen.findByTestId("evidence-panel")).toBeInTheDocument();
    expect(screen.getByText("第 4 页")).toBeInTheDocument();
    expect(screen.getByText("暂无内容片段")).toBeInTheDocument();
    expect(screen.getByText("检索得分：0.91")).toBeInTheDocument();
    expect(screen.queryByText(/Retrieval score/)).toBeNull();
  });

  it("renders zh-CN unavailable and restricted error messages", async () => {
    state.locale = "zh-CN";
    const user = userEvent.setup();
    rs.mocked(fetch).mockResolvedValueOnce({
      ok: true,
      json: async () => ({ receipts: [] }),
    } as Response);

    const { unmount } = render(
      <CitationLink href="evidence://rr_zh_missing" runId="run-1">
        缺失证据
      </CitationLink>,
    );
    await user.click(screen.getByRole("button", { name: "打开 缺失证据" }));
    expect(await screen.findByTestId("evidence-error")).toHaveAttribute(
      "data-error-state",
      "unavailable",
    );
    expect(screen.getByText("该知识证据不可用。")).toBeInTheDocument();
    unmount();
    cleanup();

    rs.mocked(fetch).mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        receipts: [{ result_status: "access_restricted", items: [] }],
      }),
    } as Response);

    render(
      <CitationLink href="evidence://rr_zh_private" runId="run-1">
        受限证据
      </CitationLink>,
    );
    await user.click(screen.getByRole("button", { name: "打开 受限证据" }));
    expect(await screen.findByTestId("evidence-error")).toHaveAttribute(
      "data-error-state",
      "restricted",
    );
    expect(screen.getByText("该知识证据受限。")).toBeInTheDocument();
  });

  it("renders zh-CN loading evidence copy before the receipt resolves", async () => {
    state.locale = "zh-CN";
    const user = userEvent.setup();
    let resolveFetch!: (value: Response) => void;
    rs.mocked(fetch).mockReturnValue(
      new Promise<Response>((resolve) => {
        resolveFetch = resolve;
      }),
    );

    render(
      <CitationLink href="evidence://rr_zh_loading" runId="run-1">
        加载证据
      </CitationLink>,
    );
    await user.click(screen.getByRole("button", { name: "打开 加载证据" }));
    expect(await screen.findByText("正在加载证据…")).toBeInTheDocument();
    resolveFetch({ ok: false, status: 503 } as Response);
    expect(await screen.findByText("该知识证据不可用。")).toBeInTheDocument();
  });
});
