"use client";

import Link from "next/link";
import { useEffect, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { BellIcon, SearchIcon } from "@/components/ui/icons";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessageKey } from "@/lib/errors";
import { t } from "@/lib/messages";
import { useProfile, useUnreadCount } from "@/lib/queries";
import { restoreSession, retryRestore, type Role } from "@/lib/session";
import { useSession } from "@/lib/use-session";
import { tShell } from "@/lib/shell-messages";
import { Initials } from "@/components/ui/initials";
import { BottomNav, isActive, Logo, SideNav } from "./app-nav";

/** The bell: drawn at Figma's size, inside a target of at least 48 px (frontend.md section 6). */
function Bell({ unread, size, ring }: { unread: number; size: number; ring: "ring-surface" | "ring-ground" }) {
  const pathname = usePathname();
  const here = pathname === "/app/inbox" || pathname.startsWith("/app/inbox/");
  return (
    <Link
      href="/app/inbox"
      aria-label={unread > 0 ? tShell("nav.unread", { count: unread }) : tShell("nav.notifications")}
      aria-current={here ? "page" : undefined}
      className="t-base group grid min-h-12 min-w-12 shrink-0 place-items-center rounded-full"
    >
      <span className={`relative grid place-items-center rounded-full border border-line group-hover:bg-sunk ${here ? "bg-accent-soft" : "bg-surface"}`} style={{ width: size, height: size }}>
        <BellIcon aria-hidden width={size * 0.45} height={size * 0.45} />
        {unread > 0 && <span aria-hidden className={`absolute -right-0.5 -top-0.5 grid min-w-5 place-items-center rounded-full bg-accent px-1 text-caption font-bold leading-5 text-on-accent ring-2 ${ring}`}>{unread > 9 ? "9+" : unread}</span>}
      </span>
    </Link>
  );
}

// From Figma (the Heritage shell, D-224). The top bar keeps the role, Search and the bell; the tabs that
// repeated the sidebar and the AI assistant, which has nothing behind it in the API, were left out by
// Erode Harish's choice (16 December 2026).
function Frame({ children, role }: { children: ReactNode; role: Role }) {
  const profile = useProfile(role);
  const unread = useUnreadCount().data?.unread ?? 0;
  const name = profile.data?.found ? profile.data.name : null;
  const searchHref = role === "brand" ? "/app/creators" : "/app/discover";
  const pathname = usePathname();
  return (
    <div className="min-h-screen bg-ground lg:flex">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-full focus:bg-ink focus:px-5 focus:py-3 focus:text-on-accent">{tShell("nav.skip")}</a>
      <SideNav role={role} name={name} />
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Phone: the mark, then the bell and the account. */}
        <header className="flex items-center gap-2.5 bg-surface px-4 py-3.5 lg:hidden">
          <Logo width={69} height={26} />
          <span className="flex-1" />
          <Bell unread={unread} size={40} ring="ring-surface" />
          <Link href="/app/me" aria-current={isActive(pathname, "/app/me") ? "page" : undefined} className="t-base grid min-h-12 min-w-12 place-items-center rounded-full">
            <Initials name={name} size={36} />
            <span className="sr-only">{name ? `${name}, ` : ""}{tShell("nav.yourAccount")}</span>
          </Link>
        </header>
        <div className="flex flex-1 flex-col gap-6 px-4 pb-28 pt-5 lg:p-8 lg:pb-8">
          {/* Laptop: whose view this is, Search, the bell. */}
          <header className="hidden items-center gap-3 lg:flex">
            <span className="inline-flex h-10 items-center rounded-full bg-accent px-4 text-footnote font-medium text-on-accent">{tShell(`nav.view.${role}`)}</span>
            <span className="flex-1" />
            <Link href={searchHref} aria-current={isActive(pathname, searchHref) ? "page" : undefined} className="t-base inline-flex min-h-12 items-center gap-2 rounded-full border border-line bg-surface p-3 text-callout font-semibold hover:bg-sunk">
              <SearchIcon aria-hidden width={20} height={20} />
              {tShell("nav.search")}
            </Link>
            <Bell unread={unread} size={46} ring="ring-ground" />
          </header>
          <main id="main" tabIndex={-1} className="flex-1 outline-none">{children}</main>
          <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-5 text-footnote text-muted">
            <p>{tShell("nav.records")}</p>
            <Link href="/app/help" className="t-base inline-flex min-h-12 items-center text-footnote font-semibold text-accent hover:underline">{tShell("nav.help")}</Link>
          </footer>
        </div>
      </div>
      <BottomNav role={role} />
    </div>
  );
}

/** The signed-in frame. Anyone who is not signed in goes to the sign-in screen; the cookie is checked first. */
export function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const state = useSession();
  useEffect(() => { void restoreSession(); }, []);
  useEffect(() => { if (state.status === "signedOut") router.replace("/sign-in"); }, [state.status, router]);

  if (state.status === "unchecked") {
    return (
      <main id="main" className="mx-auto grid w-full max-w-[40rem] gap-6 px-4 pt-10 sm:px-6">
        <Notice tone="error" action={<Button variant="secondary" className="px-4 text-sm" onClick={() => void retryRestore()}>{t("common.retry")}</Button>}>
          <p className="font-semibold">{t("session.uncheckedTitle")}</p>
          <p>{t(errorMessageKey(state.error))}</p>
        </Notice>
      </main>
    );
  }
  if (state.status !== "signedIn") {
    return (
      <div aria-busy="true" aria-label={t("common.loading")} className="mx-auto grid w-full max-w-[1200px] gap-6 px-4 pt-6 sm:px-6">
        <Skeleton className="h-11 w-full" />
        <Skeleton className="h-10 w-2/3" />
        <Skeleton className="h-72 w-full rounded-3xl" />
      </div>
    );
  }
  return <Frame role={state.session.role}>{children}</Frame>;
}
