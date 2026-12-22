"use client";

import { useI18n } from "@/core/i18n/hooks";

interface KnowledgeRevisionInfo {
  revision_id?: string | null;
  revision_no?: number | null;
  manifest_hash?: string | null;
}

function extractRevisions(
  snapshot?: Record<string, unknown>,
): Record<string, KnowledgeRevisionInfo> {
  if (!snapshot) return {};
  const evidence = snapshot.run_evidence;
  if (typeof evidence !== "object" || evidence === null) return {};
  const scope = (evidence as Record<string, unknown>).knowledge_scope;
  if (typeof scope !== "object" || scope === null) return {};
  const revisions = (scope as Record<string, unknown>).revisions;
  if (typeof revisions !== "object" || revisions === null) return {};
  return revisions as Record<string, KnowledgeRevisionInfo>;
}

function inferKnowledgeScopeMissing(
  snapshot?: Record<string, unknown>,
): boolean | undefined {
  if (!snapshot) return undefined;
  const evidence = snapshot.run_evidence;
  if (typeof evidence !== "object" || evidence === null) return true;
  const record = evidence as Record<string, unknown>;
  if (typeof record.knowledge_scope_missing === "boolean") {
    return record.knowledge_scope_missing;
  }
  const scope = record.knowledge_scope;
  return typeof scope !== "object" || scope === null;
}

export function KnowledgeSnapshotCard({
  snapshot,
  knowledgeScopeMissing,
}: {
  snapshot?: Record<string, unknown>;
  knowledgeScopeMissing?: boolean;
}) {
  const { t } = useI18n();
  const revisions = extractRevisions(snapshot);
  const knowledgeBaseIds = Object.keys(revisions);
  const missing =
    knowledgeScopeMissing ?? inferKnowledgeScopeMissing(snapshot) ?? false;
  if (!missing && knowledgeBaseIds.length === 0) return null;

  return (
    <div className="rounded-lg border p-4" data-testid="knowledge-snapshot">
      <h2 className="type-section-title font-medium">
        {t.workflows.knowledgeSnapshot.title}
      </h2>
      {missing && (
        <p
          className="type-body mt-2 rounded-md border border-amber-200 bg-amber-50 p-3 text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-300"
          data-testid="knowledge-scope-missing"
          role="status"
        >
          {t.workflows.knowledgeSnapshot.scopeMissing}
        </p>
      )}
      {knowledgeBaseIds.length > 0 && (
        <ul className="mt-2 space-y-1">
          {knowledgeBaseIds.map((knowledgeBaseId) => {
            const revision = revisions[knowledgeBaseId] ?? {};
            return (
              <li
                key={knowledgeBaseId}
                className="text-muted-foreground type-body"
              >
                {t.workflows.knowledgeSnapshot.entry(
                  knowledgeBaseId.slice(0, 8),
                  revision.revision_no ?? "?",
                  (revision.manifest_hash ?? "").slice(0, 12),
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
