import { describe, expect, it } from "vitest";

import {
  resolveSkill,
  resolveSkills,
  skillIdentityKey,
  skillInvocationName,
  skillMatchesReference,
  type SkillIdentity,
} from "@/core/skills/identity";

// Item 44 regression lock: deterministic resolution of cross-field identity
// collisions in the Skill catalog. Every assertion here pins the ACTUAL
// behavior of `frontend/src/core/skills/identity.ts` at develop tip
// 3741b7a1c (post PR #227); the prose contract is docs/identity-resolution.md.
// If a test fails, either the resolver behavior changed (update the doc in
// the same PR) or the test drifted (restore the pinned behavior).

type MinimalSkill = SkillIdentity & { enabled?: boolean };

function makeSkill(overrides: Partial<MinimalSkill> = {}): MinimalSkill {
  return {
    resource_id: undefined,
    slug: undefined,
    name: "unnamed",
    enabled: true,
    ...overrides,
  };
}

describe("cross-field collision: one skill's name equals another skill's slug", () => {
  const slugBearing = makeSkill({
    resource_id: "rid-a",
    slug: "shared",
    name: "Slug side",
  });
  const nameBearing = makeSkill({
    resource_id: "rid-b",
    slug: "distinct",
    name: "shared",
  });

  it("matches the reference on both records at the predicate level", () => {
    expect(skillMatchesReference(slugBearing, "shared")).toBe(true);
    expect(skillMatchesReference(nameBearing, "shared")).toBe(true);
  });

  it("resolves the slug-layer record regardless of catalog order", () => {
    // The resolver scans whole field layers: every slug match is found before
    // any name match, so the slug-bearing record wins even when the
    // name-bearing record sits earlier in the catalog.
    expect(resolveSkill([slugBearing, nameBearing], "shared")).toBe(
      slugBearing,
    );
    expect(resolveSkill([nameBearing, slugBearing], "shared")).toBe(
      slugBearing,
    );
  });
});

describe("cross-field collision: one skill's slug equals another skill's resource_id", () => {
  const idBearing = makeSkill({
    resource_id: "shared-key",
    slug: "id-side",
    name: "ID side",
  });
  const slugBearing = makeSkill({
    resource_id: "other-id",
    slug: "shared-key",
    name: "Slug side",
  });

  it("resolves on the resource_id layer regardless of catalog order", () => {
    expect(resolveSkill([idBearing, slugBearing], "shared-key")).toBe(
      idBearing,
    );
    expect(resolveSkill([slugBearing, idBearing], "shared-key")).toBe(
      idBearing,
    );
  });

  it("breaks same-field ties by catalog order", () => {
    const firstId = makeSkill({
      resource_id: "dup-key",
      slug: "first",
      name: "First record",
    });
    const secondId = makeSkill({
      resource_id: "dup-key",
      slug: "second",
      name: "Second record",
    });

    expect(resolveSkill([firstId, secondId], "dup-key")).toBe(firstId);
    expect(resolveSkill([secondId, firstId], "dup-key")).toBe(secondId);
  });
});

describe("extreme collision: one record's slug equals its own resource_id", () => {
  const twin = makeSkill({
    resource_id: "SAME-VALUE",
    slug: "SAME-VALUE",
    name: "Twin record",
  });

  it("resolves the record deterministically", () => {
    expect(resolveSkill([twin], "SAME-VALUE")).toBe(twin);
    expect(resolveSkill([twin], " same-value ")).toBe(twin);
  });

  it("keeps the canonical key and invocation name on the shared value", () => {
    expect(skillIdentityKey(twin)).toBe("SAME-VALUE");
    expect(skillInvocationName(twin)).toBe("SAME-VALUE");
    expect(skillMatchesReference(twin, "SAME-VALUE")).toBe(true);
  });

  it("resolves a cross-record reference onto the resource_id-bearing record", () => {
    const idSide = makeSkill({ resource_id: "X", slug: "x", name: "ID side" });
    const slugSide = makeSkill({
      resource_id: "Y",
      slug: "X",
      name: "Slug side",
    });

    expect(resolveSkill([idSide, slugSide], "X")).toBe(idSide);
    expect(resolveSkill([slugSide, idSide], "X")).toBe(idSide);
  });
});

describe("cross-field collision with case and whitespace differences", () => {
  const slugUpper = makeSkill({
    resource_id: "rid-1",
    slug: "Deep-Research",
    name: "Slug side",
  });
  const nameLower = makeSkill({
    resource_id: "rid-2",
    slug: "other-slug",
    name: "deep-research",
  });

  it("normalizes both sides before comparing, so the slug layer still wins", () => {
    expect(resolveSkill([slugUpper, nameLower], "DEEP-RESEARCH")).toBe(
      slugUpper,
    );
    expect(resolveSkill([nameLower, slugUpper], "deep-research")).toBe(
      slugUpper,
    );
    expect(resolveSkill([nameLower, slugUpper], "  Deep-Research ")).toBe(
      slugUpper,
    );
  });

  it("matches padded fields through trimming on both sides", () => {
    const padded = makeSkill({
      resource_id: undefined,
      slug: "  Padded  ",
      name: "Padded side",
    });
    const namePad = makeSkill({
      resource_id: undefined,
      slug: "other",
      name: "PADDED",
    });

    expect(resolveSkill([padded, namePad], " padded ")).toBe(padded);
    expect(resolveSkill([namePad, padded], "PADDED")).toBe(padded);
  });
});

describe("enabledOnly interacts with field layering", () => {
  const disabledSlug = makeSkill({
    resource_id: "rid-1",
    slug: "shared",
    name: "Disabled slug side",
    enabled: false,
  });
  const enabledName = makeSkill({
    resource_id: "rid-2",
    slug: "other",
    name: "shared",
    enabled: true,
  });

  it("lets a disabled slug-layer record win by default", () => {
    expect(resolveSkill([disabledSlug, enabledName], "shared")).toBe(
      disabledSlug,
    );
  });

  it("filters disabled records before layering, so the enabled name-layer record wins", () => {
    expect(
      resolveSkill([disabledSlug, enabledName], "shared", {
        enabledOnly: true,
      }),
    ).toBe(enabledName);
    expect(
      resolveSkill([enabledName, disabledSlug], "shared", {
        enabledOnly: true,
      }),
    ).toBe(enabledName);
  });
});

describe("blank identity fields never answer a reference", () => {
  const blankFields = makeSkill({
    resource_id: "   ",
    slug: "",
    name: "Blank fields",
  });

  it("returns null for nullish and blank references", () => {
    for (const reference of [null, undefined, "", "   ", "\t"]) {
      expect(resolveSkill([blankFields], reference)).toBeNull();
    }
  });

  it("keeps the non-blank name resolvable", () => {
    expect(resolveSkill([blankFields], "blank fields")).toBe(blankFields);
  });
});

describe("resolveSkills deduplication under cross-field resolution", () => {
  const first = makeSkill({ resource_id: "RID", slug: "s1", name: "n1" });
  const second = makeSkill({ resource_id: "RID", slug: "s2", name: "n2" });
  const distinct = makeSkill({
    resource_id: "RID-2",
    slug: "s3",
    name: "n3",
  });

  it("collapses references that resolve to records sharing a canonical key", () => {
    // "RID" hits `first` on the resource_id layer; "s2" hits `second` on the
    // slug layer. Both records share the canonical key "RID", so the
    // first-seen record survives deduplication.
    expect(resolveSkills([first, second], ["RID", "s2"])).toEqual([first]);
  });

  it("keeps distinct canonical keys in reference order", () => {
    expect(resolveSkills([first, distinct], ["s3", "RID"])).toEqual([
      distinct,
      first,
    ]);
  });
});

describe("round trip in a collision-free catalog", () => {
  const catalog = [
    makeSkill({
      resource_id: "11111111-1111-5111-8111-111111111111",
      slug: "deep-research",
      name: "深度研究",
    }),
    makeSkill({
      resource_id: "22222222-2222-5222-8222-222222222222",
      slug: "data-analysis",
      name: "数据分析",
    }),
    makeSkill({
      resource_id: undefined,
      slug: "quick-note",
      name: "Quick Note",
    }),
  ];

  it("resolves every skill's invocation name back to that skill", () => {
    for (const skill of catalog) {
      const invocation = skillInvocationName(skill);
      expect(resolveSkill(catalog, invocation)).toBe(skill);
      expect(resolveSkill(catalog, invocation, { enabledOnly: true })).toBe(
        skill,
      );
      expect(skillMatchesReference(skill, invocation)).toBe(true);
    }
  });
});
