import { afterEach, beforeEach, expect, test, rs } from "@rstest/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";

import {
  SettingsDialog,
  type SettingsSection,
} from "@/components/workspace/settings/settings-dialog";
import { useAuth } from "@/core/auth/AuthProvider";
import { enUS } from "@/core/i18n/locales/en-US";
import { isStaticWebsiteOnly } from "@/core/static-mode";

rs.mock("next/navigation", () => ({
  useRouter: () => ({ push: rs.fn(), replace: rs.fn() }),
  usePathname: () => "/workspace/chats/new",
  useSearchParams: () => new URLSearchParams(),
}));
rs.mock("@/core/auth/AuthProvider", () => ({ useAuth: rs.fn() }));
rs.mock("@/core/i18n/hooks", () => ({ useI18n: () => ({ t: enUS }) }));
rs.mock("@/core/static-mode", () => ({ isStaticWebsiteOnly: rs.fn() }));

const auth = (role: "super_admin" | "user") =>
  ({ user: { id: "u-admin", system_role: role } }) as ReturnType<
    typeof useAuth
  >;

beforeEach(() => {
  rs.mocked(useAuth).mockReturnValue(auth("super_admin"));
  rs.mocked(isStaticWebsiteOnly).mockReturnValue(false);
});
afterEach(() => {
  cleanup();
  rs.clearAllMocks();
});

// The deep-link bridge calls `openSettingsDialog(section)`, so
// `defaultSection` is the section a `?settings=<section>` URL lands on.
function mountDialog(section?: SettingsSection) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <SettingsDialog open defaultSection={section} />
    </QueryClientProvider>,
  );
}

test("a non-admin `?settings=users` deep link falls back to the first section", async () => {
  rs.mocked(useAuth).mockReturnValue(auth("user"));
  mountDialog("users");
  expect(screen.queryByRole("button", { name: "Users" })).toBeNull();
  await screen.findByText(enUS.settings.appearance.themeTitle);
  expect(screen.queryByText(enUS.settings.users.adminOnly)).toBeNull();
});

test("an admin `?settings=users` deep link also falls back to the first section", async () => {
  // The legacy /api/v1/admin/users surface is unmounted and the Users
  // section is unavailable to everyone, so an admin deep link no longer
  // lands on user management: it falls back to appearance like any other
  // role.
  mountDialog("users");
  expect(screen.queryByRole("button", { name: "Users" })).toBeNull();
  await screen.findByText(enUS.settings.appearance.themeTitle);
  expect(screen.queryByText(enUS.settings.users.adminOnly)).toBeNull();
});

test("a static-website admin deep link hides the Users entry and falls back", async () => {
  rs.mocked(isStaticWebsiteOnly).mockReturnValue(true);
  mountDialog("users");
  expect(screen.queryByRole("button", { name: "Users" })).toBeNull();
  await screen.findByText(enUS.settings.appearance.themeTitle);
});
