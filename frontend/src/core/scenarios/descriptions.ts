import type { Agent } from "@/core/agents/types";

/** Match an Agent Pill slug the same way the chat page does (slug, then name). */
export function findAgentForPill(
  agents: Agent[],
  agentSlug: string,
): Agent | undefined {
  return agents.find((agent) => (agent.slug ?? agent.name) === agentSlug);
}
