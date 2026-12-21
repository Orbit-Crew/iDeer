import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  buildScenarioSubmissionBinding,
  useScenarioBinding,
} from "@/core/scenarios/binding";
import { getChipsByPill } from "@/core/scenarios/config";

describe("useScenarioBinding", () => {
  it("does not retain a paper-review Skill when the Expert switches to fault-zeroing", () => {
    const binding = buildScenarioSubmissionBinding({
      baseContext: {
        mode: "flash",
        agent_resource_id: "old-paper-agent",
        skill_resource_id: "paper-skill-id",
        skill_name: "academic-paper-review",
      },
      selectedPill: { scenarioId: "professional", agentSlug: "fault-zeroing" },
      selectedChip: null,
      agent: { resource_id: "fault-agent-id", slug: "fault-zeroing" },
      agentDetails: { skills: ["fault-skill-id"] },
      skills: [
        {
          resource_id: "paper-skill-id",
          slug: "academic-paper-review",
          name: "Academic paper review",
        },
        {
          resource_id: "fault-skill-id",
          slug: "fault-zeroing",
          name: "Fault zeroing",
        },
      ],
    });

    expect(binding).toMatchObject({
      valid: true,
      context: {
        agent_resource_id: "fault-agent-id",
        agent_name: "fault-zeroing",
      },
    });
    expect(binding.valid).toBe(true);
    if (!binding.valid) throw new Error("expected valid binding");
    expect(binding.context).not.toHaveProperty("skill_resource_id");
    expect(binding.context).not.toHaveProperty("skill_name");
  });

  it("rejects a selected Task Skill outside the loaded Expert closure", () => {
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
      reason: "请重新选择当前专家下的任务后再提交。",
    });
  });

  it("resolves legacy display-name and mixed-case closure references", () => {
    const binding = buildScenarioSubmissionBinding({
      baseContext: { mode: "flash" },
      selectedPill: { scenarioId: "daily", agentSlug: "data-analysis" },
      selectedChip: {
        scenarioId: "daily",
        agentSlug: "data-analysis",
        taskId: "data-report",
      },
      agent: { resource_id: "data-analysis-agent-id", slug: "data-analysis" },
      agentDetails: { skills: [" 数据分析报告 ", " DATA-REPORT "] },
      skills: [
        {
          resource_id: "data-report-skill-id",
          slug: "data-report",
          name: "数据分析报告",
        },
      ],
    });

    expect(binding.valid).toBe(true);
    if (!binding.valid) throw new Error("expected valid binding");
    expect(binding.context).toMatchObject({
      skill_name: "data-report",
      skill_resource_id: "data-report-skill-id",
    });
  });

  it("prefers slug matches over name matches when resolving the task skill", () => {
    const binding = buildScenarioSubmissionBinding({
      baseContext: { mode: "flash" },
      selectedPill: { scenarioId: "daily", agentSlug: "data-analysis" },
      selectedChip: {
        scenarioId: "daily",
        agentSlug: "data-analysis",
        taskId: "data-report",
      },
      agent: { resource_id: "data-analysis-agent-id", slug: "data-analysis" },
      agentDetails: { skills: ["slug-match-id"] },
      skills: [
        {
          resource_id: "name-match-id",
          slug: "name-match",
          name: "data-report",
        },
        {
          resource_id: "slug-match-id",
          slug: "data-report",
          name: "数据分析报告",
        },
      ],
    });

    expect(binding.valid).toBe(true);
    if (!binding.valid) throw new Error("expected valid binding");
    expect(binding.context).toMatchObject({
      skill_name: "data-report",
      skill_resource_id: "slug-match-id",
    });
  });

  it("writes the resolved invocation slug as the skill context name", () => {
    const binding = buildScenarioSubmissionBinding({
      baseContext: { mode: "flash" },
      selectedPill: { scenarioId: "daily", agentSlug: "data-analysis" },
      selectedChip: {
        scenarioId: "daily",
        agentSlug: "data-analysis",
        taskId: "data-report",
      },
      agent: { resource_id: "data-analysis-agent-id", slug: "data-analysis" },
      agentDetails: { skills: ["renamed-skill-id"] },
      skills: [
        {
          resource_id: "renamed-skill-id",
          slug: "data-report-v2",
          name: "data-report",
        },
      ],
    });

    expect(binding.valid).toBe(true);
    if (!binding.valid) throw new Error("expected valid binding");
    expect(binding.context).toMatchObject({
      skill_name: "data-report-v2",
      skill_resource_id: "renamed-skill-id",
    });
  });

  it("trims skill identity fields during resolution", () => {
    const binding = buildScenarioSubmissionBinding({
      baseContext: { mode: "flash" },
      selectedPill: { scenarioId: "daily", agentSlug: "data-analysis" },
      selectedChip: {
        scenarioId: "daily",
        agentSlug: "data-analysis",
        taskId: "data-report",
      },
      agent: { resource_id: "data-analysis-agent-id", slug: "data-analysis" },
      agentDetails: { skills: ["  data-report  "] },
      skills: [
        {
          resource_id: "data-report-skill-id",
          slug: "  Data-Report  ",
          name: "数据分析报告",
        },
      ],
    });

    expect(binding.valid).toBe(true);
    if (!binding.valid) throw new Error("expected valid binding");
    expect(binding.context).toMatchObject({
      skill_name: "Data-Report",
      skill_resource_id: "data-report-skill-id",
    });
  });

  it("selects the scenario and Agent pill for a configured agent", () => {
    const { result } = renderHook(() => useScenarioBinding());

    act(() => result.current.selectAgent("fault-zeroing"));

    expect(result.current.selectedScenario).toBe("professional");
    expect(result.current.selectedPill).toEqual({
      scenarioId: "professional",
      agentSlug: "fault-zeroing",
    });
  });

  it("starts on creative and derives Agent-only binding", () => {
    const { result } = renderHook(() => useScenarioBinding());

    act(() => result.current.selectScenario("daily"));
    act(() => result.current.togglePill("office-docs"));

    expect(result.current.selectedScenario).toBe("daily");
    expect(result.current.activeBinding).toMatchObject({
      agentSlug: "office-docs",
      agentName: "办公文档",
      skillName: null,
      promptTemplate: null,
    });
  });

  it("keeps skill and prompt together and clears them on re-click", () => {
    const { result } = renderHook(() => useScenarioBinding("daily"));
    act(() => result.current.togglePill("office-docs"));
    act(() => result.current.toggleChip("word-editor"));

    expect(result.current.activeBinding).toMatchObject({
      skillName: "anthropic-docx",
      promptTemplate:
        "请处理以下 Word 文档。目标：[要完成的事情]；材料：[上传文件或粘贴内容]；要求：[格式/语气/保留内容]。请先概括处理方案，再完成修改并列出变更点与待确认项。",
    });
    expect(result.current.activeBinding.tags.at(-1)).toEqual({
      id: "task:word-editor",
      text: "anthropic-docx",
      kind: "task",
    });

    act(() => result.current.toggleChip("word-editor"));
    expect(result.current.activeBinding?.skillName).toBeNull();
    expect(result.current.activeBinding?.promptTemplate).toBeNull();
    expect(result.current.activeBinding.tags).toHaveLength(1);
  });

  it("does not cancel the active scenario and rejects an unknown chip", () => {
    const { result } = renderHook(() => useScenarioBinding("daily"));
    act(() => result.current.selectScenario("daily"));
    act(() => result.current.togglePill("office-docs"));
    act(() => result.current.toggleChip("missing"));

    expect(result.current.selectedScenario).toBe("daily");
    expect(result.current.selectedChip).toBeNull();
  });

  it("rejects a chip that does not belong to the selected Agent Pill", () => {
    const { result } = renderHook(() => useScenarioBinding("daily"));
    act(() => result.current.togglePill("office-docs"));
    act(() => result.current.toggleChip("excel-data-analysis"));

    expect(result.current.selectedChip).toBeNull();
  });

  it("writes localized label fields while keeping stable submission identity", () => {
    const binding = buildScenarioSubmissionBinding({
      baseContext: { mode: "flash" },
      selectedPill: {
        scenarioId: "professional",
        agentSlug: "mattpocock-skills",
      },
      selectedChip: {
        scenarioId: "professional",
        agentSlug: "mattpocock-skills",
        taskId: "spec-implementation",
      },
      agent: {
        resource_id: "matt-agent-id",
        slug: "mattpocock-skills",
      },
      agentDetails: { skills: ["implement-skill-id"] },
      skills: [
        {
          resource_id: "implement-skill-id",
          slug: "implement",
          name: "Implement from spec",
        },
      ],
      labels: {
        agent: "Code Development",
        task: "Implement to Spec",
      },
    });

    expect(binding.valid).toBe(true);
    if (!binding.valid) throw new Error("expected valid binding");
    expect(binding.context).toMatchObject({
      scenario_id: "professional",
      agent_name: "mattpocock-skills",
      agent_resource_id: "matt-agent-id",
      agent_label: "Code Development",
      skill_name: "implement",
      skill_resource_id: "implement-skill-id",
      task_id: "spec-implementation",
      task_label: "Implement to Spec",
    });
  });

  it("binds the daily data-analysis data-report chip through the agent closure", () => {
    const binding = buildScenarioSubmissionBinding({
      baseContext: { mode: "flash" },
      selectedPill: { scenarioId: "daily", agentSlug: "data-analysis" },
      selectedChip: {
        scenarioId: "daily",
        agentSlug: "data-analysis",
        taskId: "data-report",
      },
      agent: { resource_id: "data-analysis-agent-id", slug: "data-analysis" },
      agentDetails: { skills: ["data-report-skill-id"] },
      skills: [
        {
          resource_id: "data-report-skill-id",
          slug: "data-report",
          name: "数据分析报告",
        },
      ],
    });

    expect(binding.valid).toBe(true);
    if (!binding.valid) throw new Error("expected valid binding");
    const chip = getChipsByPill("daily", "data-analysis").find(
      (entry) => entry.taskId === "data-report",
    );
    expect(binding.context).toMatchObject({
      context_source: "scenario_binding",
      scenario_id: "daily",
      agent_name: "data-analysis",
      agent_resource_id: "data-analysis-agent-id",
      skill_name: "data-report",
      skill_resource_id: "data-report-skill-id",
      task_id: "data-report",
      task_label: "数据分析报告",
      prompt_template: chip?.promptTemplate,
    });
  });
});
