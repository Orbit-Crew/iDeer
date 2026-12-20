import type { Agent } from "@/core/agents/types";
import type { Skill } from "@/core/skills/type";

/** Match an Agent Pill slug the same way the chat page does (slug, then name). */
export function findAgentForPill(
  agents: Agent[],
  agentSlug: string,
): Agent | undefined {
  return agents.find((agent) => (agent.slug ?? agent.name) === agentSlug);
}

/**
 * Match a Task Chip skill name the same way scenario binding does
 * (resource_id, slug, then name).
 */
export function findSkillForChip(
  skills: Skill[],
  skillName: string,
): Skill | undefined {
  return skills.find(
    (skill) =>
      skill.resource_id === skillName ||
      skill.slug === skillName ||
      skill.name === skillName,
  );
}
