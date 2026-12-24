"use client";

import {
  BotIcon,
  DownloadIcon,
  LockIcon,
  MessageSquareIcon,
  StarIcon,
  Trash2Icon,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useDeleteAgent, useToggleAgentFavorite } from "@/core/agents";
import type { Agent } from "@/core/agents";
import { exportAgent } from "@/core/agents/api";
import { resolveAgentBadges } from "@/core/agents/badges";
import { agentInvocationName } from "@/core/agents/identity";
import { presentAgent } from "@/core/capabilities/presentation";
import { useI18n } from "@/core/i18n/hooks";
import { useSkills } from "@/core/skills/hooks";
import { pathOfThread } from "@/core/threads/utils";

interface AgentCardProps {
  agent: Agent;
}

export function AgentCard({ agent }: AgentCardProps) {
  const { locale, t } = useI18n();
  const presentation = presentAgent(agent, locale);
  const router = useRouter();
  const deleteAgent = useDeleteAgent();
  const toggleFavorite = useToggleAgentFavorite();
  const [deleteOpen, setDeleteOpen] = useState(false);
  const resourceIdentity = agent.resource_id ?? agent.name;
  const chatIdentity = agentInvocationName(agent);
  const { skills: skillCatalog } = useSkills();
  const badges = resolveAgentBadges(
    agent,
    skillCatalog,
    t.agents.toolGroupLabels,
    locale,
  );
  const [exporting, setExporting] = useState(false);

  function handleChat() {
    router.push(pathOfThread("new", { agent_name: chatIdentity }));
  }

  async function handleToggleFavorite() {
    try {
      await toggleFavorite.mutateAsync(
        agent.resource_id
          ? {
              id: agent.resource_id,
              isFavorited: agent.is_favorited ?? false,
            }
          : agent.name,
      );
      toast.success(
        agent.is_favorited ? t.agents.favoriteRemoved : t.agents.favoriteAdded,
      );
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleDelete() {
    try {
      await deleteAgent.mutateAsync(resourceIdentity);
      toast.success(t.agents.deleteSuccess);
      setDeleteOpen(false);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleExport() {
    setExporting(true);
    try {
      const blob = await exportAgent(resourceIdentity);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${agent.name}.zip`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      toast.success(t.agents.exportSuccess);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setExporting(false);
    }
  }

  return (
    <>
      <Card
        className="workbench-resource-card group flex flex-col transition-shadow hover:shadow-md"
        data-testid="agent-card"
      >
        <CardHeader className="pb-3">
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-center gap-2">
              <div className="bg-primary/10 text-primary flex h-9 w-9 shrink-0 items-center justify-center rounded-lg">
                <BotIcon className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <CardTitle className="type-body truncate">
                  <Link
                    href={`/workspace/agents/${resourceIdentity}`}
                    className="hover:underline"
                  >
                    {presentation.title}
                  </Link>
                  {agent.read_only && (
                    <Badge variant="outline" className="type-body ml-1.5">
                      <LockIcon className="mr-0.5 h-2.5 w-2.5" />
                      {t.agents.readOnly}
                    </Badge>
                  )}
                </CardTitle>
                <div className="mt-0.5 flex items-center gap-1.5">
                  {agent.model && (
                    <Badge variant="secondary" className="type-body">
                      {agent.model}
                    </Badge>
                  )}
                </div>
              </div>
            </div>
            <Button
              size="icon"
              variant="ghost"
              className="h-8 w-8 shrink-0"
              onClick={handleToggleFavorite}
              data-testid="agent-favorite-button"
            >
              <StarIcon
                className={`h-4 w-4 ${agent.is_favorited ? "fill-yellow-400 text-yellow-400" : "text-muted-foreground"}`}
              />
            </Button>
          </div>
          {presentation.description && (
            <CardDescription className="type-body mt-2 line-clamp-2">
              {presentation.description}
            </CardDescription>
          )}
        </CardHeader>

        {(badges.toolGroups.length > 0 || badges.skills.length > 0) && (
          <CardContent className="pt-0 pb-3">
            <div className="flex flex-wrap gap-1">
              {badges.toolGroups.map((group) => (
                <Badge
                  key={`tg:${group}`}
                  variant="outline"
                  className="type-body"
                >
                  {group}
                </Badge>
              ))}
              {badges.skills.map((skill) => (
                <Badge
                  key={`sk:${skill}`}
                  variant="secondary"
                  className="type-body"
                >
                  {skill}
                </Badge>
              ))}
            </div>
          </CardContent>
        )}

        <CardFooter className="mt-auto flex items-center justify-between gap-2 pt-3">
          <Button
            size="sm"
            className="flex-1"
            onClick={handleChat}
            data-testid="agent-chat-button"
          >
            <MessageSquareIcon className="mr-1.5 h-3.5 w-3.5" />
            {t.agents.chat}
          </Button>
          <div className="flex gap-1">
            <Button
              size="icon"
              variant="ghost"
              className="h-8 w-8 shrink-0"
              onClick={handleExport}
              disabled={exporting}
              title={t.common.export}
              data-testid="agent-export-button"
            >
              <DownloadIcon className="h-3.5 w-3.5" />
            </Button>
            {!agent.read_only && (
              <Button
                size="icon"
                variant="ghost"
                className="text-destructive hover:text-destructive h-8 w-8 shrink-0"
                onClick={() => setDeleteOpen(true)}
                title={t.agents.delete}
                data-testid="agent-delete-button"
              >
                <Trash2Icon className="h-3.5 w-3.5" />
              </Button>
            )}
          </div>
        </CardFooter>
      </Card>

      {/* Delete Confirm */}
      <Dialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t.agents.delete}</DialogTitle>
            <DialogDescription>{t.agents.deleteConfirm}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setDeleteOpen(false)}
              disabled={deleteAgent.isPending}
            >
              {t.common.cancel}
            </Button>
            <Button
              variant="destructive"
              onClick={handleDelete}
              disabled={deleteAgent.isPending}
            >
              {deleteAgent.isPending ? t.common.loading : t.common.delete}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
