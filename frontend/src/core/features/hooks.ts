import { useQuery } from "@tanstack/react-query";

import {
  DEFAULT_SCHEDULED_TASKS_FEATURE,
  DEFAULT_THREAD_ACTIVITY_FEATURE,
  fetchFeatures,
  type ConversationReferencesCapability,
  type FeaturesResponse,
  type KnowledgeCapability,
  type ScheduledTasksFeature,
  type SubagentBatchesCapability,
  type ThreadActivityFeature,
} from "./api";

const FEATURES_QUERY_KEY = ["features"] as const;
const FEATURES_STALE_TIME_MS = 30_000;

export function useFeaturesQuery<TData = FeaturesResponse>(
  select?: (data: FeaturesResponse) => TData,
) {
  return useQuery({
    queryKey: FEATURES_QUERY_KEY,
    queryFn: fetchFeatures,
    staleTime: FEATURES_STALE_TIME_MS,
    retry: false,
    select,
  });
}

function selectKnowledgeCapability(
  features: FeaturesResponse,
): KnowledgeCapability {
  const feature = features.knowledge;
  return {
    enabled: feature?.enabled ?? false,
    providerAvailable: feature?.provider_available ?? false,
    workerRunning: feature?.worker_running ?? false,
    maxFileSize: feature?.max_file_size ?? 0,
    supportedExtensions: feature?.supported_extensions ?? [],
  };
}

function selectBrowserControlEnabled(features: FeaturesResponse): boolean {
  return features.browser_control?.enabled ?? false;
}

function selectMcpTasksEnabled(features: FeaturesResponse): boolean {
  return features.mcp_tasks?.enabled ?? false;
}

function selectSubagentBatchesCapability(
  features: FeaturesResponse,
): SubagentBatchesCapability {
  const feature = features.subagent_batches;
  const legacyEnabled = feature?.enabled ?? false;
  return {
    repositoryAvailable: feature?.repository_available ?? legacyEnabled,
    workerRunning: feature?.worker_running ?? legacyEnabled,
    maxRunning: feature?.max_running ?? 0,
  };
}

function selectConversationReferencesCapability(
  features: FeaturesResponse,
): ConversationReferencesCapability {
  const capability = features.conversation_references;
  const maxReferences = capability?.max_references;
  return {
    enabled: capability?.enabled === true,
    maxReferences:
      typeof maxReferences === "number" &&
      Number.isInteger(maxReferences) &&
      maxReferences > 0
        ? maxReferences
        : 0,
  };
}

function selectKnowledgeBaseFeature(features: FeaturesResponse): {
  scopeSelectionEnabled: boolean;
} {
  return {
    scopeSelectionEnabled:
      features.knowledge_base?.scope_selection_enabled ?? false,
  };
}

function selectScheduledTasksFeature(
  features: FeaturesResponse,
): ScheduledTasksFeature {
  const feature = features.scheduled_tasks;
  const defaults = DEFAULT_SCHEDULED_TASKS_FEATURE;
  const minInterval = feature?.min_interval_seconds;
  return {
    available:
      typeof feature?.available === "boolean"
        ? feature.available
        : defaults.available,
    running:
      typeof feature?.running === "boolean"
        ? feature.running
        : defaults.running,
    toolEnabled:
      typeof feature?.tool_enabled === "boolean"
        ? feature.tool_enabled
        : defaults.toolEnabled,
    groupNotifications: feature?.group_notifications === true,
    minIntervalSeconds:
      typeof minInterval === "number" &&
      Number.isInteger(minInterval) &&
      minInterval > 0
        ? minInterval
        : defaults.minIntervalSeconds,
  };
}

function selectThreadActivityFeature(
  features: FeaturesResponse,
): ThreadActivityFeature {
  return {
    available: features.thread_activity?.available === true,
  };
}

export function useKnowledgeCapability() {
  const { data, isPending, error } = useFeaturesQuery(
    selectKnowledgeCapability,
  );
  return {
    enabled: data?.enabled ?? false,
    providerAvailable: data?.providerAvailable ?? false,
    workerRunning: data?.workerRunning ?? false,
    maxFileSize: data?.maxFileSize ?? 0,
    supportedExtensions: data?.supportedExtensions ?? [],
    isLoading: isPending,
    error,
  };
}

export function useBrowserControlEnabled() {
  const { data, isPending } = useFeaturesQuery(selectBrowserControlEnabled);

  return {
    enabled: data ?? false,
    isLoading: isPending,
  };
}

export function useMcpTasksEnabled() {
  const { data, isPending } = useFeaturesQuery(selectMcpTasksEnabled);

  return {
    enabled: data ?? false,
    isLoading: isPending,
  };
}

export function useSubagentBatchesCapability() {
  const { data, isPending } = useFeaturesQuery(selectSubagentBatchesCapability);
  return {
    repositoryAvailable: data?.repositoryAvailable ?? false,
    workerRunning: data?.workerRunning ?? false,
    maxRunning: data?.maxRunning ?? 0,
    isLoading: isPending,
  };
}

export function useConversationReferencesCapability() {
  const { data, isPending, isSuccess, error, refetch } = useFeaturesQuery(
    selectConversationReferencesCapability,
  );
  return {
    enabled: isSuccess && (data?.enabled ?? false),
    maxReferences: data?.maxReferences ?? 0,
    isLoading: isPending,
    isSuccess,
    error,
    refetch,
  };
}

export function useKnowledgeBaseEnabled() {
  const { data, isPending } = useFeaturesQuery(selectKnowledgeBaseFeature);
  return {
    scopeSelectionEnabled: data?.scopeSelectionEnabled ?? false,
    isLoading: isPending,
  };
}

/**
 * Scheduled-task availability. While loading, or when the request fails, the
 * defaults apply (available and running, chat tool off), so the page never
 * flashes an "unavailable" state on a working server.
 */
export function useScheduledTasksFeature() {
  const { data, isPending } = useFeaturesQuery(selectScheduledTasksFeature);
  const feature = data ?? DEFAULT_SCHEDULED_TASKS_FEATURE;
  return {
    available: feature.available,
    running: feature.running,
    toolEnabled: feature.toolEnabled,
    groupNotifications: feature.groupNotifications,
    minIntervalSeconds: feature.minIntervalSeconds,
    isLoading: isPending,
  };
}

/**
 * Thread activity (origin markers' live refresh, read markers, unread). Off
 * while loading, on error and on servers without the block, so nothing polls
 * or posts against a backend that lacks the endpoints.
 */
export function useThreadActivityFeature() {
  const { data, isPending } = useFeaturesQuery(selectThreadActivityFeature);
  const feature = data ?? DEFAULT_THREAD_ACTIVITY_FEATURE;
  return {
    available: feature.available,
    isLoading: isPending,
  };
}
