import { describe, expect, it } from "vitest";

import { normalizeSkillReferencesForSubmit } from "@/core/skills/reference-normalization";
import type { Skill } from "@/core/skills/type";

// Catalog fixtures mirror the canonical shape loadSkills() produces: every
// real skill carries a resource id and a slug. The backend (save_agent_draft)
// accepts only an exact resource UUID or an exact slug, and rejects empty
// entries, so these tests pin that write-back semantics.
const DEEP_RESEARCH_ID = "11111111-1111-5111-8111-111111111111";
const DEEP_RESEARCH = {
  resource_id: DEEP_RESEARCH_ID,
  slug: "deep-research",
  name: "深度研究",
  description: "Research skill",
  category: "custom",
  license: "MIT",
  enabled: true,
  editable: true,
} satisfies Skill;

const DATA_ANALYSIS_ID = "22222222-2222-5222-8222-222222222222";
const DATA_ANALYSIS = {
  resource_id: DATA_ANALYSIS_ID,
  slug: "data-analysis",
  name: "数据分析",
  description: "Analysis skill",
  category: "custom",
  license: "MIT",
  enabled: true,
  editable: true,
} satisfies Skill;

const LEGACY_SLUG_ONLY = {
  slug: "legacy-skill",
  name: "Legacy Skill",
  description: "Legacy skill without a resource id",
  category: "custom",
  license: "MIT",
  enabled: true,
  editable: true,
} satisfies Skill;

const NAME_ONLY = {
  name: "name-only-skill",
  description: "Skill without resource id or slug",
  category: "custom",
  license: "MIT",
  enabled: true,
  editable: true,
} satisfies Skill;

const catalog: Skill[] = [
  DEEP_RESEARCH,
  DATA_ANALYSIS,
  LEGACY_SLUG_ONLY,
  NAME_ONLY,
];

describe("normalizeSkillReferencesForSubmit", () => {
  it("rewrites a whitespace-padded reference to the canonical resource id", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["  deep-research  "],
      catalog,
    );
    expect(result).toEqual({ ok: true, references: [DEEP_RESEARCH_ID] });
  });

  it("case-folds a legacy reference to the canonical resource id", () => {
    const result = normalizeSkillReferencesForSubmit(
      [" DEEP-RESEARCH "],
      catalog,
    );
    expect(result).toEqual({ ok: true, references: [DEEP_RESEARCH_ID] });
  });

  it("resolves a reference by display name to the canonical resource id", () => {
    const result = normalizeSkillReferencesForSubmit(["深度研究"], catalog);
    expect(result).toEqual({ ok: true, references: [DEEP_RESEARCH_ID] });
  });

  it("passes an already-canonical resource id through unchanged", () => {
    const result = normalizeSkillReferencesForSubmit(
      [DEEP_RESEARCH_ID],
      catalog,
    );
    expect(result).toEqual({ ok: true, references: [DEEP_RESEARCH_ID] });
  });

  it("falls back to the trimmed slug when the skill has no resource id", () => {
    const result = normalizeSkillReferencesForSubmit(
      [" Legacy-Skill "],
      catalog,
    );
    expect(result).toEqual({ ok: true, references: ["legacy-skill"] });
  });

  it("preserves input order across normalized references", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["data-analysis", " deep-research "],
      catalog,
    );
    expect(result).toEqual({
      ok: true,
      references: [DATA_ANALYSIS_ID, DEEP_RESEARCH_ID],
    });
  });

  it("deduplicates references that resolve to the same skill, keeping first-seen order", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["深度研究", "deep-research", "data-analysis"],
      catalog,
    );
    expect(result).toEqual({
      ok: true,
      references: [DEEP_RESEARCH_ID, DATA_ANALYSIS_ID],
    });
  });

  it("flags a reference that matches no skill as unmatched with the raw text", () => {
    const result = normalizeSkillReferencesForSubmit(["ghost"], catalog);
    expect(result).toEqual({
      ok: false,
      issues: [{ reference: "ghost", index: 0, reason: "unmatched" }],
    });
  });

  it("flags empty and whitespace-only references as empty with their position", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["", "   ", "deep-research"],
      catalog,
    );
    expect(result).toEqual({
      ok: false,
      issues: [
        { reference: "", index: 0, reason: "empty" },
        { reference: "   ", index: 1, reason: "empty" },
      ],
    });
  });

  it("flags null and undefined entries as empty", () => {
    const result = normalizeSkillReferencesForSubmit(
      [null, undefined],
      catalog,
    );
    expect(result).toEqual({
      ok: false,
      issues: [
        { reference: "", index: 0, reason: "empty" },
        { reference: "", index: 1, reason: "empty" },
      ],
    });
  });

  it("flags a matched skill without resource id or slug as unnormalizable", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["name-only-skill"],
      catalog,
    );
    expect(result).toEqual({
      ok: false,
      issues: [
        { reference: "name-only-skill", index: 0, reason: "unnormalizable" },
      ],
    });
  });

  it("reports every invalid reference instead of stopping at the first", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["ghost", " deep-research ", "phantom"],
      catalog,
    );
    expect(result).toEqual({
      ok: false,
      issues: [
        { reference: "ghost", index: 0, reason: "unmatched" },
        { reference: "phantom", index: 2, reason: "unmatched" },
      ],
    });
  });

  it("treats a null reference list as empty and valid", () => {
    expect(normalizeSkillReferencesForSubmit(null, catalog)).toEqual({
      ok: true,
      references: [],
    });
    expect(normalizeSkillReferencesForSubmit(undefined, catalog)).toEqual({
      ok: true,
      references: [],
    });
    expect(normalizeSkillReferencesForSubmit([], catalog)).toEqual({
      ok: true,
      references: [],
    });
  });
});
