import { redirect } from "next/navigation";
import { type ReactNode } from "react";
import { Toaster } from "sonner";

import { GatewayOfflineFallback } from "@/components/workspace/gateway-offline-fallback";
import { AuthProvider } from "@/core/auth/AuthProvider";
import { getServerSideUser } from "@/core/auth/server";
import { assertNever } from "@/core/auth/types";
import { I18nProvider } from "@/core/i18n/context";
import { detectLocaleServer } from "@/core/i18n/server";

export const dynamic = "force-dynamic";

export default async function AuthLayout({
  children,
}: {
  children: ReactNode;
}) {
  const locale = await detectLocaleServer();
  const result = await getServerSideUser();

  let content: ReactNode;

  switch (result.tag) {
    case "authenticated":
      redirect("/workspace");
    case "needs_setup":
      // Allow access to setup page
      content = (
        <AuthProvider initialUser={result.user}>{children}</AuthProvider>
      );
      break;
    case "system_setup_required":
    case "unauthenticated":
      content = <AuthProvider initialUser={null}>{children}</AuthProvider>;
      break;
    case "gateway_unavailable":
      // Auth pages have no banner of their own, so render one here. The
      // fallback's AuthProvider replaces the bare-HTML branch that
      // previously locked users out without any logout/retry capability.
      content = (
        <GatewayOfflineFallback renderBanner>
          <div className="flex h-screen flex-col items-center justify-center gap-4">
            <p className="text-muted-foreground">
              Service temporarily unavailable.
            </p>
          </div>
        </GatewayOfflineFallback>
      );
      break;
    case "config_error":
      throw new Error(result.message);
    default:
      assertNever(result);
  }

  // Auth pages report failures through sonner toasts (login errors, SSO
  // errors, network timeouts). Only the workspace tree mounted a <Toaster>,
  // so on these routes every toast silently no-opped and a failed sign-in
  // looked like a dead button. Mount one here to match the workspace.
  return (
    <I18nProvider initialLocale={locale}>
      {content}
      <Toaster position="top-center" />
    </I18nProvider>
  );
}
