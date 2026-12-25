"use client";

import { BoxIcon } from "lucide-react";

import { useI18n } from "@/core/i18n/hooks";
import { type SkillUsage } from "@/core/skills/usage";

import { MarkdownContent } from "../messages/markdown-content";

import { snapshotMarkdownComponents } from "./snapshot-markdown-components";
import { skillSourceLabel } from "./source-label";

export function SkillUsagePanel({ skill }: { skill: SkillUsage }) {
  const { t } = useI18n();
  // The snapshot remains intact for copying; metadata is presented separately.
  const body = skill.content.replace(
    /^\uFEFF?---\r?\n[\s\S]*?\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)/,
    "",
  );

  return (
    <div>
      <div className="border-b px-6 py-5">
        <p
          className="text-muted-foreground type-compact mb-5 font-mono leading-relaxed break-all"
          title={skill.path}
        >
          {skill.path}
        </p>
        <div className="mb-4 flex items-center gap-3">
          <span className="bg-muted rounded-lg p-2">
            <BoxIcon className="size-5" strokeWidth={2.25} />
          </span>
          <h3 className="type-section-title min-w-0 flex-1 font-semibold break-words">
            {skill.name}
          </h3>
          <span className="bg-muted text-muted-foreground type-compact shrink-0 rounded-md px-2 py-1">
            {skillSourceLabel(skill.category, t)}
          </span>
        </div>
        <dl className="type-supporting grid grid-cols-[auto_1fr] gap-x-5 gap-y-3">
          <dt className="text-muted-foreground">{t.skillUsage.name}</dt>
          <dd className="min-w-0 break-words">{skill.name}</dd>
          <dt className="text-muted-foreground">{t.skillUsage.description}</dt>
          <dd className="min-w-0 leading-relaxed break-words">
            {skill.description || "—"}
          </dd>
        </dl>
      </div>
      {skill.partial && (
        <p
          role="status"
          className="bg-muted text-muted-foreground type-compact mx-6 mt-5 rounded-lg px-3 py-2 leading-relaxed"
        >
          {t.skillUsage.partial}
        </p>
      )}
      <div className="px-6 py-6">
        <MarkdownContent
          content={body}
          isLoading={false}
          className="type-supporting"
          components={snapshotMarkdownComponents}
        />
      </div>
    </div>
  );
}
