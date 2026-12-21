import type { AgentPill, TaskChip } from "./types";

/**
 * Structural view of the `scenarios` i18n dictionary block used to localize
 * the scenario cascade (Agent Pills and Task Chips). Kept structural so the
 * real `Translations["scenarios"]` object and partial test mocks both fit.
 */
export interface ScenarioLabelDictionary {
  pills?: Record<string, string | undefined>;
  chips?: Record<string, string | undefined>;
}

/**
 * Display label for an Agent Pill. The dictionary block keyed by agent slug
 * (`scenarios.pills`) wins; the configured label is the fallback for entries
 * a deployment or test fixture has not localized yet.
 */
export function resolvePillLabel(
  dictionary: ScenarioLabelDictionary | null | undefined,
  pill: AgentPill,
): string {
  return dictionary?.pills?.[pill.agentSlug] ?? pill.label;
}

/**
 * Display label for a Task Chip. Chips sharing one Skill need per-task
 * labels, so the taskId-keyed entry wins, then the skillName-keyed entry
 * (`scenarios.chips`), then the configured label.
 */
export function resolveChipLabel(
  dictionary: ScenarioLabelDictionary | null | undefined,
  chip: TaskChip,
): string {
  const chips = dictionary?.chips;
  return chips?.[chip.taskId] ?? chips?.[chip.skillName] ?? chip.label;
}
