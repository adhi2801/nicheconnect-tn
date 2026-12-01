import type { components } from "@colyv/api";
import type { Role } from "./session.ts";

// One deal's page (frontend/design/screen-plan.md C7 and B10, the deal pass): where it stands on its journey and what happens next. The
// API says the stage and whose move it is (D-076); this file only places them on the journey and picks the words.
export type DealMemo = components["schemas"]["MemoWithStageRead"];
export type DealPayment = components["schemas"]["PaymentRead"];
export type DealProof = components["schemas"]["ProofRead"];
export type DealRecord = components["schemas"]["DealRecordRead"];
export type DealDispute = components["schemas"]["DisputeRead"];

/** The five steps every deal passes through, in order. A draft under review is part of the work (in progress). */
export const JOURNEY = ["memo_sent", "agreed", "in_progress", "payment", "finished"] as const;
export type JourneyStep = (typeof JOURNEY)[number];
export type StepState = "done" | "current" | "ahead";

export type Journey = {
  steps: { step: JourneyStep; state: StepState }[];
  /** The deal ended without finishing, at this step. */
  ended: "declined" | "cancelled" | null;
  /** The brand's own memo, not sent yet: nothing on the journey has happened. */
  notSent: boolean;
};

const indexOf = (memo: Pick<DealMemo, "stage" | "accepted_at">): number => {
  switch (memo.stage) {
    case "draft": return -1;
    case "memo_sent": return 0;
    case "agreed": return 1;
    case "draft_review": case "in_progress": return 2;
    case "payment": return 3;
    case "finished": return 4;
    case "declined": return 0;
    case "cancelled": return memo.accepted_at ? 1 : 0; // cancelled after it was agreed, or before
    default: return 0; // a stage this client does not know yet: shown at the start, never as finished
  }
};

/** Each step done, current or ahead. A finished deal has every step done; an ended one stops where it ended. */
export function journeyOf(memo: Pick<DealMemo, "stage" | "accepted_at">): Journey {
  const at = indexOf(memo);
  const finished = memo.stage === "finished";
  return {
    steps: JOURNEY.map((step, i) => ({ step, state: finished || i < at ? "done" : i === at ? "current" : "ahead" })),
    ended: memo.stage === "declined" || memo.stage === "cancelled" ? memo.stage : null,
    notSent: memo.stage === "draft",
  };
}

export type Move = "yours" | "theirs" | "none";
/** Whose move it is, from the API's waiting_on; none once the deal has ended. */
export const moveFor = (memo: Pick<DealMemo, "waiting_on">, role: Role): Move => (!memo.waiting_on ? "none" : memo.waiting_on === role ? "yours" : "theirs");

/** The words for what happens next: by step, by role, and by whose move it is (message keys under deal.next). */
export function nextKey(memo: Pick<DealMemo, "stage" | "waiting_on" | "status">, role: Role): string {
  const move = moveFor(memo, role);
  if (memo.stage === "declined" || memo.stage === "cancelled" || memo.stage === "finished") return `deal.next.${memo.stage}`;
  if (memo.stage === "draft") return "deal.next.draft";
  // A creator asked for a change: the brand answers it by sending the memo again.
  if (memo.stage === "memo_sent" && memo.status === "change_requested") return `deal.next.changeRequested.${role}`;
  const stage = memo.stage === "draft_review" ? "draftReview" : memo.stage === "memo_sent" ? "memoSent" : memo.stage === "in_progress" ? "inProgress" : memo.stage;
  return `deal.next.${stage}.${role}.${move === "yours" ? "yours" : "theirs"}`;
}

/** The fee that holds: the figure agreed through a counter-offer when there is one, else the memo's fee; null on a barter deal. */
export const feeOf = (memo: Pick<DealMemo, "agreed_amount_paise" | "fee_amount_paise">): number | null => memo.agreed_amount_paise ?? memo.fee_amount_paise ?? null;

/** A seal shortened for reading (its first and last characters), never shown as the whole of it. */
export const shortSeal = (seal: string | null | undefined): string | null => (seal ? `${seal.slice(0, 8)}…${seal.slice(-6)}` : null);
