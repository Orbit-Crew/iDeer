import { describe, expect, it } from "vitest";

import { normalizeSkillReferencesForSubmit } from "@/core/skills/reference-normalization";
import type { Skill } from "@/core/skills/type";

// Catalog fixtures mirror the canonical shape loadSkills() produces: every
// real skill carries a resource id and a slug. The write-back rules mirror
// the backend's agent-draft resolution (save_agent_draft →
// ResourceService.resolve_legacy_alias): an exact resource id first, then an
// exact (case-sensitive, trimmed) slug; when several visible skills share a
// slug the backend prefers the caller's own resource and otherwise rejects
// the reference with a 409. Display names are never a backend-acceptable
// reference form, so a display-name-only entry is an error, never a binding.
const CURRENT_USER_ID = "user-current";
const USER_A_ID = "user-a";
const USER_B_ID = "user-b";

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

// Two visible skills from different owners sharing one slug: the backend's
// slug uniqueness is scoped per owner, so both can coexist and a bare-slug
// reference is ambiguous unless it resolves to the caller's own resource.
const SHARED_SLUG_A_ID = "33333333-3333-5333-8333-333333333333";
const SHARED_SLUG_B_ID = "44444444-4444-5444-8444-444444444444";
const sharedSlugCatalog: Skill[] = [
  {
    resource_id: SHARED_SLUG_A_ID,
    slug: "shared-slug",
    name: "Shared Alpha",
    description: "First owner's skill",
    category: "custom",
    license: "MIT",
    enabled: true,
    editable: true,
    owner_id: USER_A_ID,
  },
  {
    resource_id: SHARED_SLUG_B_ID,
    slug: "shared-slug",
    name: "Shared Beta",
    description: "Second owner's skill",
    category: "custom",
    license: "MIT",
    enabled: true,
    editable: true,
    owner_id: USER_B_ID,
  },
];

// Two visible skills colliding on display name only; the backend never
// accepts display names, and the collision must surface, not silently bind.
const DUPLICATE_NAME_CATALOG: Skill[] = [
  {
    resource_id: "55555555-5555-5555-8555-555555555555",
    slug: "dup-alpha",
    name: "Duplicate Name",
    description: "First skill",
    category: "custom",
    license: "MIT",
    enabled: true,
    editable: true,
    owner_id: USER_A_ID,
  },
  {
    resource_id: "66666666-6666-5666-8666-666666666666",
    slug: "dup-beta",
    name: "Duplicate Name",
    description: "Second skill",
    category: "custom",
    license: "MIT",
    enabled: true,
    editable: true,
    owner_id: USER_B_ID,
  },
];

// A display-name hit that collides with another skill's slug: id/slug
// resolution must win over the display-name-only entry.
const GHOST_BY_SLUG_ID = "77777777-7777-5777-8777-777777777777";
const PRIORITY_CATALOG: Skill[] = [
  {
    resource_id: "88888888-8888-5888-8888-888888888888",
    slug: "name-alias",
    name: "ghost",
    description: "Skill whose display name collides with another slug",
    category: "custom",
    license: "MIT",
    enabled: true,
    editable: true,
    owner_id: USER_A_ID,
  },
  {
    resource_id: GHOST_BY_SLUG_ID,
    slug: "ghost",
    name: "Ghost Skill",
    description: "Skill whose slug collides with another display name",
    category: "custom",
    license: "MIT",
    enabled: true,
    editable: true,
    owner_id: USER_B_ID,
  },
];

describe("normalizeSkillReferencesForSubmit", () => {
  it("rewrites a whitespace-padded reference to the canonical resource id", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["  deep-research  "],
      catalog,
      CURRENT_USER_ID,
    );
    expect(result).toEqual({ ok: true, references: [DEEP_RESEARCH_ID] });
  });

  it("reports a case-mismatched legacy reference as unmatched, mirroring the backend's case-sensitive slug lookup", () => {
    const result = normalizeSkillReferencesForSubmit(
      [" DEEP-RESEARCH "],
      catalog,
      CURRENT_USER_ID,
    );
    expect(result).toEqual({
      ok: false,
      issues: [{ reference: " DEEP-RESEARCH ", index: 0, reason: "unmatched" }],
    });
  });

  it("reports a display-name-only reference as unmatched because the backend never accepts display names", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["深度研究"],
      catalog,
      CURRENT_USER_ID,
    );
    expect(result).toEqual({
      ok: false,
      issues: [{ reference: "深度研究", index: 0, reason: "unmatched" }],
    });
  });

  it("prefers id/slug resolution when a reference also hits another skill's display name", () => {
    // "ghost" is GHOST_BY_DISPLAY_NAME's display name and GHOST_BY_SLUG's
    // slug; the backend only ever resolves by id/slug, so the slug owner
    // wins and the display-name hit must not turn the reference into an error.
    const result = normalizeSkillReferencesForSubmit(
      ["ghost"],
      PRIORITY_CATALOG,
      CURRENT_USER_ID,
    );
    expect(result).toEqual({ ok: true, references: [GHOST_BY_SLUG_ID] });
  });

  it("passes an already-canonical resource id through unchanged", () => {
    const result = normalizeSkillReferencesForSubmit(
      [DEEP_RESEARCH_ID],
      catalog,
      CURRENT_USER_ID,
    );
    expect(result).toEqual({ ok: true, references: [DEEP_RESEARCH_ID] });
  });

  it("falls back to the trimmed slug when the skill has no resource id", () => {
    const result = normalizeSkillReferencesForSubmit(
      [" legacy-skill "],
      catalog,
      CURRENT_USER_ID,
    );
    expect(result).toEqual({ ok: true, references: ["legacy-skill"] });
  });

  it("preserves input order across normalized references", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["data-analysis", " deep-research "],
      catalog,
      CURRENT_USER_ID,
    );
    expect(result).toEqual({
      ok: true,
      references: [DATA_ANALYSIS_ID, DEEP_RESEARCH_ID],
    });
  });

  it("deduplicates references that resolve to the same skill, keeping first-seen order", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["deep-research", "  deep-research  ", "data-analysis"],
      catalog,
      CURRENT_USER_ID,
    );
    expect(result).toEqual({
      ok: true,
      references: [DEEP_RESEARCH_ID, DATA_ANALYSIS_ID],
    });
  });

  it("flags a reference that matches no skill as unmatched with the raw text", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["ghost"],
      catalog,
      CURRENT_USER_ID,
    );
    expect(result).toEqual({
      ok: false,
      issues: [{ reference: "ghost", index: 0, reason: "unmatched" }],
    });
  });

  it("flags empty and whitespace-only references as empty with their position", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["", "   ", "deep-research"],
      catalog,
      CURRENT_USER_ID,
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
      CURRENT_USER_ID,
    );
    expect(result).toEqual({
      ok: false,
      issues: [
        { reference: "", index: 0, reason: "empty" },
        { reference: "", index: 1, reason: "empty" },
      ],
    });
  });

  it("flags a name-only catalog entry referenced by display name as unmatched", () => {
    // The entry carries no resource id or slug, and the backend only accepts
    // those two forms, so a display-name reference can never be written back.
    const result = normalizeSkillReferencesForSubmit(
      ["name-only-skill"],
      catalog,
      CURRENT_USER_ID,
    );
    expect(result).toEqual({
      ok: false,
      issues: [{ reference: "name-only-skill", index: 0, reason: "unmatched" }],
    });
  });

  it("flags a same-slug collision as ambiguous instead of silently binding the first match", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["shared-slug"],
      sharedSlugCatalog,
      "user-without-either-skill",
    );
    expect(result).toEqual({
      ok: false,
      issues: [{ reference: "shared-slug", index: 0, reason: "ambiguous" }],
    });
  });

  it("treats a same-slug collision as ambiguous when the current user is unknown", () => {
    const withoutUser = normalizeSkillReferencesForSubmit(
      ["shared-slug"],
      sharedSlugCatalog,
    );
    expect(withoutUser).toEqual({
      ok: false,
      issues: [{ reference: "shared-slug", index: 0, reason: "ambiguous" }],
    });
  });

  it("resolves a same-slug collision to the current user's own skill", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["shared-slug"],
      sharedSlugCatalog,
      USER_B_ID,
    );
    expect(result).toEqual({ ok: true, references: [SHARED_SLUG_B_ID] });
  });

  it("flags a display-name collision as ambiguous instead of silently binding the first match", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["Duplicate Name"],
      DUPLICATE_NAME_CATALOG,
      CURRENT_USER_ID,
    );
    expect(result).toEqual({
      ok: false,
      issues: [{ reference: "Duplicate Name", index: 0, reason: "ambiguous" }],
    });
  });

  it("reports every invalid reference instead of stopping at the first", () => {
    const result = normalizeSkillReferencesForSubmit(
      ["ghost", " deep-research ", "phantom"],
      catalog,
      CURRENT_USER_ID,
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
