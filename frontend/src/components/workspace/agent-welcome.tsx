"use client";

import { BotIcon } from "lucide-react";

import { type Agent } from "@/core/agents";
import { cn } from "@/lib/utils";

export function AgentWelcome({
  className,
  agent,
  agentName,
  title,
  description: presentedDescription,
}: {
  className?: string;
  agent: Agent | null | undefined;
  agentName: string;
  title?: string;
  description?: string;
}) {
  const pick = (value: string | null | undefined) => {
    const trimmed = value?.trim();
    if (!trimmed) return undefined;
    return trimmed;
  };
  const displayName =
    pick(title) ?? pick(agent?.display_name) ?? pick(agent?.name) ?? agentName;
  const description = presentedDescription ?? agent?.description;

  return (
    <div
      className={cn(
        "mx-auto flex w-full flex-col items-center justify-center gap-2 px-8 py-4 text-center",
        className,
      )}
    >
      <div className="bg-primary/10 flex h-12 w-12 items-center justify-center rounded-full">
        <BotIcon className="text-primary h-6 w-6" />
      </div>
      <h2 className="type-page-title font-bold">{displayName}</h2>
      {description && (
        <p className="text-muted-foreground type-supporting max-w-sm">
          {description}
        </p>
      )}
    </div>
  );
}
