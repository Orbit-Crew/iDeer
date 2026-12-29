import { describe, expect, it } from "vitest";

import { enUS } from "@/core/i18n/locales/en-US";
import { zhCN } from "@/core/i18n/locales/zh-CN";
import { buildScenarioSubmissionBinding } from "@/core/scenarios/binding";
import {
  scenarioBindingReason,
  scenarioTaskLabel,
} from "@/core/scenarios/labels";

const CHINESE = /[\u4e00-\u9fff]/;

describe("scenarioTaskLabel", () => {
  it("resolves a recent-task card name from task_id/scenario in en-US", () => {
    const label = scenarioTaskLabel(
      enUS,
      {
        taskId: "data-report",
        scenarioId: "daily",
        agentSlug: "data-analysis",
      },
      enUS.workbench.defaultTaskType,
    );

    expect(label).toBe("Data Analysis Report");
    expect(label).not.toMatch(CHINESE);
  });

  it("keeps the zh-CN dictionary name for the same task", () => {
    expect(
      scenarioTaskLabel(
        zhCN,
        {
          taskId: "data-report",
          scenarioId: "daily",
          agentSlug: "data-analysis",
        },
        zhCN.workbench.defaultTaskType,
      ),
    ).toBe("数据分析报告");
  });

  it("finds a task by task_id alone when scenario/agent are absent", () => {
    const label = scenarioTaskLabel(
      enUS,
      { taskId: "spec-implementation" },
      enUS.workbench.defaultTaskType,
    );

    expect(label).toBe("Implement to Spec");
    expect(label).not.toMatch(CHINESE);
  });

  it("falls back to the localized default instead of leaking a Chinese label", () => {
    expect(
      scenarioTaskLabel(
        enUS,
        { taskId: "unknown-task" },
        enUS.workbench.defaultTaskType,
      ),
    ).toBe("Conversation task");
    expect(scenarioTaskLabel(enUS, {}, enUS.workbench.defaultTaskType)).toBe(
      "Conversation task",
    );
  });
});

describe("scenario binding reason codes", () => {
  it("returns reason codes instead of localized strings from the binding", () => {
    const binding = buildScenarioSubmissionBinding({
      baseContext: { mode: "flash" },
      selectedPill: { scenarioId: "professional", agentSlug: "fault-zeroing" },
      selectedChip: {
        scenarioId: "professional",
        agentSlug: "fault-zeroing",
        taskId: "fault-zeroing",
      },
      agent: { resource_id: "fault-agent-id", slug: "fault-zeroing" },
      agentDetails: { skills: ["other-skill-id"] },
      skills: [
        {
          resource_id: "fault-skill-id",
          slug: "fault-zeroing",
          name: "Fault zeroing",
        },
      ],
    });

    expect(binding).toEqual({
      valid: false,
      reasonCode: "reselect_task",
    });
  });

  it("returns the agent_loading code when the expert has no resource id yet", () => {
    const binding = buildScenarioSubmissionBinding({
      baseContext: { mode: "flash" },
      selectedPill: { scenarioId: "daily", agentSlug: "office-docs" },
      selectedChip: null,
      agent: { slug: "office-docs" },
      skills: [],
    });

    expect(binding).toEqual({
      valid: false,
      reasonCode: "agent_loading",
    });
  });

  it("translates reason codes to English in en-US", () => {
    expect(scenarioBindingReason(enUS, "reselect_task")).toBe(
      "Please select a task under the current expert again before submitting.",
    );
    expect(scenarioBindingReason(enUS, "agent_loading")).toBe(
      "The expert is still loading. Please try again later.",
    );
    expect(scenarioBindingReason(enUS, "reselect_task")).not.toMatch(CHINESE);
  });

  it("keeps the original zh-CN wording for reason codes", () => {
    expect(scenarioBindingReason(zhCN, "reselect_task")).toBe(
      "请重新选择当前专家下的任务后再提交。",
    );
    expect(scenarioBindingReason(zhCN, "agent_loading")).toBe(
      "当前专家仍在加载，请稍后再提交。",
    );
  });
});

describe("workflow download titles", () => {
  it("exposes English download titles in en-US", () => {
    expect(enUS.workflows.downloadRecordMarkdown).toBe("Run record (Markdown)");
    expect(enUS.workflows.downloadRecordJsonl).toBe("Event log (JSONL)");
    expect(enUS.workflows.downloadRecordMarkdown).not.toMatch(CHINESE);
    expect(enUS.workflows.downloadRecordJsonl).not.toMatch(CHINESE);
  });

  it("keeps the original zh-CN download titles", () => {
    expect(zhCN.workflows.downloadRecordMarkdown).toBe("运行记录 (Markdown)");
    expect(zhCN.workflows.downloadRecordJsonl).toBe("事件日志 (JSONL)");
  });
});
