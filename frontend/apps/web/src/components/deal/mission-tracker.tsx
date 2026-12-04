"use client";

import { useId } from "react";
import { Button } from "@/components/ui/button";
import { CheckIcon } from "@/components/ui/icons";
import { Notice } from "@/components/ui/notice";
import { Pill } from "@/components/ui/pill";
import { nextKey, type DealMemo, type DealPayment, type DealProof, type DealRecord } from "@/lib/deal";
import { formatDayMonth, indiaDay } from "@/lib/format";
import { actionKey, countdown, dueFor, isLate, missionOf, type Countdown } from "@/lib/mission";
import { todayInIndia } from "@/lib/onboarding";
import type { Role } from "@/lib/session";
import { t, type MessageKey } from "@/lib/app-messages";

const DUE_WORDS: Record<Countdown["key"], MessageKey> = { days: "mission.due.days", today: "mission.due.today", tomorrow: "mission.due.tomorrow", late: "mission.due.late", lateOne: "mission.due.lateOne" };

/**
 * A deal as a mission (HD-011, D-213): six checkpoints worked out from the API, a progress bar, the current objective with its one
 * action and its countdown, and a banner while a dispute is open. The action is shown labelled "Coming next" until it is wired.
 * A finished deal is "sealed" only once its record has been read and holds together: while it is read, or if the read fails, it says so.
 */
export function MissionTracker({ memo, role, proofs, payment, record, recordFailed = false }: { memo: DealMemo; role: Role; proofs?: DealProof[] | undefined; payment?: DealPayment | null | undefined; record?: DealRecord | undefined; recordFailed?: boolean }) {
  const id = useId();
  const mission = missionOf({ memo, proofs, payment, record });
  const done = mission.checkpoints.filter((c) => c.state === "done").length;
  const percent = Math.round(mission.progress * 100);
  const action = actionKey(memo, role);
  const due = dueFor(memo, payment);
  const left = due ? countdown(due, todayInIndia()) : null;
  const name = memo.counterparty_name ?? t("deals.card.someone");
  const current = mission.checkpoints.find((c) => c.state === "current");

  return (
    <div className="grid gap-5">
      {memo.has_open_dispute && <Notice tone="error"><p className="font-semibold">{t("mission.dispute")}</p></Notice>}

      <section aria-labelledby={`${id}-mission`} className="grid gap-5 rounded-[2rem] bg-surface p-5 shadow-card sm:p-6">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <h2 id={`${id}-mission`} className="text-[15px] font-medium">{t("mission.title")}</h2>
          <p className="text-[13px] text-muted">{t("mission.progress", { done, of: mission.checkpoints.length })}{mission.barter && <> · {t("mission.barter")}</>}</p>
        </div>
        <div role="progressbar" aria-label={t("mission.progressLabel")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} className="h-3 overflow-hidden rounded-full bg-sunk">
          {percent > 0 && <div className="bar-grow h-full rounded-full bg-lime" style={{ width: `${percent}%` }} />}
        </div>
        <ol aria-label={t("mission.title")} className={`grid gap-3 sm:gap-2 ${mission.barter ? "sm:grid-cols-5" : "sm:grid-cols-6"}`}>
          {mission.checkpoints.map((c, i) => (
            <li key={c.key} aria-current={c.state === "current" ? "step" : undefined} className="relative flex items-center gap-3 sm:grid sm:justify-items-center sm:gap-2 sm:text-center">
              {i > 0 && <span aria-hidden className={`absolute right-1/2 top-5 hidden h-0.5 w-full -translate-y-1/2 sm:block ${c.state === "ahead" ? "bg-line" : "bg-accent"}`} />}
              <span aria-hidden className={`relative grid size-10 shrink-0 place-items-center rounded-full ${c.state === "done" ? "check-in bg-lime text-on-lime" : c.state === "current" ? "bg-accent text-on-accent" : "bg-sunk text-muted ring-1 ring-line"}`}>
                {c.state === "done" ? <CheckIcon width={16} height={16} strokeWidth={3} /> : <span className={`size-2 rounded-full ${c.state === "current" ? "bg-lime" : "bg-line-strong"}`} />}
              </span>
              <span className="grid gap-0.5">
                <span className={`text-[13px] leading-4 ${c.state === "ahead" ? "text-muted" : "font-semibold"}`}>
                  {t(`mission.checkpoints.${c.key}`)}
                  <span className="sr-only">, {t(`mission.state.${c.state}`)}</span>
                </span>
                {c.on && <span className="text-[12px] text-muted">{formatDayMonth(indiaDay(c.on))}</span>}
              </span>
            </li>
          ))}
        </ol>
      </section>

      <section aria-labelledby={`${id}-objective`} className="hero on-dark grid gap-4 rounded-[2rem] p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id={`${id}-objective`} className="text-[13px] font-medium text-on-accent/75">{t("mission.objective")}</h2>
          {left && mission.current && <Pill tone={isLate(left) ? "bad" : left.days <= 2 ? "warn" : "neutral"}>{t(DUE_WORDS[left.key], { days: left.days })}</Pill>}
        </div>
        {mission.ended ? (
          <p className="text-[19px] leading-7">{t(`mission.ended.${mission.ended}`)}</p>
        ) : !mission.current ? (
          <p className="text-[19px] leading-7">{t("mission.complete")}</p>
        ) : mission.current === "sealed" ? (
          // Finished, but the record is not (yet) shown to hold together: never "complete" until it is.
          <p className="text-[19px] leading-7">{t(record ? "mission.record.broken" : recordFailed ? "mission.record.failed" : "mission.record.checking")}</p>
        ) : (
          <>
            <p className="type-subtitle">{current ? t(`mission.checkpoints.${current.key}`) : ""}</p>
            <p className="text-[17px] leading-7 text-on-accent/90">{t(nextKey(memo, role) as MessageKey, { name, date: due ? formatDayMonth(due) : t("deal.next.noDate") })}</p>
            {action ? (
              <div className="flex flex-wrap items-center gap-3">
                <Button variant="highlight" disabled aria-describedby={`${id}-next`}>{t(action as MessageKey)}</Button>
                <span id={`${id}-next`} className="text-[13px] text-on-accent/75">{t("mission.comingNext")}</span>
              </div>
            ) : (
              <p className="text-[15px] text-on-accent/75">{t("mission.waiting", { name })}</p>
            )}
          </>
        )}
      </section>
    </div>
  );
}
