import { describe, expect, it } from "vitest";

import { canReviewVisibilityApplication } from "@/core/visibility-applications/permissions";

const baseApplication = {
  status: "pending",
  canonical_resource_id: "res-1",
  applicant_id: "applicant-1",
  department_id: "dept-1",
  target_visibility: "department",
};

describe("canReviewVisibilityApplication", () => {
  it("allows super_admin to review any pending canonical application", () => {
    expect(
      canReviewVisibilityApplication(
        { ...baseApplication, target_visibility: "public" },
        { id: "admin-1", system_role: "super_admin", department_id: null },
      ),
    ).toBe(true);
  });

  it("allows department_admin to review another applicant in their department", () => {
    expect(
      canReviewVisibilityApplication(baseApplication, {
        id: "admin-1",
        system_role: "department_admin",
        department_id: "dept-1",
      }),
    ).toBe(true);
  });

  it("hides public-target applications from department_admin", () => {
    expect(
      canReviewVisibilityApplication(
        { ...baseApplication, target_visibility: "public" },
        {
          id: "admin-1",
          system_role: "department_admin",
          department_id: "dept-1",
        },
      ),
    ).toBe(false);
  });

  it("hides own applications from department_admin", () => {
    expect(
      canReviewVisibilityApplication(
        { ...baseApplication, applicant_id: "admin-1" },
        {
          id: "admin-1",
          system_role: "department_admin",
          department_id: "dept-1",
        },
      ),
    ).toBe(false);
  });

  it("hides other-department applications from department_admin", () => {
    expect(
      canReviewVisibilityApplication(
        { ...baseApplication, department_id: "dept-2" },
        {
          id: "admin-1",
          system_role: "department_admin",
          department_id: "dept-1",
        },
      ),
    ).toBe(false);
  });

  it("fails closed for department_admin without a department", () => {
    expect(
      canReviewVisibilityApplication(
        { ...baseApplication, department_id: null },
        { id: "admin-1", system_role: "department_admin", department_id: null },
      ),
    ).toBe(false);
  });

  it("fails closed when a departmented department_admin faces a department-less application", () => {
    expect(
      canReviewVisibilityApplication(
        { ...baseApplication, department_id: null },
        {
          id: "admin-1",
          system_role: "department_admin",
          department_id: "dept-1",
        },
      ),
    ).toBe(false);
  });

  it("hides review from non-admin roles", () => {
    expect(
      canReviewVisibilityApplication(baseApplication, {
        id: "user-1",
        system_role: "user",
        department_id: "dept-1",
      }),
    ).toBe(false);
    expect(canReviewVisibilityApplication(baseApplication, null)).toBe(false);
  });

  it("hides review for non-pending or legacy rows", () => {
    const admin = {
      id: "admin-1",
      system_role: "super_admin",
      department_id: null,
    };
    expect(
      canReviewVisibilityApplication(
        { ...baseApplication, status: "approved" },
        admin,
      ),
    ).toBe(false);
    expect(
      canReviewVisibilityApplication(
        { ...baseApplication, canonical_resource_id: null },
        admin,
      ),
    ).toBe(false);
  });
});
