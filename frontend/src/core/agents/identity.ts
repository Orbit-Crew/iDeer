import type { Agent } from "./types";

export type AgentIdentityField = "resource_id" | "slug" | "name";
export type AgentIdentity = Pick<Agent, "resource_id" | "slug" | "name">;
type AgentRecord = AgentIdentity;

const IDENTITY_FIELDS: readonly AgentIdentityField[] = [
  "resource_id",
  "slug",
  "name",
];

/**
 * The Agent's chat/route identity: slug first, then name.
 *
 * Mirrors the `slug ?? name` nullish fallback the route links, scenario
 * pills, and export file names have always used. Unlike the Skill identity
 * module this value is kept verbatim: no trimming, no case folding, and an
 * empty-string slug is a value, not a missing field.
 */
export function agentInvocationName(
  agent: Pick<Agent, "slug" | "name">,
): string {
  return agent.slug ?? agent.name;
}

/**
 * Whether one Agent record answers a reference on its invocation identity
 * (slug, then name) — the Agent Pill slug semantics. Exact comparison; a
 * nullish reference never matches.
 */
export function agentMatchesInvocation<T extends AgentRecord>(
  agent: T,
  reference: string | null | undefined,
): boolean {
  if (reference == null) return false;
  return agentInvocationName(agent) === reference;
}

/**
 * Resolve an Agent reference on its invocation identity: the first record in
 * list order whose `slug ?? name` matches exactly. A record's name is not a
 * reference form while its slug is present. Returns undefined when the
 * reference is nullish or unknown.
 */
export function resolveAgentByInvocation<T extends AgentRecord>(
  agents: readonly T[],
  reference: string | null | undefined,
): T | undefined {
  if (reference == null) return undefined;
  return agents.find((agent) => agentInvocationName(agent) === reference);
}

/**
 * Whether one Agent record answers a reference on any of its identity fields
 * (resource_id, slug, name). Exact comparison; a nullish reference never
 * matches.
 */
export function agentMatchesReference<T extends AgentRecord>(
  agent: T,
  reference: string | null | undefined,
): boolean {
  if (reference == null) return false;
  return IDENTITY_FIELDS.some((field) => agent[field] === reference);
}

/**
 * Resolve an Agent reference against the catalog by any identity field, in
 * list order — record-first, not the Skill resolver's field-layered
 * priority. Returns undefined when the reference is nullish or unknown.
 */
export function resolveAgent<T extends AgentRecord>(
  agents: readonly T[],
  reference: string | null | undefined,
): T | undefined {
  if (reference == null) return undefined;
  return agents.find((agent) => agentMatchesReference(agent, reference));
}
