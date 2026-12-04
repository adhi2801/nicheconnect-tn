import { useId } from "react";
import { ChevronRightIcon } from "@/components/ui/icons";
import { Avatar } from "@/components/dashboard/panel";
import { journeyOf } from "@/lib/deal";
import { amountOf, moveOf, type Memo, type Payment } from "@/lib/deals";
import { formatPaise } from "@/lib/format";
import { actionKey, countdown, dueFor, isLate, type Countdown } from "@/lib/mission";
import { todayInIndia } from "@/lib/onboarding";
import type { Role } from "@/lib/session";
import { t, type MessageKey } from "@/lib/app-messages";

/** The one column template every row and the header share, so every column lines up down the whole list (laptop and wider). */
export const DEAL_COLUMNS = "sm:grid-cols-[2.5rem_minmax(0,1.35fr)_5.5rem_minmax(0,1.25fr)_6.5rem_6.5rem_1.25rem]";

/** A deal's five stages as a slim segmented bar: done in ink, now in lime, to come in grey. Its words are in the status column. */
function Steps({ memo }: { memo: Memo }) {
  return (
    <span aria-hidden className="grid w-[5.5rem] grid-cols-5 gap-1">
      {journeyOf(memo).steps.map((s) => <span key={s.step} className={`h-1.5 rounded-full ${s.state === "done" ? "bg-accent" : s.state === "current" ? "bg-lime ring-1 ring-accent/30" : "bg-sunk"}`} />)}
    </span>
  );
}

function statusOf(memo: Memo, role: Role): string {
  if (memo.stage === "declined" || memo.stage === "cancelled") return t("dealsPage.status.ended");
  if (memo.stage === "finished") return t("dealsPage.status.finished");
  // The reader's own move comes first: a brand's unsent memo reads "Send the memo", not "Not sent yet".
  const action = actionKey(memo, role);
  if (action) return t(action as MessageKey);
  if (memo.stage === "draft") return t("dealsPage.status.draft");
  return t(`dealsPage.status.${memo.stage as "agreed"}.${role}` as MessageKey);
}

const DUE_WORDS: Record<Countdown["key"], MessageKey> = { days: "dealsPage.due.days", today: "dealsPage.due.today", tomorrow: "dealsPage.due.tomorrow", late: "dealsPage.due.late", lateOne: "dealsPage.due.lateOne" };

/** When the reader's or the other side's next step is due: the work's date while the creator owes it, the payment's while it is owed. */
function dueWords(memo: Memo, payment: Payment | undefined): { text: string; late: boolean } | null {
  const due = dueFor(memo, payment ?? null);
  if (!due) return null;
  const c = countdown(due, todayInIndia());
  return { text: t(DUE_WORDS[c.key], { days: c.days }), late: isLate(c) };
}

/** One deal as a row of the list: who and which campaign, the five stages, what is happening, when it is due, and the fee. A thin lime
 *  edge marks the rows that need the reader. The button is the deal's name and campaign, exactly as shown, stretched over the whole row
 *  so any part of it opens the deal's mission; the progress, the move, the date and the fee sit beside it as its description. */
export function DealLine({ memo, role, onOpen, payment }: { memo: Memo; role: Role; onOpen: (memo: Memo) => void; payment?: Payment | undefined }) {
  const id = useId();
  const yours = moveOf(memo, role) === "yours";
  const amount = amountOf(memo);
  const due = dueWords(memo, payment);
  const done = journeyOf(memo).steps.filter((s) => s.state === "done").length;
  const name = memo.counterparty_name ?? t("deals.card.someone");
  const campaign = memo.campaign_title ?? t("deals.card.untitled");
  const dueClass = due?.late ? "font-semibold text-bad" : yours ? "text-ink" : "text-muted";
  return (
    <div className={`t-base group relative grid w-full grid-cols-[2.5rem_minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 px-4 py-3.5 text-left hover:bg-sunk/70 has-[:focus-visible]:z-10 sm:gap-y-0 sm:px-6 ${DEAL_COLUMNS}`}>
      {yours && <span aria-hidden className="absolute inset-y-3 left-0 w-[3px] rounded-r-full bg-lime" />}
      <Avatar name={name} className={yours ? "bg-lime text-on-lime" : ""} />
      <button type="button" onClick={() => onOpen(memo)} aria-describedby={`${id}-progress ${id}-status ${id}-due ${id}-fee`} className="grid min-w-0 gap-0.5 text-left outline-none after:absolute after:inset-0 after:content-[''] focus-visible:after:outline focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-accent">
        <span className="truncate text-[15px] font-semibold">{name}</span>
        <span className="truncate text-[13px] text-muted">{campaign}</span>
      </button>
      <span className="col-span-2 col-start-2 row-start-2 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5 sm:contents">
        <span className="flex shrink-0 items-center"><Steps memo={memo} /><span id={`${id}-progress`} className="sr-only">{t("dealsPage.progress", { done })}</span></span>
        <span id={`${id}-status`} data-col="status" className="flex min-w-0 items-center gap-2">
          <span className={`min-w-0 truncate text-[14px] ${yours ? "rounded-full bg-lime px-3 py-1 font-semibold text-on-lime" : "text-muted"}`}>
            {statusOf(memo, role)}{yours && <span aria-hidden> →</span>}
          </span>
          {memo.has_open_dispute && <span className="shrink-0 rounded-full bg-bad-soft px-2.5 py-1 text-[12px] font-semibold text-bad">{t("deals.dispute")}</span>}
        </span>
        <span id={`${id}-due`} data-col="due" className={`hidden text-[13px] tabular-nums sm:block ${dueClass}`}>{due ? due.text : <span aria-hidden>{t("dealsPage.due.none")}</span>}</span>
      </span>
      <span data-col="fee" className="col-start-3 row-start-1 grid justify-items-end gap-0.5 text-right sm:col-auto sm:row-auto">
        <span id={`${id}-fee`} className="text-[15px] font-semibold tabular-nums">{amount === null ? t("dealsPage.row.barter") : formatPaise(amount)}</span>
        {/* On a phone the date has no column of its own, so it sits under the fee; on a laptop it is in the Due column (above). */}
        {due && <span aria-hidden className={`text-[12px] tabular-nums sm:hidden ${dueClass}`}>{due.text}</span>}
      </span>
      <ChevronRightIcon aria-hidden width={18} height={18} className="t-base hidden text-muted group-hover:translate-x-0.5 group-hover:text-ink sm:block" />
    </div>
  );
}

/** The column names over the list, on the same grid as the rows (laptop and wider; on a phone each row speaks for itself). */
export function DealColumns() {
  const cell = "text-[12px] font-medium text-muted";
  return (
    <div aria-hidden className={`hidden items-center gap-x-4 border-b border-line px-6 pb-3 sm:grid ${DEAL_COLUMNS}`}>
      <span />
      <span className={cell}>{t("dealsPage.columns.deal")}</span>
      <span className={cell}>{t("dealsPage.columns.progress")}</span>
      <span data-col="status" className={cell}>{t("dealsPage.columns.status")}</span>
      <span data-col="due" className={cell}>{t("dealsPage.columns.due")}</span>
      <span data-col="fee" className={`${cell} text-right`}>{t("dealsPage.columns.fee")}</span>
      <span />
    </div>
  );
}
