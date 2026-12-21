import type { VisibilityApplication } from "./types";

export interface ReviewViewer {
  id: string;
  system_role?: string | null;
  department_id?: string | null;
}

/**
 * Mirrors `ResourceService.review_visibility_application` authorization so the
 * admin UI never renders a Review entry the API would reject with 403:
 * - only pending, canonical applications are reviewable (legacy rows are
 *   withdraw-only);
 * - super_admin may review any pending canonical application;
 * - department_admin only applications from their own department, never their
 *   own application, never public-target applications, and never without a
 *   department (fail-closed).
 */
export function canReviewVisibilityApplication(
  application: Pick<
    VisibilityApplication,
    | "status"
    | "canonical_resource_id"
    | "applicant_id"
    | "department_id"
    | "target_visibility"
  >,
  viewer: ReviewViewer | null | undefined,
): boolean {
  if (!viewer) return false;
  if (application.status !== "pending") return false;
  if (!application.canonical_resource_id) return false;
  if (viewer.system_role === "super_admin") return true;
  if (viewer.system_role !== "department_admin") return false;
  if (application.target_visibility === "public") return false;
  if (application.applicant_id === viewer.id) return false;
  if (!viewer.department_id) return false;
  return application.department_id === viewer.department_id;
}
