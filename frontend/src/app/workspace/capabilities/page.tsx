import { redirect } from "next/navigation";

import { legacyRedirectTarget } from "@/app/workspace/agents/legacy-redirect";

const TABS = [
  "agents",
  "skills",
  "connectors",
  "plugins",
  "extensions",
] as const;

export default async function CapabilitiesPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const requested = Array.isArray(params.tab) ? params.tab[0] : params.tab;
  const tab = TABS.includes(requested as (typeof TABS)[number])
    ? requested!
    : "agents";
  const preserved: Record<string, string | string[] | undefined> = {};
  for (const [key, value] of Object.entries(params)) {
    if (key !== "tab") preserved[key] = value;
  }
  redirect(legacyRedirectTarget(`/workspace/capabilities/${tab}`, preserved));
}
