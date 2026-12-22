import { describe, expect, it } from "vitest";

import {
  findMissingSkillReferences,
  type MissingSkillReferenceStatus,
} from "@/core/skills/missing-references";
import type { Skill } from "@/core/skills/type";

// ---------------------------------------------------------------------------
// Fixture helpers
// ---------------------------------------------------------------------------

function skill(overrides: Partial<Skill> & { name: string }): Skill {
  return {
    description: "A skill",
    category: "custom",
    license: "",
    enabled: true,
    editable: true,
    ...overrides,
  };
}

const WEB_SEARCH = skill({
  resource_id: "11111111-1111-5111-8111-111111111111",
  slug: "web-search",
  name: "web-search",
});

const LEGACY_NAME_SKILL = skill({
  resource_id: "22222222-2222-5222-8222-222222222222",
  slug: "new-slug",
  name: "深度研究",
});

const DISABLED_SKILL = skill({
  resource_id: "33333333-3333-5333-8333-333333333333",
  slug: "off-limits",
  name: "off-limits",
  enabled: false,
});

const CATALOG: Skill[] = [WEB_SEARCH, LEGACY_NAME_SKILL, DISABLED_SKILL];

function statuses(
  references: readonly string[],
  catalog: readonly Skill[] = CATALOG,
): Array<[string, MissingSkillReferenceStatus]> {
  return findMissingSkillReferences(references, catalog).map((item) => [
    item.reference,
    item.status,
  ]);
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe("findMissingSkillReferences", () => {
  it("returns an empty list for null, undefined, or empty references", () => {
    expect(findMissingSkillReferences(null, CATALOG)).toEqual([]);
    expect(findMissingSkillReferences(undefined, CATALOG)).toEqual([]);
    expect(findMissingSkillReferences([], CATALOG)).toEqual([]);
  });

  it("does not report references that resolve to an enabled catalog skill", () => {
    // Resolution reuses the existing identity fields: resource_id, slug, name.
    expect(
      statuses([
        "11111111-1111-5111-8111-111111111111", // resource_id
        "web-search", // slug
        "深度研究", // display name
      ]),
    ).toEqual([]);
  });

  it("matches references with the same trim/case normalization as the identity module", () => {
    expect(statuses(["  WEB-SEARCH  "])).toEqual([]);
  });

  it("reports a reference that matches no catalog skill as deleted", () => {
    expect(statuses(["gone-skill", "also-gone"])).toEqual([
      ["gone-skill", "deleted"],
      ["also-gone", "deleted"],
    ]);
  });

  it("reports blank or whitespace-only references as unresolvable", () => {
    expect(statuses(["", "   ", "\t"])).toEqual([
      ["", "unresolvable"],
      ["   ", "unresolvable"],
      ["\t", "unresolvable"],
    ]);
  });

  it("reports a reference matching a non-enabled catalog skill as hidden", () => {
    expect(statuses(["off-limits"])).toEqual([["off-limits", "hidden"]]);
    // The hidden skill's resource_id is hidden too, not deleted.
    expect(statuses(["33333333-3333-5333-8333-333333333333"])).toEqual([
      ["33333333-3333-5333-8333-333333333333", "hidden"],
    ]);
  });

  it("keeps the original reference string verbatim, without normalizing it", () => {
    // The list shows the stored reference so removal can target it exactly.
    expect(statuses(["  Gone-Skill  "])).toEqual([
      ["  Gone-Skill  ", "deleted"],
    ]);
  });

  it("deduplicates identical reference strings, keeping first-seen order", () => {
    expect(statuses(["b-skill", "a-skill", "b-skill"])).toEqual([
      ["b-skill", "deleted"],
      ["a-skill", "deleted"],
    ]);
  });

  it("preserves the stored reference order across mixed statuses", () => {
    expect(
      statuses(["gone-one", "web-search", "", "off-limits", "gone-two"]),
    ).toEqual([
      ["gone-one", "deleted"],
      ["", "unresolvable"],
      ["off-limits", "hidden"],
      ["gone-two", "deleted"],
    ]);
  });

  it("reports every real reference deleted against a confirmed empty catalog", () => {
    // An empty array is a loaded catalog that contains no skills: absence is
    // a confirmed fact, so every reference fails to resolve.
    expect(findMissingSkillReferences(["gone-skill"], [])).toEqual([
      { reference: "gone-skill", status: "deleted" },
    ]);
    expect(findMissingSkillReferences(["web-search", ""], [])).toEqual([
      { reference: "web-search", status: "deleted" },
      { reference: "", status: "unresolvable" },
    ]);
  });

  it("lists nothing when the catalog is unknown (null or undefined)", () => {
    // A catalog that has not loaded yet — or failed to load — is unknown.
    // Nothing can be confirmed missing against an unknown catalog, so the
    // result stays empty; unknown must never degrade into "everything is
    // deleted" (H-1 data-loss guard).
    expect(findMissingSkillReferences(["gone-skill"], null)).toEqual([]);
    expect(findMissingSkillReferences(["gone-skill"], undefined)).toEqual([]);
    // Blank references are not listed either while the catalog is unknown.
    expect(findMissingSkillReferences(["", "   "], null)).toEqual([]);
  });
});
