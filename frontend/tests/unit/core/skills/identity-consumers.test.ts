import { describe, expect, it } from "vitest";

import {
  resolveSkill,
  resolveSkills,
  skillIdentityKey,
  skillInvocationName,
  skillMatchesReference,
  type SkillIdentity,
} from "@/core/skills/identity";

type CatalogSkill = SkillIdentity & { enabled?: boolean };

const DEEP_RESEARCH_ID = "11111111-1111-5111-8111-111111111111";
const DEEP_RESEARCH = {
  resource_id: DEEP_RESEARCH_ID,
  slug: "deep-research",
  name: "深度研究",
  enabled: true,
} satisfies CatalogSkill;
const DATA_ANALYSIS = {
  resource_id: "22222222-2222-5222-8222-222222222222",
  slug: "data-analysis",
  name: "数据分析",
  enabled: true,
} satisfies CatalogSkill;
const DISABLED = {
  resource_id: "33333333-3333-5333-8333-333333333333",
  slug: "disabled-skill",
  name: "停用技能",
  enabled: false,
} satisfies CatalogSkill;

const catalog: CatalogSkill[] = [DEEP_RESEARCH, DATA_ANALYSIS, DISABLED];
const REFERENCES = [
  DEEP_RESEARCH_ID,
  "deep-research",
  "深度研究",
  " DEEP-RESEARCH ",
];

describe("skill identity API consistency", () => {
  it("resolves the same differentiated skill through every reference form", () => {
    for (const reference of REFERENCES) {
      const resolved = resolveSkill(catalog, reference);

      expect(resolved).toBe(DEEP_RESEARCH);
      expect(skillMatchesReference(DEEP_RESEARCH, reference)).toBe(true);
      expect(resolved && skillInvocationName(resolved)).toBe("deep-research");
      expect(resolved && skillIdentityKey(resolved)).toBe(DEEP_RESEARCH_ID);
    }
  });

  it("deduplicates all reference forms to one resolved skill in first-seen order", () => {
    const resolved = resolveSkills(catalog, [
      ...REFERENCES,
      "data-analysis",
      DEEP_RESEARCH_ID,
    ]);

    expect(resolved).toEqual([DEEP_RESEARCH, DATA_ANALYSIS]);
    expect(resolved[0]).toBe(DEEP_RESEARCH);
    expect(resolved[1]).toBe(DATA_ANALYSIS);
  });

  it("keeps invocation and identity helpers consistent across the catalog", () => {
    expect(skillInvocationName(DEEP_RESEARCH)).toBe("deep-research");
    expect(skillIdentityKey(DEEP_RESEARCH)).toBe(DEEP_RESEARCH_ID);
    expect(skillInvocationName(DATA_ANALYSIS)).toBe("data-analysis");
    expect(skillIdentityKey(DATA_ANALYSIS)).toBe(DATA_ANALYSIS.resource_id);
    expect(resolveSkill(catalog, skillInvocationName(DEEP_RESEARCH))).toBe(
      DEEP_RESEARCH,
    );
    expect(resolveSkill(catalog, skillIdentityKey(DEEP_RESEARCH))).toBe(
      DEEP_RESEARCH,
    );
    expect(
      skillMatchesReference(DATA_ANALYSIS, skillInvocationName(DATA_ANALYSIS)),
    ).toBe(true);
    expect(
      skillMatchesReference(DATA_ANALYSIS, skillIdentityKey(DATA_ANALYSIS)),
    ).toBe(true);
  });

  it("excludes disabled skills when consumers opt into enabledOnly", () => {
    expect(
      resolveSkill(catalog, "disabled-skill", { enabledOnly: true }),
    ).toBeNull();
    expect(
      resolveSkills(catalog, ["disabled-skill", "停用技能"], {
        enabledOnly: true,
      }),
    ).toEqual([]);
    expect(
      resolveSkills(catalog, [skillIdentityKey(DISABLED)], {
        enabledOnly: true,
      }),
    ).toEqual([]);
  });
});
