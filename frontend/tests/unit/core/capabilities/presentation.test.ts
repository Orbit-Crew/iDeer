import { describe, expect, it } from "@rstest/core";

import {
  capabilitySearchText,
  presentAgent,
  presentSkill,
} from "@/core/capabilities/presentation";

type SkillInput = Parameters<typeof presentSkill>[0];
type AgentInput = Parameters<typeof presentAgent>[0];

// Fixtures use the canonical shape: a Chinese display_name with an English slug
// so slug-keyed lookup cannot pass by accident.
function skill(overrides: Partial<SkillInput> = {}): SkillInput {
  return {
    slug: "academic-paper-review",
    name: "学术论文评审",
    description: "Source skill description",
    category: "public",
    ...overrides,
  };
}

function agent(overrides: Partial<AgentInput> = {}): AgentInput {
  return {
    slug: "fault-zeroing",
    name: "fault-zeroing",
    display_name: "故障归零专家",
    description: "Source agent description",
    provenance: "bundled",
    ...overrides,
  };
}

describe("presentSkill", () => {
  it("matches curated zh-CN copy by slug even when name is a Chinese display name", () => {
    const presented = presentSkill(skill(), "zh-CN");

    expect(presented.title).toBe("学术论文审阅");
    expect(presented.description).toBe(
      "评审上传的论文 PDF，检查方法、贡献、文献定位并生成结构化审稿意见。",
    );
    expect(presented.icon).toBeDefined();
  });

  it("uses RESOURCE_SUMMARIES copy for overlapping slugs and keeps skill-reviewer copy", () => {
    const deepResearch = presentSkill(
      skill({
        slug: "deep-research",
        name: "深度研究",
        description: "Raw trigger description",
      }),
      "zh-CN",
    );
    expect(deepResearch.description).toBe(
      "围绕一个问题开展多角度联网研究，整理高可信来源和证据链。",
    );

    const skillReviewer = presentSkill(
      skill({
        slug: "skill-reviewer",
        name: "技能审阅",
        description: "Raw trigger description",
      }),
      "zh-CN",
    );
    expect(skillReviewer.title).toBe("技能审阅");
    expect(skillReviewer.description).toBe(
      "检查技能包的质量与潜在问题，给出可执行的改进建议。",
    );
    expect(skillReviewer.icon).toBeDefined();
  });

  it("ignores zh-CN curated copy for en-US and keeps the icon locale-agnostic", () => {
    const source = skill({
      slug: "academic-paper-review",
      name: "学术论文评审",
      description: "English source description",
    });
    const presented = presentSkill(source, "en-US");

    expect(presented.title).toBe("academic-paper-review");
    expect(presented.description).toBe("English source description");
    expect(presented.icon).toBeDefined();
  });

  it("uses a non-Chinese title fallback for en-US and keeps canonical names for zh-CN", () => {
    const chineseName = skill({
      slug: "uncurated-skill",
      name: "未收录技能",
      description: "Source description",
    });
    expect(presentSkill(chineseName, "zh-CN").title).toBe("未收录技能");
    expect(presentSkill(chineseName, "en-US").title).toBe("uncurated-skill");

    const englishName = skill({
      slug: "custom-english-skill",
      name: "My English Skill",
      description: "Source description",
      category: "custom",
    });
    expect(presentSkill(englishName, "en-US").title).toBe("My English Skill");
    expect(presentSkill(englishName, "zh-CN").title).toBe("My English Skill");

    const slugOnly = skill({
      slug: "slug-only-skill",
      name: "   ",
      description: "Source description",
    });
    expect(presentSkill(slugOnly, "en-US").title).toBe("slug-only-skill");
  });

  it("prefers description_zh for zh-CN and description for en-US", () => {
    const source = skill({
      slug: "uncurated-skill",
      name: "未收录技能",
      description: "English description",
      description_zh: "中文简介",
    });

    expect(presentSkill(source, "zh-CN").description).toBe("中文简介");
    expect(presentSkill(source, "en-US").description).toBe(
      "English description",
    );
  });

  it("treats blank description_zh as missing and falls back by locale", () => {
    expect(
      presentSkill(
        skill({
          slug: "uncurated-skill",
          name: "未收录技能",
          description: "English description",
          description_zh: "   ",
        }),
        "zh-CN",
      ).description,
    ).toBe("English description");

    expect(
      presentSkill(
        skill({
          slug: "uncurated-skill",
          name: "未收录技能",
          description: "   ",
          description_zh: "中文简介",
        }),
        "en-US",
      ).description,
    ).toBe("中文简介");

    expect(
      presentSkill(
        skill({
          slug: "uncurated-skill",
          name: "未收录技能",
          description: "  ",
          description_zh: "",
        }),
        "zh-CN",
      ).description,
    ).toBe("");
  });

  it.each(["custom", "integrations", "legacy"])(
    "does not apply curated copy to %s skills with a curated slug",
    (category) => {
      const source = skill({ category });
      expect(presentSkill(source, "zh-CN")).toEqual({
        title: source.name,
        description: source.description,
        icon: undefined,
      });
    },
  );

  it("falls back to source metadata for uncurated slugs", () => {
    const source = skill({
      slug: "new-public-skill",
      name: "新技能",
      description: "New public skill description",
    });
    expect(presentSkill(source, "zh-CN")).toEqual({
      title: "新技能",
      description: "New public skill description",
      icon: undefined,
    });
  });

  it.each(["constructor", "toString", "__proto__"])(
    "does not hit prototype keys for %s",
    (name) => {
      const source = skill({
        slug: undefined,
        name,
        description: "Prototype-named skill",
      });
      expect(presentSkill(source, "zh-CN")).toEqual({
        title: name,
        description: "Prototype-named skill",
        icon: undefined,
      });
    },
  );

  it("looks up curated copy by name when slug is absent or blank", () => {
    const withoutSlug = skill({
      slug: undefined,
      name: "deep-research",
      description: "Raw description",
    });
    expect(presentSkill(withoutSlug, "zh-CN").title).toBe("深度研究");

    const blankSlug = skill({
      slug: "   ",
      name: "deep-research",
      description: "Raw description",
    });
    expect(presentSkill(blankSlug, "zh-CN").title).toBe("深度研究");
  });

  it("handles blank slug and name fields when falling back", () => {
    const blankName = skill({
      slug: "some-public-skill",
      name: "   ",
      description: "",
    });
    expect(presentSkill(blankName, "zh-CN")).toEqual({
      title: "some-public-skill",
      description: "",
      icon: undefined,
    });

    const allBlank = skill({
      slug: " ",
      name: "",
      description: "   ",
    });
    expect(presentSkill(allBlank, "zh-CN")).toEqual({
      title: "",
      description: "",
      icon: undefined,
    });
  });

  it("does not mutate a frozen source skill", () => {
    const source = Object.freeze(
      skill({
        slug: "deep-research",
        name: "深度研究",
        description: "Current description from the skill manifest.",
      }),
    );
    const presented = presentSkill(source, "zh-CN");

    expect(presented.title).toBe("深度研究");
    expect(presented.description).not.toBe(source.description);
    expect(source.description).toBe(
      "Current description from the skill manifest.",
    );
  });
});

describe("presentAgent", () => {
  it("uses canonical display_name as title and curated zh-CN description", () => {
    const presented = presentAgent(agent(), "zh-CN");

    expect(presented.title).toBe("故障归零专家");
    expect(presented.description).toBe(
      "根据资料建立故障树、评估底事件和证据链，生成可审查的归零报告。",
    );
    expect(presented.icon).toBeUndefined();
  });

  it("does not consume curated skill title or icon for an agent", () => {
    const presented = presentAgent(
      agent({
        slug: "data-analysis",
        name: "data-analysis",
        display_name: "数据分析助手",
        description: "Source agent description",
      }),
      "zh-CN",
    );

    expect(presented.title).toBe("数据分析助手");
    expect(presented.description).toBe(
      "读取 Excel 或 CSV，完成清洗、统计、透视、关联分析并输出可复用结果。",
    );
    expect(presented.icon).toBeUndefined();
  });

  it("falls back from blank display_name to name and then slug", () => {
    expect(
      presentAgent(
        agent({ display_name: "   ", name: "故障归零专家" }),
        "zh-CN",
      ).title,
    ).toBe("故障归零专家");
    expect(
      presentAgent(agent({ display_name: null, name: "   " }), "zh-CN").title,
    ).toBe("fault-zeroing");
    expect(
      presentAgent(agent({ display_name: "", name: " ", slug: "  " }), "zh-CN")
        .title,
    ).toBe("");
  });

  it("applies curated copy by bundled origin, independent of can_modify", () => {
    // Bundled agents keep curated copy for every viewer — including owners
    // who can modify them (the old can_modify gate dropped it there).
    expect(
      presentAgent(agent({ can_modify: false }), "zh-CN").description,
    ).toContain("故障树");
    expect(
      presentAgent(agent({ can_modify: undefined }), "zh-CN").description,
    ).toContain("故障树");
    expect(
      presentAgent(agent({ can_modify: true }), "zh-CN").description,
    ).toContain("故障树");

    // User-created agents never get curated copy, even when read-only.
    const userOwned = presentAgent(
      agent({
        provenance: "user",
        can_modify: false,
        description: "User agent description",
      }),
      "zh-CN",
    );
    expect(userOwned.description).toBe("User agent description");

    // Missing origin does not unlock curated copy either.
    const unknownOrigin = presentAgent(
      agent({
        provenance: undefined,
        can_modify: false,
        description: "Unknown origin agent description",
      }),
      "zh-CN",
    );
    expect(unknownOrigin.description).toBe("Unknown origin agent description");
  });

  it("ignores curated copy for en-US and falls back to source description", () => {
    const source = agent({
      description: "English agent description",
    });
    const presented = presentAgent(source, "en-US");

    expect(presented.title).toBe("故障归零专家");
    expect(presented.description).toBe("English agent description");
    expect(presented.icon).toBeUndefined();
  });

  it("handles uncurated slugs and blank descriptions", () => {
    expect(
      presentAgent(
        agent({
          slug: "new-agent",
          name: "new-agent",
          display_name: "新专家",
          description: "Agent source description",
        }),
        "zh-CN",
      ),
    ).toEqual({
      title: "新专家",
      description: "Agent source description",
      icon: undefined,
    });

    expect(
      presentAgent(
        agent({
          slug: "uncurated-agent",
          name: "uncurated-agent",
          description: "   ",
        }),
        "zh-CN",
      ).description,
    ).toBe("");
  });

  it("does not hit prototype keys", () => {
    const source = agent({
      slug: undefined,
      name: "constructor",
      display_name: "构造器",
      description: "Prototype-named agent",
    });
    expect(presentAgent(source, "zh-CN")).toEqual({
      title: "构造器",
      description: "Prototype-named agent",
      icon: undefined,
    });
  });

  it("does not mutate a frozen source agent", () => {
    const source = Object.freeze(agent());
    const presented = presentAgent(source, "zh-CN");

    expect(presented.description).not.toBe(source.description);
    expect(source.description).toBe("Source agent description");
  });
});

describe("capabilitySearchText", () => {
  it("joins non-blank identities with the presented title and description", () => {
    const presented = {
      title: "学术论文审阅",
      description: "评审上传的论文 PDF",
    };
    expect(
      capabilitySearchText(presented, [
        "academic-paper-review",
        "  ",
        null,
        undefined,
        " 学术论文评审 ",
      ]),
    ).toBe(
      "academic-paper-review 学术论文评审 学术论文审阅 评审上传的论文 PDF",
    );
  });

  it("preserves raw casing and excludes curated-overridden raw descriptions", () => {
    const source = skill({
      slug: "Deep-Research",
      name: "深度研究",
      description: "RAW SOURCE DESCRIPTION",
    });
    const presented = presentSkill(
      { ...source, slug: "deep-research" },
      "zh-CN",
    );
    const searchText = capabilitySearchText(presented, [
      source.slug,
      source.name,
    ]);

    expect(searchText).toContain("Deep-Research");
    expect(searchText).toContain("深度研究");
    expect(searchText).toContain("围绕一个问题开展多角度联网研究");
    expect(searchText).not.toContain("RAW SOURCE DESCRIPTION");
  });

  it("omits blank presented text and identities", () => {
    expect(
      capabilitySearchText({ title: "", description: "" }, ["", "   "]),
    ).toBe("");
  });
});
