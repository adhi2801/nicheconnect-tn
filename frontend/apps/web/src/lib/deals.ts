import type { components } from "@colyv/api";
import type { Role } from "./session.ts";

// The facts behind a deal in a list (frontend/design/screen-plan.md C6 and B9): whose move it is, its figure, a payment's words. The API
// says each deal's `stage` and whose move it is; everything here is arranging and wording, never deciding.
type Api = components["schemas"]["MemoWithStageRead"];
/** The memo list now carries the campaign's title and the other side's name (the contract marks both required). They stay optional
 *  here so a screen still reads sensibly if an older response, or a test, leaves them out. */
export type Memo = Api & { campaign_title?: string | null; counterparty_name?: string | null };
export type Payment = components["schemas"]["PaymentListItem"];
export type Stage = Api["stage"];
export type BoardStage = Exclude<Stage, "declined" | "cancelled">;

export type Move = "yours" | "theirs" | "ended";
export const moveOf = (memo: Memo, role: Role): Move => (memo.waiting_on === null || memo.waiting_on === undefined ? "ended" : memo.waiting_on === role ? "yours" : "theirs");

/** The figure a card shows: what was agreed once there is an agreement, else the fee in the memo. A draft may have neither yet. */
export const amountOf = (memo: Memo): number | null => memo.agreed_amount_paise ?? memo.fee_amount_paise ?? null;

export type PaymentPill = { tone: "ok" | "warn" | "bad" | "neutral"; key: string; vars: Record<string, string | number> };

/** The words and colour for a payment's state. Facts only: who did what, never a bare "Paid" (docs/standards/ux.md section 6). */
export function paymentPill(p: Pick<Payment, "state" | "due_on" | "days_overdue">, formatDayMonth: (isoDate: string) => string): PaymentPill {
  switch (p.state) {
    case "due": return { tone: "neutral", key: "deals.payments.state.due", vars: { date: formatDayMonth(p.due_on) } };
    case "late": return { tone: "bad", key: p.days_overdue === 1 ? "deals.payments.state.late.one" : "deals.payments.state.late.other", vars: { days: p.days_overdue } };
    case "unpaid": return { tone: "bad", key: "deals.payments.state.unpaid", vars: { days: p.days_overdue } };
    case "paid": return { tone: "warn", key: "deals.payments.state.paid", vars: {} };
    case "unconfirmed": return { tone: "warn", key: "deals.payments.state.unconfirmed", vars: {} };
    case "confirmed": return { tone: "ok", key: "deals.payments.state.confirmed", vars: {} };
  }
}
