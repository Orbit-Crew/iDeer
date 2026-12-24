import { ExternalLinkIcon } from "lucide-react";
import { isValidElement, type ComponentProps, type ReactNode } from "react";
import { useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from "@/components/ui/hover-card";
import { isSafeHref } from "@/components/workspace/messages/is-safe-href";
import { fetch } from "@/core/api/fetcher";
import { getBackendBaseURL } from "@/core/config";
import type { Translations } from "@/core/i18n";
import { useI18n } from "@/core/i18n/hooks";
import { cn } from "@/lib/utils";

import { KnowledgeCitationLink } from "./knowledge-source";

type EvidenceCopy = Translations["citations"]["evidence"];

type EvidenceItem = {
  display_name?: string | null;
  content?: string | null;
  position?: Record<string, unknown>;
  score?: number | null;
};

/** Extract visible text from renderer-provided ReactNode children. */
export function extractReactNodeText(node: ReactNode): string | null {
  if (typeof node === "string" || typeof node === "number") {
    return String(node);
  }
  if (Array.isArray(node)) {
    const text = node
      .map(extractReactNodeText)
      .filter((value): value is string => value !== null)
      .join("");
    return text || null;
  }
  if (isValidElement(node)) {
    const children = (node.props as { children?: ReactNode }).children;
    return children === undefined ? null : extractReactNodeText(children);
  }
  return null;
}

export function CitationLink({
  href,
  children,
  runId,
  className,
  ...props
}: ComponentProps<"a"> & { runId?: string }) {
  const { t } = useI18n();
  if (href?.startsWith("evidence://")) {
    return (
      <EvidenceCitationLink href={href} runId={runId} className={className}>
        {children}
      </EvidenceCitationLink>
    );
  }
  // Defense in depth: the sanitize pipeline already blocks unsafe schemes,
  // but this renderer must not depend on pipeline ordering — the same
  // front-line check markdown-link and artifact-link apply (report 07-L6).
  if (href !== undefined && !isSafeHref(href)) {
    return null;
  }
  const domain = extractDomain(href ?? "");

  // Priority: children > domain
  const childrenText =
    extractReactNodeText(children)?.replace(/^citation:\s*/i, "") ?? null;
  const isGenericText = childrenText === "Source" || childrenText === "来源";
  const displayText = (!isGenericText && childrenText) ?? domain;

  if (href && /^#(?:user-content-)?knowledge-/.test(href)) {
    return (
      <KnowledgeCitationLink href={href}>{displayText}</KnowledgeCitationLink>
    );
  }

  return (
    <HoverCard closeDelay={0} openDelay={0}>
      <HoverCardTrigger asChild>
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          className={cn("inline-flex items-center", className)}
          onClick={(e) => e.stopPropagation()}
          {...props}
        >
          <Badge
            variant="secondary"
            className="hover:bg-secondary/80 type-compact mx-0.5 cursor-pointer gap-1 rounded-full px-2 py-0.5 font-normal"
          >
            {displayText}
            <ExternalLinkIcon className="size-3" />
          </Badge>
        </a>
      </HoverCardTrigger>
      <HoverCardContent className={cn("relative w-80 p-0", className)}>
        <div className="p-3">
          <div className="space-y-1">
            {displayText && (
              <h4 className="type-supporting truncate leading-tight font-medium">
                {displayText}
              </h4>
            )}
            {href && (
              <p className="text-muted-foreground type-compact truncate break-all">
                {href}
              </p>
            )}
          </div>
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="text-primary type-compact mt-2 inline-flex items-center gap-1 hover:underline"
          >
            {t.citations.visitSource}
            <ExternalLinkIcon className="size-3" />
          </a>
        </div>
      </HoverCardContent>
    </HoverCard>
  );
}

function EvidenceCitationLink({
  href,
  children,
  runId,
  className,
}: ComponentProps<"a"> & { runId?: string }) {
  const { t } = useI18n();
  const text = t.citations.evidence;
  const evidenceId = href?.slice("evidence://".length) ?? "";
  const label = extractReactNodeText(children) ?? text.defaultLabel;
  const [open, setOpen] = useState(false);
  const [item, setItem] = useState<EvidenceItem | null>(null);
  const [error, setError] = useState<"restricted" | "unavailable" | null>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open || !runId || !evidenceId) return;
    let cancelled = false;
    setItem(null);
    setError(null);
    const evidenceUrl = `${getBackendBaseURL()}/api/runs/${encodeURIComponent(runId)}/evidence?evidence_id=${encodeURIComponent(evidenceId)}`;
    void fetch(evidenceUrl)
      .then(async (response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return (await response.json()) as {
          receipts?: Array<Record<string, unknown>>;
        };
      })
      .then((payload) => {
        if (cancelled) return;
        for (const receipt of payload.receipts ?? []) {
          const items = Array.isArray(receipt.items) ? receipt.items : [];
          const found = items.find(
            (candidate): candidate is EvidenceItem =>
              typeof candidate === "object" &&
              candidate !== null &&
              (candidate as Record<string, unknown>).evidence_id === evidenceId,
          );
          if (found) {
            setItem(found);
            return;
          }
          if (receipt.result_status === "access_restricted") {
            setError("restricted");
            return;
          }
        }
        setError("unavailable");
      })
      .catch(() => {
        if (!cancelled) setError("unavailable");
      });
    return () => {
      cancelled = true;
    };
  }, [evidenceId, open, runId]);

  const errorMessage =
    error === "restricted"
      ? text.restricted
      : error === "unavailable"
        ? text.unavailable
        : null;

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onClick={(event) => {
          event.stopPropagation();
          if (runId) setOpen(true);
        }}
        disabled={!runId}
        aria-label={runId ? text.open(label) : text.unavailableLabel(label)}
        className={cn(
          "text-primary mx-0.5 inline-flex items-center underline underline-offset-2",
          className,
        )}
      >
        {label}
        <ExternalLinkIcon className="ml-1 size-3" />
      </button>
      <Dialog
        open={open}
        onOpenChange={(nextOpen) => {
          setOpen(nextOpen);
          if (!nextOpen) {
            requestAnimationFrame(() => triggerRef.current?.focus());
          }
        }}
      >
        <DialogContent data-testid="evidence-panel">
          <DialogHeader>
            <DialogTitle>{item?.display_name ?? label}</DialogTitle>
            <DialogDescription>
              {formatPosition(item?.position, text) ?? text.locationUnavailable}
            </DialogDescription>
          </DialogHeader>
          {errorMessage ? (
            <p
              className="text-destructive type-body"
              data-testid="evidence-error"
              data-error-state={error}
            >
              {errorMessage}
            </p>
          ) : item ? (
            <div
              className="max-h-80 overflow-y-auto rounded border p-3"
              data-testid="evidence-content"
            >
              <p className="type-body whitespace-pre-wrap">
                {item.content ?? text.snippetUnavailable}
              </p>
              {typeof item.score === "number" && (
                <p className="text-muted-foreground type-compact mt-3">
                  {text.retrievalScore(item.score)}
                </p>
              )}
            </div>
          ) : (
            <p
              className="text-muted-foreground type-body"
              data-testid="evidence-loading"
            >
              {text.loading}
            </p>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}

function formatPosition(
  position: Record<string, unknown> | undefined,
  text: EvidenceCopy,
): string | null {
  if (!position) return null;
  const page = position.page ?? position.page_number;
  if (typeof page === "string" || typeof page === "number")
    return text.page(page);
  return typeof position.section === "string" ? position.section : null;
}

function extractDomain(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./i, "");
  } catch {
    return url;
  }
}
