"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useTheme } from "next-themes";
import { createContext, useContext, useEffect, useState } from "react";
import { toast } from "sonner";

import { RememberSessionOption } from "@/components/auth/remember-session-option";
import { Button } from "@/components/ui/button";
import { FlickeringGrid } from "@/components/ui/flickering-grid";
import { Input } from "@/components/ui/input";
import { AuthDisabledContext, useAuth } from "@/core/auth/AuthProvider";
import { isValidEmail } from "@/core/auth/email";
import { resolveAuthNextPath } from "@/core/auth/next-path";
import {
  loadRememberLoginPreference,
  saveRememberLoginPreference,
} from "@/core/auth/remember-login";
import {
  canCreateRegularAccount,
  fetchSetupStatus,
  type SetupStatusResponse,
} from "@/core/auth/setup";
import { parseAuthError } from "@/core/auth/types";
import { useI18n } from "@/core/i18n/hooks";

const FallbackAuthDisabledContext = createContext(false);

export default function LoginPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { isAuthenticated } = useAuth();
  const { theme, resolvedTheme } = useTheme();
  const { t: rawT } = useI18n();
  const authT = rawT.auth;
  const loginT = rawT.login;
  const t = {
    ...authT,
    ...loginT,
    noAccountSignUp: loginT.noAccountSignUp ?? authT.noAccount,
    haveAccountSignIn: loginT.haveAccountSignIn ?? authT.hasAccount,
    backToHome: loginT.backToHome ?? authT.backToHome,
    emailPlaceholder: loginT.emailPlaceholder ?? "you@example.com",
    passwordPlaceholder: loginT.passwordPlaceholder ?? "•••••••",
    networkError: loginT.networkError ?? authT.errorNetwork,
    errors: {
      ...authT.errors,
      ...loginT.errors,
    } as Record<string, string>,
  };

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [rememberMe, setRememberMe] = useState(true);
  const [isLogin, setIsLogin] = useState(true);
  const [ssoProviders, setSsoProviders] = useState<
    { id: string; display_name: string; type?: string }[]
  >([]);
  const [setupStatus, setSetupStatus] = useState<SetupStatusResponse | null>(
    null,
  );
  const [setupStatusPhase, setSetupStatusPhase] = useState<
    "checking" | "ready" | "unavailable"
  >("checking");
  const [setupStatusAttempt, setSetupStatusAttempt] = useState(0);

  // Extract error from query params (e.g., ?error=sso_failed)
  const errorParam = searchParams.get("error");
  // Direct auth-page entry with a suspended session: the layout hands the
  // SSR account_disabled verdict down through context — the only place the
  // reason is known before a (deliberately generic) login attempt.
  const resolveDisabledContext = () => {
    try {
      return (
        (AuthDisabledContext as typeof AuthDisabledContext | undefined) ??
        FallbackAuthDisabledContext
      );
    } catch {
      return FallbackAuthDisabledContext;
    }
  };
  const ssrDisabled = useContext(resolveDisabledContext());
  const [error, setError] = useState(
    errorParam
      ? (t.errors[errorParam] ?? t.authFailed)
      : ssrDisabled
        ? t.errors.account_disabled
        : "",
  );
  // Soft hint shown after a failed login when SSO is configured: an SSO-only
  // account has no local password, so the backend returns a generic
  // "incorrect email or password" (deliberately, to avoid account enumeration).
  // Nudge the user toward the SSO buttons without confirming the account exists.
  const [showSsoHint, setShowSsoHint] = useState(false);
  const [loading, setLoading] = useState(false);

  // Get next parameter for validated redirect
  const nextParam = searchParams.get("next");
  const redirectPath = resolveAuthNextPath(nextParam);
  const regularSignupAllowed = canCreateRegularAccount({
    // A failed probe must not expose registration while the system's setup
    // state is unknown. Existing users can still sign in normally.
    checked: setupStatusPhase === "ready",
    status: setupStatus,
  });
  const systemNeedsAdminSetup = setupStatus?.needs_setup === true;
  const showSetupStatusUnavailable =
    setupStatusPhase === "unavailable" ||
    (setupStatusAttempt > 0 && setupStatusPhase === "checking");

  // Redirect if already authenticated. Replace, so Back does not return to a
  // sign-in page that immediately redirects again.
  useEffect(() => {
    if (isAuthenticated) {
      if (typeof router.replace === "function") {
        router.replace(redirectPath);
      } else {
        window.location.assign(redirectPath);
      }
    }
  }, [isAuthenticated, redirectPath, router]);

  useEffect(() => {
    const preference = loadRememberLoginPreference();
    // Default unchecked until the user has a remembered email or an explicit
    // remembered-session preference.
    setRememberMe(preference.email ? preference.rememberMe : false);
    if (preference.email) {
      setEmail(preference.email);
    }
  }, []);

  // Fetch setup state independently so retrying a slow Gateway does not also
  // refetch unrelated auth-provider configuration.
  useEffect(() => {
    let cancelled = false;
    setSetupStatusPhase("checking");

    void fetchSetupStatus()
      .then((data) => {
        if (cancelled) return;
        setSetupStatus(data);
        setSetupStatusPhase("ready");
        if (data.needs_setup) {
          setIsLogin(true);
          router.push("/setup");
        }
      })
      .catch(() => {
        if (!cancelled) {
          setSetupStatus(null);
          setSetupStatusPhase("unavailable");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [setupStatusAttempt]);

  // SSO providers are static for the page lifetime and should not be coupled to
  // setup-status retries.
  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 5_000);

    void fetch("/api/v1/auth/providers", { signal: controller.signal })
      .then((r) => r.json())
      .then(
        (data: {
          providers: { id: string; display_name: string; type?: string }[];
        }) => {
          if (!cancelled) {
            setSsoProviders(data.providers ?? []);
          }
        },
      )
      .catch(() => {
        // Ignore errors; no SSO providers shown
      })
      .finally(() => clearTimeout(timeout));

    return () => {
      cancelled = true;
      clearTimeout(timeout);
      controller.abort();
    };
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setShowSsoHint(false);

    if (!isLogin && setupStatusPhase === "ready" && !regularSignupAllowed) {
      setError(t.adminSetupRequiredDescription);
      return;
    }

    // The form is `noValidate`, so the browser no longer rejects addresses
    // its `type="email"` rule dislikes (e.g. a non-ASCII local part, which
    // the backend accepts — #7488). Apply the permissive JS check instead.
    const address = email.trim();
    if (!isValidEmail(address)) {
      setError(t.errors.invalid_email ?? "Please enter a valid email address");
      return;
    }

    if (password.length < (isLogin ? 6 : 8)) {
      setError(
        isLogin
          ? (t.errors.password_too_short ??
              "Password must be at least 6 characters.")
          : (t.errors.registration_password_too_short ??
              "Password must be at least 8 characters."),
      );
      return;
    }

    setLoading(true);
    try {
      const endpoint = isLogin
        ? "/api/v1/auth/login/local"
        : "/api/v1/auth/register";
      const body = isLogin
        ? (() => {
            const params = new URLSearchParams();
            params.append("username", address);
            params.append("password", password);
            params.append("remember_me", String(rememberMe));
            return params;
          })()
        : JSON.stringify({ email: address, password });

      const headers: HeadersInit = isLogin
        ? { "Content-Type": "application/x-www-form-urlencoded" }
        : { "Content-Type": "application/json" };

      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 15_000);
      let res: Response;
      try {
        res = await fetch(endpoint, {
          method: "POST",
          headers,
          body,
          credentials: "include", // Important: include HttpOnly cookie
          signal: controller.signal,
        });
      } finally {
        clearTimeout(timeout);
      }

      if (!res.ok) {
        const data = await res.json();
        const authError = parseAuthError(data);
        if (res.status === 403) {
          const blocked = isLogin
            ? t.errorLoginBlocked
            : t.errorRegistrationDisabled;
          toast.error(blocked, { duration: 8000 });
          return;
        }
        // account_disabled is the one code with user-facing copy of its own
        // (#4063 gap 3): the backend message is not localized. Login-only:
        // sign-up keeps the backend message verbatim so a suspended
        // account's email cannot be probed through the register surface.
        setError(
          isLogin && authError.code === "account_disabled"
            ? t.errors.account_disabled
            : authError.message,
        );
        // On a failed login with SSO configured, surface a hint pointing at the
        // SSO buttons — the "wrong password" may really mean "this is an SSO account".
        if (isLogin && ssoProviders.length > 0) {
          setShowSsoHint(true);
        }
        return;
      }

      saveRememberLoginPreference({ email: address, rememberMe });

      // Both login and register set a cookie — redirect to workspace
      if (typeof router.replace === "function") {
        router.push(redirectPath);
      } else {
        window.location.assign(redirectPath);
      }
    } catch {
      setError(t.networkError ?? "Network error. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  // A signed-in session is already on its way to `redirectPath` (see the
  // effect above), so it never sees the sign-in form.
  if (isAuthenticated) {
    return (
      <div className="bg-background flex min-h-screen items-center justify-center">
        <p className="text-muted-foreground type-supporting">{t.pleaseWait}</p>
      </div>
    );
  }

  const actualTheme = theme === "system" ? resolvedTheme : theme;

  return (
    <div className="bg-background relative flex min-h-screen items-center justify-center overflow-x-hidden overflow-y-auto">
      <FlickeringGrid
        className="absolute inset-0 z-0 mask-[url(/images/deer.svg)] mask-size-[100vw] mask-center mask-no-repeat md:mask-size-[72vh]"
        squareSize={4}
        gridGap={4}
        color={actualTheme === "dark" ? "white" : "black"}
        maxOpacity={0.3}
        flickerChance={0.25}
      />
      <div className="border-border/20 bg-background/5 w-full max-w-md space-y-6 rounded-3xl border p-8 backdrop-blur-sm">
        <div className="text-center">
          <h1 className="text-foreground type-body font-serif">iDeer</h1>
          <p className="text-muted-foreground mt-2">
            {isLogin ? t.signInTitle : t.createAccountTitle}
          </p>
        </div>

        {showSetupStatusUnavailable && (
          <div
            role="status"
            aria-live="polite"
            className="type-supporting border-l-2 border-amber-500 ps-3"
          >
            <p className="font-medium">{t.serviceUnavailableTitle}</p>
            <p className="text-muted-foreground mt-1">
              {t.serviceUnavailableDescription}
            </p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="mt-3"
              disabled={setupStatusPhase === "checking"}
              onClick={() => {
                setSetupStatusPhase("checking");
                setSetupStatusAttempt((attempt) => attempt + 1);
              }}
            >
              {setupStatusPhase === "checking" ? t.pleaseWait : t.retry}
            </Button>
          </div>
        )}

        {systemNeedsAdminSetup && (
          <div className="type-supporting border-l-2 border-blue-500 ps-3">
            <p className="font-medium">{t.adminSetupRequiredTitle}</p>
            <p className="text-muted-foreground mt-1">
              {t.adminSetupRequiredDescription}
            </p>
            <Link
              href="/setup"
              className="mt-2 inline-block font-medium text-blue-500 hover:underline"
            >
              {t.createAdminAccount}
            </Link>
          </div>
        )}

        <form onSubmit={handleSubmit} noValidate className="space-y-2">
          <div className="flex flex-col space-y-1">
            <label htmlFor="email" className="type-supporting font-medium">
              {t.email}
            </label>
            <Input
              id="email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder={t.emailPlaceholder}
              required
            />
          </div>
          <div className="flex flex-col space-y-1">
            <label htmlFor="password" className="type-supporting font-medium">
              {t.password}
            </label>
            <Input
              id="password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={t.passwordPlaceholder}
              required
              minLength={isLogin ? 6 : 8}
            />
          </div>

          <RememberSessionOption
            checked={rememberMe}
            onCheckedChange={setRememberMe}
          />

          {error && <p className="type-supporting text-red-500">{error}</p>}

          <Button type="submit" className="w-full" disabled={loading}>
            {loading ? t.pleaseWait : isLogin ? t.signIn : t.createAccount}
          </Button>
        </form>

        {isLogin && ssoProviders.length > 0 && (
          <div className="space-y-2">
            <div className="relative my-4">
              <div className="absolute inset-0 flex items-center">
                <span className="w-full border-t" />
              </div>
              <div className="type-compact relative flex justify-center uppercase">
                <span className="bg-background text-muted-foreground px-2">
                  {t.orContinueWith}
                </span>
              </div>
            </div>
            {showSsoHint && (
              <p className="text-muted-foreground type-supporting text-center">
                {t.ssoHint}
              </p>
            )}
            {ssoProviders.map((provider) => (
              <a
                key={provider.id}
                href={`/api/v1/auth/oauth/${provider.id}?next=${encodeURIComponent(redirectPath)}&remember_me=${String(rememberMe)}`}
                className="border-input bg-background hover:bg-accent hover:text-accent-foreground type-body flex h-10 w-full items-center justify-center rounded-md border px-4 py-2 font-medium transition-colors"
              >
                {t.continueWith(provider.display_name)}
              </a>
            ))}
          </div>
        )}

        {(regularSignupAllowed || setupStatusPhase === "checking") && (
          <div className="type-supporting text-center">
            <button
              type="button"
              onClick={() => {
                setIsLogin(!isLogin);
                setError("");
                setShowSsoHint(false);
              }}
              className="text-blue-500 hover:underline"
            >
              {isLogin ? t.noAccountSignUp : t.haveAccountSignIn}
            </button>
          </div>
        )}

        <div className="text-muted-foreground type-compact text-center">
          <Link href="/" className="hover:underline">
            {t.backToHome}
          </Link>
        </div>
      </div>
    </div>
  );
}
