"use client";

import { presentSkill } from "@/core/capabilities/presentation";
import { useI18n } from "@/core/i18n/hooks";
import { resolveChipLabel } from "@/core/scenarios/labels";
import type { TaskChip as TaskChipType } from "@/core/scenarios/types";
import { useSkills } from "@/core/skills/hooks";
import { resolveSkill } from "@/core/skills/identity";

import { ChipBar } from "./chip-bar";

interface TaskChipBarProps {
  chips: TaskChipType[];
  selectedTaskId: string | null;
  onSelect: (taskId: string) => void;
}

export function TaskChipBar({
  chips,
  selectedTaskId,
  onSelect,
}: TaskChipBarProps) {
  const { skills } = useSkills();
  const { locale, t } = useI18n();
  return (
    <ChipBar
      items={chips.map((chip) => {
        const skill = resolveSkill(skills, chip.skillName);
        return {
          id: chip.taskId,
          label: resolveChipLabel(t.scenarios, chip),
          description: skill
            ? presentSkill(skill, locale).description || undefined
            : undefined,
        };
      })}
      selectedId={selectedTaskId}
      onSelect={onSelect}
      variant="chip"
      testId="task-chip-bar"
    />
  );
}
