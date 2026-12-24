export interface Skill {
  resource_id?: string;
  slug?: string;
  read_only?: boolean;
  name: string;
  description: string;
  description_zh?: string | null;
  category: string;
  /** Server-declared origin ("bundled" | "user"); display category never reverse-derives it. */
  provenance?: string;
  license: string;
  enabled: boolean;
  visibility?: string | null;
  owner_id?: string | null;
  department_id?: string | null;
  is_favorited?: boolean;
  latest_version?: number;
  draft_revision?: number;
  can_modify?: boolean;
  system_owned?: boolean;
  allowed_tools?: string[] | null;
  requires_internet?: boolean;
  skill_md?: string;
  published_at?: string | null;
  editable: boolean;
}

export interface SkillLoadDiagnostic {
  package: string;
  path: "SKILL.md";
  code: "invalid_frontmatter";
  hint?: "quote_colon_value" | null;
  line?: number | null;
  column?: number | null;
}
