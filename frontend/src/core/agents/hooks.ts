import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchAgentsApiEnabled } from "@/core/features/api";

import {
  createAgent,
  deleteAgent,
  getAgent,
  importAgentPackage,
  listAgentToolGroups,
  listAgents,
  toggleAgentFavorite,
  updateAgent,
} from "./api";
import type { CreateAgentRequest, UpdateAgentRequest } from "./types";

export function useAgentsApiEnabled() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["features", "agents_api"],
    queryFn: () => fetchAgentsApiEnabled(),
    retry: false,
  });
  return { enabled: data ?? false, isLoading, error };
}

export function useAgents() {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["agents"],
    queryFn: () => listAgents(),
  });
  return { agents: data ?? [], isLoading, error, refetch };
}

export function useAgentToolGroups() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["agent-tool-groups"],
    queryFn: () => listAgentToolGroups(),
  });
  return { toolGroups: data ?? [], isLoading, error };
}

export function useAgent(name: string | null | undefined) {
  const { data, isLoading, error } = useQuery({
    queryKey: ["agents", name],
    queryFn: () => getAgent(name!),
    enabled: !!name,
  });
  return { agent: data ?? null, isLoading, error };
}

export function useCreateAgent() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (request: CreateAgentRequest) => createAgent(request),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["agents"] });
    },
  });
}

export function useImportAgentPackage() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      agentPackage,
      name,
    }: {
      agentPackage: unknown;
      name?: string;
    }) => importAgentPackage(agentPackage, name),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["agents"] });
    },
  });
}

export function useUpdateAgent() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      name,
      request,
    }: {
      name: string;
      request: UpdateAgentRequest;
    }) => updateAgent(name, request),
    onSuccess: (_data, { name }) => {
      void queryClient.invalidateQueries({ queryKey: ["agents"] });
      void queryClient.invalidateQueries({ queryKey: ["agents", name] });
    },
  });
}

export function useDeleteAgent() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => deleteAgent(name),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["agents"] });
    },
  });
}

export function useToggleAgentFavorite() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: string | { id: string; isFavorited?: boolean }) =>
      typeof input === "string"
        ? toggleAgentFavorite(input)
        : toggleAgentFavorite(input.id, input.isFavorited ?? false),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["agents"] });
    },
  });
}
