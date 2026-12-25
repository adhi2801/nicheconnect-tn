"use client";

import { Button, ButtonLink } from "@/components/ui/button";
import { LoadError } from "@/components/ui/load-error";
import { Notice } from "@/components/ui/notice";
import { Reveal } from "@/components/ui/reveal";
import { Skeleton } from "@/components/ui/skeleton";
import { StaleNotice } from "@/components/ui/stale-notice";
import { AllClear } from "@/components/today/all-clear";
import { FirstRun } from "@/components/today/first-run";
import { NeedsYou } from "@/components/today/needs-you";
import { NextDeadline } from "@/components/today/next-deadline";
import { PaymentGauge } from "@/components/today/payment-gauge";
import { StatRow } from "@/components/today/stat-row";
import { errorMessageKey } from "@/lib/errors";
import { formatLongDate, partOfDay } from "@/lib/format";
import { t } from "@/lib/messages";
import { useAttention, usePaymentTotals, useProfile } from "@/lib/queries";
import { useSession } from "@/lib/use-session";
import { tToday } from "@/lib/today-messages";

// Today (frontend/design/screen-plan.md C1 and B1): what needs the person, before anything else.
function errorWords(error: unknown): string {
  return t(errorMessageKey(error));
}

export default function TodayPage() {
  const state = useSession();
  const role = state.status === "signedIn" ? state.session.role : "creator";
  const profile = useProfile(role);
  const attention = useAttention();
  const totals = usePaymentTotals();
  const name = profile.data?.found ? profile.data.name : null;
  const noProfile = profile.data?.found === false;
  const data = attention.data;
  const count = data?.total ?? 0;
  const hasItems = !!data && data.items.length > 0;

  return (
    <div className="grid gap-6 lg:gap-7">
      <Reveal>
        <header className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
          <div className="grid gap-1.5">
            <p className="text-sm font-medium text-muted">{data ? formatLongDate(data.as_of) : attention.isError ? null : <Skeleton className="h-5 w-40" />}</p>
            <h1 className="font-display text-[2rem] font-semibold leading-[1.1] tracking-tight sm:text-[2.5rem]">
              {name ? tToday(`greeting.${partOfDay()}`, { name }) : noProfile ? tToday("greeting.welcome") : profile.isError ? tToday(`greetingPlain.${partOfDay()}`) : <Skeleton className="h-10 w-3/4 max-w-md" />}
            </h1>
            {!noProfile && <p className="text-base text-muted">{data ? tToday(count === 0 ? "summary.none" : count === 1 ? "summary.one" : "summary.other", { count }) : ""}</p>}
          </div>
          {!noProfile && (
            <div className="flex flex-wrap gap-2.5">
              <ButtonLink href={role === "creator" ? "/app/discover" : "/app/campaigns/new"}>{tToday(role === "creator" ? "actions.browse" : "actions.newCampaign")}</ButtonLink>
              <ButtonLink href="/app/deals" variant="secondary">{tToday(role === "creator" ? "actions.deals" : "actions.dealsBrand")}</ButtonLink>
            </div>
          )}
        </header>
        {profile.isError && profile.data === undefined && (
          <div className="mt-4">
            <Notice tone="error" action={<Button variant="secondary" className="min-h-10 px-4 text-sm" onClick={() => void profile.refetch()}>{t("common.retry")}</Button>}>
              <p>{tToday("profileError")} {errorWords(profile.error)}</p>
            </Notice>
          </div>
        )}
      </Reveal>

      <StaleNotice of={[attention, totals]} />

      {noProfile && <Reveal index={1}><FirstRun role={role} /></Reveal>}

      {/* Before a profile exists there are no payments and nothing is "all clear", so only a waiting item (a sign-in to check) shows. */}
      {!(noProfile && !hasItems) && (
        <>
          {!noProfile && data && <Reveal index={1}><StatRow role={role} items={data.items} total={data.total} /></Reveal>}
          <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,21rem)]">
            <Reveal index={2}>
              {!attention.isFetched ? (
                <div aria-busy="true" className="grid gap-3 rounded-3xl bg-sunk p-5"><Skeleton className="h-8 w-1/3 bg-line" /><Skeleton className="h-24 bg-line" /><Skeleton className="h-24 bg-line" /></div>
              ) : data === undefined ? (
                <LoadError query={attention} title={tToday("errorTitle")} />
              ) : hasItems ? (
                <NeedsYou items={data.items} total={data.total} truncated={data.truncated} role={role} />
              ) : (
                <AllClear role={role} />
              )}
            </Reveal>
            {!noProfile && (
              <Reveal index={3} className="grid gap-5 lg:sticky lg:top-6">
                {hasItems && data && <NextDeadline items={data.items} role={role} />}
                <PaymentGauge role={role} />
              </Reveal>
            )}
          </div>
        </>
      )}
    </div>
  );
}
