import { describe, expect, it } from "@rstest/core";

import type { Skill } from "@/core/skills";
import {
  parseSlashSkillReference,
  resolveSlashSkillDisplay,
} from "@/core/skills/slash";

function makeSkill(name: string, overrides: Partial<Skill> = {}): Skill {
  return {
    name,
    description: `${name} description`,
    enabled: true,
    ...overrides,
  } as Skill;
}

describe("parseSlashSkillReference", () => {
  it("parses a leading /skill and captures the remaining text", () => {
    expect(parseSlashSkillReference("/data-analysis summarize this")).toEqual({
      name: "data-analysis",
      remainingText: "summarize this",
    });
  });

  it("parses a bare /skill with no task text", () => {
    expect(parseSlashSkillReference("/data-analysis")).toEqual({
      name: "data-analysis",
      remainingText: "",
    });
  });

  it("ignores reserved control commands", () => {
    expect(parseSlashSkillReference("/goal ship it")).toBeNull();
    expect(parseSlashSkillReference("/help")).toBeNull();
  });

  it("allows a context skill except for the compact alias", () => {
    expect(parseSlashSkillReference("/context compact")).toBeNull();
    expect(parseSlashSkillReference("/context use this skill")).toEqual({
      name: "context",
      remainingText: "use this skill",
    });
  });

  it("returns null when text is not a leading slash command", () => {
    expect(parseSlashSkillReference("hello /data-analysis")).toBeNull();
    expect(parseSlashSkillReference("/a/b")).toBeNull();
    expect(parseSlashSkillReference("plain text")).toBeNull();
  });
});

describe("resolveSlashSkillDisplay", () => {
  const skills = [makeSkill("data-analysis"), makeSkill("frontend-design")];

  it("resolves when the referenced skill exists and is enabled", () => {
    expect(resolveSlashSkillDisplay("/data-analysis go", skills)).toEqual({
      name: "data-analysis",
      remainingText: "go",
    });
  });

  it("returns null for a slash command that is not an installed skill", () => {
    expect(resolveSlashSkillDisplay("/hello world", skills)).toBeNull();
    expect(resolveSlashSkillDisplay("/unknown-skill do it", skills)).toBeNull();
  });

  it("returns null when the skill exists but is disabled", () => {
    expect(
      resolveSlashSkillDisplay("/legacy-skill x", [
        makeSkill("legacy-skill", { enabled: false }),
      ]),
    ).toBeNull();
  });

  it("resolves a differentiated display name/slug skill by its slug", () => {
    const differentiated = [makeSkill("数据分析", { slug: "data-analysis" })];

    expect(
      resolveSlashSkillDisplay("/data-analysis go", differentiated),
    ).toEqual({
      name: "data-analysis",
      remainingText: "go",
    });
    expect(resolveSlashSkillDisplay("/data-analysis", differentiated)).toEqual({
      name: "data-analysis",
      remainingText: "",
    });
    expect(resolveSlashSkillDisplay("/数据分析 go", differentiated)).toBeNull();
  });

  it("returns null for disabled, unknown, and reserved slash commands", () => {
    const skills = [
      makeSkill("数据分析", { slug: "data-analysis", enabled: false }),
    ];

    expect(resolveSlashSkillDisplay("/data-analysis go", skills)).toBeNull();
    expect(resolveSlashSkillDisplay("/unknown-skill do it", skills)).toBeNull();
    expect(resolveSlashSkillDisplay("/goal ship it", skills)).toBeNull();
  });

  it("does not resolve a skill resource id as a slash reference", () => {
    const resourceId = "11111111-1111-5111-8111-111111111111";
    const skills = [
      makeSkill("数据分析", {
        resource_id: resourceId,
        slug: "data-analysis",
      }),
    ];

    expect(resolveSlashSkillDisplay(`/${resourceId} go`, skills)).toBeNull();
    expect(resolveSlashSkillDisplay("/data-analysis go", skills)).toEqual({
      name: "data-analysis",
      remainingText: "go",
    });
  });

  it("skips disabled candidates and resolves the enabled slug match", () => {
    const skills = [
      makeSkill("shared", { enabled: false }),
      makeSkill("数据分析", { slug: "shared", enabled: true }),
    ];

    expect(resolveSlashSkillDisplay("/shared go", skills)).toEqual({
      name: "shared",
      remainingText: "go",
    });
  });
});
