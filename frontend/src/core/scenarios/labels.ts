import type { Translations } from "@/core/i18n/locales/types";

import type { ScenarioBindingReasonCode } from "./binding";
import { findChipByTaskId } from "./config";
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

const SCENARIO_IDS = ["daily", "creative", "professional"] as const;

export interface ScenarioTaskRef {
  taskId?: string | null;
  scenarioId?: string | null;
  agentSlug?: string | null;
}

/**
 * Resolve a persisted task (e.g. a recent-task card) through the locale
 * dictionary instead of rendering the stored `task_label`, which is frozen
 * in whichever language the run was submitted from. The fallback is the
 * caller's localized default — never the config `label`, which is Chinese —
 * so an unknown task ID or a missing dictionary entry cannot leak Chinese
 * into an en-US UI.
 */
export function scenarioTaskLabel(
  t: Translations,
  ref: ScenarioTaskRef,
  fallback: string,
): string {
  if (!ref.taskId) return fallback;
  const scenarioId = SCENARIO_IDS.includes(
    ref.scenarioId as (typeof SCENARIO_IDS)[number],
  )
    ? (ref.scenarioId as (typeof SCENARIO_IDS)[number])
    : undefined;
  const chip = findChipByTaskId(
    ref.taskId,
    scenarioId,
    ref.agentSlug ?? undefined,
  );
  if (!chip) return fallback;
  return scenarioLabel(t, chip.labelKey, fallback);
}

/**
 * Translate a scenario submission binding failure by its stable reason
 * code. The binding itself carries no localized text, so the same failure
 * renders in the active locale at the display site.
 */
export function scenarioBindingReason(
  t: Translations,
  reasonCode: ScenarioBindingReasonCode,
): string {
  switch (reasonCode) {
    case "agent_loading":
      return t.scenarios.errors.agentLoading;
    case "reselect_task":
      return t.scenarios.errors.reselectTask;
  }
}
