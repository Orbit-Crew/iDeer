import { describe, it, expect } from "vitest";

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

describe("findAgentForPill", () => {
  const agents = [agent({ slug: "fault-zeroing", name: "故障归零专家" })];

  it("matches by slug first", () => {
    expect(findAgentForPill(agents, "fault-zeroing")).toBe(agents[0]);
  });

  it("falls back to matching by name when slug is absent", () => {
    const nameless = [agent({ name: "故障归零专家", slug: undefined })];
    expect(findAgentForPill(nameless, "故障归零专家")).toBe(nameless[0]);
  });

  it("returns undefined when nothing matches", () => {
    expect(findAgentForPill(agents, "nope")).toBeUndefined();
  });
});
