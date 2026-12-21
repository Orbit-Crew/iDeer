import { resolveSkills, type SkillIdentity } from "@/core/skills/identity";

import type { Agent } from "./types";

/** Canonical tool group identifiers shown on agent configuration surfaces. */
export const TOOL_GROUP_IDS = [
  "file:read",
  "file:write",
  "bash",
  "web",
  "browser",
  "knowledge",
  "document",
  "code",
  "telemetry",
  "fault-zeroing",
  "enterprise",
] as const;

export interface AgentBadgeLabels {
  toolGroups: string[];
  skills: string[];
}

/**
 * Turn an Agent's raw configuration references into labels that are safe to
 * show to users: tool groups map to localized labels, skill references
 * (slug, or resource UUID after bundled install) resolve against the visible
 * skill catalog. Unknown references are dropped rather than leaked raw.
 */
export function resolveAgentBadges(
  agent: Pick<Agent, "tool_groups" | "skills">,
  skills: readonly SkillIdentity[],
  toolGroupLabels: Readonly<Record<string, string | undefined>>,
): AgentBadgeLabels {
  const toolGroups: string[] = [];
  for (const group of agent.tool_groups ?? []) {
    const label = Object.hasOwn(toolGroupLabels, group)
      ? toolGroupLabels[group]
      : undefined;
    if (label && !toolGroups.includes(label)) toolGroups.push(label);
  }

  const skillLabels: string[] = [];
  for (const skill of resolveSkills(skills, agent.skills)) {
    if (!skillLabels.includes(skill.name)) {
      skillLabels.push(skill.name);
    }
  }

  return { toolGroups, skills: skillLabels };
}
