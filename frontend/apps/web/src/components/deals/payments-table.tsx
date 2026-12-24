"use client";

import Link from "next/link";
import { Card } from "@/components/ui/card";
import { LoadError } from "@/components/ui/load-error";
import { Pill } from "@/components/ui/pill";
import { Skeleton } from "@/components/ui/skeleton";
import { paymentPill, type Payment } from "@/lib/deals";
import { formatDayMonth, formatPaise } from "@/lib/format";
import { t, type MessageKey } from "@/lib/messages";
import { usePayments } from "@/lib/queries";
import type { Role } from "@/lib/session";

const SHOWN = 6;

/** The newest payments, with who and what each is for, and where it stands in words. Facts only: who marked what, and when.
 *  On a page of its own (`page`) it shows every one it fetched, leaves the title to the page, and says so when it fails.
 *  The page says when what is shown may be old (StaleNotice), once for everything on it. */
export function PaymentsTable({ role, page = false }: { role: Role; page?: boolean }) {
  const payments = usePayments();
  if (!payments.isFetched) return <div aria-busy="true" aria-label={t("common.loading")}><Skeleton className="h-56 rounded-[1.75rem]" /></div>;
  if (payments.data === undefined) {
    if (!page) return null; // the board above stands on its own; payments are extra
    return <LoadError query={payments} />;
  }
  const rows = page ? payments.data.items : payments.data.items.slice(0, SHOWN);
  const who = (p: Payment) => (role === "creator" ? p.brand_name : p.creator_display_name);
  const status = (p: Payment) => {
    const pill = paymentPill(p, formatDayMonth);
    return (
      <span className="flex flex-wrap gap-2">
        <Pill tone={pill.tone}>{t(pill.key as MessageKey, pill.vars)}</Pill>
        {p.has_open_dispute && <Pill tone="bad">{t("deals.dispute")}</Pill>}
      </span>
    );
  };
  return (
    <Card className="grid gap-4 p-5 sm:p-6">
      {!page && <h2 className="font-display text-xl font-semibold tracking-tight">{t("deals.payments.title")}</h2>}
      {rows.length === 0 ? (
        <p className="text-sm text-muted">{t("deals.payments.none")}</p>
      ) : (
        <>
          <table className="hidden w-full text-left text-sm sm:table">
            <caption className="sr-only">{t("deals.payments.title")}</caption>
            <thead>
              <tr className="text-xs text-muted">
                <th scope="col" className="pb-2 font-medium">{t("deals.payments.deal")}</th>
                <th scope="col" className="pb-2 font-medium">{t(`deals.payments.with.${role}`)}</th>
                <th scope="col" className="pb-2 font-medium">{t("deals.payments.amount")}</th>
                <th scope="col" className="pb-2 font-medium">{t("deals.payments.status")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.id} className="border-t border-line">
                  <td className="py-3 pr-4"><Link href={`/app/deals/${p.deal_memo_id}`} className="font-semibold underline-offset-4 hover:underline">{p.campaign_title}</Link></td>
                  <td className="py-3 pr-4 text-muted">{who(p)}</td>
                  <td className="py-3 pr-4 font-semibold tabular-nums">{formatPaise(p.amount_paise)}</td>
                  <td className="py-3">{status(p)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <ul className="grid gap-3 sm:hidden">
            {rows.map((p) => (
              <li key={p.id} className="grid gap-1.5 rounded-2xl bg-sunk p-3.5">
                <Link href={`/app/deals/${p.deal_memo_id}`} className="font-semibold">{p.campaign_title}</Link>
                <p className="text-sm text-muted">{who(p)}</p>
                <div className="flex flex-wrap items-center justify-between gap-2"><span className="font-display font-semibold tabular-nums">{formatPaise(p.amount_paise)}</span>{status(p)}</div>
              </li>
            ))}
          </ul>
          {page && payments.data.more && <p className="text-footnote text-muted">{t("deals.payments.more", { shown: rows.length })}</p>}
        </>
      )}
    </Card>
  );
}
