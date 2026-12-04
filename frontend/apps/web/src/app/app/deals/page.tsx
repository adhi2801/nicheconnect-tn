"use client";

import { useMemo, useState } from "react";
import { Button, ButtonLink } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Chip } from "@/components/ui/chip";
import { Notice } from "@/components/ui/notice";
import { Reveal } from "@/components/ui/reveal";
import { Skeleton } from "@/components/ui/skeleton";
import { DealColumns, DealLine } from "@/components/deals/deal-line";
import { MissionDrawer } from "@/components/deals/mission-drawer";
import { PaymentsTable } from "@/components/deals/payments-table";
import { PipelineBar } from "@/components/deals/pipeline-bar";
import { Kolam } from "@/components/today/kolam";
import { percent, share } from "@/lib/dashboard";
import { campaignsOf, figuresOf, groupsOf, isEnded, pipelineOf, stepOf, type Step } from "@/lib/deal-list";
import type { Memo } from "@/lib/deals";
import { formatPaise } from "@/lib/format";
import { ApiError } from "@/lib/errors";
import { t } from "@/lib/app-messages";
import { useDeals, usePayments } from "@/lib/queries";
import { useSession } from "@/lib/use-session";

// Deals (screen-plan C6 and B9; Harish's brief HD-011 and his choice of "Pipeline + list", D-213): a summary with the whole pipeline in
// one bar, then one list in order of urgency (what needs you, what waits on others, what is finished), a brand's deals by campaign,
// closed deals folded away, payments in their own view, and each deal opening as a mission in a drawer. The rules are in lib/deal-list.
type View = "deals" | "payments";

export default function DealsPage() {
  const state = useSession();
  const role = state.status === "signedIn" ? state.session.role : "creator";
  const deals = useDeals();
  const payments = usePayments();
  const byMemo = useMemo(() => new Map((payments.data ?? []).map((p) => [p.deal_memo_id, p])), [payments.data]);
  const [step, setStep] = useState<Step | null>(null);
  const [view, setView] = useState<View>("deals");
  const [campaign, setCampaign] = useState<string | null>(null);
  const [opened, setOpened] = useState<Memo | null>(null);

  const memos = useMemo(() => deals.data ?? [], [deals.data]);
  const campaigns = role === "brand" ? campaignsOf(memos.filter((m) => !isEnded(m))) : [];
  // Everything below follows the chosen campaign, closed deals included.
  const inCampaign = campaign === null ? memos : memos.filter((m) => (m.campaign_title ?? "") === campaign);
  const closed = inCampaign.filter(isEnded);
  const live = inCampaign.filter((m) => !isEnded(m));
  const counts = pipelineOf(inCampaign, role);
  const shown = step ? inCampaign.filter((m) => stepOf(m) === step) : inCampaign;
  const groups = groupsOf(shown, role, byMemo);
  const figures = figuresOf(inCampaign, role);
  const finished = live.filter((m) => m.stage === "finished").length;
  const progress = percent(share(finished, live.length));
  const choose = (title: string | null) => { setCampaign(title); setStep(null); };

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:gap-8">
      <Reveal>
        <header className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
          <div className="grid gap-2">
            <h1 className="type-title">{t("deals.title")}</h1>
            <p className="type-lede max-w-[60ch]">{t("dealsPage.subtitle")}</p>
          </div>
          {memos.length > 0 && (
            <div role="group" aria-label={t("dealsPage.tabs.label")} className="inline-flex gap-1 justify-self-start rounded-full bg-surface p-1 shadow-[0_0_0_1px_var(--c-line)]">
              {(["deals", "payments"] as const).map((v) => (
                <button key={v} type="button" aria-pressed={view === v} onClick={() => setView(v)} className={`t-base min-h-10 rounded-full px-5 text-sm font-medium ${view === v ? "bg-accent text-on-accent" : "text-ink hover:bg-sunk"}`}>{t(`dealsPage.tabs.${v}`)}</button>
              ))}
            </div>
          )}
        </header>
      </Reveal>

      {deals.isPending ? (
        <div aria-busy="true" className="grid gap-3">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-20 rounded-[2rem]" />)}</div>
      ) : deals.isError ? (
        <Notice tone="error" action={<Button variant="secondary" className="min-h-10 px-4 text-sm" onClick={() => void deals.refetch()}>{t("common.retry")}</Button>}>
          <p className="font-semibold">{t("deals.errorTitle")}</p>
          <p>{deals.error instanceof ApiError && deals.error.kind === "busy" ? t("common.busy") : deals.error instanceof ApiError && deals.error.kind === "network" ? t("common.offline") : t("common.somethingWrong")}</p>
        </Notice>
      ) : memos.length === 0 ? (
        <Card className="grid justify-items-start gap-5 p-6 sm:p-8">
          <Kolam />
          <div className="grid gap-2">
            <h2 className="type-subtitle">{t("deals.empty.title")}</h2>
            <p className="max-w-[52ch] text-[15px] leading-6 text-muted">{t(`deals.empty.body.${role}`)}</p>
          </div>
          <ButtonLink href={role === "creator" ? "/app/discover" : "/app/campaigns"}>{t(role === "creator" ? "deals.empty.ctaCreator" : "deals.empty.ctaBrand")}</ButtonLink>
        </Card>
      ) : view === "payments" ? (
        <Reveal index={1}><PaymentsTable role={role} /></Reveal>
      ) : (
        <Reveal index={1}>
          <div className="grid gap-5">
            {campaigns.length > 0 && (
              <div className="grid gap-4">
                <div role="group" aria-label={t("dealsPage.campaigns.label")} className="flex flex-wrap gap-2">
                  <Chip pressed={campaign === null} onClick={() => choose(null)} count={memos.filter((m) => !isEnded(m)).length}>{t("dealsPage.campaigns.all")}</Chip>
                  {campaigns.map((c) => <Chip key={c.title} pressed={campaign === c.title} onClick={() => choose(c.title)} count={c.memos.length}>{c.title || t("deals.card.untitled")}</Chip>)}
                </div>
                {campaign !== null && (
                  <div className="grid gap-2 rounded-[2rem] bg-surface p-5 shadow-card sm:p-6">
                    <div className="flex flex-wrap items-baseline justify-between gap-3">
                      <h2 className="type-subtitle">{campaign || t("deals.card.untitled")}</h2>
                      <p className="text-[13px] text-muted">{finished > 0 ? t("dealsPage.campaigns.progress", { done: finished, of: live.length }) : t("dealsPage.campaigns.noProgress")}</p>
                    </div>
                    <div aria-hidden className="h-3 overflow-hidden rounded-full bg-sunk">{progress !== null && progress > 0 && <div key={campaign} className="bar-grow h-full rounded-full bg-lime" style={{ width: `${progress}%` }} />}</div>
                  </div>
                )}
              </div>
            )}
            <PipelineBar
              counts={counts}
              selected={step}
              onSelect={setStep}
              figures={[
                { label: t("dealsPage.figures.yours"), value: String(figures.yours), mark: figures.yours > 0 },
                { label: t("dealsPage.figures.theirs"), value: String(figures.theirs), mark: false },
                { label: t("dealsPage.figures.inMotion"), value: figures.value === null ? t("dealsPage.figures.barterOnly") : formatPaise(figures.value), mark: false },
              ]}
            />
            <section aria-label={t("deals.title")} className="overflow-hidden rounded-[2rem] bg-surface shadow-card sm:pt-5">
              <DealColumns />
              {groups.length === 0 ? (
                <p className="px-6 py-8 text-[15px] text-muted">{step ? t("dealsPage.none") : t("dealsPage.noneOpen")}</p>
              ) : groups.map((g) => (
                <div key={g.key} role="group" aria-labelledby={`group-${g.key}`}>
                  <h2 id={`group-${g.key}`} className="flex items-center gap-2 border-b border-line bg-sunk/40 px-6 py-2.5 text-[12px] font-semibold uppercase tracking-[0.08em] text-muted">
                    {g.key === "yours" && <span aria-hidden className="size-1.5 rounded-full bg-lime ring-2 ring-accent/70" />}
                    {t(`dealsPage.groups.${g.key}`)}<span className="font-medium tabular-nums">· {g.memos.length}</span>
                  </h2>
                  <ul>{g.memos.map((m) => <li key={m.id} className="border-b border-line last:border-b-0"><DealLine memo={m} role={role} onOpen={setOpened} payment={byMemo.get(m.id)} /></li>)}</ul>
                </div>
              ))}
              {closed.length > 0 && (
                <details className="group border-t border-line">
                  <summary className="t-base flex min-h-14 cursor-pointer list-none items-center justify-between gap-4 rounded-b-[2rem] px-6 text-[14px] text-muted hover:text-ink">
                    <span><span className="font-semibold text-ink">{t("dealsPage.closed.label")}</span> · {t("dealsPage.closed.summary", { count: closed.length })}</span>
                  </summary>
                  <ul className="border-t border-line">{closed.map((m) => <li key={m.id} className="border-b border-line last:border-b-0"><DealLine memo={m} role={role} onOpen={setOpened} payment={byMemo.get(m.id)} /></li>)}</ul>
                </details>
              )}
            </section>
          </div>
        </Reveal>
      )}

      <MissionDrawer memo={opened} role={role} onClose={() => setOpened(null)} />
    </div>
  );
}
