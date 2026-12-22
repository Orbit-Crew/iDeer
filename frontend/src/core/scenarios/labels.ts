import type { Translations } from "@/core/i18n/locales/types";

import type { AgentPill, TaskChip } from "./types";

/**
 * Resolve a Scenario Entry label from the active locale dictionary.
 *
 * `labelKey` points at a string in the translation tree (for example
 * `scenarios.pills.office-docs`); the config `label` stays the legacy fallback
 * when a fixture or dictionary omits the key. Only own-property segments are
 * followed, so a key can never reach a prototype member.
 */
export function scenarioLabel(
  t: Translations,
  labelKey: string | undefined,
  fallback: string,
): string {
  if (!labelKey) return fallback;
  let cursor: unknown = t;
  for (const segment of labelKey.split(".")) {
    if (
      typeof cursor !== "object" ||
      cursor === null ||
      !Object.hasOwn(cursor, segment)
    ) {
      return fallback;
    }
    cursor = (cursor as Record<string, unknown>)[segment];
  }
  return typeof cursor === "string" && cursor.trim() ? cursor : fallback;
}

export function scenarioPillLabel(
  t: Translations,
  pill: Pick<AgentPill, "labelKey" | "label">,
): string {
  return scenarioLabel(t, pill.labelKey, pill.label);
}

export function scenarioChipLabel(
  t: Translations,
  chip: Pick<TaskChip, "labelKey" | "label">,
): string {
  return scenarioLabel(t, chip.labelKey, chip.label);
}
