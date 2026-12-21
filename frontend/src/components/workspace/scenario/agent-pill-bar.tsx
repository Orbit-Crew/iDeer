"use client";

import { useAgents } from "@/core/agents/hooks";
import { presentAgent } from "@/core/capabilities/presentation";
import { useI18n } from "@/core/i18n/hooks";
import { findAgentForPill } from "@/core/scenarios/descriptions";
import { resolvePillLabel } from "@/core/scenarios/labels";
import type { AgentPill } from "@/core/scenarios/types";

import { ChipBar } from "./chip-bar";

interface AgentPillBarProps {
  pills: AgentPill[];
  selectedSlug: string | null;
  onSelect: (agentSlug: string) => void;
}

export function AgentPillBar({
  pills,
  selectedSlug,
  onSelect,
}: AgentPillBarProps) {
  const { locale, t } = useI18n();
  const { agents } = useAgents();
  return (
    <ChipBar
      items={pills.map((pill) => {
        const agent = findAgentForPill(agents, pill.agentSlug);
        return {
          id: pill.agentSlug,
          label: resolvePillLabel(t.scenarios, pill),
          description: agent
            ? presentAgent(agent, locale).description || undefined
            : undefined,
        };
      })}
      selectedId={selectedSlug}
      onSelect={onSelect}
      variant="pill"
      testId="agent-pill-bar"
    />
  );
}
