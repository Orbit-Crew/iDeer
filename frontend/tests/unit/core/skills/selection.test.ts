import { describe, expect, it } from "vitest";

import {
  clearSelection,
  fromDraft,
  matchSkills,
  offerableSkills,
  select,
  selectedSkillName,
  submitTextFor,
  type SkillSuggestion,
} from "@/core/skills/selection";
import { RESERVED_SLASH_SKILL_NAMES } from "@/core/skills/slash";
import type { Skill } from "@/core/skills/type";

function makeSkill(name: string, overrides: Partial<Skill> = {}): Skill {
  return {
    name,
    description: `${name} description`,
    category: "public",
    license: "",
    enabled: true,
    editable: true,
    ...overrides,
  };
}

describe("offerableSkills", () => {
  it("keeps the whole catalog when no allowlist is set (inherit)", () => {
    const skills = [makeSkill("research"), makeSkill("writer")];

    expect(offerableSkills(skills, undefined)).toEqual(skills);
  });

  it("treats an empty allowlist as no skills available", () => {
    expect(offerableSkills([makeSkill("research")], [])).toEqual([]);
  });

  it("keeps only skills whose name, slug, or resource id is allowed", () => {
    const skills = [
      makeSkill("research"),
      makeSkill("restricted", { slug: "private-research" }),
      makeSkill("officecli", { resource_id: "skill-resource-id" }),
      makeSkill("writer"),
    ];

    expect(
      offerableSkills(skills, [
        "RESEARCH",
        "private-research",
        "skill-resource-id",
      ]).map((skill) => skill.name),
    ).toEqual(["research", "restricted", "officecli"]);
  });

  it("normalizes whitespace and case in the allowlist and catalog fields", () => {
    const skills = [
      makeSkill("restricted", { slug: " Private-Research " }),
      makeSkill("research"),
    ];

    expect(
      offerableSkills(skills, ["  PRIVATE-RESEARCH  "]).map(
        (skill) => skill.name,
      ),
    ).toEqual(["restricted"]);
  });

  it("keeps disabled skills in the offerable set (matching gates enabled separately)", () => {
    const skills = [makeSkill("research", { enabled: false })];

    expect(offerableSkills(skills, ["research"])).toEqual(skills);
  });
});

describe("matchSkills", () => {
  const CATALOG: Skill[] = [
    makeSkill("anthropic-docx", { description: "Word document processing" }),
    makeSkill("skill-creator", { description: "Create new skills" }),
    makeSkill("consulting-analysis", {
      description: "Professional research reports",
    }),
    makeSkill("research", { description: "Deep dive research" }),
    makeSkill("research-pro", {
      description: "Deeper research",
      enabled: false,
    }),
    makeSkill("web-search", { description: "Search the web" }),
  ];
  const builtins: SkillSuggestion[] = [
    {
      name: "goal",
      description: "Set, show, or clear an active goal",
      kind: "builtin",
    },
    { name: "new", description: "Start a new thread", kind: "builtin" },
  ];

  it("matches by name or description, case-insensitively", () => {
    expect(
      matchSkills({ skills: CATALOG, locale: "en-US" }, "research reports").map(
        (suggestion) => suggestion.name,
      ),
    ).toEqual(["consulting-analysis"]);
    const upper = matchSkills(
      { skills: CATALOG, locale: "en-US" },
      "RESEARCH",
    ).map((suggestion) => suggestion.name);
    expect(upper[0]).toBe("research");
    expect(upper).toContain("consulting-analysis");
  });

  it("widens the typing flow: a description match beats no match even when the name misses", () => {
    // Behavior change of the unified matcher: the "/" typing flow previously
    // matched names only; it now shares the overlay's name-or-description rule.
    expect(
      matchSkills(
        {
          skills: [makeSkill("summarizer", { description: "deep research" })],
          locale: "en-US",
        },
        "research",
      ).map((suggestion) => suggestion.name),
    ).toEqual(["summarizer"]);
  });

  it("returns every enabled skill for an empty query", () => {
    expect(matchSkills({ skills: CATALOG, locale: "en-US" }, "")).toHaveLength(
      5,
    );
  });

  it("excludes disabled skills", () => {
    expect(
      matchSkills({ skills: CATALOG, locale: "en-US" }, "research-pro"),
    ).toEqual([]);
  });

  it("ranks startsWith matches ahead of substring matches, stable otherwise", () => {
    const skills = [makeSkill("my-research"), makeSkill("research")];
    expect(
      matchSkills({ skills, locale: "en-US" }, "research").map(
        (suggestion) => suggestion.name,
      ),
    ).toEqual(["research", "my-research"]);
  });

  it("drops skills whose name the slash parsers refuse (shared contract)", () => {
    for (const reserved of RESERVED_SLASH_SKILL_NAMES) {
      const skills = [makeSkill(reserved), makeSkill(`${reserved}-helper`)];
      expect(
        matchSkills({ skills, locale: "en-US" }, reserved).map(
          (suggestion) => suggestion.name,
        ),
      ).toEqual([`${reserved}-helper`]);
    }
  });

  it("reserves extra names (the composer's builtin commands) on top of the contract", () => {
    const skills = [makeSkill("goal"), makeSkill("goal-helper")];

    const result = matchSkills({ skills, builtins, locale: "en-US" }, "goal", [
      "goal",
      "new",
    ]);

    expect(
      result.map((suggestion) => `${suggestion.kind}:${suggestion.name}`),
    ).toEqual(["skill:goal-helper", "builtin:goal"]);
  });

  it("offers only builtin commands when the catalog is empty (denied role)", () => {
    expect(
      matchSkills({ skills: [], builtins, locale: "en-US" }, "").map(
        (suggestion) => suggestion.name,
      ),
    ).toEqual(["goal", "new"]);
    expect(
      matchSkills({ skills: [], builtins, locale: "en-US" }, "deep"),
    ).toEqual([]);
  });

  it("matches builtin commands by name or description and lists them after skills", () => {
    const result = matchSkills(
      {
        skills: [
          makeSkill("goal-helper", { description: "tracks the active goal" }),
        ],
        builtins,
        locale: "en-US",
      },
      "active goal",
    );

    expect(result.map((suggestion) => suggestion.name)).toEqual([
      "goal-helper",
      "goal",
    ]);
  });

  it("caps the combined list when the scope carries a limit", () => {
    const skills = Array.from({ length: 10 }, (_, i) =>
      makeSkill(`skill-${i}`),
    );

    expect(
      matchSkills({ skills, builtins, limit: 6, locale: "en-US" }, ""),
    ).toHaveLength(6);
    expect(matchSkills({ skills, locale: "en-US" }, "")).toHaveLength(10);
  });

  it("returns an empty list when nothing matches", () => {
    expect(matchSkills({ skills: CATALOG, locale: "en-US" }, "zzzzz")).toEqual(
      [],
    );
  });
});

describe("selection state and submission prefix", () => {
  it("select builds the chip state and clear is the null selection", () => {
    const skill = makeSkill("research", { description: "Research a topic" });

    expect(select(skill)).toEqual({
      name: "research",
      description: "Research a topic",
    });
    expect(clearSelection()).toBeNull();
  });

  it("selectedSkillName reads the activated name, null otherwise", () => {
    expect(selectedSkillName(select(makeSkill("research")))).toBe("research");
    expect(selectedSkillName(null)).toBeNull();
  });

  it("submitTextFor produces the `/name ` wire prefix only when a skill is selected", () => {
    expect(submitTextFor("summarize this", "research")).toBe(
      "/research summarize this",
    );
    expect(submitTextFor("summarize this", null)).toBe("summarize this");
  });
});

describe("fromDraft", () => {
  it("restores the chip when the saved skill is enabled and offerable", () => {
    const skills = [makeSkill("research", { description: "Research a topic" })];

    expect(
      fromDraft("research", { text: "topic", skills, locale: "en-US" }),
    ).toEqual({
      text: "topic",
      selected: { name: "research", description: "Research a topic" },
    });
  });

  it("folds the saved skill back into `/name text` when it is no longer offerable", () => {
    expect(
      fromDraft("data-analysis", {
        text: "Analyze the latest results",
        skills: [],
        locale: "en-US",
      }),
    ).toEqual({
      text: "/data-analysis Analyze the latest results",
      selected: null,
    });
  });

  it("folds without a separating space when the draft text is empty", () => {
    expect(
      fromDraft("data-analysis", {
        text: "",
        skills: [],
        locale: "en-US",
      }),
    ).toEqual({
      text: "/data-analysis",
      selected: null,
    });
  });

  it("passes through a draft without a skill", () => {
    expect(
      fromDraft(null, { text: "hello", skills: [], locale: "en-US" }),
    ).toEqual({
      text: "hello",
      selected: null,
    });
  });

  it("degrades a saved skill that is offerable but disabled", () => {
    const skills = [makeSkill("research", { enabled: false })];

    expect(
      fromDraft("research", { text: "topic", skills, locale: "en-US" }),
    ).toEqual({
      text: "/research topic",
      selected: null,
    });
  });
});

describe("presentation-aware matching and selection", () => {
  const deepResearch = makeSkill("深度研究", {
    slug: "deep-research",
    description: "Raw trigger description",
    description_zh: "原始中文简介",
    category: "public",
  });
  const customSkill = makeSkill("我的深度技能", {
    slug: "deep-research",
    description: "Custom trigger text",
    category: "custom",
  });

  it("describes matches with presented copy and uses the invocation name identity", () => {
    const results = matchSkills(
      { skills: [deepResearch], locale: "zh-CN" },
      "证据链",
    );

    expect(results).toEqual([
      {
        name: "deep-research",
        description: "围绕一个问题开展多角度联网研究，整理高可信来源和证据链。",
        kind: "skill",
      },
    ]);
    expect(results[0]?.name).toBe("deep-research");
    expect(submitTextFor("summarize this", results[0]?.name ?? null)).toBe(
      "/deep-research summarize this",
    );
  });

  it("matches presented title and identity but not the replaced source description", () => {
    const scope = { skills: [deepResearch], locale: "zh-CN" as const };

    expect(matchSkills(scope, "深度研究").map((s) => s.name)).toEqual([
      "deep-research",
    ]);
    expect(matchSkills(scope, "deep-research").map((s) => s.name)).toEqual([
      "deep-research",
    ]);
    expect(matchSkills(scope, "Raw trigger")).toEqual([]);
    expect(matchSkills(scope, "原始中文简介")).toEqual([]);
  });

  it("matches a curated title that differs from the raw skill name", () => {
    const paperReview = makeSkill("学术论文评审", {
      slug: "academic-paper-review",
      description: "Raw trigger description",
      category: "public",
    });

    const results = matchSkills(
      { skills: [paperReview], locale: "zh-CN" },
      "审阅",
    );
    expect(results.map((suggestion) => suggestion.name)).toEqual([
      "academic-paper-review",
    ]);
    expect(results[0]?.description).toBe(
      "评审上传的论文 PDF，检查方法、贡献、文献定位并生成结构化审稿意见。",
    );
    expect(
      matchSkills({ skills: [paperReview], locale: "en-US" }, "审阅"),
    ).toEqual([]);
  });

  it("falls back to the source description for en-US and ignores zh-CN curated copy", () => {
    const scope = { skills: [deepResearch], locale: "en-US" as const };

    expect(matchSkills(scope, "Raw trigger").map((s) => s.name)).toEqual([
      "deep-research",
    ]);
    expect(matchSkills(scope, "证据链")).toEqual([]);
    expect(
      matchSkills(scope, "深度研究").map(
        (suggestion) => suggestion.description,
      ),
    ).toEqual(["Raw trigger description"]);
  });

  it("does not apply curated copy to non-public skills", () => {
    expect(
      matchSkills({ skills: [customSkill], locale: "zh-CN" }, "Custom"),
    ).toEqual([
      {
        name: "deep-research",
        description: "Custom trigger text",
        kind: "skill",
      },
    ]);
    expect(
      matchSkills({ skills: [customSkill], locale: "zh-CN" }, "证据链"),
    ).toEqual([]);
  });

  it("keeps prefix ranking and catalog order with presented copy", () => {
    const skills = [
      makeSkill("my-research", { description: "Deep dive research" }),
      makeSkill("research", { description: "Deep dive research" }),
    ];

    expect(
      matchSkills({ skills, locale: "en-US" }, "research").map((s) => s.name),
    ).toEqual(["research", "my-research"]);
  });

  it("ranks prefix matches on either the raw name or the invocation slug", () => {
    const other = makeSkill("其他技能", {
      slug: "other-deep",
      description: "深度 research",
    });

    expect(
      matchSkills(
        { skills: [other, deepResearch], locale: "zh-CN" },
        "deep",
      ).map((s) => s.name),
    ).toEqual(["deep-research", "other-deep"]);
    expect(
      matchSkills(
        { skills: [other, deepResearch], locale: "zh-CN" },
        "深度",
      ).map((s) => s.name),
    ).toEqual(["deep-research", "other-deep"]);
  });

  it("applies reserved-name rules to the invocation name, not the raw name", () => {
    const hiddenBySlug = makeSkill("goal-helper", {
      slug: "goal",
      description: "goal helper",
    });
    const offeredBySlug = makeSkill("goal", {
      slug: "goal-helper",
      description: "goal helper",
    });

    expect(
      matchSkills(
        { skills: [hiddenBySlug, offeredBySlug], locale: "en-US" },
        "goal",
      ).map((s) => s.name),
    ).toEqual(["goal-helper"]);

    const hiddenByExtra = makeSkill("compact-helper", {
      slug: "compact",
      description: "compact helper",
    });
    const offeredByExtra = makeSkill("compact", {
      slug: "compact-helper",
      description: "compact helper",
    });

    expect(
      matchSkills(
        { skills: [hiddenByExtra, offeredByExtra], locale: "en-US" },
        "compact",
        ["compact"],
      ).map((s) => s.name),
    ).toEqual(["compact-helper"]);
  });

  it("restores a draft chip with the presented description and invocation name", () => {
    const skills = [
      makeSkill("学术论文评审", {
        slug: "academic-paper-review",
        description: "Raw description",
        category: "public",
      }),
    ];

    expect(
      fromDraft("学术论文评审", { text: "review", skills, locale: "zh-CN" }),
    ).toEqual({
      text: "review",
      selected: {
        name: "academic-paper-review",
        description:
          "评审上传的论文 PDF，检查方法、贡献、文献定位并生成结构化审稿意见。",
      },
    });
  });

  it("uses the source description for en-US drafts", () => {
    const skills = [
      makeSkill("学术论文评审", {
        slug: "academic-paper-review",
        description: "Raw description",
        category: "public",
      }),
    ];

    expect(
      fromDraft("学术论文评审", { text: "review", skills, locale: "en-US" }),
    ).toEqual({
      text: "review",
      selected: {
        name: "academic-paper-review",
        description: "Raw description",
      },
    });
  });

  it("restores legacy display-name, slug, and UUID drafts under the invocation name", () => {
    const resourceId = "11111111-1111-5111-8111-111111111111";
    const skills = [
      makeSkill("深度研究", {
        resource_id: resourceId,
        slug: "deep-research",
        description: "Raw description",
        category: "public",
      }),
    ];

    for (const saved of [
      "深度研究",
      "deep-research",
      resourceId,
      "  DEEP-RESEARCH  ",
    ]) {
      expect(
        fromDraft(saved, { text: "topic", skills, locale: "en-US" }),
      ).toEqual({
        text: "topic",
        selected: { name: "deep-research", description: "Raw description" },
      });
    }
  });

  it("degrades a disabled saved draft using the saved reference", () => {
    const skills = [
      makeSkill("深度研究", {
        slug: "deep-research",
        description: "Raw description",
        enabled: false,
      }),
    ];

    expect(
      fromDraft("深度研究", { text: "topic", skills, locale: "zh-CN" }),
    ).toEqual({
      text: "/深度研究 topic",
      selected: null,
    });
  });
});
