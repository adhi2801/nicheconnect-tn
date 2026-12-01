"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { Figure, Panel } from "@/components/dashboard/panel";
import { ReportBlockSheet } from "@/components/safety/report-block-sheet";
import { Button } from "@/components/ui/button";
import { FlagNote } from "@/components/ui/flag-note";
import { AlertIcon, CheckIcon, ChevronLeftIcon } from "@/components/ui/icons";
import { Pill, type Tone } from "@/components/ui/pill";
import { Skeleton } from "@/components/ui/skeleton";
import { flagsFor } from "@/lib/campaigns";
import { feeOf, journeyOf, moveFor, nextKey, shortSeal, type DealMemo, type DealPayment, type DealProof, type DealRecord } from "@/lib/deal";
import { formatDate, formatPaise, indiaDay } from "@/lib/format";
import { formatLabel, platformLabel } from "@/lib/labels";
import { t, type MessageKey } from "@/lib/app-messages";
import { useDealDispute, usePayments } from "@/lib/queries";
import type { Role } from "@/lib/session";
import { JourneyStrip } from "./journey";

const PAY_TONE: Record<string, Tone> = { due: "neutral", late: "bad", unpaid: "bad", paid: "warn", unconfirmed: "warn", confirmed: "ok" };
const PROOF_TONE: Record<string, Tone> = { submitted: "warn", approved: "ok", revision_requested: "bad" };
const day = (timestamp: string | null | undefined) => (timestamp ? formatDate(indiaDay(timestamp)) : null);

type Part<T> = { data?: T; isPending: boolean; isError: boolean };
const Wait = () => <div aria-busy="true" className="grid gap-3"><Skeleton className="h-6" /><Skeleton className="h-6 w-2/3" /></div>;

function Terms({ memo }: { memo: DealMemo }) {
  const fee = feeOf(memo);
  const rows: { term: MessageKey; detail: string }[] = [
    { term: "deal.figures.fee", detail: fee !== null ? formatPaise(fee) : t("deal.figures.barter") },
    { term: "deal.terms.contentDue", detail: memo.content_due_on ? formatDate(memo.content_due_on) : t("deal.figures.notSet") },
    { term: "deal.terms.usage", detail: memo.usage_rights_days ? t("deal.terms.usageDays", { days: memo.usage_rights_days }) : t("deal.terms.notStated") },
    { term: "deal.terms.paymentDue", detail: t("deal.terms.paymentDays", { days: memo.payment_due_days }) },
    { term: "deal.terms.approval", detail: t("deal.terms.approvalDays", { days: memo.approval_window_days }) },
    { term: "deal.terms.cancellation", detail: formatPaise(memo.cancellation_fee_paise) },
    { term: "deal.terms.disclosure", detail: t(memo.disclosure_required ? "deal.terms.disclosureYes" : "deal.terms.disclosureNo") },
  ];
  return (
    <Panel title={t("deal.terms.title")}>
      <section className="grid gap-2">
        <h3 className="text-[13px] text-muted">{t("deal.terms.deliverables")}</h3>
        {memo.deliverable_items.length > 0 ? (
          <ul className="grid gap-2">
            {memo.deliverable_items.map((d, i) => (
              <li key={i} className="rounded-2xl bg-sunk px-4 py-3 text-[15px] leading-6">
                <span className="font-semibold">{t("campaign.deliverable", { quantity: d.quantity, format: formatLabel(d.format), platform: platformLabel(d.platform) })}</span>
                {/* The brand's own words: text only, never a link (frontend.md section 10). */}
                {d.note && <span className="block text-muted">{d.note}</span>}
              </li>
            ))}
          </ul>
        ) : (
          <p className="whitespace-pre-line text-[15px] leading-6">{memo.deliverables}</p>
        )}
        <FlagNote flags={flagsFor(memo.text_flags, "deliverables")} />
      </section>
      <dl className="grid gap-x-6 gap-y-4 text-[15px] sm:grid-cols-2">
        {rows.map((r) => (
          <div key={r.term} className="grid gap-0.5"><dt className="text-[13px] text-muted">{t(r.term)}</dt><dd>{r.detail}</dd></div>
        ))}
      </dl>
      {memo.extra_terms && (
        <section className="grid gap-1">
          <h3 className="text-[13px] text-muted">{t("deal.terms.extra")}</h3>
          <p className="whitespace-pre-line text-[15px] leading-6">{memo.extra_terms}</p>
          <FlagNote flags={flagsFor(memo.text_flags, "extra_terms")} />
        </section>
      )}
      {memo.change_request_message && (
        <section className="grid gap-1 rounded-2xl bg-sunk p-4">
          <h3 className="text-[13px] text-muted">{t("deal.terms.change")}</h3>
          <p className="whitespace-pre-line text-[15px] leading-6">{memo.change_request_message}</p>
          <FlagNote flags={flagsFor(memo.text_flags, "change_request_message")} />
        </section>
      )}
    </Panel>
  );
}

function Work({ proof }: { proof: Part<DealProof[]> }) {
  return (
    <Panel title={t("deal.work.title")}>
      {proof.isPending ? <Wait /> : proof.isError ? <p className="text-[15px] text-muted">{t("deal.error")}</p> : (proof.data ?? []).length === 0 ? (
        <p className="text-[15px] text-muted">{t("deal.work.none")}</p>
      ) : (
        <ul className="grid gap-3">
          {(proof.data ?? []).map((p) => (
            <li key={p.id} className="grid gap-2 rounded-2xl bg-sunk p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-[15px] font-semibold">{formatLabel(p.format)}</span>
                <Pill tone={PROOF_TONE[p.status] ?? "neutral"}>{t(`deal.work.status.${p.status as "approved"}`)}</Pill>
              </div>
              <p className="text-sm text-muted">
                {t("deal.work.sentOn", { date: day(p.created_at) ?? "" })}
                {p.approved_at ? ` · ${t("deal.work.approvedOn", { date: day(p.approved_at) ?? "" })}${p.auto_approved ? ` (${t("deal.work.auto")})` : ""}` : ""}
              </p>
              {p.revision_note && (
                <div className="grid gap-1">
                  <p className="text-[13px] text-muted">{t("deal.work.changes")}</p>
                  <p className="whitespace-pre-line text-[15px] leading-6">{p.revision_note}</p>
                  <FlagNote flags={flagsFor(p.text_flags, "revision_note")} />
                </div>
              )}
              {p.note && <p className="whitespace-pre-line text-[15px] leading-6">{p.note}</p>}
              <FlagNote flags={flagsFor(p.text_flags, "note")} />
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function Payment({ payment }: { payment: Part<DealPayment | null> }) {
  const p = payment.data;
  return (
    <Panel title={t("deal.payment.title")}>
      {payment.isPending ? <Wait /> : payment.isError ? <p className="text-[15px] text-muted">{t("deal.error")}</p> : !p ? (
        <p className="text-[15px] leading-6 text-muted">{t("deal.payment.none")}</p>
      ) : (
        <>
          <div className="flex flex-wrap items-end justify-between gap-3">
            <p className="type-figure text-[2.5rem]">{formatPaise(p.amount_paise)}</p>
            <Pill tone={PAY_TONE[p.state] ?? "neutral"}>{t(`brandCampaigns.view.pay.${p.state as "due"}`)}</Pill>
          </div>
          <ul className="grid gap-1.5 text-[15px]">
            <li>{t("deal.payment.due", { date: formatDate(p.due_on) })}</li>
            {p.marked_paid_at && <li>{t("deal.payment.marked", { date: day(p.marked_paid_at) ?? "" })}{p.method ? ` ${t(`deal.payment.method.${p.method as "upi"}`)}` : ""}</li>}
            {p.reference && <li className="text-muted">{t("deal.payment.reference", { ref: p.reference })}</li>}
            {p.confirmed_at && <li>{t("deal.payment.confirmed", { date: day(p.confirmed_at) ?? "" })}</li>}
          </ul>
        </>
      )}
      <p className="text-[13px] text-muted">{t("deal.payment.direct")}</p>
    </Panel>
  );
}

function Dispute({ id }: { id: string }) {
  const dispute = useDealDispute(id, true);
  const d = dispute.data;
  return (
    <Panel title={t("deal.dispute.title")}>
      {dispute.isPending ? <Wait /> : dispute.isError || !d ? <p className="text-[15px] text-muted">{t("deal.error")}</p> : (
        <p className="text-[15px] leading-6">
          {d.state === "open" ? t("deal.dispute.open", { who: t(`deal.dispute.who.${d.opened_by}`), date: day(d.created_at) ?? "", due: formatDate(d.response_due_on) })
            : d.state === "unresolved" ? t("deal.dispute.unresolved") : t("deal.dispute.closed")}
        </p>
      )}
    </Panel>
  );
}

function Record({ record }: { record: Part<DealRecord> }) {
  const r = record.data;
  return (
    <Panel title={t("deal.record.title")} tone="sage">
      {record.isPending ? <Wait /> : record.isError || !r ? <p className="text-[15px]">{t("deal.error")}</p> : (
        <>
          <p className="flex items-center gap-3 text-[17px] font-semibold">
            <span aria-hidden className={`grid size-8 place-items-center rounded-full ${r.intact ? "bg-lime text-on-lime" : "bg-bad-soft text-bad"}`}>{r.intact ? <CheckIcon width={16} height={16} strokeWidth={3} /> : <AlertIcon width={16} height={16} />}</span>
            {t(r.intact ? "deal.record.intact" : "deal.record.broken")}
          </p>
          {!r.intact && r.first_broken_sequence !== null && r.first_broken_sequence !== undefined && <p className="text-[15px] text-bad">{t("deal.record.brokenAt", { n: r.first_broken_sequence })}</p>}
          <ul className="grid gap-1.5 text-[15px]">
            <li>{r.terms_unchanged_since_accepted === null || r.terms_unchanged_since_accepted === undefined ? t("deal.record.termsNotYet") : t(r.terms_unchanged_since_accepted ? "deal.record.terms" : "deal.record.termsChanged")}</li>
            <li>{t("deal.record.entries", { count: r.entries.length })}</li>
            {shortSeal(r.latest_seal) && <li className="font-mono text-[13px] text-muted">{t("deal.record.seal", { seal: shortSeal(r.latest_seal) ?? "" })}</li>}
          </ul>
          <p className="text-[13px] leading-5 text-muted">{t("deal.record.explain")}</p>
        </>
      )}
    </Panel>
  );
}

/** One deal, for either side: where it stands, what happens next, the terms, the work, the payment, any dispute, and the sealed record. */
export function DealView({ memo, role, payment, proof, record }: { memo: DealMemo; role: Role; payment: Part<DealPayment | null>; proof: Part<DealProof[]>; record: Part<DealRecord> }) {
  const router = useRouter();
  const [reporting, setReporting] = useState(false);
  const journey = journeyOf(memo);
  const move = moveFor(memo, role);
  const name = memo.counterparty_name;
  const fee = feeOf(memo);
  const due = memo.work_due_on ?? memo.content_due_on;
  // Report and block, one tap from anything the brand sent (trust-and-safety.md section 5). The memo does not carry the brand's id (request
  // R14); the payments list does for a deal that has a payment, so the button shows when the brand is known.
  const payments = usePayments();
  const brandId = role === "creator" ? (payments.data ?? []).find((p) => p.deal_memo_id === memo.id)?.brand_id : undefined;

  return (
    <div className="grid gap-8 lg:gap-10">
      <header className="grid gap-5">
        <Link href="/app/deals" className="t-base inline-flex min-h-11 items-center gap-1.5 justify-self-start rounded-full pr-3 text-sm font-semibold text-muted hover:text-ink">
          <ChevronLeftIcon width={18} height={18} aria-hidden />{t("deal.back")}
        </Link>
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
          <div className="grid gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <Pill tone={move === "yours" ? "dark" : "neutral"}>{move === "yours" ? t("deal.move.yours") : move === "theirs" ? t("deal.move.theirs", { name }) : t("deal.move.none")}</Pill>
              <Pill tone={journey.ended ? "bad" : "neutral"}>{t(`deals.stage.${memo.stage as "agreed"}.label`)}</Pill>
              {brandId && <Button variant="quiet" className="min-h-10 px-3 text-sm" onClick={() => setReporting(true)}>{t("safety.open")}</Button>}
            </div>
            <h1 className="type-title">{memo.campaign_title}</h1>
            <p className="type-lede">{t("deal.with", { name })}</p>
          </div>
          <div className="flex flex-wrap gap-x-10 gap-y-5">
            <Figure label={t("deal.figures.fee")} value={fee !== null ? formatPaise(fee) : t("deal.figures.barter")} />
            <Figure label={t("deal.figures.workDue")} value={due ? formatDate(due) : t("deal.figures.notSet")} />
          </div>
        </div>
      </header>

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
        <div className="grid gap-4">
          <Panel title={t("deal.journey.title")}>
            <JourneyStrip journey={journey} />
            {journey.notSent && <p className="text-[15px] text-muted">{t("deal.journey.notSent")}</p>}
            {memo.stage === "draft_review" && <p className="text-[15px] text-muted">{t("deal.journey.draftReview")}</p>}
            {journey.ended && <p className="text-[15px] font-semibold text-bad">{t(`deal.journey.ended.${journey.ended}`)}</p>}
          </Panel>
          <Panel title={t("deal.next.title")} tone="dark">
            <p className="text-[19px] leading-7">{t(nextKey(memo, role) as MessageKey, { name, date: due ? formatDate(due) : t("deal.next.noDate") })}</p>
            {move === "yours" && <p className="text-[13px] text-on-accent/75">{t("deal.next.soon")}</p>}
          </Panel>
          <Terms memo={memo} />
          <Work proof={proof} />
        </div>
        <div className="grid gap-4">
          <Payment payment={payment} />
          {memo.has_open_dispute && <Dispute id={memo.id} />}
          <Record record={record} />
        </div>
      </div>

      {brandId && <ReportBlockSheet open={reporting} onClose={() => setReporting(false)} subject={{ kind: "brand", id: brandId }} brandId={brandId} brandName={name} onBlocked={() => router.replace("/app/deals")} />}
    </div>
  );
}
