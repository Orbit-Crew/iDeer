import { resolveSkill } from "./identity";
import type { Skill } from "./type";

/**
 * Why one stored skill reference cannot be written back in a form the backend
 * accepts. Mirrors the backend gate in `save_agent_draft`
 * (`backend/app/gateway/routers/resources.py`), which resolves each entry as
 * an exact resource UUID first and an exact slug second, and rejects empty or
 * non-string entries outright.
 *
 * - `empty`: the entry is null/blank after trimming — the backend rejects it.
 * - `unmatched`: the entry matches no skill in the catalog, so the backend's
 *   exact UUID/slug lookup cannot resolve it either (this is the
 *   "frontend pre-check passed but the submit 409/404s" class).
 * - `unnormalizable`: the entry resolves to a catalog skill, but that skill
 *   carries neither a resource id nor a slug, so no backend-acceptable form
 *   exists.
 */
export type SkillReferenceIssueReason =
  | "empty"
  | "unmatched"
  | "unnormalizable";

export type SkillReferenceIssue = {
  /** The raw reference as stored/typed, for the error message. */
  reference: string;
  /** Zero-based position in the input list. */
  index: number;
  reason: SkillReferenceIssueReason;
};

export type SkillReferenceNormalization =
  | { ok: true; references: string[] }
  | { ok: false; issues: SkillReferenceIssue[] };

function trimmedText(value: string | null | undefined): string {
  return typeof value === "string" ? value.trim() : "";
}

/**
 * Normalize Agent skill references for submission so the backend's exact
 * UUID/slug resolution accepts them: each reference is resolved through the
 * lenient (trim + case-insensitive) identity module and written back as the
 * resolved skill's canonical identity — resource id first, trimmed slug as
 * the fallback. Duplicates introduced by normalization collapse, first-seen
 * order is preserved, and references that cannot be normalized are reported
 * as issues instead of being sent to a guaranteed backend rejection.
 */
export function normalizeSkillReferencesForSubmit(
  references: readonly (string | null | undefined)[] | null | undefined,
  skills: readonly Skill[],
): SkillReferenceNormalization {
  if (references === null || references === undefined) {
    return { ok: true, references: [] };
  }

  const issues: SkillReferenceIssue[] = [];
  const normalized: string[] = [];
  const seen = new Set<string>();

  references.forEach((reference, index) => {
    const raw = typeof reference === "string" ? reference : "";
    const text = trimmedText(reference);
    if (text === "") {
      issues.push({ reference: raw, index, reason: "empty" });
      return;
    }
    const skill = resolveSkill(skills, reference);
    if (!skill) {
      issues.push({ reference: raw, index, reason: "unmatched" });
      return;
    }
    const canonical = trimmedText(skill.resource_id) || trimmedText(skill.slug);
    if (canonical === "") {
      issues.push({ reference: raw, index, reason: "unnormalizable" });
      return;
    }
    if (seen.has(canonical)) return;
    seen.add(canonical);
    normalized.push(canonical);
  });

  if (issues.length > 0) return { ok: false, issues };
  return { ok: true, references: normalized };
}
