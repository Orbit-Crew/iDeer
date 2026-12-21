import { describe, expect, test } from "vitest";

import { resolveChipLabel, resolvePillLabel } from "@/core/scenarios/labels";
import type { AgentPill, TaskChip } from "@/core/scenarios/types";

const pill: AgentPill = {
  agentSlug: "office-docs",
  label: "办公文档",
  chips: [],
};

const chip: TaskChip = {
  taskId: "word-editor",
  label: "Word 创建编辑",
  skillName: "anthropic-docx",
  promptTemplate: "…",
};

describe("resolvePillLabel", () => {
  test("prefers the scenarios.pills dictionary entry keyed by agent slug", () => {
    expect(
      resolvePillLabel({ pills: { "office-docs": "Office Documents" } }, pill),
    ).toBe("Office Documents");
  });

  test("falls back to the configured label when the slug is missing", () => {
    expect(resolvePillLabel({ pills: {} }, pill)).toBe("办公文档");
  });

  test("falls back when the dictionary block is absent", () => {
    expect(resolvePillLabel(undefined, pill)).toBe("办公文档");
    expect(resolvePillLabel(null, pill)).toBe("办公文档");
    expect(resolvePillLabel({}, pill)).toBe("办公文档");
  });
});

describe("resolveChipLabel", () => {
  test("prefers a taskId-keyed entry so shared-skill chips keep distinct labels", () => {
    const summarizeChip: TaskChip = {
      taskId: "meeting-minutes",
      label: "会议纪要",
      skillName: "summarize",
      promptTemplate: "…",
    };
    expect(
      resolveChipLabel(
        { chips: { summarize: "摘要", "meeting-minutes": "会议纪要" } },
        summarizeChip,
      ),
    ).toBe("会议纪要");
  });

  test("falls back to the skillName-keyed entry when no taskId entry exists", () => {
    expect(
      resolveChipLabel({ chips: { "anthropic-docx": "Word 创建编辑" } }, chip),
    ).toBe("Word 创建编辑");
  });

  test("falls back to the configured label when neither key resolves", () => {
    expect(resolveChipLabel({ chips: {} }, chip)).toBe("Word 创建编辑");
  });

  test("falls back when the dictionary block is absent", () => {
    expect(resolveChipLabel(undefined, chip)).toBe("Word 创建编辑");
    expect(resolveChipLabel(null, chip)).toBe("Word 创建编辑");
    expect(resolveChipLabel({}, chip)).toBe("Word 创建编辑");
  });
});
