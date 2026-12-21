import type { Skill } from "./type";

export type SkillIdentityField = "resource_id" | "slug" | "name";
export type SkillIdentity = Pick<Skill, "resource_id" | "slug" | "name">;
type SkillRecord = SkillIdentity & { enabled?: boolean };

export type ResolveSkillOptions = {
  /** 匹配字段与优先级；默认 ["resource_id", "slug", "name"] */
  fields?: readonly SkillIdentityField[];
  /** true 时只在 enabled 的 skill 中解析；默认 false */
  enabledOnly?: boolean;
};

const DEFAULT_FIELDS: readonly SkillIdentityField[] = [
  "resource_id",
  "slug",
  "name",
];

function trimmedText(value: string | null | undefined): string {
  return typeof value === "string" ? value.trim() : "";
}

function normalize(value: string | null | undefined): string | null {
  const text = trimmedText(value).toLowerCase();
  return text ? text : null;
}

function resolveFields(
  options?: Pick<ResolveSkillOptions, "fields">,
): readonly SkillIdentityField[] {
  return options?.fields ?? DEFAULT_FIELDS;
}

/** The slash/composer invocation identity: trimmed slug first, then name. */
export function skillInvocationName(
  skill: Pick<Skill, "slug" | "name">,
): string {
  return trimmedText(skill.slug) || trimmedText(skill.name);
}

/** The canonical persisted identity: resource_id, then slug, then name. */
export function skillIdentityKey(skill: SkillIdentity): string {
  return (
    trimmedText(skill.resource_id) ||
    trimmedText(skill.slug) ||
    trimmedText(skill.name)
  );
}

/** Whether one skill record answers a reference on the selected identity fields. */
export function skillMatchesReference<T extends SkillRecord>(
  skill: T,
  reference: string | null | undefined,
  options?: Pick<ResolveSkillOptions, "fields">,
): boolean {
  const normalizedReference = normalize(reference);
  if (normalizedReference === null) return false;
  for (const field of resolveFields(options)) {
    if (normalize(skill[field]) === normalizedReference) return true;
  }
  return false;
}

/**
 * Resolve a skill reference against the catalog by identity field priority,
 * then catalog order. Returns null when the reference is blank or unknown.
 */
export function resolveSkill<T extends SkillRecord>(
  skills: readonly T[],
  reference: string | null | undefined,
  options?: ResolveSkillOptions,
): T | null {
  const normalizedReference = normalize(reference);
  if (normalizedReference === null) return null;

  const candidates =
    options?.enabledOnly === true
      ? skills.filter((skill) => skill.enabled === true)
      : skills;

  for (const field of resolveFields(options)) {
    for (const skill of candidates) {
      if (normalize(skill[field]) === normalizedReference) return skill;
    }
  }
  return null;
}

/**
 * Resolve a list of references, dropping unknown entries and deduplicating
 * skills by canonical identity key while preserving first-seen order.
 */
export function resolveSkills<T extends SkillRecord>(
  skills: readonly T[],
  references: readonly (string | null | undefined)[] | null | undefined,
  options?: ResolveSkillOptions,
): T[] {
  if (references === null || references === undefined) return [];

  const seen = new Set<string>();
  const resolved: T[] = [];
  for (const reference of references) {
    const skill = resolveSkill(skills, reference, options);
    if (!skill) continue;
    const key = skillIdentityKey(skill);
    if (seen.has(key)) continue;
    seen.add(key);
    resolved.push(skill);
  }
  return resolved;
}
