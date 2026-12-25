"use client";

import { SearchIcon } from "lucide-react";
import dynamic from "next/dynamic";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";

import { Input } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { WorkspaceSidebarTrigger } from "@/components/workspace/workspace-sidebar-trigger";
import { useAuth } from "@/core/auth/AuthProvider";
import { useI18n } from "@/core/i18n/hooks";
import { env } from "@/env";

import { SkillDiagnostics } from "../capabilities/skill-diagnostics";

import { AgentList } from "./agent-list";
import { ConnectorList } from "./connector-list";
import { SkillList } from "./skill-list";

// Heavy management surfaces stay behind a dynamic boundary so the capability
// center's initial chunk only ships the resource lists.
const PluginGallery = dynamic(() =>
  import("../capabilities/plugin-gallery").then(
    (module) => module.PluginGallery,
  ),
);
const ExtensionGallery = dynamic(() =>
  import("../capabilities/extension-gallery").then(
    (module) => module.ExtensionGallery,
  ),
);

const RESOURCE_TABS = [
  "agents",
  "skills",
  "connectors",
  "plugins",
  "extensions",
] as const;

type ResourceTab = (typeof RESOURCE_TABS)[number];

export function ResourceGallery({
  defaultTab = "agents",
}: {
  defaultTab?: ResourceTab;
}) {
  const { t } = useI18n();
  const { user } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [query, setQuery] = useState("");
  const pathTab = pathname.split("/").at(-1) as ResourceTab;
  const activeTab = RESOURCE_TABS.includes(pathTab) ? pathTab : defaultTab;
  const isAdmin = user?.system_role === "super_admin";
  const searchLabel =
    activeTab === "extensions"
      ? t.extensions.search
      : activeTab === "connectors" || activeTab === "plugins"
        ? t.capabilities.searchPlugins
        : t.capabilities.searchSkills;

  return (
    <div className="workbench-resource-surface flex h-full flex-col gap-6 p-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <WorkspaceSidebarTrigger className="md:hidden" />
          <div className="min-w-0">
            <h1 className="type-page-title font-bold">{t.resources.title}</h1>
            <p className="text-muted-foreground">{t.resources.description}</p>
          </div>
        </div>
        <div className="relative w-full md:w-64">
          <SearchIcon className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2" />
          <Input
            className="pl-8"
            aria-label={searchLabel}
            placeholder={searchLabel}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>
      </div>

      <Tabs
        value={activeTab}
        onValueChange={(value) =>
          router.push(`/workspace/capabilities/${value}`)
        }
        className="flex-1"
      >
        <TabsList>
          <TabsTrigger value="agents">{t.resources.experts}</TabsTrigger>
          <TabsTrigger value="skills">{t.resources.skills}</TabsTrigger>
          <TabsTrigger value="connectors">{t.resources.connectors}</TabsTrigger>
          <TabsTrigger value="plugins">{t.capabilities.plugins}</TabsTrigger>
          <TabsTrigger value="extensions">{t.extensions.title}</TabsTrigger>
        </TabsList>

        <TabsContent value="agents" className="flex-1">
          <AgentList />
        </TabsContent>

        <TabsContent value="skills" className="flex-1">
          {/* Skills are governed exclusively through the canonical
              `/api/resources` SkillList; diagnostics is the one stateless
              upstream admin panel kept here. */}
          {isAdmin && env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY !== "true" && (
            <SkillDiagnostics key={user?.id} userId={user?.id ?? ""} />
          )}
          <SkillList />
        </TabsContent>

        <TabsContent value="connectors" className="flex-1">
          <ConnectorList />
        </TabsContent>

        <TabsContent value="plugins" className="flex-1">
          <PluginGallery query={query} />
        </TabsContent>

        <TabsContent value="extensions" className="flex-1">
          <ExtensionGallery query={query} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
