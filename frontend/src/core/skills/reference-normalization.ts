import type { Skill } from "./type";

/**
 * Why one stored skill reference cannot be written back in a form the backend
 * accepts. Mirrors the backend gate in `save_agent_draft`
 * (`backend/app/gateway/routers/resources.py`): each entry is resolved as an
 * exact resource UUID first, then as an exact (case-sensitive) slug through
 * `ResourceService.resolve_legacy_alias`, which prefers the caller's own
 * resource when several visible skills share a slug and rejects the entry
 * outright when they cannot be told apart. Empty or non-string entries are
 * rejected regardless.
 *
 * - `empty`: the entry is null/blank after trimming — the backend rejects it.
 * - `unmatched`: the entry matches neither resource id nor slug (display-name
 *   entries included — the backend never accepts display names), so the
 *   backend's exact lookup cannot resolve it either.
 * - `ambiguous`: several visible skills match the reference and ownership
 *   does not single one out — the backend answers these with a 409, so the
 *   frontend must report them instead of silently binding the first match.
 */
export type SkillReferenceIssueReason = "empty" | "unmatched" | "ambiguous";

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
 * UUID/slug resolution accepts them, following the backend's own resolution
 * order:
 *
 * 1. exact resource id (the backend's `session.get(Resource, id)` step);
 * 2. trimmed slug candidates — the backend compares slugs exactly and
 *    case-sensitively. When several visible skills share a slug, the current
 *    user's own resource wins (the backend's owner-preference); when
 *    ownership cannot single one out, the reference is reported as
 *    `ambiguous` rather than silently bound to the first match (the backend
 *    would reject it with a 409).
 *
 * Display names are never written back: the backend never accepts them, so a
 * reference that only hits a display name is an error (`unmatched`, or
 * `ambiguous` on a display-name collision). Resolved references are written
 * back as the resolved skill's canonical identity — resource id first,
 * trimmed slug as the fallback — duplicates introduced by normalization
 * collapse, and first-seen order is preserved.
 */
export function normalizeSkillReferencesForSubmit(
  references: readonly (string | null | undefined)[] | null | undefined,
  skills: readonly Skill[],
  currentUserId?: string | null,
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

    // 1. Exact resource id — the backend resolves ids before slugs.
    const byId = skills.filter((skill) => skill.resource_id === text);
    // 2. Slug candidates — trimmed on both sides so padded legacy entries
    //    still normalize; case stays significant like the backend's lookup.
    const bySlug =
      byId.length === 0
        ? skills.filter((skill) => trimmedText(skill.slug) === text)
        : [];

    let resolved: Skill | undefined;
    if (byId.length > 0) {
      // Resource ids are primary keys, so one entry is expected.
      resolved = byId[0];
    } else if (bySlug.length === 1) {
      resolved = bySlug[0];
    } else if (bySlug.length > 1) {
      // Backend owner preference: the caller's own resource wins. The
      // (type, owner, slug) uniqueness leaves at most one own match, so
      // exactly one own match singles the reference out.
      const owned = currentUserId
        ? bySlug.filter((skill) => skill.owner_id === currentUserId)
        : [];
      if (owned.length === 1) {
        resolved = owned[0];
      }
    }

    if (!resolved) {
      if (bySlug.length > 1) {
        // The backend rejects unresolvable slug collisions with a 409;
        // surface that instead of binding the first match silently.
        issues.push({ reference: raw, index, reason: "ambiguous" });
        return;
      }
      // Display names are never a write-back alias. Counting them only
      // classifies the error message (case-insensitive, so case variants of
      // one display name still collide); the reference is never bound.
      const displayHits = skills.filter(
        (skill) => trimmedText(skill.name).toLowerCase() === text.toLowerCase(),
      );
      issues.push({
        reference: raw,
        index,
        reason: displayHits.length > 1 ? "ambiguous" : "unmatched",
      });
      return;
    }

    const canonical =
      trimmedText(resolved.resource_id) || trimmedText(resolved.slug);
    if (canonical === "") {
      // Unreachable: resolution requires an id or a non-empty slug. Guarded
      // so a reference without any backend-acceptable form is reported
      // instead of submitting an empty entry.
      issues.push({ reference: raw, index, reason: "unmatched" });
      return;
    }
    if (seen.has(canonical)) return;
    seen.add(canonical);
    normalized.push(canonical);
  });

  if (issues.length > 0) return { ok: false, issues };
  return { ok: true, references: normalized };
}
