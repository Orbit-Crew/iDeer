import { describe, expect, it } from "vitest";

import { resolveAgentBadges } from "@/core/agents/badges";
import { presentSkill } from "@/core/capabilities/presentation";
import { buildScenarioSubmissionBinding } from "@/core/scenarios/binding";
import {
  resolveSkill,
  resolveSkills,
  skillIdentityKey,
  skillInvocationName,
  skillMatchesReference,
  type SkillIdentity,
} from "@/core/skills/identity";
import {
  fromDraft,
  matchSkills,
  offerableSkills,
  submitTextFor,
} from "@/core/skills/selection";
import { resolveSlashSkillDisplay } from "@/core/skills/slash";
import type { Skill } from "@/core/skills/type";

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

const DATA_REPORT_ID = "44444444-4444-5444-8444-444444444444";

const fullCatalog: Skill[] = [
  {
    ...DEEP_RESEARCH,
    description: "Multi-angle web research methodology",
    category: "public",
    license: "requires_internet",
    editable: false,
  },
  {
    ...DATA_ANALYSIS,
    description: "Analyze structured data and produce charts.",
    category: "public",
    license: "",
    editable: false,
  },
  {
    resource_id: DATA_REPORT_ID,
    slug: "data-report",
    name: "数据分析报告",
    description: "Generate data analysis reports.",
    category: "public",
    license: "",
    enabled: true,
    editable: false,
  },
  {
    ...DISABLED,
    description: "Disabled skill",
    category: "public",
    license: "",
    editable: false,
  },
];
const DATA_REPORT = fullCatalog[2]!;
const DISABLED_SKILL = fullCatalog[3]!;
const DATA_REPORT_REFS = [
  DATA_REPORT_ID,
  "data-report",
  "数据分析报告",
  "  DATA-REPORT  ",
];

describe("cross-surface skill identity consistency", () => {
  it("resolves every reference form to the same Agent badge label", () => {
    const resolved = resolveSkill(fullCatalog, "data-report");
    expect(resolved).toBe(DATA_REPORT);
    if (!resolved) throw new Error("expected resolved skill");

    const badges = resolveAgentBadges(
      { tool_groups: [], skills: DATA_REPORT_REFS },
      fullCatalog,
      {},
      "zh-CN",
    );

    expect(badges.skills).toEqual([resolved.name]);
    expect(badges.skills).toEqual(["数据分析报告"]);
  });

  it("renders non-Chinese skill badge titles for en-US", () => {
    const badges = resolveAgentBadges(
      {
        tool_groups: [],
        skills: [DATA_REPORT_ID, "deep-research"],
      },
      fullCatalog,
      {},
      "en-US",
    );

    expect(badges.skills).toEqual(["data-report", "deep-research"]);
  });

  it("drops unknown badge references and keeps the resolver default disabled behavior", () => {
    const badges = resolveAgentBadges(
      {
        tool_groups: [],
        skills: ["unknown-skill", "disabled-skill", "停用技能"],
      },
      fullCatalog,
      {},
      "zh-CN",
    );

    expect(badges.skills).toEqual(["停用技能"]);
    expect(
      resolveAgentBadges(
        { tool_groups: [], skills: null },
        fullCatalog,
        {},
        "zh-CN",
      ).skills,
    ).toEqual([]);
  });

  it("writes the same resolved invocation slug and resource id in scenario binding", () => {
    const resolved = resolveSkill(fullCatalog, "data-report");
    expect(resolved).toBe(DATA_REPORT);
    if (!resolved) throw new Error("expected resolved skill");

    for (const closureRef of DATA_REPORT_REFS) {
      const binding = buildScenarioSubmissionBinding({
        baseContext: { mode: "flash" },
        selectedPill: { scenarioId: "daily", agentSlug: "data-analysis" },
        selectedChip: {
          scenarioId: "daily",
          agentSlug: "data-analysis",
          taskId: "data-report",
        },
        agent: {
          resource_id: "data-analysis-agent-id",
          slug: "data-analysis",
        },
        agentDetails: { skills: [closureRef] },
        skills: fullCatalog,
      });

      expect(binding.valid).toBe(true);
      if (!binding.valid) throw new Error("expected valid binding");
      expect(binding.context).toMatchObject({
        skill_name: skillInvocationName(resolved),
        skill_resource_id: resolved.resource_id,
        task_id: "data-report",
        task_label: "数据分析报告",
      });
      expect(binding.context.skill_name).toBe("data-report");
    }

    const rejected = buildScenarioSubmissionBinding({
      baseContext: { mode: "flash" },
      selectedPill: { scenarioId: "daily", agentSlug: "data-analysis" },
      selectedChip: {
        scenarioId: "daily",
        agentSlug: "data-analysis",
        taskId: "data-report",
      },
      agent: { resource_id: "data-analysis-agent-id", slug: "data-analysis" },
      agentDetails: { skills: ["disabled-skill"] },
      skills: fullCatalog,
    });
    expect(rejected).toEqual({
      valid: false,
      reason: "请重新选择当前专家下的任务后再提交。",
    });
  });

  it("offers, matches, restores, and submits the same invocation identity in the composer", () => {
    const resolved = resolveSkill(fullCatalog, "data-report");
    expect(resolved).toBe(DATA_REPORT);
    if (!resolved) throw new Error("expected resolved skill");
    const invocation = skillInvocationName(resolved);
    const description = presentSkill(resolved, "en-US").description;

    expect(invocation).toBe("data-report");
    expect(offerableSkills(fullCatalog, DATA_REPORT_REFS)).toEqual([
      DATA_REPORT,
    ]);
    expect(offerableSkills(fullCatalog, ["disabled-skill"])).toEqual([
      DISABLED_SKILL,
    ]);

    expect(
      matchSkills({ skills: fullCatalog, locale: "en-US" }, "data-report"),
    ).toEqual([{ name: invocation, description, kind: "skill" }]);
    expect(
      matchSkills({ skills: fullCatalog, locale: "en-US" }, "disabled-skill"),
    ).toEqual([]);
    expect(
      matchSkills({ skills: fullCatalog, locale: "en-US" }, "深度研究").map(
        (suggestion) => suggestion.name,
      ),
    ).toEqual(["deep-research"]);

    for (const reference of DATA_REPORT_REFS) {
      const draft = fromDraft(reference, {
        text: "summarize this dataset",
        skills: fullCatalog,
        locale: "en-US",
      });

      expect(draft).toEqual({
        text: "summarize this dataset",
        selected: { name: invocation, description },
      });
      expect(submitTextFor(draft.text, draft.selected?.name ?? null)).toBe(
        "/data-report summarize this dataset",
      );
    }

    expect(
      fromDraft("disabled-skill", {
        text: "keep this",
        skills: fullCatalog,
        locale: "en-US",
      }),
    ).toEqual({ text: "/disabled-skill keep this", selected: null });
  });

  it("resolves slash transcript chips with the same invocation identity and excludes resource ids", () => {
    const resolved = resolveSkill(fullCatalog, "data-report");
    expect(resolved).toBe(DATA_REPORT);
    if (!resolved) throw new Error("expected resolved skill");
    const invocation = skillInvocationName(resolved);

    expect(
      resolveSlashSkillDisplay(
        `/${invocation} analyze uploads/foo.csv`,
        fullCatalog,
      ),
    ).toEqual({
      name: invocation,
      remainingText: "analyze uploads/foo.csv",
    });
    expect(
      resolveSlashSkillDisplay(
        "/数据分析报告 analyze uploads/foo.csv",
        fullCatalog,
      ),
    ).toBeNull();
    expect(
      resolveSlashSkillDisplay(
        `/${DATA_REPORT_ID} analyze uploads/foo.csv`,
        fullCatalog,
      ),
    ).toBeNull();
    expect(
      resolveSlashSkillDisplay("/disabled-skill go", fullCatalog),
    ).toBeNull();
    expect(
      resolveSlashSkillDisplay("/unknown-skill go", fullCatalog),
    ).toBeNull();
  });
});
