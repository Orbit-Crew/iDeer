import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { enUS } from "@/core/i18n/locales/en-US";
import { zhCN } from "@/core/i18n/locales/zh-CN";
import {
  SCENARIOS,
  getScenarioById,
  getPillsByScenario,
  getChipsByPill,
} from "@/core/scenarios/config";
import { scenarioLabel } from "@/core/scenarios/labels";

const REPO_ROOT = resolve(import.meta.dirname, "../../../../..");

function bundledSlugs(type: "agent" | "skill") {
  const manifest = JSON.parse(
    readFileSync(resolve(REPO_ROOT, "bundled-resources.json"), "utf-8"),
  ) as { resources: Array<{ type: string; slug: string }> };

  return new Set(
    manifest.resources
      .filter((resource) => resource.type === type)
      .map((resource) => resource.slug),
  );
}

function agentSkills(agentSlug: string) {
  const config = readFileSync(
    resolve(REPO_ROOT, "resources", "agents", agentSlug, "config.yaml"),
    "utf-8",
  );
  const skillsBlock =
    /^skills:\s*\n((?:^[ \t]*-\s+.+(?:\n|$))*)/m.exec(config)?.[1] ?? "";

  return skillsBlock
    .split("\n")
    .map((line) => line.trimStart())
    .filter((line) => line.startsWith("- "))
    .map((line) => line.slice(2));
}

describe("SCENARIOS config", () => {
  it("has 3 scenario tabs", () => {
    expect(SCENARIOS).toHaveLength(3);
  });

  it("has daily, creative, professional ids", () => {
    const ids = SCENARIOS.map((s) => s.id);
    expect(ids).toEqual(["daily", "creative", "professional"]);
  });

  it("each scenario has at least one pill", () => {
    for (const scenario of SCENARIOS) {
      expect(scenario.agentPills.length).toBeGreaterThanOrEqual(1);
    }
  });

  it("keeps the complete scenario entry inventory aligned with the release", () => {
    expect(SCENARIOS.flatMap((scenario) => scenario.agentPills)).toHaveLength(
      16,
    );
    expect(
      SCENARIOS.flatMap((scenario) =>
        scenario.agentPills.flatMap((pill) => pill.chips ?? []),
      ),
    ).toHaveLength(47);
  });

  it("assigns a unique task ID to every task entry", () => {
    const taskIds = SCENARIOS.flatMap((scenario) =>
      scenario.agentPills.flatMap((pill) =>
        (pill.chips ?? []).map((chip) => chip.taskId),
      ),
    );

    expect(taskIds).toHaveLength(new Set(taskIds).size);
  });

  it("exposes the data analysis report task under the daily data-analysis pill", () => {
    const chip = getChipsByPill("daily", "data-analysis").find(
      (entry) => entry.taskId === "data-report",
    );

    expect(chip).toMatchObject({
      taskId: "data-report",
      label: "数据分析报告",
      skillName: "data-report",
    });
    expect(chip?.promptTemplate).toBeTruthy();
    expect(chip?.promptTemplate).toContain("[");
    expect(chip?.promptTemplate).toContain("报告");
  });

  it("maps configured resources to the bundled catalog and agent closures", () => {
    const pills = SCENARIOS.flatMap((scenario) => scenario.agentPills);
    const chips = pills.flatMap((pill) => pill.chips ?? []);

    expect(pills.map((pill) => pill.agentSlug)).toHaveLength(
      new Set(pills.map((pill) => pill.agentSlug)).size,
    );
    expect(
      pills.every((pill) => bundledSlugs("agent").has(pill.agentSlug)),
    ).toBe(true);
    expect(
      chips.every((chip) => bundledSlugs("skill").has(chip.skillName)),
    ).toBe(true);

    for (const pill of pills) {
      const configuredSkills = new Set(
        (pill.chips ?? []).map((chip) => chip.skillName),
      );
      const declaredSkills = new Set(agentSkills(pill.agentSlug));

      if (pill.agentSlug === "mattpocock-skills") {
        expect(declaredSkills).toEqual(
          new Set([
            "ask-matt",
            "code-review",
            "codebase-design",
            "diagnosing-bugs",
            "domain-modeling",
            "grill-me",
            "grill-with-docs",
            "grilling",
            "handoff",
            "implement",
            "implement-spec",
            "improve-codebase-architecture",
            "pr",
            "prototype",
            "research",
            "retro",
            "setup-matt-pocock-skills",
            "tdd",
            "teach",
            "to-questionnaire",
            "to-spec",
            "to-tickets",
            "triage",
            "wait-what",
            "wayfinder",
            "wizard",
            "writing-for-agents",
          ]),
        );
        expect(
          [...configuredSkills].every((skill) => declaredSkills.has(skill)),
        ).toBe(true);
      } else {
        expect(declaredSkills).toEqual(configuredSkills);
      }
    }
  });
});

describe("getScenarioById", () => {
  it("returns scenario for valid id", () => {
    expect(getScenarioById("daily")?.id).toBe("daily");
  });

  it("returns undefined for invalid id", () => {
    expect(getScenarioById("nonexistent" as any)).toBeUndefined();
  });
});

describe("getPillsByScenario", () => {
  it("returns pills for daily scenario", () => {
    const pills = getPillsByScenario("daily");
    expect(pills.length).toBeGreaterThanOrEqual(1);
    expect(pills.map((p) => p.agentSlug)).toContain("office-docs");
  });

  it("returns empty array for invalid scenario", () => {
    expect(getPillsByScenario("nonexistent" as any)).toEqual([]);
  });
});

describe("getChipsByPill", () => {
  it("returns chips for office-docs pill", () => {
    const chips = getChipsByPill("daily", "office-docs");
    expect(chips.length).toBeGreaterThanOrEqual(1);
    expect(chips.some((c) => c.skillName === "anthropic-docx")).toBe(true);
  });

  it("returns empty array for invalid pill", () => {
    expect(getChipsByPill("daily", "nonexistent")).toEqual([]);
  });

  it("exposes the approved code-development task labels", () => {
    expect(
      getChipsByPill("professional", "mattpocock-skills").map(
        (chip) => chip.label,
      ),
    ).toEqual([
      "方案质询",
      "需求规格化",
      "拆分研发任务",
      "按规格实现",
      "代码变更评审",
      "代码库架构改进",
      "疑难故障诊断",
    ]);
  });
});

describe("scenario localization dictionaries", () => {
  const pills = SCENARIOS.flatMap((scenario) => scenario.agentPills);
  const chips = pills.flatMap((pill) => pill.chips ?? []);

  it("maps every configured pill and chip through both locale dictionaries", () => {
    expect(Object.keys(enUS.scenarios.pills).sort()).toEqual(
      pills.map((pill) => pill.agentSlug).sort(),
    );
    expect(Object.keys(zhCN.scenarios.pills).sort()).toEqual(
      pills.map((pill) => pill.agentSlug).sort(),
    );
    expect(Object.keys(enUS.scenarios.chips).sort()).toEqual(
      chips.map((chip) => chip.taskId).sort(),
    );
    expect(Object.keys(zhCN.scenarios.chips).sort()).toEqual(
      chips.map((chip) => chip.taskId).sort(),
    );

    for (const scenario of SCENARIOS) {
      expect(scenarioLabel(enUS, scenario.labelKey, "")).toBe(
        enUS.scenarios[scenario.id],
      );
      expect(scenarioLabel(zhCN, scenario.labelKey, "")).toBe(
        zhCN.scenarios[scenario.id],
      );
    }

    for (const pill of pills) {
      expect(pill.labelKey).toBe(`scenarios.pills.${pill.agentSlug}`);
      const zh = scenarioLabel(zhCN, pill.labelKey, "");
      const en = scenarioLabel(enUS, pill.labelKey, "");
      expect(zh).toBe(pill.label);
      expect(en.length).toBeGreaterThan(0);
      expect(en).not.toBe(zh);
      expect(en).not.toMatch(/[\u4e00-\u9fff]/);
    }

    for (const chip of chips) {
      expect(chip.labelKey).toBe(`scenarios.chips.${chip.taskId}`);
      const zh = scenarioLabel(zhCN, chip.labelKey, "");
      const en = scenarioLabel(enUS, chip.labelKey, "");
      expect(zh).toBe(chip.label);
      expect(en.length).toBeGreaterThan(0);
      expect(en).not.toBe(zh);
      expect(en).not.toMatch(/[\u4e00-\u9fff]/);
    }
  });

  it("keeps the three welcome-page scenario category labels aligned with CONTEXT.md", () => {
    expect([
      zhCN.scenarios.daily,
      zhCN.scenarios.creative,
      zhCN.scenarios.professional,
    ]).toEqual(["日常办公", "创意设计", "专业任务"]);
    expect([
      enUS.scenarios.daily,
      enUS.scenarios.creative,
      enUS.scenarios.professional,
    ]).toEqual(["Daily Office", "Creative Design", "Professional Tasks"]);
  });
});
