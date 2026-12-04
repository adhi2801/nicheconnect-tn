import type { DealMemo, DealPayment, DealProof, DealRecord } from "./deal.ts";
import { daysUntil } from "./dashboard.ts";
import type { Role } from "./session.ts";

// A deal as a mission (HD-011, D-213): six checkpoints, each worked out from what the API says happened, never from a guess. Where the
// detail is not loaded (the drawer before its reads arrive), a checkpoint is placed from the memo's stage alone, and never claims more.
export const CHECKPOINTS = ["memoSent", "agreed", "submitted", "approved", "paid", "sealed"] as const;
export type Checkpoint = (typeof CHECKPOINTS)[number];
export type CheckState = "done" | "current" | "ahead";

type Facts = { memo: DealMemo; proofs?: DealProof[] | undefined; payment?: DealPayment | null | undefined; record?: DealRecord | undefined };

const AFTER_WORK = ["payment", "finished"];
const AGREED_ON = ["agreed", "draft_review", "in_progress", "payment", "finished"];

/** A payment still owed: not yet marked paid. Once the brand marks it paid ("paid", or "unconfirmed" when the creator has not answered),
 *  nobody is late on it any more; "confirmed" is done (the backend's payment_status states). */
export const OWED: readonly string[] = ["due", "late", "unpaid"];

/** A barter deal has no fee, so it has no payment and no payment checkpoint: it is finished once its work is approved. */
export const isBarter = (memo: Pick<DealMemo, "agreed_amount_paise" | "fee_amount_paise">): boolean => (memo.agreed_amount_paise ?? memo.fee_amount_paise ?? null) === null;

/** The furthest checkpoint each stage allows. The stage is the API's word on where a deal is, so no other read (work approved on a deal
 *  the API still has in progress, a payment confirmed before the memo list catches up) carries the mission past it. */
const CEILING: Record<string, Checkpoint | null> = { draft: null, memo_sent: "memoSent", agreed: "agreed", draft_review: "submitted", in_progress: "submitted", payment: "approved", finished: "sealed", declined: "memoSent" };
function ceilingOf(memo: DealMemo): number {
  // A stage this client does not know yet goes no further than sent.
  const top = memo.stage === "cancelled" ? (memo.accepted_at ? "agreed" : memo.sent_at ? "memoSent" : null) : memo.stage in CEILING ? CEILING[memo.stage] : "memoSent";
  return top === null || top === undefined ? -1 : CHECKPOINTS.indexOf(top);
}

export type Mission = {
  /** The checkpoints this deal has: a barter deal has no payment checkpoint. */
  checkpoints: { key: Checkpoint; state: CheckState; on: string | null }[];
  /** Share of checkpoints done, 0 to 1. */
  progress: number;
  current: Checkpoint | null;
  ended: "declined" | "cancelled" | null;
  barter: boolean;
};

export function missionOf({ memo, proofs, payment, record }: Facts): Mission {
  const stage = memo.stage;
  const list = proofs ?? [];
  const latest = [...list].sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0))[0];
  const approvedProof = list.find((p) => p.status === "approved");
  const done: Record<Checkpoint, { done: boolean; on: string | null }> = {
    // Sent: it has a sent date, or a stage only a sent memo reaches. A brand's draft cancelled before anyone saw it was never sent.
    memoSent: { done: !!memo.sent_at || !["draft", "cancelled"].includes(stage), on: memo.sent_at ?? null },
    agreed: { done: !!memo.accepted_at || AGREED_ON.includes(stage), on: memo.accepted_at ?? null },
    // Work sent and not sent back: the latest submission is with the brand, or was approved. Sent back, it is to be sent again.
    submitted: { done: (!!latest && latest.status !== "revision_requested") || AFTER_WORK.includes(stage), on: latest?.created_at ?? null },
    approved: { done: !!approvedProof || AFTER_WORK.includes(stage), on: approvedProof?.approved_at ?? null },
    paid: { done: payment?.state === "confirmed" || stage === "finished", on: payment?.confirmed_at ?? null },
    // Finished, and the record read and found to hold together. An unread record (loading, or a failed read) is never shown as sealed.
    sealed: { done: stage === "finished" && record?.intact === true, on: null },
  };
  const barter = isBarter(memo);
  const keys = CHECKPOINTS.filter((key) => !(barter && key === "paid"));
  // A mission reads in order: a checkpoint counts only once every one before it has, and never past what the stage allows. Facts that
  // disagree (work approved on a memo never agreed) never show a later step ticked before an earlier one.
  const ceiling = ceilingOf(memo);
  let reached = true;
  for (const key of keys) {
    reached = reached && done[key].done && CHECKPOINTS.indexOf(key) <= ceiling;
    if (!reached) done[key] = { done: false, on: done[key].on };
  }
  const ended = stage === "declined" || stage === "cancelled" ? stage : null;
  const firstOpen = keys.find((key) => !done[key].done) ?? null;
  const current = ended ? null : firstOpen;
  return {
    checkpoints: keys.map((key) => ({ key, state: done[key].done ? "done" : key === current ? "current" : "ahead", on: done[key].on })),
    progress: keys.filter((key) => done[key].done).length / keys.length,
    current,
    ended,
    barter,
  };
}

/** The objective's one action, by step and side, when it is the reader's move; null when it is not (nothing to press). Message keys. */
export function actionKey(memo: Pick<DealMemo, "stage" | "status" | "waiting_on" | "draft_review">, role: Role): string | null {
  if (memo.waiting_on !== role) return null;
  switch (memo.stage) {
    case "draft": return "mission.action.sendMemo";
    case "memo_sent": return memo.status === "change_requested" ? (role === "brand" ? "mission.action.sendAgain" : null) : role === "creator" ? "mission.action.reviewAgree" : null;
    // A deal agreed with a draft review starts with the draft; without one, with the work itself.
    case "agreed": return role === "creator" ? (memo.draft_review ? "mission.action.sendDraft" : "mission.action.sendWork") : "mission.action.reviewWork";
    case "in_progress": return role === "creator" ? "mission.action.sendWork" : "mission.action.reviewWork";
    case "draft_review": return role === "creator" ? "mission.action.sendDraft" : "mission.action.reviewDraft";
    case "payment": return role === "brand" ? "mission.action.markPaid" : "mission.action.confirmPaid";
    default: return null;
  }
}

/** The date the current objective is due by: the work's date while the creator owes the work, the payment's while the money is still
 *  owed. Once the work is with the brand, or the payment is marked paid, there is no deadline to count down to here. */
export function dueFor(memo: Pick<DealMemo, "stage" | "waiting_on" | "work_due_on" | "content_due_on">, payment: Pick<DealPayment, "state" | "due_on"> | null | undefined): string | null {
  if (memo.stage === "payment") return payment && OWED.includes(payment.state) ? payment.due_on : null;
  if (["agreed", "draft_review", "in_progress"].includes(memo.stage) && memo.waiting_on === "creator") return memo.work_due_on ?? memo.content_due_on ?? null;
  return null;
}

export type Countdown = { key: "days" | "today" | "tomorrow" | "late" | "lateOne"; days: number };

/** "in 3 days", "today", "2 days late": the countdown's words as a key (under mission.due or dealsPage.due) and its count. */
export function countdown(due: string, today: string): Countdown {
  const days = daysUntil(due, today);
  if (days < 0) return { key: days === -1 ? "lateOne" : "late", days: -days };
  if (days === 0) return { key: "today", days: 0 };
  if (days === 1) return { key: "tomorrow", days: 1 };
  return { key: "days", days };
}
export const isLate = (c: Countdown): boolean => c.key === "late" || c.key === "lateOne";
