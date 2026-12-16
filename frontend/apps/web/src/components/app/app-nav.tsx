"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion, useReducedMotion } from "motion/react";
import type { ReactNode } from "react";
import { ChevronRightIcon, HomeIcon, ListIcon, MegaphoneIcon, RupeeIcon, UserIcon } from "@/components/ui/icons";
import { Initials } from "@/components/ui/initials";
import { tShell, type ShellKey } from "@/lib/shell-messages";
import type { Role } from "@/lib/session";

// From the Figma file "Colyv" (pages "Colyv · Brands" and "Colyv · Creators"), the Heritage shell (D-224):
// the sidebar of every laptop screen and the five tabs of every phone screen (HD-025).

type Item = { href: string; label: ShellKey };
type Tab = Item & { icon: ReactNode };

// Where "Campaigns" leads: a brand's own campaigns, or the open campaigns a creator can apply to.
const campaignsHref = (role: Role) => (role === "brand" ? "/app/campaigns" : "/app/discover");

/** The sidebar's five places, in Figma's order. The Inbox is on the bell; the account is at the foot. */
export function sideItems(role: Role): Item[] {
  return [
    { href: "/app", label: "nav.home" },
    { href: "/app/deals", label: "nav.deals" },
    { href: campaignsHref(role), label: "nav.campaigns" },
    { href: "/app/payments", label: "nav.payments" },
    { href: "/app/record", label: "nav.record" },
  ];
}

/** The phone's five tabs (HD-025): Record moves into the Me menu, the Inbox stays on the bell. */
export function tabItems(role: Role): Tab[] {
  const size = { width: 22, height: 22, strokeWidth: 1.8 };
  return [
    { href: "/app", label: "nav.home", icon: <HomeIcon {...size} /> },
    { href: "/app/deals", label: "nav.deals", icon: <ListIcon {...size} /> },
    { href: campaignsHref(role), label: "nav.campaigns", icon: <MegaphoneIcon {...size} /> },
    { href: "/app/payments", label: "nav.payments", icon: <RupeeIcon {...size} /> },
    { href: "/app/me", label: "nav.me", icon: <UserIcon {...size} /> },
  ];
}

// The highlight glides to the chosen place: quick, settled, no bounce (frontend.md, motion).
const GLIDE = { type: "spring", stiffness: 420, damping: 40 } as const;

export const isActive = (pathname: string, href: string): boolean => (href === "/app" ? pathname === "/app" : pathname === href || pathname.startsWith(`${href}/`));

/** The open-c Colyv mark (Erode Harish's brand kit, 9 December 2026; made by him, so Colyv's). */
export function Logo({ width, height }: { width: number; height: number }) {
  return (
    <Link href="/app" className="t-base inline-flex min-h-12 items-center rounded-md">
      {/* eslint-disable-next-line @next/next/no-img-element -- a small static SVG; next/image adds nothing for it */}
      <img src="/brand/colyv-logo.svg" alt="Colyv" width={width} height={height} />
    </Link>
  );
}

/** The sidebar on a laptop: the mark and the role, five places, then the kolam and the account at the foot. */
export function SideNav({ role, name }: { role: Role; name: string | null }) {
  const pathname = usePathname();
  const reduce = useReducedMotion();
  return (
    // The white column runs the page's full height; the sidebar inside it stays in view as the page scrolls.
    <div className="hidden w-52 shrink-0 border-r border-line bg-surface lg:block">
    <aside className="sticky top-0 flex h-screen flex-col justify-between gap-8 overflow-y-auto px-6 pb-6 pt-8">
      <div className="grid gap-10">
        <div className="grid justify-items-start gap-3">
          <Logo width={81} height={30} />
          <span className="rounded-full bg-sunk px-3 py-1 text-caption uppercase">{tShell(`nav.role.${role}`)}</span>
        </div>
        <nav aria-label={tShell("nav.label")}>
          <ul className="grid gap-2">
            {sideItems(role).map((item) => {
              const active = isActive(pathname, item.href);
              return (
                <li key={item.href} className="relative">
                  {active && (
                    <motion.span
                      layoutId="side-active"
                      aria-hidden
                      className="absolute inset-0 rounded-xl bg-accent-soft"
                      transition={reduce ? { duration: 0 } : GLIDE}
                    />
                  )}
                  <Link
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    className={`t-base relative flex min-h-12 items-center rounded-xl p-4 text-[15px] font-semibold leading-[1.2] ${active ? "text-on-accent-soft" : "text-muted hover:bg-sunk hover:text-ink"}`}
                  >
                    {tShell(item.label)}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
      </div>
      <div className="grid gap-6">
        {/* The sikku kolam, one line around every dot: the brand's Tamil signature (TAMIL_DESIGN_ROOTS.md section 3), quiet. */}
        <div className="grid justify-items-center gap-3">
          {/* eslint-disable-next-line @next/next/no-img-element -- decorative static SVG */}
          <img src="/brand/sikku-kolam.svg" alt="" width={74} height={55} className="opacity-65" />
          <p className="text-caption text-muted">{tShell("nav.madeIn")}</p>
        </div>
        <div className="border-t border-line pt-4">
          <Link href="/app/me" aria-current={isActive(pathname, "/app/me") ? "page" : undefined} className="t-base -mx-2 flex min-h-12 items-center gap-2 rounded-xl px-2 py-2 hover:bg-sunk aria-[current=page]:bg-accent-soft">
            <Initials name={name} size={32} />
            <span className="min-w-0 flex-1 truncate text-footnote font-medium">{name ?? ""}</span>
            <span className="sr-only">{name ? ", " : ""}{tShell("nav.yourAccount")}</span>
            <ChevronRightIcon aria-hidden width={16} height={16} />
          </Link>
        </div>
      </div>
    </aside>
    </div>
  );
}

/** The phone's tab bar, fixed where the thumb is. The current tab's icon sits in the soft accent. */
export function BottomNav({ role }: { role: Role }) {
  const pathname = usePathname();
  const reduce = useReducedMotion();
  return (
    <nav aria-label={tShell("nav.label")} className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-surface px-1.5 pb-[max(0.875rem,env(safe-area-inset-bottom))] pt-2 lg:hidden">
      <ul className="mx-auto flex max-w-md">
        {tabItems(role).map((item) => {
          // Record lives in Me on a phone (HD-025), so Me is the current tab there.
          const active = isActive(pathname, item.href) || (item.href === "/app/me" && isActive(pathname, "/app/record"));
          return (
            <li key={item.href} className="min-w-0 flex-1">
              <Link href={item.href} aria-current={active ? "page" : undefined} className={`t-base grid min-h-12 justify-items-center gap-1 py-1 text-[11px] font-medium leading-[1.333] tracking-[0.01em] ${active ? "text-accent" : "text-muted"}`}>
                <span className="relative grid place-items-center rounded-full px-3.5 py-1">
                  {active && <motion.span layoutId="tab-active" aria-hidden className="absolute inset-0 rounded-full bg-accent-soft" transition={reduce ? { duration: 0 } : GLIDE} />}
                  <span className="relative">{item.icon}</span>
                </span>
                {tShell(item.label)}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
