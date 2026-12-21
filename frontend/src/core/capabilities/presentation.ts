import type { LucideIcon } from "lucide-react";

import type { Agent } from "@/core/agents/types";
import type { Locale } from "@/core/i18n";
import type { Skill } from "@/core/skills/type";

import {
  CURATED_CAPABILITY_COPY,
  type CuratedCapabilityCopyEntry,
} from "./curated-copy";

export interface CapabilityPresentation {
  title: string;
  description: string;
  icon?: LucideIcon;
}

const HAN_CHARACTER = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/;

type SkillPresentationInput = Pick<Skill, "slug" | "name"> &
  Partial<Pick<Skill, "description" | "category">> & {
    description_zh?: string | null;
  };

type AgentPresentationInput = Pick<
  Agent,
  "slug" | "name" | "display_name" | "description" | "provenance"
> & { can_modify?: boolean };

function pickText(value: string | null | undefined): string | undefined {
  const text = value?.trim();
  if (!text) return undefined;
  return text;
}

/**
 * Locale-neutral selection of the skill title fallback. zh-CN keeps the
 * canonical display name (the detail header's source of truth); en-US avoids
 * leaking Chinese canonical names by keeping a non-Chinese display name or
 * falling back to the authored slug once curated English copy is absent.
 */
function skillTitleFallback(
  skill: SkillPresentationInput,
  locale: Locale,
): string | undefined {
  const name = pickText(skill.name);
  const slug = pickText(skill.slug);
  if (locale !== "en-US") return name ?? slug;
  if (name && !HAN_CHARACTER.test(name)) return name;
  return slug ?? name;
}

function lookupCuratedCopy(
  slug: string | null | undefined,
  name: string | null | undefined,
): CuratedCapabilityCopyEntry | undefined {
  const key = pickText(slug) ?? pickText(name);
  if (!key || !Object.hasOwn(CURATED_CAPABILITY_COPY, key)) return undefined;
  return CURATED_CAPABILITY_COPY[key];
}

function localeText(
  copy: Partial<Record<Locale, string>> | undefined,
  locale: Locale,
): string | undefined {
  return pickText(copy?.[locale]);
}

export function presentSkill(
  skill: SkillPresentationInput,
  locale: Locale,
): CapabilityPresentation {
  // "public" is the official display bucket: canonical API mappers derive it
  // from the server-declared origin (bundled provenance), never from
  // can_modify, so owners keep curated copy for official skills.
  const curated =
    skill.category === "public"
      ? lookupCuratedCopy(skill.slug, skill.name)
      : undefined;
  const title =
    localeText(curated?.title, locale) ??
    skillTitleFallback(skill, locale) ??
    "";
  const sourceDescription =
    locale === "zh-CN"
      ? (pickText(skill.description_zh) ?? pickText(skill.description))
      : (pickText(skill.description) ?? pickText(skill.description_zh));
  const description =
    localeText(curated?.description, locale) ?? sourceDescription ?? "";
  return { title, description, icon: curated?.icon };
}

export function presentAgent(
  agent: AgentPresentationInput,
  locale: Locale,
): CapabilityPresentation {
  // Curated copy follows the server-declared origin (bundled), never the
  // viewer's edit permission: owners keep the official copy, and
  // user-created agents never get curated copy.
  const curated =
    agent.provenance === "bundled"
      ? lookupCuratedCopy(agent.slug, agent.name)
      : undefined;
  const title =
    pickText(agent.display_name) ??
    pickText(agent.name) ??
    pickText(agent.slug) ??
    "";
  const description =
    localeText(curated?.description, locale) ??
    pickText(agent.description) ??
    "";
  return { title, description, icon: undefined };
}

export function capabilitySearchText(
  presentation: CapabilityPresentation,
  identities: ReadonlyArray<string | null | undefined>,
): string {
  const parts = identities
    .map((identity) => pickText(identity))
    .filter((identity): identity is string => Boolean(identity));
  for (const text of [presentation.title, presentation.description]) {
    if (text) parts.push(text);
  }
  return parts.join(" ");
}
