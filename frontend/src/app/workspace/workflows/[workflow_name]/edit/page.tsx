"use client";

import { yaml } from "@codemirror/lang-yaml";
import { basicLightInit } from "@uiw/codemirror-theme-basic";
import { monokaiInit } from "@uiw/codemirror-theme-monokai";
import CodeMirror from "@uiw/react-codemirror";
import { ArrowLeftIcon, SaveIcon } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { KnowledgeDependencySelector } from "@/components/workspace/capabilities/knowledge-dependency-selector";
import { WorkspaceBreadcrumb } from "@/components/workspace/workspace-breadcrumb";
import { useAuth } from "@/core/auth/AuthProvider";
import { useI18n } from "@/core/i18n/hooks";
import { listKnowledgeBasesPreservingLoaded } from "@/core/resources/api";
import { useUpdateWorkflow, useWorkflow } from "@/core/workflows";
import type { WorkflowDetail } from "@/core/workflows/types";
import { validateYaml } from "@/core/workflows/validate";

const customDarkTheme = monokaiInit({
  settings: {
    background: "transparent",
    gutterBackground: "transparent",
    gutterForeground: "#555",
    gutterActiveForeground: "#fff",
    fontSize: "var(--type-body)",
  },
});

const customLightTheme = basicLightInit({
  settings: {
    background: "transparent",
    fontSize: "var(--type-body)",
  },
});

type KnowledgeBaseOption = { id: string; slug: string; display_name: string };

// A partial load only guarantees its own pages, never a superset of what is
// already shown, so partial results merge by id instead of replacing: the
// loaded list must never shrink or lose an option a selection points at.
function mergeKnowledgeBasesById(
  previous: KnowledgeBaseOption[],
  incoming: KnowledgeBaseOption[],
): KnowledgeBaseOption[] {
  const knownIds = new Set(previous.map((knowledgeBase) => knowledgeBase.id));
  const additions = incoming.filter(
    (knowledgeBase) => !knownIds.has(knowledgeBase.id),
  );
  return additions.length > 0 ? [...previous, ...additions] : previous;
}

export default function WorkflowEditPage() {
  const router = useRouter();
  const { workflow_name } = useParams<{ workflow_name: string }>();
  const { workflow, isLoading: isLoadingWorkflow } = useWorkflow(workflow_name);
  const updateWorkflow = useUpdateWorkflow();
  const { resolvedTheme } = useTheme();
  const { t } = useI18n();
  const { user } = useAuth();

  const isOwner = !workflow?.owner_id || workflow.owner_id === user?.id;

  const [content, setContent] = useState("");
  const [validationErrors, setValidationErrors] = useState<string[]>([]);
  const [knowledgeBases, setKnowledgeBases] = useState<KnowledgeBaseOption[]>(
    [],
  );
  const [knowledgeDependencies, setKnowledgeDependencies] = useState<
    NonNullable<WorkflowDetail["knowledge_dependencies"]>
  >([]);
  const [knowledgeDialogOpen, setKnowledgeDialogOpen] = useState(false);
  const [knowledgeBasesLoadFailed, setKnowledgeBasesLoadFailed] =
    useState(false);
  const knowledgeBasesRequestIdRef = useRef(0);

  useEffect(() => {
    if (workflow) {
      setContent(workflow.yaml_content);
      setKnowledgeDependencies(workflow.knowledge_dependencies ?? []);
    }
  }, [workflow]);

  // A failed follow-up page must never clear the loaded options or the
  // selection: a complete load replaces the list, a partial load merges by id
  // so a retry that fails earlier can never shrink it, and only the newest
  // request may write state so an out-of-order stale result cannot overwrite
  // a newer one. A failed first page rejects, leaving the prompt as the only
  // recovery path.
  const loadKnowledgeBases = useCallback(() => {
    const requestId = ++knowledgeBasesRequestIdRef.current;
    void listKnowledgeBasesPreservingLoaded()
      .then((result) => {
        if (requestId !== knowledgeBasesRequestIdRef.current) return;
        if (result.pageError) {
          setKnowledgeBases((previous) =>
            mergeKnowledgeBasesById(previous, result.items),
          );
        } else {
          setKnowledgeBases(result.items);
        }
        setKnowledgeBasesLoadFailed(result.pageError !== undefined);
      })
      .catch(() => {
        if (requestId !== knowledgeBasesRequestIdRef.current) return;
        setKnowledgeBasesLoadFailed(true);
      });
  }, []);

  useEffect(() => {
    loadKnowledgeBases();
  }, [loadKnowledgeBases]);

  const extensions = useMemo(() => [yaml()], []);

  const handleChange = useCallback((value: string) => {
    setContent(value);
    setValidationErrors(validateYaml(value));
  }, []);

  const workflowResourceId = workflow?.resource_id;
  const workflowDraftRevision = workflow?.draft_revision;
  const workflowVersion = workflow?.version;

  const handleSave = useCallback(async () => {
    const errors = validateYaml(content);
    setValidationErrors(errors);
    if (errors.length > 0) return;

    try {
      await updateWorkflow.mutateAsync({
        name: workflow_name,
        data: workflowResourceId
          ? {
              yaml_content: content,
              draft_revision: workflowDraftRevision,
              knowledge_dependencies: knowledgeDependencies,
            }
          : { yaml_content: content, version: Number(workflowVersion) },
      });
      toast.success(t.workflows.updated);
      router.push(`/workspace/workflows/${workflow_name}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  }, [
    content,
    router,
    updateWorkflow,
    workflow_name,
    t,
    workflowDraftRevision,
    workflowResourceId,
    workflowVersion,
    knowledgeDependencies,
  ]);

  if (isLoadingWorkflow) {
    return (
      <div className="flex size-full items-center justify-center">
        <div className="text-muted-foreground type-body">
          {t.common.loading}
        </div>
      </div>
    );
  }

  if (!workflow) {
    return (
      <div className="flex size-full flex-col items-center justify-center gap-4">
        <div className="text-destructive type-body">{t.workflows.notFound}</div>
        <Button
          variant="outline"
          onClick={() => router.push("/workspace/workflows")}
        >
          {t.workflows.backToWorkflows}
        </Button>
      </div>
    );
  }

  if (!isOwner) {
    return (
      <div className="flex size-full flex-col items-center justify-center gap-4">
        <div className="text-destructive type-body">{t.workflows.notOwner}</div>
        <Button
          variant="outline"
          onClick={() => router.push(`/workspace/workflows/${workflow_name}`)}
        >
          {t.workflows.backToWorkflows}
        </Button>
      </div>
    );
  }

  return (
    <div className="flex size-full flex-col">
      <WorkspaceBreadcrumb />
      {/* Header */}
      <div className="flex items-center justify-between border-b px-6 py-4">
        <div className="flex items-center gap-3">
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => router.push(`/workspace/workflows/${workflow_name}`)}
          >
            <ArrowLeftIcon className="h-4 w-4" />
          </Button>
          <div>
            <h1 className="type-page-title font-semibold">
              {t.workflows.edit}
            </h1>
            <p className="text-muted-foreground type-body mt-0.5">
              {workflow_name}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {knowledgeBases.length > 0 && (
            <Button
              variant="outline"
              onClick={() => setKnowledgeDialogOpen(true)}
            >
              {t.library.knowledgeBases}
            </Button>
          )}
          <Button
            variant="outline"
            onClick={() => router.push(`/workspace/workflows/${workflow_name}`)}
          >
            {t.common.cancel}
          </Button>
          <Button onClick={handleSave} disabled={updateWorkflow.isPending}>
            <SaveIcon className="mr-1.5 h-4 w-4" />
            {updateWorkflow.isPending
              ? t.workflows.saving
              : t.workflows.saveChanges}
          </Button>
        </div>
      </div>

      {/* Knowledge base load failure: keep loaded data, offer a retry */}
      {knowledgeBasesLoadFailed && (
        <div className="border-b px-6 py-2">
          <Alert variant="destructive">
            <AlertDescription>
              <div className="flex items-center justify-between gap-3">
                <span>{t.workflows.knowledgeBasesLoadError}</span>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={loadKnowledgeBases}
                >
                  {t.workflows.retry}
                </Button>
              </div>
            </AlertDescription>
          </Alert>
        </div>
      )}

      {/* Validation errors */}
      {validationErrors.length > 0 && (
        <div className="border-b px-6 py-2">
          <Alert variant="destructive">
            <AlertDescription>
              <ul className="list-inside list-disc">
                {validationErrors.map((error, i) => (
                  <li key={i}>{error}</li>
                ))}
              </ul>
            </AlertDescription>
          </Alert>
        </div>
      )}

      <Dialog open={knowledgeDialogOpen} onOpenChange={setKnowledgeDialogOpen}>
        <DialogContent
          aria-describedby={undefined}
          className="max-h-[80vh] overflow-y-auto sm:max-w-2xl"
        >
          <DialogHeader>
            <DialogTitle>{t.library.knowledgeBases}</DialogTitle>
          </DialogHeader>
          <KnowledgeDependencySelector
            knowledgeBases={knowledgeBases}
            dependencies={knowledgeDependencies}
            onChange={setKnowledgeDependencies}
          />
        </DialogContent>
      </Dialog>

      {/* Editor */}
      <div className="flex min-h-0 flex-1">
        <div className="flex w-full flex-col">
          <div className="border-b px-4 py-2">
            <span className="type-body font-medium">
              {t.workflows.yamlEditor}
            </span>
          </div>
          <div className="flex-1 overflow-auto">
            <CodeMirror
              value={content}
              onChange={handleChange}
              extensions={extensions}
              theme={
                resolvedTheme === "dark" ? customDarkTheme : customLightTheme
              }
              className="h-full [&_.cm-editor]:h-full [&_.cm-focused]:outline-none!"
              basicSetup={{
                lineNumbers: true,
                foldGutter: true,
                highlightActiveLine: true,
                highlightActiveLineGutter: true,
              }}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
