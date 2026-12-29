export interface FeaturesResponse {
  /**
   * Legacy custom-agent flag. The backend still reports it, but no frontend
   * code consumes it: the `/api/agents` router it gated is no longer mounted
   * (agent management goes through the canonical `/api/resources` surface).
   */
  agents_api?: { enabled: boolean };
  browser_control?: { enabled: boolean };
  mcp_tasks?: { enabled: boolean };
  subagent_batches?: {
    enabled?: boolean;
    repository_available?: boolean;
    worker_running?: boolean;
    max_running?: number;
  };
  knowledge?: {
    enabled: boolean;
    provider_available: boolean;
    worker_running: boolean;
    max_file_size: number;
    supported_extensions: string[];
  };
  conversation_references?: {
    enabled?: boolean;
    max_references?: number;
  };
  knowledge_base?: {
    scope_selection_enabled?: boolean;
  };
  scheduled_tasks?: {
    available?: boolean;
    running?: boolean;
    tool_enabled?: boolean;
    group_notifications?: boolean;
    min_interval_seconds?: number;
  };
  thread_activity?: {
    available?: boolean;
  };
}
