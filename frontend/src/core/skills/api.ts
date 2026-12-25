import { extractError } from "@/core/api/errors";
import { fetch } from "@/core/api/fetcher";
import { getBackendBaseURL } from "@/core/config";
import { listAllResources } from "@/core/resources/catalog";

import type { Skill, SkillLoadDiagnostic } from "./type";

type CanonicalSkill = {
  id: string;
  slug: string;
  display_name: string;
  description?: string | null;
  /** Authored base description before the backend's zh-first display choice. */
  description_source?: string | null;
  description_zh?: string | null;
  owner_id: string;
  visibility: string;
  scope_department_id: string | null;
  system_owned: boolean;
  can_modify: boolean;
  is_favorited?: boolean;
  latest_version?: number;
  draft_revision?: number;
  /** Server-declared origin; "bundled" marks manifest-seeded official resources. */
  provenance?: string;
};

/**
 * Display category follows the server-declared origin, never can_modify:
 * bundled resources stay "public" (official) for every viewer, including
 * owners who may edit them. Editability is carried separately by can_modify.
 */
function categoryFromProvenance(provenance: string | undefined): string {
  return provenance === "bundled" ? "public" : "custom";
}

export async function loadSkills(): Promise<Skill[]> {
  const { items } = await listAllResources<CanonicalSkill>({
    type: "skill",
    errorMessage: "Failed to load canonical skills",
  });
  return items.map(
    (resource): Skill => ({
      resource_id: resource.id,
      slug: resource.slug,
      read_only: !resource.can_modify,
      editable: resource.can_modify,
      name: resource.display_name,
      description:
        resource.description_source ??
        resource.description ??
        resource.display_name,
      description_zh: resource.description_zh ?? null,
      category: categoryFromProvenance(resource.provenance),
      provenance: resource.provenance,
      license: "",
      enabled: true,
      visibility: resource.visibility,
      owner_id: resource.owner_id,
      department_id: resource.scope_department_id,
      is_favorited: resource.is_favorited,
      latest_version: resource.latest_version,
      draft_revision: resource.draft_revision,
      can_modify: resource.can_modify,
      system_owned: resource.system_owned,
    }),
  );
}

export async function getSkill(resourceId: string): Promise<Skill> {
  const response = await fetch(
    `${getBackendBaseURL()}/api/resources/${encodeURIComponent(resourceId)}/published`,
  );
  if (!response.ok) await extractError(response, "Failed to load Skill");
  const payload = (await response.json()) as {
    resource: CanonicalSkill;
    content: {
      name: string;
      description: string;
      description_zh?: string | null;
      license?: string | null;
      allowed_tools?: string[] | null;
      requires_internet?: boolean;
    };
    skill_md?: string;
    version: { version: number; published_at?: string | null };
  };
  const resource = payload.resource;
  return {
    resource_id: resource.id,
    slug: resource.slug,
    name: resource.display_name,
    description: payload.content.description,
    description_zh: payload.content.description_zh ?? null,
    category: categoryFromProvenance(resource.provenance),
    provenance: resource.provenance,
    license: payload.content.license ?? "",
    enabled: true,
    visibility: resource.visibility,
    owner_id: resource.owner_id,
    department_id: resource.scope_department_id,
    read_only: !resource.can_modify,
    editable: resource.can_modify,
    is_favorited: resource.is_favorited,
    latest_version: resource.latest_version,
    draft_revision: resource.draft_revision,
    can_modify: resource.can_modify,
    system_owned: resource.system_owned,
    allowed_tools: payload.content.allowed_tools,
    requires_internet: payload.content.requires_internet,
    skill_md: payload.skill_md,
    published_at: payload.version.published_at,
  };
}

export async function updateSkill(
  resourceId: string,
  content: string,
  expectedRevision: number,
): Promise<void> {
  const draftResponse = await fetch(
    `${getBackendBaseURL()}/api/resources/${encodeURIComponent(resourceId)}/skill-draft`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content, expected_revision: expectedRevision }),
    },
  );
  if (!draftResponse.ok)
    await extractError(draftResponse, "Failed to save Skill draft");
  const draft = (await draftResponse.json()) as { revision: number };
  const publishResponse = await fetch(
    `${getBackendBaseURL()}/api/resources/${encodeURIComponent(resourceId)}/publish`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        expected_draft_revision: draft.revision,
        scan_result: {},
      }),
    },
  );
  if (!publishResponse.ok)
    await extractError(publishResponse, "Failed to publish Skill");
}

export async function enableSkill(
  skillName: string,
  enabled: boolean,
): Promise<void> {
  void skillName;
  void enabled;
  throw new Error(
    "Skill enable/disable is managed by the resource lifecycle in canonical mode; use /api/resources/{id}/archive or /api/resources/{id}/suspend",
  );
}

export async function importSkill(archive: File): Promise<void> {
  const body = new FormData();
  body.append("archive", archive);
  const response = await fetch(
    `${getBackendBaseURL()}/api/resources/import/skill`,
    {
      method: "POST",
      body,
    },
  );
  if (!response.ok) await extractError(response, "Failed to import Skill");
}

export async function archiveSkill(resourceId: string): Promise<void> {
  const response = await fetch(
    `${getBackendBaseURL()}/api/resources/${encodeURIComponent(resourceId)}/archive`,
    { method: "POST" },
  );
  if (!response.ok) await extractError(response, "Failed to archive Skill");
}

export async function exportSkill(resourceId: string): Promise<Blob> {
  const response = await fetch(
    `${getBackendBaseURL()}/api/resources/${encodeURIComponent(resourceId)}/export`,
  );
  if (!response.ok) await extractError(response, "Failed to export Skill");
  return response.blob();
}

export async function toggleSkillFavorite(
  resourceId: string,
  isFavorited: boolean,
): Promise<void> {
  const response = await fetch(
    `${getBackendBaseURL()}/api/resources/${encodeURIComponent(resourceId)}/favorite`,
    { method: isFavorited ? "DELETE" : "POST" },
  );
  if (!response.ok)
    await extractError(response, "Failed to update Skill favorite");
}

export interface SkillApplicationResponse {
  id: string;
  skill_id: string;
  skill_name: string;
  applicant_id: string;
  request_level: string;
  department_id: string | null;
  reason: string;
  status: string;
  submitted_at: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_comment: string | null;
}

export async function listSkillApplications(
  status?: string,
): Promise<{ applications: SkillApplicationResponse[] }> {
  const params = status
    ? `?status=${encodeURIComponent(status)}&resource_type=skill`
    : "?resource_type=skill";
  const response = await fetch(
    `${getBackendBaseURL()}/api/visibility-applications${params}`,
  );
  if (!response.ok) {
    await extractError(response, "Failed to list skill applications");
  }
  return response.json();
}

export async function reviewSkillApplication(
  applicationId: string,
  action: "approved" | "rejected",
  comment = "",
): Promise<{ message: string }> {
  const response = await fetch(
    `${getBackendBaseURL()}/api/visibility-applications/${encodeURIComponent(applicationId)}`,
    {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ action, comment, version: 1 }),
    },
  );
  if (!response.ok) {
    await extractError(response, "Failed to review skill application");
  }
  return response.json();
}

export interface InstallSkillRequest {
  thread_id: string;
  path: string;
}

export interface InstallSkillResponse {
  success: boolean;
  skill_name: string;
  message: string;
}

// Keep this in lockstep with `_MAX_SKILL_ARCHIVE_UPLOAD_BYTES` in
// `backend/app/gateway/routers/skills.py`; nginx and Ingress allow 101 MiB so
// multipart framing fits around the same 100 MiB archive limit.
export const MAX_SKILL_ARCHIVE_UPLOAD_BYTES = 100 * 1024 * 1024;

export interface SkillSecurityFinding {
  rule_id: string;
  severity: string;
  file: string | null;
  line: number | null;
  message: string;
  remediation: string | null;
}

export class SkillRequestError extends Error {
  readonly status: number;
  readonly skillName?: string;
  readonly findings: SkillSecurityFinding[];

  constructor(
    status: number,
    message: string,
    options: {
      skillName?: string;
      findings?: SkillSecurityFinding[];
    } = {},
  ) {
    super(message);
    this.name = "SkillRequestError";
    this.status = status;
    this.skillName = options.skillName;
    this.findings = options.findings ?? [];
  }

  get isAdminRequired(): boolean {
    return this.status === 403;
  }
}

interface SkillErrorDetail {
  message: string;
  skillName?: string;
  findings: SkillSecurityFinding[];
}

function parseSecurityFindings(value: unknown): SkillSecurityFinding[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((candidate) => {
    if (typeof candidate !== "object" || candidate === null) return [];
    const finding = candidate as Record<string, unknown>;
    if (
      typeof finding.rule_id !== "string" ||
      typeof finding.severity !== "string" ||
      typeof finding.message !== "string"
    ) {
      return [];
    }
    return [
      {
        rule_id: finding.rule_id,
        severity: finding.severity,
        file: typeof finding.file === "string" ? finding.file : null,
        line: typeof finding.line === "number" ? finding.line : null,
        message: finding.message,
        remediation:
          typeof finding.remediation === "string" ? finding.remediation : null,
      },
    ];
  });
}

export function formatSkillSecurityFindings(
  findings: SkillSecurityFinding[],
): string {
  const lines = findings.slice(0, 3).map((finding) => {
    const location = finding.file
      ? `${finding.file}${finding.line === null ? "" : `:${finding.line}`}`
      : finding.line === null
        ? "archive"
        : `archive:${finding.line}`;
    return `${finding.severity} ${finding.rule_id} · ${location}: ${finding.message}${finding.remediation ? ` ${finding.remediation}` : ""}`;
  });
  const omittedCount = findings.length - lines.length;
  if (omittedCount > 0) {
    lines.push(`... and ${omittedCount} more`);
  }
  return lines.join("\n");
}

async function readErrorDetail(response: Response): Promise<SkillErrorDetail> {
  const data = (await response.json().catch(() => ({}))) as {
    detail?:
      | string
      | {
          message?: unknown;
          skill_name?: unknown;
          findings?: unknown;
        };
  };
  if (typeof data.detail === "string") {
    return { message: data.detail, findings: [] };
  }
  if (typeof data.detail?.message === "string") {
    return {
      message: data.detail.message,
      skillName:
        typeof data.detail.skill_name === "string"
          ? data.detail.skill_name
          : undefined,
      findings: parseSecurityFindings(data.detail.findings),
    };
  }
  return {
    message: `HTTP ${response.status}${response.statusText ? `: ${response.statusText}` : ""}`,
    findings: [],
  };
}

export async function loadSkillDiagnostics(
  signal?: AbortSignal,
): Promise<SkillLoadDiagnostic[]> {
  const response = await fetch(
    `${getBackendBaseURL()}/api/skills/diagnostics/custom`,
    { signal, cache: "no-store" },
  );
  if (!response.ok) {
    const detail = await readErrorDetail(response);
    throw new SkillRequestError(response.status, detail.message, detail);
  }
  const data = (await response.json()) as {
    diagnostics: SkillLoadDiagnostic[];
  };
  return data.diagnostics;
}

export async function reloadSkills(): Promise<void> {
  const response = await fetch(`${getBackendBaseURL()}/api/skills/reload`, {
    method: "POST",
  });
  if (!response.ok) {
    const detail = await readErrorDetail(response);
    throw new SkillRequestError(response.status, detail.message, detail);
  }
}

export async function installSkill(
  request: InstallSkillRequest,
): Promise<InstallSkillResponse> {
  void request;
  return {
    success: false,
    skill_name: "",
    message:
      "Skill installation is not available in canonical mode; use resource workflows to create a Skill",
  };
}

export async function uploadSkillArchive(
  archive: File,
): Promise<InstallSkillResponse> {
  const formData = new FormData();
  formData.append("archive", archive);

  const response = await fetch(
    `${getBackendBaseURL()}/api/skills/install/upload`,
    {
      method: "POST",
      body: formData,
    },
  );

  if (!response.ok) {
    const detail = await readErrorDetail(response);
    if (
      response.status === 403 ||
      response.status === 413 ||
      detail.findings.length > 0
    ) {
      throw new SkillRequestError(response.status, detail.message, detail);
    }
    return {
      success: false,
      skill_name: "",
      message: detail.message,
    };
  }

  return response.json();
}
