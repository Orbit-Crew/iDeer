import { describe, expect, it } from "vitest";

import {
  agentInvocationName,
  resolveAgent,
  resolveAgentByInvocation,
} from "@/core/agents/identity";
import type { Agent } from "@/core/agents/types";
import { findAgentForPill } from "@/core/scenarios/descriptions";

function agent(overrides: Partial<Agent> = {}): Agent {
  return {
    name: "Agent",
    description: "Description",
    model: null,
    tool_groups: null,
    skills: null,
    visibility: "public",
    owner_id: null,
    department_id: null,
    ...overrides,
  };
}

const faultZeroing = agent({
  resource_id: "11111111-1111-5111-8111-111111111111",
  slug: "fault-zeroing",
  name: "故障归零专家",
});
const paperReview = agent({
  resource_id: "22222222-2222-5222-8222-222222222222",
  slug: "paper-review",
  name: "学术论文审阅",
});
const nameless = agent({
  resource_id: "33333333-3333-5333-8333-333333333333",
  slug: undefined,
  name: "无slug专家",
});

const catalog = [faultZeroing, paperReview, nameless];

describe("agent identity consumer consistency", () => {
  it("keeps the scenario pill lookup on the same rule as the identity module", () => {
    const references = [
      "fault-zeroing",
      "paper-review",
      "无slug专家",
      "故障归零专家",
      "Fault-Zeroing",
      " fault-zeroing ",
      "",
      null,
      undefined,
      "unknown-agent",
    ];

    for (const reference of references) {
      // findAgentForPill's contract is string-only; the nullish cases prove
      // the delegation keeps the old no-match behavior.
      expect(findAgentForPill(catalog, reference!)).toBe(
        resolveAgentByInvocation(catalog, reference),
      );
    }
  });

  it("resolves the new-chat URL reference to the same Agent and pill identity", () => {
    // Mirrors the chat page initialization: a URL reference (slug, legacy
    // resource UUID, or display name) resolves through the catalog, and the
    // selected pill identity is the resolved agent's invocation name.
    for (const reference of [
      "fault-zeroing",
      "11111111-1111-5111-8111-111111111111",
      "故障归零专家",
    ]) {
      const resolved = resolveAgent(catalog, reference);
      expect(resolved).toBe(faultZeroing);
      if (!resolved) continue;

      const pillIdentity = agentInvocationName(resolved);
      expect(pillIdentity).toBe("fault-zeroing");
      expect(resolveAgentByInvocation(catalog, pillIdentity)).toBe(
        faultZeroing,
      );
    }
  });

  it("keeps the card and detail chat identity on the invocation rule", () => {
    // Mirrors agent-card / agent detail: the chat route uses `slug ?? name`,
    // and that identity resolves back to the same agent on both resolvers.
    for (const candidate of catalog) {
      const chatIdentity = agentInvocationName(candidate);
      expect(chatIdentity).toBe(candidate.slug ?? candidate.name);
      expect(resolveAgentByInvocation(catalog, chatIdentity)).toBe(candidate);
      expect(resolveAgent(catalog, chatIdentity)).toBe(candidate);
    }
  });
});
