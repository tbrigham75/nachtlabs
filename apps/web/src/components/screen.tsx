"use client";
import Link from "next/link";
import { useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  api,
  ApiError,
  type SetupPreflight,
  type User,
} from "@nachtlabs/api-client";
import { AuthScreen } from "@/features/auth";
import { Overview } from "@/features/overview";
import { Projects, ProjectScreen } from "@/features/projects";
import { SettingsScreen } from "@/features/settings";
import { KeysScreen } from "@/features/keys";
import { AuditScreen } from "@/features/audit";
import { IntegrationsScreen } from "@/features/integrations";
import { AgentsModelsScreen } from "@/features/agents-models";
import { LlmSetupScreen } from "@/features/llm-setup";
import { HelpScreen } from "@/features/help";
import { FactoryScreen } from "@/features/factory";
import { MonitoringScreen } from "@/features/monitoring";
import { QAScreen } from "@/features/qa";
import { Shell } from "./shell";
import { Empty, ErrorNotice, Loading } from "./ui";
const publicPaths = [
  "/login",
  "/setup",
  "/forgot-password",
  "/reset-password",
  "/accept-invitation",
  "/mfa/verify",
];
// Password reset and invitation links are unusable until an account exists, so
// they must not compete with Owner setup.
function signedInPath(path: string) {
  return path === "/setup" || path === "/mfa/verify";
}
/**
 * Resolve exactly one redirect destination.
 *
 * Returning a single target is the point: two router.replace calls in one
 * effect let /login and /setup race, and on a slow API that race could land a
 * first-time operator on a sign-in form they cannot use. Priority is ordered
 * so the most specific, most safety-relevant answer wins, and an unknown setup
 * status never produces a redirect at all.
 */
function destination(input: {
  path: string;
  publicPage: boolean;
  signedOut: boolean;
  initialized: boolean | undefined;
  setupUnreachable: boolean;
  mfaRequired: boolean;
  /* Whether the identity check has finished. */
  authSettled: boolean;
}): string | null {
  const {
    path,
    publicPage,
    signedOut,
    initialized,
    setupUnreachable,
    mfaRequired,
    authSettled,
  } = input;
  // An unreadable setup status must not be treated as "no account exists", and
  // must not push a signed-in operator out of the application either.
  if (setupUnreachable) return null;
  if (mfaRequired && !["/mfa/setup", "/settings/security"].includes(path))
    return "/mfa/setup";
  // Fail-safe direction only. This fires on a positive "no account exists", so a
  // wrong or missing answer leaves the operator where they are rather than
  // stranding them. The dangerous direction is the opposite one, a wrongly
  // reported "true", so the sign-in page keeps the setup link permanently and
  // /setup always explains itself. Nothing here can make registration
  // unreachable.
  //
  // An uninitialized installation must reach Owner setup, but only once the
  // status is actually known. On the first render it is undefined, so a visitor
  // at "/" fell past this rule into the signed-out rule below and was sent to
  // /login, then to /setup on a second navigation: two commits for one decision,
  // and a hop through a sign-in form that first-run visitors must never see.
  if (initialized === false && !signedInPath(path)) return "/setup";
  // Deliberately no "/setup" -> "/login" redirect. Bouncing a visitor off the
  // setup page looked like a broken refresh and hid the reason they could not
  // register. /setup now always explains itself, and creating an account is
  // still refused server-side with 409 setup_closed.
  //
  // The signed-out rule is only trustworthy once the identity check has landed.
  // Before that signedOut is false for everyone, so it would never fire and a
  // signed-out visitor would be left on a private route.
  if (!publicPage && signedOut && authSettled) return "/login";
  // The bare origin is not a page of its own. No dispatch branch matches "/"
  // because parts is empty, so an authenticated operator typing the site
  // address fell through to "Page not found" with no nav item highlighted and
  // an empty breadcrumb. Send them where they were headed. This sits after the
  // MFA, uninitialized and signed-out rules so an anonymous or unconfigured
  // visitor still reaches /login or /setup first, and it uses replace so Back
  // cannot return to "/" and loop.
  //
  // authSettled is what makes the signed-out rule above trustworthy. signedOut is
  // derived from the 401, so on the first render it is false for *everyone*:
  // without waiting for that check, a signed-out visitor at "/" matched this
  // branch and was sent to the private overview before the 401 arrived, and the
  // sign-in rule only corrected it on a second navigation. The redirect is an
  // effect, so that wrong hop was committed and visible.
  //
  // A confirmed account is enough to allow the jump; the setup status is not
  // consulted here. It is an org-level fact about whether an Owner exists, and
  // a signed-in operator cannot be in an uninitialized installation, so waiting
  // for it would only add a round trip before a page they are entitled to see.
  if (path === "/" && authSettled && !signedOut) return "/overview";
  return null;
}
/**
 * Whether the address in this browser is missing from the permitted set.
 *
 * preflight's own origin_accepted is deliberately not consulted. A same-origin
 * GET carries no Origin header at all, so that field reads false on a perfectly
 * healthy installation and a banner driven by it would appear for every
 * operator. The browser knows which address it is using; the server knows which
 * it answers on; comparing them here is the only reliable signal, and it needs
 * no request of its own.
 *
 * Silent until the set is known: guessing would be worse than saying nothing.
 */
export function originNotPermitted(
  here: string | null,
  permitted: string[],
  preflightFailed: boolean,
): boolean {
  if (preflightFailed || here === null || permitted.length === 0) return false;
  return !permitted.includes(here);
}

export function Screen() {
  const path = usePathname();
  const router = useRouter();
  const publicPage = publicPaths.includes(path);
  const me = useQuery({
    queryKey: ["me"],
    queryFn: () => api<User>("/auth/me"),
    enabled: !publicPage,
    refetchOnWindowFocus: true,
  });
  // An installation with no account yet has to offer Owner setup before it can
  // offer sign-in, otherwise a first-time operator is asked to log in to an
  // installation nobody has registered on. This is also the only way the
  // interface can tell "no account exists" from "the API is unreachable" -- if
  // setup-status cannot be read we must say so rather than quietly showing a
  // sign-in form that cannot work.
  const setup = useQuery({
    queryKey: ["setup-status"],
    queryFn: () => api<{ initialized: boolean }>("/auth/setup-status"),
    enabled: publicPage || me.isError,
    staleTime: 30_000,
    retry: 1,
    refetchOnWindowFocus: true,
  });
  const initialized = setup.data?.initialized;
  const setupUnreachable = setup.isError;
  const signedOut = me.error instanceof ApiError && me.error.status === 401;
  const mfaRequired = me.data?.mfa_required === true;
  /*
    Which browser origins the API will answer on. Shared key with the setup
    form's own preflight query so the two dedupe into a single request.

    The comparison is made here, in the browser, against the address the browser
    is actually using. It deliberately ignores preflight's origin_accepted: a
    same-origin GET carries no Origin header, so that field reads false even on a
    healthy installation and trusting it would nag every operator. window is
    guarded because this component also renders on the server.
  */
  const preflight = useQuery({
    queryKey: ["auth-preflight"],
    queryFn: () => api<SetupPreflight>("/auth/preflight"),
    staleTime: 300_000,
    retry: 1,
  });
  const here = typeof window === "undefined" ? null : window.location.origin;
  const permitted = preflight.data?.allowed ?? [];
  const originMismatch = originNotPermitted(here, permitted, preflight.isError);
  const target = destination({
    path,
    publicPage,
    signedOut,
    initialized,
    setupUnreachable,
    mfaRequired,
    authSettled: !me.isPending,
  });
  useEffect(() => {
    if (target) router.replace(target);
  }, [router, target]);
  if (publicPage)
    return (
      <AuthScreen
        key={path}
        path={path}
        initialized={initialized}
        checkingSetup={setup.isPending}
        setupUnreachable={setupUnreachable}
        retrySetup={() => void setup.refetch()}
      />
    );
  if (me.isPending) return <Loading />;
  // With the API unreachable the operator must be told that, not shown a bare
  // error box for a sign-in they cannot complete.
  if (setupUnreachable && !me.data)
    return (
      <AuthScreen
        key="unreachable"
        path="/login"
        initialized={undefined}
        checkingSetup={false}
        setupUnreachable
        retrySetup={() => void setup.refetch()}
      />
    );
  if (me.error) return <ErrorNotice error={me.error} />;
  if (!me.data) return null;
  const user = me.data;
  const parts = path.split("/").filter(Boolean);
  let content: React.ReactNode;
  if (path === "/overview") content = <Overview user={user} />;
  else if (path === "/projects" || path === "/projects/new")
    content = <Projects user={user} create={path.endsWith("/new")} />;
  else if (parts[0] === "projects" && parts[1])
    content = (
      <ProjectScreen key={parts[1]} id={parts[1]} tab={parts[2]} user={user} />
    );
  else if (parts[0] === "settings" || path === "/mfa/setup")
    content = (
      <SettingsScreen
        user={user}
        tab={path === "/mfa/setup" ? "security" : (parts[1] ?? "general")}
      />
    );
  else if (path === "/api-keys") content = <KeysScreen user={user} />;
  else if (path === "/audit-log") content = <AuditScreen />;
  else if (parts[0] === "integrations")
    content = <IntegrationsScreen user={user} provider={parts[1]} />;
  else if (parts[0] === "agents-models")
    content = <AgentsModelsScreen user={user} provider={parts[1]} />;
  else if (parts[0] === "llm-setup") content = <LlmSetupScreen user={user} />;
  else if (path === "/help") content = <HelpScreen />;
  else if (
    ["work-requests", "runs", "workflows", "regressions"].includes(parts[0])
  )
    content = <FactoryScreen area={parts[0]} id={parts[1]} user={user} />;
  else if (
    [
      "monitoring",
      "incidents",
      "logs",
      "recommendations",
      "notifications",
      "retention",
    ].includes(parts[0])
  )
    content = <MonitoringScreen area={parts[0]} id={parts[1]} user={user} />;
  else if (parts[0] === "qa")
    content = <QAScreen user={user} />;
  else
    content = (
      <Empty title="Page not found">
        <p>
          <code>{path}</code> is not a page in this installation. Nothing has
          been changed and no action was performed.
        </p>
        <p>
          <Link className="button primary" href="/overview">
            Go to the overview
          </Link>
        </p>
      </Empty>
    );
  return (
    <Shell
      user={user}
      origin={{
        here,
        permitted,
        mismatch: originMismatch,
        secure: preflight.data?.secure_cookies ?? true,
      }}
    >
      {content}
    </Shell>
  );
}
