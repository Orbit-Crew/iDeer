import { describe, expect, it } from "vitest";

import {
  agentInvocationName,
  agentMatchesInvocation,
  agentMatchesReference,
  resolveAgent,
  resolveAgentByInvocation,
  type AgentIdentity,
  type AgentIdentityField,
} from "@/core/agents/identity";
import type { Agent } from "@/core/agents/types";

const FAULT_ZEROING_ID = "11111111-1111-5111-8111-111111111111";
const PAPER_REVIEW_ID = "22222222-2222-5222-8222-222222222222";

type MinimalAgent = AgentIdentity;

function makeAgent(overrides: Partial<MinimalAgent> = {}): MinimalAgent {
  return {
    resource_id: FAULT_ZEROING_ID,
    slug: "fault-zeroing",
    name: "故障归零专家",
    ...overrides,
  };
}

function makeFullAgent(overrides: Partial<Agent> = {}): Agent {
  return {
    resource_id: FAULT_ZEROING_ID,
    slug: "fault-zeroing",
    name: "故障归零专家",
    description: "基于证据构建故障报告",
    model: null,
    tool_groups: null,
    skills: null,
    ...overrides,
  };
}

const faultZeroing = makeAgent();
const paperReview = makeAgent({
  resource_id: PAPER_REVIEW_ID,
  slug: "paper-review",
  name: "学术论文审阅",
});

const EMPTY_REFERENCES: Array<string | null | undefined> = [
  null,
  undefined,
  "unknown-agent",
];

describe("exported types", () => {
  it("accepts the identity fields and records", () => {
    const fields: readonly AgentIdentityField[] = [
      "resource_id",
      "slug",
      "name",
    ];
    const identity: AgentIdentity = faultZeroing;

    expect(agentMatchesReference(identity, "fault-zeroing")).toBe(true);
    expect(fields).toHaveLength(3);
  });
});

describe("agentInvocationName", () => {
  it("prefers the slug over the name", () => {
    expect(agentInvocationName(faultZeroing)).toBe("fault-zeroing");
  });

  it("falls back to the name when the slug is missing", () => {
    const nameless = makeAgent({ slug: undefined });
    expect(agentInvocationName(nameless)).toBe("故障归零专家");
  });

  it("keeps an empty slug as the identity instead of falling back", () => {
    // The routes use the `slug ?? name` nullish fallback: an empty-string
    // slug is a value, not a missing field. Do not "fix" this to `||`.
    expect(agentInvocationName(makeAgent({ slug: "" }))).toBe("");
  });

  it("preserves case and surrounding whitespace (no trim, no case fold)", () => {
    expect(agentInvocationName(makeAgent({ slug: " Fault-Zeroing " }))).toBe(
      " Fault-Zeroing ",
    );
  });

  it("accepts full Agent records", () => {
    expect(agentInvocationName(makeFullAgent())).toBe("fault-zeroing");
    expect(
      agentInvocationName(makeFullAgent({ slug: undefined, name: "n" })),
    ).toBe("n");
  });
});

describe("resolveAgentByInvocation", () => {
  const catalog = [faultZeroing, paperReview];

  it("matches the composed invocation identity (slug, then name)", () => {
    expect(resolveAgentByInvocation(catalog, "fault-zeroing")).toBe(
      faultZeroing,
    );
    expect(resolveAgentByInvocation(catalog, "paper-review")).toBe(paperReview);
  });

  it("does not match the name while the slug is present", () => {
    // Composed identity: `slug ?? name` resolves to the slug, so the name
    // is not a reference form for a slug-bearing agent. This is the pill
    // lookup semantics the scenario bars have always used.
    expect(resolveAgentByInvocation(catalog, "故障归零专家")).toBeUndefined();
    expect(resolveAgentByInvocation(catalog, "学术论文审阅")).toBeUndefined();
  });

  it("falls back to the name when the slug is absent", () => {
    const nameless = makeAgent({ slug: undefined });
    expect(resolveAgentByInvocation([nameless], "故障归零专家")).toBe(nameless);
  });

  it("returns the first catalog match within the same invocation identity", () => {
    const twin = makeAgent({
      resource_id: "33333333-3333-5333-8333-333333333333",
    });
    expect(
      resolveAgentByInvocation([twin, faultZeroing], "fault-zeroing"),
    ).toBe(twin);
  });

  it("matches exactly: no trim and no case folding", () => {
    expect(resolveAgentByInvocation(catalog, "Fault-Zeroing")).toBeUndefined();
    expect(
      resolveAgentByInvocation(catalog, " fault-zeroing "),
    ).toBeUndefined();
  });

  it("returns undefined for null, undefined, and unknown references", () => {
    for (const reference of EMPTY_REFERENCES) {
      expect(resolveAgentByInvocation(catalog, reference)).toBeUndefined();
    }
  });

  it("treats the empty reference as a literal value", () => {
    const blank = makeAgent({ slug: "" });
    expect(resolveAgentByInvocation([blank], "")).toBe(blank);
    expect(resolveAgentByInvocation(catalog, "")).toBeUndefined();
  });

  it("is safe for prototype-like references", () => {
    for (const reference of [
      "constructor",
      "__proto__",
      "toString",
      "hasOwnProperty",
    ]) {
      expect(resolveAgentByInvocation(catalog, reference)).toBeUndefined();
      expect(agentMatchesInvocation(faultZeroing, reference)).toBe(false);
    }
  });

  it("accepts full Agent records and minimal identity records", () => {
    const full = makeFullAgent();
    expect(resolveAgentByInvocation([full], "fault-zeroing")).toBe(full);

    const minimal = { name: "only-name" };
    expect(resolveAgentByInvocation([minimal], "only-name")).toBe(minimal);
  });
});

describe("agentMatchesInvocation", () => {
  it("matches the composed identity exactly", () => {
    expect(agentMatchesInvocation(faultZeroing, "fault-zeroing")).toBe(true);
    expect(agentMatchesInvocation(faultZeroing, "故障归零专家")).toBe(false);
    expect(
      agentMatchesInvocation(makeAgent({ slug: undefined }), "故障归零专家"),
    ).toBe(true);
  });

  it("returns false for null, undefined, and unknown references", () => {
    for (const reference of EMPTY_REFERENCES) {
      expect(agentMatchesInvocation(faultZeroing, reference)).toBe(false);
    }
  });
});

describe("resolveAgent", () => {
  const catalog = [faultZeroing, paperReview];

  it("matches each identity field of a differentiated catalog", () => {
    expect(resolveAgent(catalog, FAULT_ZEROING_ID)).toBe(faultZeroing);
    expect(resolveAgent(catalog, "fault-zeroing")).toBe(faultZeroing);
    expect(resolveAgent(catalog, "故障归零专家")).toBe(faultZeroing);
    expect(resolveAgent(catalog, PAPER_REVIEW_ID)).toBe(paperReview);
    expect(resolveAgent(catalog, "paper-review")).toBe(paperReview);
    expect(resolveAgent(catalog, "学术论文审阅")).toBe(paperReview);
  });

  it("prefers catalog order over identity field priority", () => {
    // The new-chat URL lookup is record-first: the first agent carrying the
    // reference on ANY identity field wins, even when a later agent would
    // match on a "higher priority" field. This is not the Skill resolver's
    // field-layered priority.
    const nameFirst = makeAgent({
      resource_id: undefined,
      slug: undefined,
      name: "code-review",
    });
    const slugBearing = makeAgent({
      resource_id: "44444444-4444-5444-8444-444444444444",
      slug: "code-review",
      name: "其他专家",
    });

    expect(resolveAgent([nameFirst, slugBearing], "code-review")).toBe(
      nameFirst,
    );
    expect(resolveAgent([slugBearing, nameFirst], "code-review")).toBe(
      slugBearing,
    );
  });

  it("matches exactly: no trim and no case folding", () => {
    expect(resolveAgent(catalog, "Fault-Zeroing")).toBeUndefined();
    expect(resolveAgent(catalog, ` ${FAULT_ZEROING_ID} `)).toBeUndefined();
  });

  it("returns undefined for null, undefined, and unknown references", () => {
    for (const reference of EMPTY_REFERENCES) {
      expect(resolveAgent(catalog, reference)).toBeUndefined();
    }
  });

  it("treats the empty reference as a literal value", () => {
    const blank = makeAgent({ slug: "" });
    expect(resolveAgent([blank], "")).toBe(blank);
    expect(resolveAgent(catalog, "")).toBeUndefined();
  });

  it("is safe for prototype-like references", () => {
    for (const reference of [
      "constructor",
      "__proto__",
      "toString",
      "hasOwnProperty",
    ]) {
      expect(resolveAgent(catalog, reference)).toBeUndefined();
      expect(agentMatchesReference(faultZeroing, reference)).toBe(false);
    }
  });

  it("accepts full Agent records and minimal identity records", () => {
    const full = makeFullAgent();
    expect(resolveAgent([full], FAULT_ZEROING_ID)).toBe(full);

    const minimal = { name: "only-name" };
    expect(resolveAgent([minimal], "only-name")).toBe(minimal);
  });
});

describe("agent identity round trip", () => {
  // Collision-free catalog: no agent's name may equal another agent's
  // composed invocation identity, otherwise the record-first catalog
  // lookup and the composed invocation lookup legitimately disagree.
  const catalog = [
    faultZeroing,
    paperReview,
    makeAgent({
      resource_id: "33333333-3333-5333-8333-333333333333",
      slug: undefined,
      name: "无slug专家",
    }),
  ];

  it("resolves the invocation name of every agent back to that agent", () => {
    for (const agent of catalog) {
      const invocation = agentInvocationName(agent);
      expect(resolveAgentByInvocation(catalog, invocation)).toBe(agent);
      expect(resolveAgent(catalog, invocation)).toBe(agent);
      expect(agentMatchesInvocation(agent, invocation)).toBe(true);
    }
  });

  it("agrees between the invocation resolver and the catalog resolver", () => {
    for (const agent of catalog) {
      const invocation = agentInvocationName(agent);
      expect(resolveAgentByInvocation(catalog, invocation)).toBe(
        resolveAgent(catalog, invocation),
      );
    }
  });
});
