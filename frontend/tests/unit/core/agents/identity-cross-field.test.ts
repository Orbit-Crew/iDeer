import { describe, expect, it } from "vitest";

import {
  agentInvocationName,
  agentMatchesReference,
  resolveAgent,
  resolveAgentByInvocation,
  type AgentIdentity,
} from "@/core/agents/identity";

// Item 44 regression lock: cross-field identity collisions on the Agent side.
// The Agent identity module (consolidated by PR #227) deliberately differs
// from the Skill resolver: verbatim comparison (no trim, no case fold) and a
// record-first catalog scan. Every assertion here pins that ACTUAL behavior at
// develop tip 3741b7a1c; the prose contract is docs/identity-resolution.md.
// Base semantics live in identity.test.ts; this file only adds the
// collision-focused cases.

type MinimalAgent = AgentIdentity;

function makeAgent(overrides: Partial<MinimalAgent> = {}): MinimalAgent {
  return {
    resource_id: undefined,
    slug: undefined,
    name: "unnamed",
    ...overrides,
  };
}

describe("cross-field collision: mixed invocation forms share one reference", () => {
  const nameForm = makeAgent({ resource_id: "rid-name", name: "shared" });
  const slugForm = makeAgent({
    resource_id: "rid-slug",
    slug: "shared",
    name: "Slug side",
  });

  it("composes both records onto the same invocation identity", () => {
    // The name-bearing record reaches the shared value through the `slug ??
    // name` fallback; the slug-bearing record through its slug.
    expect(agentInvocationName(nameForm)).toBe("shared");
    expect(agentInvocationName(slugForm)).toBe("shared");
  });

  it("resolves mixed-form invocation collisions by catalog order", () => {
    // The invocation resolver has no field layering: the first record whose
    // composed identity equals the reference wins, whatever field carried it.
    expect(resolveAgentByInvocation([nameForm, slugForm], "shared")).toBe(
      nameForm,
    );
    expect(resolveAgentByInvocation([slugForm, nameForm], "shared")).toBe(
      slugForm,
    );
  });
});

describe("cross-field collision: the any-field resolver is record-first", () => {
  const idBearing = makeAgent({
    resource_id: "SHARED",
    slug: "id-side",
    name: "ID side",
  });
  const slugBearing = makeAgent({
    resource_id: "other-id",
    slug: "SHARED",
    name: "Slug side",
  });

  it("lets catalog order decide across resource_id and slug layers", () => {
    // Unlike the Skill resolver's field-layered priority, the Agent catalog
    // resolver returns the first record carrying the reference on ANY field.
    expect(resolveAgent([idBearing, slugBearing], "SHARED")).toBe(idBearing);
    expect(resolveAgent([slugBearing, idBearing], "SHARED")).toBe(slugBearing);
  });

  it("matches exactly: no trim and no case folding across fields", () => {
    expect(resolveAgent([idBearing], " shared ")).toBeUndefined();
    expect(resolveAgent([idBearing], "shared")).toBeUndefined();
    expect(resolveAgent([slugBearing], "shared")).toBeUndefined();
    expect(agentMatchesReference(idBearing, "SHARED")).toBe(true);
    expect(agentMatchesReference(slugBearing, "SHARED")).toBe(true);
  });
});

describe("extreme collision: one record's slug equals its own resource_id", () => {
  const twin = makeAgent({
    resource_id: "TWIN-VALUE",
    slug: "TWIN-VALUE",
    name: "Twin record",
  });

  it("resolves deterministically on both resolver paths", () => {
    expect(agentInvocationName(twin)).toBe("TWIN-VALUE");
    expect(resolveAgentByInvocation([twin], "TWIN-VALUE")).toBe(twin);
    expect(resolveAgent([twin], "TWIN-VALUE")).toBe(twin);
  });
});
