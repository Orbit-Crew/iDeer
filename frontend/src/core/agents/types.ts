import type { KnowledgeScopeSnapshot } from "@/core/knowledge";

export interface AgentModelSettings {
  temperature?: number | null;
  max_tokens?: number | null;
}

export type ReasoningEffort = "low" | "medium" | "high";

export interface Agent {
  resource_id?: string;
  slug?: string;
  read_only?: boolean;
  visibility?: string;
  owner_id?: string | null;
  department_id?: string | null;
  latest_version?: number;
  draft_revision?: number;
  can_modify?: boolean;
  system_owned?: boolean;
  is_favorited?: boolean;
  /** Server-declared origin ("bundled" | "user"); drives curated copy, never inferred from can_modify. */
  provenance?: string;
  name: string;
  display_name?: string | null;
  description: string;
  model: string | null;
  tool_groups: string[] | null;
  skills: string[] | null;
  mcp_plugins?: string[] | null;
  knowledge_scope?: KnowledgeScopeSnapshot | null;
  allowed_subagents?: string[] | null;
  model_settings?: AgentModelSettings | null;
  thinking_enabled?: boolean | null;
  reasoning_effort?: ReasoningEffort | null;
  soul?: string | null;
}

export interface CreateAgentRequest {
  name: string;
  display_name?: string | null;
  description?: string;
  model?: string | null;
  tool_groups?: string[] | null;
  skills?: string[] | null;
  mcp_plugins?: string[] | null;
  knowledge_scope?: KnowledgeScopeSnapshot | null;
  allowed_subagents?: string[] | null;
  model_settings?: AgentModelSettings | null;
  thinking_enabled?: boolean | null;
  reasoning_effort?: ReasoningEffort | null;
  soul?: string;
  visibility?: string;
  knowledge_dependencies?: UpdateAgentRequest["knowledge_dependencies"];
}

export interface PortableAgentDefinition extends CreateAgentRequest {
  name: string;
  memory_enabled?: boolean;
}

export interface AgentPackage {
  format: "deerflow.custom-agent";
  version: 1;
  agent: PortableAgentDefinition;
}

export interface UpdateAgentRequest {
  display_name?: string | null;
  description?: string | null;
  model?: string | null;
  tool_groups?: string[] | null;
  skills?: string[] | null;
  mcp_plugins?: string[] | null;
  knowledge_scope?: KnowledgeScopeSnapshot | null;
  allowed_subagents?: string[] | null;
  model_settings?: AgentModelSettings | null;
  thinking_enabled?: boolean | null;
  reasoning_effort?: ReasoningEffort | null;
  soul?: string | null;
  draft_revision?: number;
  visibility?: string | null;
  knowledge_dependencies?: Array<{
    resource_id: string;
    dependency_mode?: "live" | "pinned";
    revision_id?: string | null;
    required?: boolean;
    purpose?: string | null;
  }>;
}
