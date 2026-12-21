import { describe, expect, test } from "vitest";

import { enUS } from "@/core/i18n/locales/en-US";
import { zhCN } from "@/core/i18n/locales/zh-CN";
import { SCENARIOS } from "@/core/scenarios/config";
import { resolveChipLabel, resolvePillLabel } from "@/core/scenarios/labels";

const CJK = /[\u4e00-\u9fff]/;

const allPills = SCENARIOS.flatMap((scenario) => scenario.agentPills);
const allChips = allPills.flatMap((pill) => pill.chips ?? []);

describe("scenario dictionary coverage", () => {
  const locales = { "zh-CN": zhCN, "en-US": enUS } as const;

  for (const [name, dictionary] of Object.entries(locales)) {
    test(`${name} dictionary covers every configured Agent Pill`, () => {
      const missing = allPills
        .filter(
          (pill) => !Object.hasOwn(dictionary.scenarios.pills, pill.agentSlug),
        )
        .map((pill) => pill.agentSlug);
      expect(missing).toEqual([]);
    });

    test(`${name} dictionary covers every configured Task Chip`, () => {
      const missing = allChips
        .filter(
          (chip) =>
            !Object.hasOwn(dictionary.scenarios.chips, chip.taskId) &&
            !Object.hasOwn(dictionary.scenarios.chips, chip.skillName),
        )
        .map((chip) => `${chip.taskId}/${chip.skillName}`);
      expect(missing).toEqual([]);
    });
  }

  test("zh-CN resolves every pill and chip to the copy it shows today", () => {
    // The zh UI keeps its existing labels: the zh dictionary must agree with
    // the configured labels for every configured entry (no zh copy drift).
    for (const pill of allPills) {
      expect(resolvePillLabel(zhCN.scenarios, pill)).toBe(pill.label);
    }
    for (const chip of allChips) {
      expect(resolveChipLabel(zhCN.scenarios, chip)).toBe(chip.label);
    }
  });

  test("en-US resolves no pill or chip to hardcoded CJK copy", () => {
    for (const pill of allPills) {
      expect(resolvePillLabel(enUS.scenarios, pill)).not.toMatch(CJK);
    }
    for (const chip of allChips) {
      expect(resolveChipLabel(enUS.scenarios, chip)).not.toMatch(CJK);
    }
  });
});

describe("welcome scenario tab labels", () => {
  // CONTEXT.md "Scenario groups": the fixed Scenario Tabs are 日常办公,
  // 创意设计, and 专业任务 — the three welcome-page categories.
  test("zh-CN matches the canonical CONTEXT.md scenario groups", () => {
    expect(zhCN.scenarios.daily).toBe("日常办公");
    expect(zhCN.scenarios.creative).toBe("创意设计");
    expect(zhCN.scenarios.professional).toBe("专业任务");
  });

  test("en-US localizes the three welcome-page categories", () => {
    expect(enUS.scenarios.daily).not.toBe(zhCN.scenarios.daily);
    expect(enUS.scenarios.creative).not.toBe(zhCN.scenarios.creative);
    expect(enUS.scenarios.professional).not.toBe(zhCN.scenarios.professional);
    for (const label of [
      enUS.scenarios.daily,
      enUS.scenarios.creative,
      enUS.scenarios.professional,
    ]) {
      expect(label).not.toMatch(CJK);
    }
  });
});
