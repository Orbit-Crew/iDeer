"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  DownloadIcon,
  LoaderIcon,
  SparklesIcon,
  UploadIcon,
} from "lucide-react";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { type ChangeEvent, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuth } from "@/core/auth/AuthProvider";
import {
  capabilitySearchText,
  presentSkill,
} from "@/core/capabilities/presentation";
import { useI18n } from "@/core/i18n/hooks";
import {
  formatSkillSecurityFindings,
  importSkill,
  MAX_SKILL_ARCHIVE_UPLOAD_BYTES,
  SkillRequestError,
} from "@/core/skills/api";
import { useEnableSkill, useSkills } from "@/core/skills/hooks";
import type { Skill } from "@/core/skills/type";
import { env } from "@/env";

import { CapabilityCard, CapabilityIcon } from "./capability-card";
import { SkillDiagnostics } from "./skill-diagnostics";

const SkillExportDialog = dynamic(() => import("./skill-export-dialog"), {
  ssr: false,
});

export function SkillGallery({ query = "" }: { query?: string } = {}) {
  const { t } = useI18n();
  const { user } = useAuth();
  const { skills, isLoading, error } = useSkills();
  const adminRequired =
    error instanceof SkillRequestError && error.isAdminRequired;
  return (
    <div>
      {user?.system_role === "super_admin" &&
        env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" && (
          <SkillDiagnostics key={user.id} userId={user.id} />
        )}
      {isLoading ? (
        <div className="text-muted-foreground type-supporting">
          {t.common.loading}
        </div>
      ) : adminRequired ? (
        <div className="text-muted-foreground type-supporting">
          {t.settings.skills.adminRequired}
        </div>
      ) : error ? (
        <div>
          {t.common.error} {error.message}
        </div>
      ) : (
        <SkillList skills={skills} query={query} />
      )}
    </div>
  );
}

function SkillList({ skills, query }: { skills: Skill[]; query: string }) {
  const { t, locale } = useI18n();
  const router = useRouter();
  function sourceLabel(skill: Skill) {
    if (skill.category === "public") return t.capabilities.builtin;
    if (skill.category === "custom") return t.capabilities.custom;
    if (skill.category === "integrations")
      return t.capabilities.integrationSkills;
    return t.capabilities.sharedSkills;
  }

  const { user } = useAuth();
  // Upstream compared against the legacy "admin" role; the backend's admin
  // routes (skill install/export/toggle) resolve to super_admin only.
  const isAdmin = user?.system_role === "super_admin";
  const [exportName, setExportName] = useState<string | null>(null);
  const [filter, setFilter] = useState<string>("public");
  const { mutate: enableSkill, isPending: isEnabling } = useEnableSkill();
  const [selectedSkill, setSelectedSkill] = useState<Skill | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const queryClient = useQueryClient();
  const { mutateAsync: uploadSkillArchive, isPending: isUploading } =
    useMutation({
      mutationFn: (archive: File) => importSkill(archive),
      onSuccess: () => {
        void queryClient.invalidateQueries({ queryKey: ["skills"] });
      },
    });
  const isArchiveUploadDisabled =
    isUploading || !isAdmin || env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true";
  const presentedSkills = useMemo(
    () =>
      skills.map((skill) => ({
        skill,
        presentation: presentSkill(skill, locale),
      })),
    [skills, locale],
  );
  const filteredSkills = useMemo(
    () =>
      presentedSkills.filter(
        ({ skill, presentation }) =>
          (filter === "all" || skill.category === filter) &&
          capabilitySearchText(presentation, [skill.name, skill.slug])
            .toLowerCase()
            .includes(query.trim().toLowerCase()),
      ),
    [presentedSkills, filter, query],
  );
  const handleCreateSkill = () => {
    router.push("/workspace/chats/new?mode=skill");
  };
  const handleSkillArchive = async (event: ChangeEvent<HTMLInputElement>) => {
    if (isUploading) {
      event.target.value = "";
      return;
    }
    const archive = event.target.files?.[0];
    event.target.value = "";
    if (!archive) return;
    if (!archive.name.toLowerCase().endsWith(".skill")) {
      toast.error(t.settings.skills.invalidArchive);
      return;
    }
    if (archive.size > MAX_SKILL_ARCHIVE_UPLOAD_BYTES) {
      toast.error(t.settings.skills.archiveTooLarge);
      return;
    }

    try {
      await uploadSkillArchive(archive);
      toast.success(t.settings.skills.importSuccess);
      setFilter("custom");
    } catch (error) {
      if (error instanceof SkillRequestError && error.isAdminRequired) {
        toast.error(t.settings.skills.installAdminRequired);
      } else if (error instanceof SkillRequestError && error.status === 413) {
        toast.error(t.settings.skills.archiveTooLarge);
      } else if (
        error instanceof SkillRequestError &&
        error.findings.length > 0
      ) {
        toast.error(
          `${error.message}\n${formatSkillSecurityFindings(error.findings)}`,
        );
      } else {
        toast.error(
          error instanceof Error
            ? error.message
            : t.settings.skills.installFailed,
        );
      }
    }
  };
  const selectedPresentation = selectedSkill
    ? presentSkill(selectedSkill, locale)
    : null;
  return (
    <div className="flex w-full flex-col gap-4">
      {exportName &&
        isAdmin &&
        env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" && (
          <SkillExportDialog
            key={`${user.id}:${exportName}`}
            name={exportName}
            onClose={() => setExportName(null)}
          />
        )}
      <div>
        <h2 className="text-base font-semibold">
          {t.capabilities.availableSkills}
        </h2>
        <p className="text-muted-foreground type-supporting mt-1.5">
          {t.capabilities.skillHint}
        </p>
      </div>
      <header className="mt-2 flex flex-wrap items-center justify-between gap-3">
        <Tabs value={filter} onValueChange={setFilter}>
          <TabsList className="bg-muted/50 h-9 rounded-lg">
            <TabsTrigger
              value="public"
              className="type-compact rounded-md px-3"
            >
              {t.capabilities.builtin}
            </TabsTrigger>
            <TabsTrigger
              value="community"
              className="type-compact rounded-md px-3"
            >
              {t.capabilities.community}
            </TabsTrigger>
            <TabsTrigger
              value="custom"
              className="type-compact rounded-md px-3"
            >
              {t.capabilities.custom}
            </TabsTrigger>
            <TabsTrigger value="all" className="type-compact rounded-md px-3">
              {t.capabilities.allSkills}
            </TabsTrigger>
          </TabsList>
        </Tabs>
        <div className="flex gap-2">
          <input
            ref={fileInputRef}
            type="file"
            accept=".skill"
            disabled={isArchiveUploadDisabled}
            className="sr-only"
            onChange={handleSkillArchive}
          />
          {isAdmin && (
            <Button
              size="sm"
              variant="outline"
              disabled={isArchiveUploadDisabled}
              onClick={() => fileInputRef.current?.click()}
            >
              {isUploading ? (
                <LoaderIcon className="size-4 animate-spin" />
              ) : (
                <UploadIcon className="size-4" />
              )}
              {isUploading
                ? t.settings.skills.installingArchive
                : t.settings.skills.installFromFile}
            </Button>
          )}
          <Button size="sm" onClick={handleCreateSkill}>
            <SparklesIcon className="size-4" />
            {t.settings.skills.createSkill}
          </Button>
        </div>
      </header>
      {query.trim() &&
      (filter === "community" || filteredSkills.length === 0) ? (
        <div className="text-muted-foreground type-supporting py-20 text-center">
          {t.capabilities.noResults}
        </div>
      ) : filter === "community" ? (
        <Empty className="mt-5 rounded-2xl border border-dashed py-20">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <SparklesIcon />
            </EmptyMedia>
            <EmptyTitle>{t.capabilities.communityTitle}</EmptyTitle>
            <EmptyDescription>
              {t.capabilities.communityDescription}
            </EmptyDescription>
          </EmptyHeader>
          {isAdmin && (
            <EmptyContent>
              <Button
                variant="outline"
                disabled={isArchiveUploadDisabled}
                onClick={() => fileInputRef.current?.click()}
              >
                <UploadIcon />
                {t.settings.skills.installFromFile}
              </Button>
            </EmptyContent>
          )}
        </Empty>
      ) : filteredSkills.length === 0 ? (
        <EmptySkill onCreateSkill={handleCreateSkill} />
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {filteredSkills.map(({ skill, presentation }) => {
            return (
              <CapabilityCard
                key={skill.name}
                name={presentation.title}
                description={presentation.description}
                label={sourceLabel(skill)}
                icon={
                  <CapabilityIcon
                    name={skill.name}
                    skill
                    icon={presentation.icon}
                  />
                }
                status={
                  <>
                    <span
                      className={
                        skill.enabled
                          ? "size-1.5 rounded-full bg-emerald-500"
                          : "bg-muted-foreground/40 size-1.5 rounded-full"
                      }
                    />
                    {skill.enabled
                      ? t.capabilities.enabled
                      : t.capabilities.disabled}
                  </>
                }
                onDetails={() => setSelectedSkill(skill)}
                detailsLabel={`${t.capabilities.details} ${presentation.title}`}
              >
                <Button
                  variant="ghost"
                  size="sm"
                  className="type-compact h-8"
                  onClick={() => setSelectedSkill(skill)}
                >
                  {t.capabilities.details}
                </Button>
                <Switch
                  aria-label={`${t.capabilities.skillEnabled} ${presentation.title}`}
                  checked={skill.enabled}
                  disabled={
                    env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true" ||
                    !isAdmin ||
                    isEnabling
                  }
                  onCheckedChange={(enabled) =>
                    enableSkill(
                      { skillName: skill.name, enabled },
                      { onError: (error) => toast.error(error.message) },
                    )
                  }
                />
              </CapabilityCard>
            );
          })}
        </div>
      )}
      <Dialog
        open={selectedSkill !== null}
        onOpenChange={(open) => !open && setSelectedSkill(null)}
      >
        <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-xl">
          {selectedSkill && selectedPresentation && (
            <>
              <DialogHeader>
                <CapabilityIcon
                  name={selectedSkill.name}
                  skill
                  icon={selectedPresentation.icon}
                />
                <DialogTitle className="mt-3">
                  {selectedPresentation.title}
                </DialogTitle>
                {selectedSkill.slug &&
                  selectedSkill.slug !== selectedPresentation.title && (
                    <DialogDescription className="type-compact font-mono">
                      {selectedSkill.slug}
                    </DialogDescription>
                  )}
              </DialogHeader>
              <div className="text-muted-foreground type-supporting leading-7 whitespace-pre-wrap">
                {selectedPresentation.description}
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
                <span className="text-muted-foreground type-compact">
                  {selectedSkill.license || sourceLabel(selectedSkill)}
                </span>
                <div className="flex gap-2">
                  {/* Export is a permission action, not an origin display:
                      gate on can_modify (the backend export endpoint only
                      requires visibility), matching the detail page. */}
                  {isAdmin && selectedSkill.can_modify && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true"}
                      onClick={() => {
                        setExportName(selectedSkill.name);
                        setSelectedSkill(null);
                      }}
                    >
                      <DownloadIcon className="size-4" />
                      {t.settings.skills.exportSkill}
                    </Button>
                  )}
                </div>
              </div>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}

function EmptySkill({ onCreateSkill }: { onCreateSkill: () => void }) {
  const { t } = useI18n();
  return (
    <Empty>
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <SparklesIcon />
        </EmptyMedia>
        <EmptyTitle>{t.settings.skills.emptyTitle}</EmptyTitle>
        <EmptyDescription>
          {t.settings.skills.emptyDescription}
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <Button onClick={onCreateSkill}>{t.settings.skills.emptyButton}</Button>
      </EmptyContent>
    </Empty>
  );
}
