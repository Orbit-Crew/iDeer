import { describe, test, expect, vi, afterEach } from "vitest";

vi.mock("@/core/api/errors", () => ({
  extractError: vi.fn(),
  formatErrorMessage: vi.fn(),
}));

vi.mock("@/core/api/fetcher", () => ({
  fetch: vi.fn(),
}));

import { fetch as fetcher } from "@/core/api/fetcher";
import {
  formatSkillSecurityFindings,
  SkillRequestError,
  uploadSkillArchive,
} from "@/core/skills/api";

function jsonResponse(
  status: number,
  body: unknown,
  statusText = status >= 400 ? "Error" : "OK",
): Response {
  return new Response(JSON.stringify(body), {
    status,
    statusText,
    headers: { "Content-Type": "application/json" },
  });
}

vi.mock("@/core/config", () => ({
  getBackendBaseURL: vi.fn(() => "http://localhost:8000"),
}));

vi.mock("@/env", () => ({
  env: {
    NEXT_PUBLIC_BACKEND_BASE_URL: "http://localhost:8000",
    NEXT_PUBLIC_STATIC_WEBSITE_ONLY: "false",
  },
}));

describe("skills api", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.resetModules();
  });

  describe("loadSkills", () => {
    test("returns canonical skills on success", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            items: [
              {
                id: "11111111-1111-1111-1111-111111111111",
                type: "skill",
                slug: "test-skill",
                display_name: "test-skill",
                owner_id: "owner",
                visibility: "public",
                scope_department_id: null,
                system_owned: false,
                can_modify: true,
                provenance: "user",
              },
            ],
            total: 1,
          }),
          { status: 200 },
        ),
      );

      const { loadSkills } = await import("@/core/skills/api");
      const result = await loadSkills();

      expect(fetcher).toHaveBeenCalledTimes(1);
      expect(result).toHaveLength(1);
      expect(result[0]!.name).toBe("test-skill");
      expect(result[0]!.enabled).toBe(true);
      expect(result[0]!.category).toBe("custom");
    });

    test("keeps the source description without generating a summary", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            items: [
              {
                id: "11111111-1111-1111-1111-111111111111",
                type: "skill",
                slug: "data-analysis",
                display_name: "Data Analysis",
                description: "Trigger description",
                owner_id: "owner",
                visibility: "public",
                scope_department_id: null,
                can_modify: false,
                provenance: "bundled",
              },
            ],
            total: 1,
          }),
          { status: 200 },
        ),
      );

      const { loadSkills } = await import("@/core/skills/api");
      const [skill] = await loadSkills();

      expect(skill?.description).toBe("Trigger description");
      expect(skill?.category).toBe("public");
      expect(skill).not.toHaveProperty("summary");
    });

    test("maps authored description_source and description_zh for locale projection", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            items: [
              {
                id: "11111111-1111-1111-1111-111111111111",
                type: "skill",
                slug: "bilingual-skill",
                display_name: "Bilingual Skill",
                description: "中文说明",
                description_source: "English description",
                description_zh: "中文说明",
                owner_id: "owner",
                visibility: "public",
                scope_department_id: null,
                system_owned: false,
                can_modify: true,
                provenance: "user",
              },
              {
                id: "22222222-2222-2222-2222-222222222222",
                type: "skill",
                slug: "english-skill",
                display_name: "English Skill",
                description: "English only description",
                description_source: "English only description",
                description_zh: null,
                owner_id: "owner",
                visibility: "public",
                scope_department_id: null,
                system_owned: false,
                can_modify: false,
                provenance: "bundled",
              },
              {
                id: "33333333-3333-3333-3333-333333333333",
                type: "skill",
                slug: "legacy-skill",
                display_name: "Legacy Skill",
                description: "Legacy description",
                owner_id: "owner",
                visibility: "public",
                scope_department_id: null,
                system_owned: false,
                can_modify: false,
                provenance: "bundled",
              },
            ],
            total: 3,
          }),
          { status: 200 },
        ),
      );

      const { loadSkills } = await import("@/core/skills/api");
      const { capabilitySearchText, presentSkill } =
        await import("@/core/capabilities/presentation");
      const [bilingual, englishOnly, legacy] = await loadSkills();

      expect(bilingual?.description).toBe("English description");
      expect(bilingual?.description_zh).toBe("中文说明");
      expect(englishOnly?.description).toBe("English only description");
      expect(englishOnly?.description_zh).toBeNull();
      expect(legacy?.description).toBe("Legacy description");
      expect(legacy?.description_zh).toBeNull();

      const en = presentSkill(bilingual!, "en-US");
      const zh = presentSkill(bilingual!, "zh-CN");
      expect(en.description).toBe("English description");
      expect(en.description).not.toContain("中文");
      expect(zh.description).toBe("中文说明");
      expect(presentSkill(englishOnly!, "zh-CN").description).toBe(
        "English only description",
      );
      expect(presentSkill(legacy!, "en-US").description).toBe(
        "Legacy description",
      );
      expect(
        capabilitySearchText(en, [bilingual!.name, bilingual!.slug]),
      ).toContain("English description");
      expect(
        capabilitySearchText(en, [bilingual!.name, bilingual!.slug]),
      ).not.toContain("中文说明");
      expect(
        capabilitySearchText(zh, [bilingual!.name, bilingual!.slug]),
      ).toContain("中文说明");
    });

    test("falls back to the display description when description_source is null", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            items: [
              {
                id: "44444444-4444-4444-4444-444444444444",
                type: "skill",
                slug: "zh-only-skill",
                display_name: "Zh Only Skill",
                description: "仅中文说明",
                description_source: null,
                description_zh: "仅中文说明",
                owner_id: "owner",
                visibility: "public",
                scope_department_id: null,
                system_owned: false,
                can_modify: false,
                provenance: "bundled",
              },
            ],
            total: 1,
          }),
          { status: 200 },
        ),
      );

      const { loadSkills } = await import("@/core/skills/api");
      const { presentSkill } = await import("@/core/capabilities/presentation");
      const [skill] = await loadSkills();

      expect(skill?.description).toBe("仅中文说明");
      expect(skill?.description_zh).toBe("仅中文说明");
      // Without an authored base, both locales fall back to the provided
      // display description instead of inventing copy.
      expect(presentSkill(skill!, "en-US").description).toBe("仅中文说明");
      expect(presentSkill(skill!, "zh-CN").description).toBe("仅中文说明");
    });

    test("maps canonical Skills and keeps UUID identity separate from display name", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            items: [
              {
                id: "11111111-1111-1111-1111-111111111111",
                type: "skill",
                slug: "review-skill",
                display_name: "Review Skill",
                owner_id: "owner",
                visibility: "public",
                scope_department_id: null,
                can_modify: false,
                provenance: "bundled",
              },
            ],
            total: 1,
          }),
          { status: 200 },
        ),
      );

      const { loadSkills } = await import("@/core/skills/api");

      await expect(loadSkills()).resolves.toEqual([
        expect.objectContaining({
          resource_id: "11111111-1111-1111-1111-111111111111",
          name: "Review Skill",
          slug: "review-skill",
          category: "public",
          read_only: true,
        }),
      ]);
    });

    test("loads every canonical Skill page and maps them without a summary", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      const firstPage = Array.from({ length: 200 }, (_, index) => ({
        id: `skill-${index}`,
        type: "skill",
        slug: `skill-${index}`,
        display_name: `Skill ${index}`,
        description: `Skill description ${index}`,
        owner_id: "owner",
        visibility: "public",
        scope_department_id: null,
        system_owned: false,
        can_modify: true,
        provenance: "user",
      }));
      const secondPage = {
        id: "skill-200",
        type: "skill",
        slug: "last-skill",
        display_name: "Last Skill",
        description: "Last description",
        owner_id: "owner",
        visibility: "public",
        scope_department_id: null,
        system_owned: false,
        can_modify: false,
        provenance: "bundled",
      };
      vi.mocked(fetcher)
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ items: firstPage, total: 201 }), {
            status: 200,
          }),
        )
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ items: [secondPage], total: 201 }), {
            status: 200,
          }),
        );

      const { loadSkills } = await import("@/core/skills/api");
      const result = await loadSkills();

      expect(result).toHaveLength(201);
      expect(fetcher).toHaveBeenNthCalledWith(
        1,
        "http://localhost:8000/api/resources?type=skill&limit=200",
      );
      expect(fetcher).toHaveBeenNthCalledWith(
        2,
        "http://localhost:8000/api/resources?type=skill&limit=200&offset=200",
      );
      expect(result.at(-1)).toEqual(
        expect.objectContaining({
          resource_id: "skill-200",
          slug: "last-skill",
          name: "Last Skill",
          description: "Last description",
          category: "public",
          read_only: true,
        }),
      );
      expect(result.every((skill) => !("summary" in skill))).toBe(true);
    });

    test("calls extractError on non-ok response", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      const errorResponse = new Response(
        JSON.stringify({ detail: "Not found" }),
        { status: 404, statusText: "Not Found" },
      );
      vi.mocked(fetcher).mockResolvedValue(errorResponse);

      const { extractError } = await import("@/core/api/errors");
      vi.mocked(extractError).mockRejectedValue(new Error("Not found"));

      const { loadSkills } = await import("@/core/skills/api");
      await expect(loadSkills()).rejects.toThrow("Not found");

      expect(extractError).toHaveBeenCalledWith(
        errorResponse,
        "Failed to load canonical skills",
      );
    });

    test("keeps bundled provenance public even when the owner can modify", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            items: [
              {
                id: "11111111-1111-1111-1111-111111111111",
                type: "skill",
                slug: "data-analysis",
                display_name: "Data Analysis",
                owner_id: "owner",
                visibility: "public",
                scope_department_id: null,
                system_owned: false,
                provenance: "bundled",
                can_modify: true,
              },
            ],
            total: 1,
          }),
          { status: 200 },
        ),
      );

      const { loadSkills } = await import("@/core/skills/api");
      const [skill] = await loadSkills();

      // Origin comes from provenance, never reverse-derived from can_modify.
      expect(skill?.category).toBe("public");
      expect(skill?.provenance).toBe("bundled");
      // Edit permission stays independent of origin.
      expect(skill?.can_modify).toBe(true);
      expect(skill?.read_only).toBe(false);
      expect(skill?.editable).toBe(true);
    });

    test("derives the custom category from user provenance without edit rights", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            items: [
              {
                id: "11111111-1111-1111-1111-111111111111",
                type: "skill",
                slug: "my-skill",
                display_name: "My Skill",
                owner_id: "someone-else",
                visibility: "department",
                scope_department_id: "dept-a",
                system_owned: false,
                provenance: "user",
                can_modify: false,
              },
            ],
            total: 1,
          }),
          { status: 200 },
        ),
      );

      const { loadSkills } = await import("@/core/skills/api");
      const [skill] = await loadSkills();

      // A user-created resource is custom even when the viewer cannot edit it.
      expect(skill?.category).toBe("custom");
      expect(skill?.provenance).toBe("user");
      expect(skill?.can_modify).toBe(false);
      expect(skill?.read_only).toBe(true);
      expect(skill?.editable).toBe(false);
    });
  });

  describe("getSkill", () => {
    test("maps published authored description and description_zh for locale projection", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            resource: {
              id: "skill-1",
              slug: "bilingual-skill",
              display_name: "Bilingual Skill",
              owner_id: "owner",
              visibility: "public",
              scope_department_id: null,
              system_owned: false,
              can_modify: false,
              provenance: "bundled",
              is_favorited: false,
              latest_version: 2,
              draft_revision: 0,
            },
            content: {
              name: "bilingual-skill",
              description: "English description",
              description_zh: "中文说明",
              license: "MIT",
              allowed_tools: ["bash"],
              requires_internet: false,
            },
            skill_md: "---\nname: bilingual-skill\n---\n",
            version: { version: 2, published_at: "2026-01-01T00:00:00Z" },
          }),
          { status: 200 },
        ),
      );

      const { getSkill } = await import("@/core/skills/api");
      const { presentSkill } = await import("@/core/capabilities/presentation");
      const skill = await getSkill("skill-1");

      expect(fetcher).toHaveBeenCalledWith(
        "http://localhost:8000/api/resources/skill-1/published",
      );
      expect(skill.description).toBe("English description");
      expect(skill.description_zh).toBe("中文说明");
      expect(skill.resource_id).toBe("skill-1");
      expect(skill.category).toBe("public");
      expect(skill.read_only).toBe(true);
      expect(presentSkill(skill, "en-US").description).toBe(
        "English description",
      );
      expect(presentSkill(skill, "zh-CN").description).toBe("中文说明");
    });

    test("normalizes a missing published description_zh to null", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            resource: {
              id: "skill-2",
              slug: "english-skill",
              display_name: "English Skill",
              owner_id: "owner",
              visibility: "public",
              scope_department_id: null,
              system_owned: false,
              can_modify: true,
              provenance: "user",
              latest_version: 1,
              draft_revision: 0,
            },
            content: {
              name: "english-skill",
              description: "English only description",
            },
            version: { version: 1 },
          }),
          { status: 200 },
        ),
      );

      const { getSkill } = await import("@/core/skills/api");
      const { presentSkill } = await import("@/core/capabilities/presentation");
      const skill = await getSkill("skill-2");

      expect(skill.description).toBe("English only description");
      expect(skill.description_zh).toBeNull();
      expect(presentSkill(skill, "zh-CN").description).toBe(
        "English only description",
      );
    });

    function publishedResponse(resource: Record<string, unknown>) {
      return new Response(
        JSON.stringify({
          resource: {
            id: "22222222-2222-2222-2222-222222222222",
            type: "skill",
            slug: "academic-paper-review",
            display_name: "学术论文评审",
            owner_id: "someone-else",
            visibility: "public",
            scope_department_id: null,
            system_owned: false,
            ...resource,
          },
          content: {
            name: "学术论文评审",
            description: "Published description",
          },
          skill_md: "---\nname: demo\n---",
          version: { version: 1 },
        }),
        { status: 200 },
      );
    }

    test("maps bundled provenance to the public category independently of can_modify", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValueOnce(
        publishedResponse({ can_modify: true, provenance: "bundled" }),
      );

      const { getSkill } = await import("@/core/skills/api");
      const skill = await getSkill("22222222-2222-2222-2222-222222222222");

      expect(fetcher).toHaveBeenCalledTimes(1);
      expect(skill.category).toBe("public");
      expect(skill.provenance).toBe("bundled");
      // Origin stays independent of edit rights: the owner keeps the public
      // display bucket and can_modify carries editability separately.
      expect(skill.can_modify).toBe(true);
      expect(skill.read_only).toBe(false);
      expect(skill.editable).toBe(true);
    });

    test("maps user provenance to the custom category without edit rights", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValueOnce(
        publishedResponse({ can_modify: false, provenance: "user" }),
      );

      const { getSkill } = await import("@/core/skills/api");
      const skill = await getSkill("22222222-2222-2222-2222-222222222222");

      // A user-created resource is custom even when the viewer cannot edit it.
      expect(skill.category).toBe("custom");
      expect(skill.provenance).toBe("user");
      expect(skill.can_modify).toBe(false);
      expect(skill.read_only).toBe(true);
      expect(skill.editable).toBe(false);
    });
  });

  describe("enableSkill", () => {
    test("throws a readable lifecycle error and never calls the legacy endpoint", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockClear();

      const { enableSkill } = await import("@/core/skills/api");
      await expect(
        enableSkill("11111111-1111-1111-1111-111111111111", false),
      ).rejects.toThrow(/canonical/i);

      expect(fetcher).not.toHaveBeenCalled();
    });
  });

  describe("canonical Skill management", () => {
    test("imports a .skill archive through the canonical endpoint", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValue(new Response(null, { status: 201 }));

      const { importSkill } = await import("@/core/skills/api");
      await importSkill(new File(["archive"], "review.skill"));

      expect(fetcher).toHaveBeenCalledWith(
        "http://localhost:8000/api/resources/import/skill",
        expect.objectContaining({ method: "POST", body: expect.any(FormData) }),
      );
    });

    test("archives, exports, and favorites canonical Skills by resource id", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockClear();
      vi.mocked(fetcher)
        .mockResolvedValueOnce(new Response(null, { status: 204 }))
        .mockResolvedValueOnce(new Response("archive", { status: 200 }))
        .mockResolvedValueOnce(new Response(null, { status: 204 }))
        .mockResolvedValueOnce(new Response(null, { status: 204 }));
      const { archiveSkill, exportSkill, toggleSkillFavorite } =
        await import("@/core/skills/api");

      await archiveSkill("skill/id");
      await exportSkill("skill/id");
      await toggleSkillFavorite("skill/id", false);
      await toggleSkillFavorite("skill/id", true);

      expect(fetcher).toHaveBeenNthCalledWith(
        1,
        "http://localhost:8000/api/resources/skill%2Fid/archive",
        { method: "POST" },
      );
      expect(fetcher).toHaveBeenNthCalledWith(
        2,
        "http://localhost:8000/api/resources/skill%2Fid/export",
      );
      expect(fetcher).toHaveBeenNthCalledWith(
        3,
        "http://localhost:8000/api/resources/skill%2Fid/favorite",
        { method: "POST" },
      );
      expect(fetcher).toHaveBeenNthCalledWith(
        4,
        "http://localhost:8000/api/resources/skill%2Fid/favorite",
        { method: "DELETE" },
      );
    });
  });

  describe("visibility application requests", () => {
    test("submits a skill visibility application through the canonical resource endpoint", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValue(
        new Response(
          JSON.stringify({
            id: "app-1",
            resource_type: "skill",
            resource_id: "11111111-1111-1111-1111-111111111111",
            applicant_id: "user-1",
            current_visibility: "private",
            target_visibility: "department",
            department_id: "dept-1",
            reason: "share",
            status: "pending",
            submitted_at: "2024-01-01T00:00:00Z",
            reviewed_by: null,
            reviewed_at: null,
            review_comment: null,
            version: 1,
          }),
          { status: 200 },
        ),
      );
      const { createVisibilityApplication } =
        await import("@/core/visibility-applications/api");

      await expect(
        createVisibilityApplication({
          resource_type: "skill",
          resource_id: "11111111-1111-1111-1111-111111111111",
          target_visibility: "department",
          reason: "share",
        }),
      ).resolves.toEqual({
        id: "app-1",
        resource_type: "skill",
        resource_id: "11111111-1111-1111-1111-111111111111",
        applicant_id: "user-1",
        current_visibility: "private",
        target_visibility: "department",
        department_id: "dept-1",
        reason: "share",
        status: "pending",
        submitted_at: "2024-01-01T00:00:00Z",
        reviewed_by: null,
        reviewed_at: null,
        review_comment: null,
        version: 1,
      });
      expect(fetcher).toHaveBeenCalledWith(
        "http://localhost:8000/api/resources/11111111-1111-1111-1111-111111111111/visibility-applications",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            target_visibility: "department",
            reason: "share",
          }),
        },
      );
    });
  });

  describe("listSkillApplications", () => {
    test("lists skill applications with optional status", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValue(
        new Response(JSON.stringify({ applications: [] }), { status: 200 }),
      );

      const { listSkillApplications } = await import("@/core/skills/api");
      const result = await listSkillApplications("pending");

      expect(result).toEqual({ applications: [] });
      expect(fetcher).toHaveBeenCalledWith(
        "http://localhost:8000/api/visibility-applications?status=pending&resource_type=skill",
      );
    });

    test("lists skill applications without status", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValue(
        new Response(JSON.stringify({ applications: [] }), { status: 200 }),
      );

      const { listSkillApplications } = await import("@/core/skills/api");
      await listSkillApplications();

      expect(fetcher).toHaveBeenCalledWith(
        "http://localhost:8000/api/visibility-applications?resource_type=skill",
      );
    });

    test("delegates list failures to extractError", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      const response = new Response("{}", { status: 500 });
      vi.mocked(fetcher).mockResolvedValue(response);
      const { extractError } = await import("@/core/api/errors");
      vi.mocked(extractError).mockRejectedValue(new Error("list failed"));

      const { listSkillApplications } = await import("@/core/skills/api");

      await expect(listSkillApplications()).rejects.toThrow("list failed");
      expect(extractError).toHaveBeenCalledWith(
        response,
        "Failed to list skill applications",
      );
    });
  });

  describe("reviewSkillApplication", () => {
    test("reviews an application with encoded id", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockResolvedValue(
        new Response(JSON.stringify({ message: "ok" }), { status: 200 }),
      );

      const { reviewSkillApplication } = await import("@/core/skills/api");
      const result = await reviewSkillApplication(
        "app/1",
        "approved",
        "looks good",
      );

      expect(result).toEqual({ message: "ok" });
      expect(fetcher).toHaveBeenCalledWith(
        "http://localhost:8000/api/visibility-applications/app%2F1",
        expect.objectContaining({
          method: "PUT",
          body: JSON.stringify({
            action: "approved",
            comment: "looks good",
            version: 1,
          }),
        }),
      );
    });

    test("delegates review failures to extractError", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      const response = new Response("{}", { status: 400 });
      vi.mocked(fetcher).mockResolvedValue(response);
      const { extractError } = await import("@/core/api/errors");
      vi.mocked(extractError).mockRejectedValue(new Error("review failed"));

      const { reviewSkillApplication } = await import("@/core/skills/api");

      await expect(reviewSkillApplication("app-1", "rejected")).rejects.toThrow(
        "review failed",
      );
      expect(extractError).toHaveBeenCalledWith(
        response,
        "Failed to review skill application",
      );
    });
  });

  describe("installSkill", () => {
    test("returns a canonical-mode degradation message without calling the network", async () => {
      const { fetch: fetcher } = await import("@/core/api/fetcher");
      vi.mocked(fetcher).mockClear();

      const { installSkill } = await import("@/core/skills/api");
      const result = await installSkill({
        thread_id: "t1",
        path: "/skills/new-skill",
      });

      expect(result.success).toBe(false);
      expect(result.skill_name).toBe("");
      expect(result.message).toMatch(/canonical mode/i);
      expect(fetcher).not.toHaveBeenCalled();
    });
  });
  test("uploads a local .skill archive as multipart form data", async () => {
    const mockedFetch = vi.mocked(fetcher);
    mockedFetch.mockReset();
    mockedFetch.mockResolvedValueOnce(
      jsonResponse(200, {
        success: true,
        skill_name: "demo",
        message: "Installed demo",
      }),
    );
    const archive = new File(["archive"], "demo.skill", {
      type: "application/octet-stream",
    });

    await expect(uploadSkillArchive(archive)).resolves.toEqual({
      success: true,
      skill_name: "demo",
      message: "Installed demo",
    });

    expect(mockedFetch).toHaveBeenCalledTimes(1);
    const [url, init] = mockedFetch.mock.calls[0]!;
    expect(url).toBe("http://localhost:8000/api/skills/install/upload");
    expect(init?.method).toBe("POST");
    expect(init?.headers).toBeUndefined();
    expect(init?.body).toBeInstanceOf(FormData);
    expect((init?.body as FormData).get("archive")).toBe(archive);
  });

  test("preserves the admin-required error contract", async () => {
    const mockedFetch = vi.mocked(fetcher);
    mockedFetch.mockReset();
    mockedFetch.mockResolvedValueOnce(
      jsonResponse(403, { detail: "Admin privileges required" }),
    );

    await expect(
      uploadSkillArchive(new File(["archive"], "demo.skill")),
    ).rejects.toEqual(
      expect.objectContaining({
        name: "SkillRequestError",
        status: 403,
      }),
    );
  });

  test("preserves structured security findings for the upload UI", async () => {
    const mockedFetch = vi.mocked(fetcher);
    mockedFetch.mockReset();
    mockedFetch.mockResolvedValueOnce(
      jsonResponse(400, {
        detail: {
          message: "Static security scan blocked skill 'demo'",
          skill_name: "demo",
          findings: [
            {
              rule_id: "python-shell-exec",
              severity: "HIGH",
              file: "scripts/run.py",
              line: 7,
              message: "Python invokes a shell command.",
              remediation: "Remove the shell call.",
            },
          ],
        },
      }),
    );

    const error = await uploadSkillArchive(
      new File(["archive"], "demo.skill"),
    ).catch((caught: unknown) => caught);

    expect(error).toEqual(
      expect.objectContaining({
        name: "SkillRequestError",
        status: 400,
        skillName: "demo",
        findings: [
          expect.objectContaining({
            rule_id: "python-shell-exec",
            file: "scripts/run.py",
            line: 7,
          }),
        ],
      }),
    );
    if (!(error instanceof SkillRequestError)) {
      throw new Error("expected a SkillRequestError");
    }
    expect(formatSkillSecurityFindings(error.findings)).toBe(
      "HIGH python-shell-exec · scripts/run.py:7: Python invokes a shell command. Remove the shell call.",
    );
  });

  test("turns an unstructured proxy 413 into a typed request error", async () => {
    const mockedFetch = vi.mocked(fetcher);
    mockedFetch.mockReset();
    mockedFetch.mockResolvedValueOnce(
      new Response("", { status: 413, statusText: "" }),
    );

    await expect(
      uploadSkillArchive(new File(["archive"], "demo.skill")),
    ).rejects.toEqual(
      expect.objectContaining({
        name: "SkillRequestError",
        status: 413,
        message: "HTTP 413",
      }),
    );
  });

  test("limits formatted findings and reports how many remain", () => {
    const findings = Array.from({ length: 5 }, (_, index) => ({
      rule_id: `rule-${index + 1}`,
      severity: "HIGH",
      file: `scripts/run-${index + 1}.py`,
      line: index + 1,
      message: `Finding ${index + 1}.`,
      remediation: null,
    }));

    expect(formatSkillSecurityFindings(findings).split("\n")).toEqual([
      "HIGH rule-1 · scripts/run-1.py:1: Finding 1.",
      "HIGH rule-2 · scripts/run-2.py:2: Finding 2.",
      "HIGH rule-3 · scripts/run-3.py:3: Finding 3.",
      "... and 2 more",
    ]);
  });
});
