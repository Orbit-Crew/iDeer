import { resolveSkill } from "./identity";
import type { Skill } from "./type";

/**
 * Why a stored skill reference no longer resolves to a selectable catalog
 * skill.
 *
 * - `deleted`: no catalog skill answers the reference on any identity field
 *   (the skill was removed, archived, or the reference is otherwise stale).
 *   The server cannot distinguish those causes, so the UI presents this
 *   status neutrally as "Unavailable" instead of claiming a specific cause.
 * - `hidden`: a catalog skill answers the reference but is not enabled, so
 *   the skill exists yet is not offered as selectable.
 *   This branch is currently unreachable in production: /api/resources only
 *   returns resources that are visible and active, and loadSkills()
 *   hardcodes enabled: true. It is kept as a forward-compatible
 *   classification and should be re-enabled (with user-facing copy) once the
 *   catalog exposes enabled metadata.
 * - `unresolvable`: the reference itself is blank or whitespace-only, so no
 *   identity can be extracted from it.
 *
 * The resource catalog only exposes resources visible and active to the
 * current user, and hidden versus removed resources are indistinguishable
 * server-side (both read as absent). The classification therefore stays
 * purely client-side: it reuses the existing identity resolver and never
 * adds a new matching or normalization rule.
 */
export type MissingSkillReferenceStatus = "deleted" | "hidden" | "unresolvable";

export interface MissingSkillReference {
  /** The stored reference string, verbatim — never trimmed or rewritten. */
  reference: string;
  status: MissingSkillReferenceStatus;
}

/**
 * List the stored skill references that no longer resolve to an enabled
 * catalog skill, in stored order.
 *
 * References that resolve to an enabled catalog skill are selected, not
 * missing, and are omitted. Identical reference strings are deduplicated to
 * their first occurrence. Matching reuses `resolveSkill` (resource_id, slug,
 * name, trim + case-fold); only the enabled check and the blank-reference
 * rule live here.
 *
 * The catalog parameter distinguishes "unknown" from "confirmed empty":
 * `null` or `undefined` means the catalog has not loaded (or failed to
 * load), so nothing can be confirmed missing and the result stays empty.
 * A confirmed empty array `[]` is a loaded catalog with no skills, so
 * every non-blank reference is genuinely missing. Degrading unknown into
 * empty would mark every valid reference deleted and invite destructive
 * cleanup of references that are merely unverifiable right now.
 */
export function findMissingSkillReferences(
  references: readonly string[] | null | undefined,
  catalog: readonly Skill[] | null | undefined,
): MissingSkillReference[] {
  if (!references || references.length === 0) return [];
  // Unknown catalog (still loading or failed): list nothing. A reference can
  // never be confirmed missing against a catalog that has not been seen.
  if (!catalog) return [];
  const skills = catalog;

  const seen = new Set<string>();
  const missing: MissingSkillReference[] = [];
  for (const reference of references) {
    if (seen.has(reference)) continue;
    seen.add(reference);

    if (!reference.trim()) {
      missing.push({ reference, status: "unresolvable" });
      continue;
    }

    const matched = resolveSkill(skills, reference);
    if (matched && matched.enabled !== false) continue;
    missing.push({ reference, status: matched ? "hidden" : "deleted" });
  }
  return missing;
}
