"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useTheme } from "next-themes";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { RememberSessionOption } from "@/components/auth/remember-session-option";
import { Button } from "@/components/ui/button";
import { FlickeringGrid } from "@/components/ui/flickering-grid";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/core/auth/AuthProvider";
import { resolveAuthNextPath } from "@/core/auth/next-path";
import { useI18n } from "@/core/i18n/hooks";

interface AuthProvider {
  id: string;
  display_name: string;
}

export default function LoginPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { isAuthenticated } = useAuth();
  const { theme, resolvedTheme } = useTheme();

  const { t } = useI18n();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [isLogin, setIsLogin] = useState(true);
  const [rememberMe, setRememberMe] = useState(false);
  const [loading, setLoading] = useState(false);
  const [ssoProviders, setSsoProviders] = useState<AuthProvider[]>([]);

  // Get next parameter for validated redirect (shared next-path implementation)
  const nextParam = searchParams.get("next");
  const redirectPath = resolveAuthNextPath(nextParam);
  const ssoError = searchParams.get("error");

  useEffect(() => {
    if (!ssoError) return;

    const errorMessage =
      t.auth.errors[ssoError as keyof typeof t.auth.errors] ??
      t.auth.authFailed;
    toast.error(errorMessage);
  }, [ssoError, t]);

  // Redirect if already authenticated (client-side, post-login)
  useEffect(() => {
    if (isAuthenticated) {
      window.location.assign(redirectPath);
    }
  }, [isAuthenticated, redirectPath, router]);

  // Redirect to setup if the system has no users yet
  useEffect(() => {
    let cancelled = false;

    const setupController = new AbortController();
    setTimeout(() => setupController.abort(), 5_000);
    void fetch("/api/v1/auth/setup-status", { signal: setupController.signal })
      .then((r) => r.json())
      .then((data: { needs_setup?: boolean }) => {
        if (!cancelled && data.needs_setup) {
          router.push("/setup");
        }
      })
      .catch(() => {
        // Ignore errors; user stays on login page
      });

    return () => {
      cancelled = true;
    };
  }, [router]);

  useEffect(() => {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 5_000);

    void fetch("/api/v1/auth/providers", { signal: controller.signal })
      .then((res) => (res.ok ? res.json() : null))
      .then((data: { providers?: unknown } | null) => {
        if (!Array.isArray(data?.providers)) return;

        setSsoProviders(
          data.providers.filter(
            (provider): provider is AuthProvider =>
              typeof provider === "object" &&
              provider !== null &&
              "id" in provider &&
              "display_name" in provider &&
              typeof provider.id === "string" &&
              provider.id.length > 0 &&
              typeof provider.display_name === "string" &&
              provider.display_name.length > 0,
          ),
        );
      })
      .catch(() => {
        // An unavailable SSO provider must not prevent email login.
      })
      .finally(() => clearTimeout(timeout));

    return () => {
      clearTimeout(timeout);
      controller.abort();
    };
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);

    try {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 15_000);

      const endpoint = isLogin
        ? "/api/v1/auth/login/local"
        : "/api/v1/auth/register";
      const body = isLogin
        ? `username=${encodeURIComponent(email)}&password=${encodeURIComponent(password)}&remember_me=${rememberMe}`
        : JSON.stringify({ email, password });

      const headers: HeadersInit = isLogin
        ? { "Content-Type": "application/x-www-form-urlencoded" }
        : { "Content-Type": "application/json" };

      const res = await fetch(endpoint, {
        method: "POST",
        headers,
        body,
        credentials: "include",
        signal: controller.signal,
      });
      clearTimeout(timeout);

      if (!res.ok) {
        // Sign-in and registration have distinct 403 semantics on the
        // gateway: sign-in 403 is only the CSRF cross-site denial
        // (disabled accounts never reject a sign-in with 403), while
        // registration 403 means self-registration is disabled.
        const message =
          res.status === 403
            ? isLogin
              ? t.auth.errorLoginBlocked
              : t.auth.errorRegistrationDisabled
            : res.status === 429
              ? t.auth.errorTooManyAttempts
              : t.auth.errorInvalidCredentials;
        // Outlive the sonner default (4s) so the failure is actually read.
        toast.error(message, { duration: 8000 });
        return;
      }

      window.location.assign(redirectPath);
    } catch (err) {
      toast.error(
        err instanceof DOMException && err.name === "AbortError"
          ? "Connection timed out. Please try again."
          : t.auth.errorNetwork,
        { duration: 8000 },
      );
    } finally {
      setLoading(false);
    }
  };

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
            {isLogin ? t.auth.signInTitle : t.auth.createAccountTitle}
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-2">
          <div className="flex flex-col space-y-1">
            <label htmlFor="email" className="type-body font-medium">
              {t.auth.email}
            </label>
            <Input
              id="email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              required
            />
          </div>
          <div className="flex flex-col space-y-1">
            <label htmlFor="password" className="type-body font-medium">
              {t.auth.password}
            </label>
            <Input
              id="password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="•••••••"
              required
              minLength={isLogin ? 6 : 8}
            />
          </div>

          {isLogin && (
            <RememberSessionOption
              checked={rememberMe}
              onCheckedChange={setRememberMe}
            />
          )}

          <Button type="submit" className="w-full" disabled={loading}>
            {loading
              ? t.auth.pleaseWait
              : isLogin
                ? t.auth.signIn
                : t.auth.createAccount}
          </Button>
        </form>

        {isLogin && ssoProviders.length > 0 && (
          <div className="space-y-3">
            <p className="text-muted-foreground type-body text-center">
              {t.auth.orContinueWith}
            </p>
            {ssoProviders.map((provider) => {
              const params = new URLSearchParams({
                next: redirectPath,
                remember_me: String(rememberMe),
              });

              return (
                <a
                  key={provider.id}
                  href={`/api/v1/auth/oauth/${encodeURIComponent(provider.id)}?${params.toString()}`}
                  className="border-input bg-background hover:bg-accent hover:text-accent-foreground type-body flex h-10 w-full items-center justify-center rounded-md border px-4 py-2 font-medium transition-colors"
                >
                  {t.auth.continueWith(provider.display_name)}
                </a>
              );
            })}
          </div>
        )}

        <div className="type-body text-center">
          <button
            type="button"
            onClick={() => setIsLogin(!isLogin)}
            className="text-blue-500 hover:underline"
          >
            {isLogin ? t.auth.noAccount : t.auth.hasAccount}
          </button>
        </div>

        <div className="text-muted-foreground type-body text-center">
          <Link href="/" className="hover:underline">
            {t.auth.backToHome}
          </Link>
        </div>
      </div>
    </div>
  );
}
