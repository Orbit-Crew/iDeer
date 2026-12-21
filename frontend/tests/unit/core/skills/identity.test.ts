import { describe, expect, it } from "vitest";

import {
  resolveSkill,
  resolveSkills,
  skillIdentityKey,
  skillInvocationName,
  skillMatchesReference,
  type ResolveSkillOptions,
  type SkillIdentity,
  type SkillIdentityField,
} from "@/core/skills/identity";
import type { Skill } from "@/core/skills/type";

const DEEP_RESEARCH_ID = "11111111-1111-5111-8111-111111111111";
const DATA_ANALYSIS_ID = "22222222-2222-5222-8222-222222222222";
const DISABLED_ID = "33333333-3333-5333-8333-333333333333";

type MinimalSkill = SkillIdentity & { enabled?: boolean };

function makeSkill(overrides: Partial<MinimalSkill> = {}): MinimalSkill {
  return {
    resource_id: DEEP_RESEARCH_ID,
    slug: "deep-research",
    name: "深度研究",
    enabled: true,
    ...overrides,
  };
}

const deepResearch = makeSkill();
const dataAnalysis = makeSkill({
  resource_id: DATA_ANALYSIS_ID,
  slug: "data-analysis",
  name: "数据分析",
});
const disabledSkill = makeSkill({
  resource_id: DISABLED_ID,
  slug: "disabled-skill",
  name: "停用技能",
  enabled: false,
});

const EMPTY_REFERENCES: Array<string | null | undefined> = [
  null,
  undefined,
  "",
  "   ",
  "unknown",
];

describe("exported types", () => {
  it("accepts typed fields and options", () => {
    const fields: readonly SkillIdentityField[] = ["slug", "name"];
    const options: ResolveSkillOptions = { fields, enabledOnly: true };
    const identity: SkillIdentity = deepResearch;

    expect(resolveSkill([identity], "deep-research", options)).toBe(
      deepResearch,
    );
  });
});

describe("resolveSkill", () => {
  const catalog = [deepResearch, dataAnalysis, disabledSkill];

  it("matches each identity field of a differentiated catalog", () => {
    expect(resolveSkill(catalog, DEEP_RESEARCH_ID)).toBe(deepResearch);
    expect(resolveSkill(catalog, "deep-research")).toBe(deepResearch);
    expect(resolveSkill(catalog, "深度研究")).toBe(deepResearch);
    expect(resolveSkill(catalog, DATA_ANALYSIS_ID)).toBe(dataAnalysis);
    expect(resolveSkill(catalog, "data-analysis")).toBe(dataAnalysis);
    expect(resolveSkill(catalog, "数据分析")).toBe(dataAnalysis);
  });

  it("trims and lowercases both references and skill fields", () => {
    const padded = [
      makeSkill({
        resource_id: `  ${DEEP_RESEARCH_ID}  `,
        slug: "  Deep-Research  ",
        name: "  深度研究  ",
      }),
    ];

    expect(resolveSkill(padded, `  ${DEEP_RESEARCH_ID}  `)).toBe(padded[0]);
    expect(resolveSkill(padded, "  DEEP-RESEARCH  ")).toBe(padded[0]);
    expect(resolveSkill(padded, "Deep-Research")).toBe(padded[0]);
    expect(resolveSkill(padded, " 深度研究 ")).toBe(padded[0]);
  });

  it("returns null for null, undefined, blank, and unknown references", () => {
    for (const reference of EMPTY_REFERENCES) {
      expect(resolveSkill(catalog, reference)).toBeNull();
    }
  });

  it("prefers an earlier identity field over catalog order", () => {
    const nameHit = makeSkill({
      resource_id: undefined,
      slug: "name-hit",
      name: "deep-research",
    });
    const slugHit = makeSkill({
      resource_id: undefined,
      slug: "deep-research",
      name: "其他技能",
    });

    expect(resolveSkill([nameHit, slugHit], "deep-research")).toBe(slugHit);

    const slugOnly = makeSkill({
      resource_id: undefined,
      slug: "shared",
      name: "slug-hit",
    });
    const idHit = makeSkill({
      resource_id: "shared",
      slug: "other-slug",
      name: "id-hit",
    });

    expect(resolveSkill([slugOnly, idHit], "shared")).toBe(idHit);
  });

  it("returns the first catalog match within the same field layer", () => {
    const first = makeSkill({
      resource_id: undefined,
      slug: "first-slug",
      name: "重名",
    });
    const second = makeSkill({
      resource_id: undefined,
      slug: "second-slug",
      name: "重名",
    });

    expect(resolveSkill([first, second], "重名")).toBe(first);
  });

  it("honors an explicit fields order and excludes other fields", () => {
    expect(
      resolveSkill([deepResearch], DEEP_RESEARCH_ID, {
        fields: ["slug", "name"],
      }),
    ).toBeNull();

    const nameHit = makeSkill({
      resource_id: undefined,
      slug: "name-hit",
      name: "shared",
    });
    const slugHit = makeSkill({
      resource_id: undefined,
      slug: "shared",
      name: "名称",
    });

    expect(
      resolveSkill([nameHit, slugHit], "shared", { fields: ["slug", "name"] }),
    ).toBe(slugHit);
  });

  it("includes disabled skills by default", () => {
    expect(resolveSkill([disabledSkill], "disabled-skill")).toBe(disabledSkill);
  });

  it("skips disabled skills and lets enabled candidates win when enabledOnly is true", () => {
    expect(
      resolveSkill([disabledSkill], "disabled-skill", { enabledOnly: true }),
    ).toBeNull();

    const disabledFirst = makeSkill({
      resource_id: undefined,
      slug: "shared",
      name: "停用",
      enabled: false,
    });
    const enabledSecond = makeSkill({
      resource_id: undefined,
      slug: "shared",
      name: "启用",
      enabled: true,
    });

    expect(resolveSkill([disabledFirst, enabledSecond], "shared")).toBe(
      disabledFirst,
    );
    expect(
      resolveSkill([disabledFirst, enabledSecond], "shared", {
        enabledOnly: true,
      }),
    ).toBe(enabledSecond);
  });

  it("requires an explicit enabled flag when enabledOnly is true", () => {
    const omitted: MinimalSkill = {
      resource_id: undefined,
      slug: "omitted",
      name: "未标记",
    };

    expect(
      resolveSkill([omitted], "omitted", { enabledOnly: true }),
    ).toBeNull();
  });

  it("is safe for prototype keys and never resolves a raw string", () => {
    for (const reference of [
      "constructor",
      "__proto__",
      "toString",
      "hasOwnProperty",
    ]) {
      expect(resolveSkill([deepResearch, dataAnalysis], reference)).toBeNull();
      expect(skillMatchesReference(deepResearch, reference)).toBe(false);
    }

    const literal = makeSkill({
      resource_id: undefined,
      slug: "__proto__",
      name: "constructor",
    });

    expect(resolveSkill([literal], "constructor")).toBe(literal);
    expect(resolveSkill([literal], "__PROTO__")).toBe(literal);
  });

  it("accepts full Skill records and minimal identity records", () => {
    const fullSkill: Skill = {
      resource_id: DEEP_RESEARCH_ID,
      slug: "deep-research",
      name: "深度研究",
      description: "description",
      category: "public",
      license: "MIT",
      enabled: true,
      editable: true,
    };

    expect(resolveSkill([fullSkill], "deep-research")).toBe(fullSkill);

    const minimal = { name: "only-name" };
    expect(resolveSkill([minimal], "ONLY-NAME")).toEqual(minimal);
  });
});

describe("resolveSkills", () => {
  const catalog = [deepResearch, dataAnalysis, disabledSkill];

  it("returns an empty array for null, undefined, or empty reference lists", () => {
    expect(resolveSkills(catalog, null)).toEqual([]);
    expect(resolveSkills(catalog, undefined)).toEqual([]);
    expect(resolveSkills(catalog, [])).toEqual([]);
  });

  it("drops unknown references and preserves reference order and original objects", () => {
    const resolved = resolveSkills(catalog, [
      "data-analysis",
      "missing",
      DEEP_RESEARCH_ID,
      null,
      "  ",
    ]);

    expect(resolved).toHaveLength(2);
    expect(resolved[0]).toBe(dataAnalysis);
    expect(resolved[1]).toBe(deepResearch);
  });

  it("deduplicates the same skill referenced through different identity fields", () => {
    const resolved = resolveSkills(catalog, [
      DEEP_RESEARCH_ID,
      "deep-research",
      "深度研究",
      " DEEP-RESEARCH ",
      "deep-research",
    ]);

    expect(resolved).toHaveLength(1);
    expect(resolved[0]).toBe(deepResearch);
  });

  it("passes resolve options through to each reference", () => {
    expect(
      resolveSkills([disabledSkill], ["disabled-skill", "停用技能"], {
        enabledOnly: true,
      }),
    ).toEqual([]);
    expect(
      resolveSkills(catalog, [DEEP_RESEARCH_ID, "deep-research"], {
        fields: ["slug", "name"],
      }),
    ).toEqual([deepResearch]);
    expect(resolveSkills(catalog, ["深度研究", "数据分析"])).toEqual([
      deepResearch,
      dataAnalysis,
    ]);
  });

  it("keeps prototype-like references from inventing results or duplicates", () => {
    const literal = makeSkill({
      resource_id: undefined,
      slug: "__proto__",
      name: "constructor",
    });
    const resolved = resolveSkills(
      [deepResearch, literal],
      ["__proto__", "constructor", "toString", "CONSTRUCTOR"],
    );

    expect(resolved).toHaveLength(1);
    expect(resolved[0]).toBe(literal);
  });
});

describe("skillMatchesReference", () => {
  it("matches any identity field case-insensitively with trimming", () => {
    expect(skillMatchesReference(deepResearch, DEEP_RESEARCH_ID)).toBe(true);
    expect(
      skillMatchesReference(
        deepResearch,
        ` ${DEEP_RESEARCH_ID.toUpperCase()} `,
      ),
    ).toBe(true);
    expect(skillMatchesReference(deepResearch, "  Deep-Research  ")).toBe(true);
    expect(skillMatchesReference(deepResearch, " 深度研究 ")).toBe(true);
  });

  it("returns false for null, undefined, blank, and unknown references", () => {
    for (const reference of EMPTY_REFERENCES) {
      expect(skillMatchesReference(deepResearch, reference)).toBe(false);
    }
  });

  it("ignores enabled so disabled skills still match", () => {
    expect(skillMatchesReference(disabledSkill, "disabled-skill")).toBe(true);
    expect(skillMatchesReference(disabledSkill, "停用技能")).toBe(true);
  });

  it("uses the same fields option as the resolver", () => {
    expect(
      skillMatchesReference(deepResearch, DEEP_RESEARCH_ID, {
        fields: ["slug", "name"],
      }),
    ).toBe(false);
    expect(
      skillMatchesReference(deepResearch, "深度研究", { fields: ["name"] }),
    ).toBe(true);
    expect(
      skillMatchesReference(deepResearch, "deep-research", {
        fields: ["name"],
      }),
    ).toBe(false);
  });

  it("trims and lowercases skill fields on both sides", () => {
    const padded = makeSkill({
      resource_id: ` ${DEEP_RESEARCH_ID} `,
      slug: " Deep-Research ",
      name: " 深度研究 ",
    });

    expect(skillMatchesReference(padded, "deep-research")).toBe(true);
    expect(skillMatchesReference(padded, DEEP_RESEARCH_ID)).toBe(true);
    expect(skillMatchesReference(padded, " 深度研究 ")).toBe(true);
  });
});

describe("skillInvocationName", () => {
  it("prefers the trimmed slug", () => {
    expect(
      skillInvocationName(
        makeSkill({ slug: "  Deep-Research  ", name: "深度研究" }),
      ),
    ).toBe("Deep-Research");
  });

  it("falls back to the trimmed name when slug is missing or blank", () => {
    expect(skillInvocationName({ name: " 深度研究 " })).toBe("深度研究");
    expect(skillInvocationName({ slug: "   ", name: " 深度研究 " })).toBe(
      "深度研究",
    );
  });

  it("preserves case and returns an empty string when both fields are blank", () => {
    expect(
      skillInvocationName({ slug: "Data-Analysis", name: "数据分析" }),
    ).toBe("Data-Analysis");
    expect(skillInvocationName({ slug: " ", name: " " })).toBe("");
    expect(skillInvocationName({ name: "" })).toBe("");
  });
});

describe("skillIdentityKey", () => {
  it("prefers resource_id, then slug, then name while preserving case and trimming", () => {
    expect(
      skillIdentityKey({
        resource_id: "  UUID-1 ",
        slug: "Slug-1",
        name: "名称",
      }),
    ).toBe("UUID-1");
    expect(skillIdentityKey({ slug: " Slug-1 ", name: "名称" })).toBe("Slug-1");
    expect(skillIdentityKey({ name: " 名称 " })).toBe("名称");
  });

  it("skips blank higher-priority fields", () => {
    expect(
      skillIdentityKey({ resource_id: "  ", slug: "Slug-1", name: "名称" }),
    ).toBe("Slug-1");
    expect(skillIdentityKey({ resource_id: "", slug: " ", name: "名称" })).toBe(
      "名称",
    );
  });

  it("returns an empty string when no field has text", () => {
    expect(skillIdentityKey({ resource_id: " ", slug: "", name: "  " })).toBe(
      "",
    );
  });
});
