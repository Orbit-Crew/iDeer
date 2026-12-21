"use client";

import type { Translations } from "@/core/i18n";
import { useI18n } from "@/core/i18n/hooks";

type RetrievalReceiptCopy = Translations["workflows"]["retrievalReceipt"];

interface RetrievalItem {
  display_name?: string | null;
  content?: string | null;
  score?: number | null;
  position?: Record<string, unknown>;
}

interface RetrievalReceipt {
  receipt_id?: string;
  knowledge_base_id?: string;
  revision_no?: number | null;
  manifest_hash?: string | null;
  configuration_source?: string | null;
  result_status?: string;
  engine?: string;
  items?: RetrievalItem[];
  returned_count?: number;
  truncated?: boolean;
}

function extractReceipts(
  snapshot?: Record<string, unknown>,
): RetrievalReceipt[] {
  const evidence = snapshot?.run_evidence;
  if (!evidence || typeof evidence !== "object") return [];
  const receipts = (evidence as Record<string, unknown>).retrieval_receipts;
  if (!Array.isArray(receipts)) return [];
  return receipts.filter(
    (receipt): receipt is RetrievalReceipt =>
      typeof receipt === "object" && receipt !== null,
  );
}

function location(
  item: RetrievalItem,
  text: RetrievalReceiptCopy,
): string | null {
  const position = item.position;
  if (!position || typeof position !== "object") return null;
  const page = position.page ?? position.page_number;
  if (typeof page === "string" || typeof page === "number") {
    return text.page(page);
  }
  if (typeof position.section === "string") return position.section;
  return null;
}

// Issue 114: a failed local source must never render as "no matching
// content" — the failure and its meaning stay visible next to the answer.
function failureMessage(
  status: string | undefined,
  text: RetrievalReceiptCopy,
): string | undefined {
  if (status === "source_unavailable") return text.sourceUnavailable;
  if (status === "paused_local_required") return text.pausedLocalRequired;
  return undefined;
}

function engineLabel(
  engine: string | undefined,
  text: RetrievalReceiptCopy,
): string | null {
  if (engine === "local_device") return text.engineDevice;
  if (engine === "server_provider") return text.engineServer;
  return null;
}

export function RetrievalReceiptCard({
  snapshot,
  loading = false,
  error,
}: {
  snapshot?: Record<string, unknown>;
  loading?: boolean;
  error?: string | null;
}) {
  const { t } = useI18n();
  const text = t.workflows.retrievalReceipt;
  if (loading) {
    return (
      <section
        className="rounded-lg border p-4"
        data-testid="retrieval-receipts-loading"
      >
        <p className="type-body text-muted-foreground">{text.loading}</p>
      </section>
    );
  }
  if (error) {
    return (
      <section
        className="rounded-lg border p-4"
        data-testid="retrieval-receipts-error"
      >
        <p className="type-body text-destructive">{error}</p>
      </section>
    );
  }
  const receipts = extractReceipts(snapshot);
  if (receipts.length === 0) return null;

  return (
    <section className="rounded-lg border p-4" data-testid="retrieval-receipts">
      <h2 className="type-section-title font-medium">{text.title}</h2>
      <div className="mt-3 space-y-4">
        {receipts.map((receipt) => {
          const failure = failureMessage(receipt.result_status, text);
          const engine = engineLabel(receipt.engine, text);
          return (
            <article
              key={
                receipt.receipt_id ??
                `${receipt.knowledge_base_id}-${receipt.revision_no}`
              }
            >
              <p className="type-body text-muted-foreground">
                {text.receiptLine(
                  receipt.knowledge_base_id?.slice(0, 8) ?? "?",
                  receipt.revision_no ?? "?",
                )}
                {engine ? ` · ${engine}` : ""} ·{" "}
                {receipt.result_status ?? text.statusUnknown}
                {receipt.configuration_source
                  ? ` · ${receipt.configuration_source}`
                  : ""}
                {receipt.truncated ? ` · ${text.truncated}` : ""}
              </p>
              {failure ? (
                <p
                  className="type-body mt-2"
                  data-testid="retrieval-source-failure"
                >
                  {failure}
                </p>
              ) : receipt.items?.length ? (
                <ul className="mt-2 space-y-2">
                  {receipt.items.map((item, index) => {
                    const itemLocation = location(item, text);
                    return (
                      <li
                        key={`${receipt.receipt_id ?? "receipt"}-${index}`}
                        className="rounded border p-2"
                      >
                        <p className="type-body font-medium">
                          {item.display_name ?? text.unnamedDocument}
                          {itemLocation ? ` · ${itemLocation}` : ""}
                          {typeof item.score === "number"
                            ? ` · ${text.retrievalScore(item.score)}`
                            : ""}
                        </p>
                        {item.content ? (
                          <p className="type-body text-muted-foreground mt-1 break-words whitespace-pre-wrap">
                            {item.content}
                          </p>
                        ) : (
                          <p className="type-body text-muted-foreground mt-1">
                            {text.snippetUnavailable}
                          </p>
                        )}
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="type-body text-muted-foreground mt-2">
                  {text.noMatches}
                </p>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}
