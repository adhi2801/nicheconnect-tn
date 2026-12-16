import { hrefFor, type AttentionItem, type Kind } from "./attention.ts";
import { formatDayMonth } from "./format.ts";
import { amountOf, counterNote, type CounterKey, type Memo } from "./deals.ts";
import type { BrandDealsKey } from "./brand-deals-messages.ts";

// Brand: Deals (Figma "Colyv · Brands", HD-012): what needs the brand first, then every other deal by campaign.
// Words are message keys; names and amounts are data. Nothing here says more than the API knows.

/** The to-dos a brand answers on a deal, most serious first. Campaign-level and account items live elsewhere.
 * An offer written but never sent is one (Erode Harish, 16 December 2026): sending it is the brand's move.
 * payment_overdue is not here: the API sends it to creators only (payment_status/attention.py). */
export const TODO_KINDS: Kind[] = ["respond_to_dispute", "revise_memo", "draft_memo", "review_draft", "review_proof", "pay_creator"];

export type Todo = {
  id: string;
  memoId: string;
  kind: Kind;
  name: string;
  campaign: string | null;
  amountPaise: number | null;
  href: string;
  /** When it is due, in words; tone "bad" once late, "warn" today or tomorrow. */
  due: { key: BrandDealsKey; vars: Record<string, string | number>; tone: "bad" | "warn" | "neutral" } | null;
};

// A draft and a post under review approve themselves at their deadline (D-025, D-140), and the line says so with the
// date (ux.md: "the approval window always visible"; Erode Harish, 16 December 2026, HD-032), with Figma's verbs.
const GROUP: Partial<Record<Kind, "look" | "check">> = { review_draft: "look", review_proof: "check" };
// A change request has no answer deadline in the API (its due_on is the content date, HD-017), and an unsent offer none.
const NO_DATE: Kind[] = ["revise_memo", "draft_memo"];

function dueOf(kind: Kind, days: number | null | undefined, dueOn: string | null | undefined): Todo["due"] {
  if (days === null || days === undefined || NO_DATE.includes(kind)) return null;
  if (days < 0) return { key: -days === 1 ? "brandDeals.due.late.one" : "brandDeals.due.late.other", vars: { days: -days }, tone: "bad" };
  const group = GROUP[kind];
  if (group) {
    if (days === 0) return { key: `brandDeals.${group}.today`, vars: {}, tone: "warn" };
    if (days === 1) return { key: `brandDeals.${group}.tomorrow`, vars: {}, tone: "warn" };
    return dueOn ? { key: `brandDeals.${group}.date`, vars: { date: formatDayMonth(dueOn) }, tone: "neutral" } : null;
  }
  if (days === 0) return { key: "brandDeals.due.today", vars: {}, tone: "warn" };
  if (days === 1) return { key: "brandDeals.due.tomorrow", vars: {}, tone: "warn" };
  return { key: "brandDeals.due.inDays", vars: { days }, tone: "neutral" };
}

const isLate = (i: AttentionItem) => !NO_DATE.includes(i.kind) && (i.days_left ?? 0) < 0;

/** The deal to-dos from GET /me/attention: anything late first (Erode Harish, 16 December 2026; the API's own order),
 * then the most serious, then the soonest. Each goes where Home's same item goes. */
export function todosOf(items: AttentionItem[], campaignId: string | null): Todo[] {
  return items
    .filter((i) => TODO_KINDS.includes(i.kind) && i.memo_id && (campaignId === null || i.campaign_id === campaignId))
    .sort((a, b) => Number(isLate(b)) - Number(isLate(a)) || TODO_KINDS.indexOf(a.kind) - TODO_KINDS.indexOf(b.kind) || (a.days_left ?? 99) - (b.days_left ?? 99))
    .map((i) => ({
      id: `${i.kind}:${i.memo_id}`,
      memoId: i.memo_id!,
      kind: i.kind,
      name: i.counterparty ?? "",
      campaign: i.campaign_title ?? null,
      amountPaise: i.amount_paise ?? null,
      href: hrefFor(i),
      due: dueOf(i.kind, i.days_left, i.due_on),
    }));
}

const ENDED = new Set(["finished", "declined", "cancelled"]);
// A row shows the work's date only while the work is still ahead; once it is delivered the date is history.
const WORK_AHEAD = new Set(["memo_sent", "agreed", "draft_review", "in_progress"]);

/** One plain sentence for a deal that does not need the brand now, from its stage and whose move it is. */
export function statusKey(memo: Memo): BrandDealsKey {
  if (memo.has_open_dispute) return "brandDeals.status.dispute";
  switch (memo.stage) {
    case "draft": return "brandDeals.status.draft";
    // memo_sent and the brand's move: the creator asked for a change (stage.py)
    case "memo_sent": return memo.waiting_on === "brand" ? "brandDeals.status.changeAsked" : "brandDeals.status.reading";
    case "agreed": return "brandDeals.status.agreed";
    case "draft_review": return memo.waiting_on === "brand" ? "brandDeals.status.draftToReview" : "brandDeals.status.drafting";
    case "in_progress": return memo.waiting_on === "brand" ? "brandDeals.status.yourReview" : "brandDeals.status.working";
    case "payment": return memo.waiting_on === "brand" ? "brandDeals.status.youPayNext" : "brandDeals.status.checkingPayment";
    default: return "brandDeals.status.working";
  }
}

// counter: the counter-offer's figure whenever it differs from the fee, so a lower fee is never a quiet one
// (the contract's MemoRead.agreed_amount_paise: "When the two differ, show both"; deals.ts counterNote).
export type Row = { id: string; name: string; statusKey: BrandDealsKey; dueOn: string | null; amountPaise: number | null; counter: { key: CounterKey; amount: number } | null; href: string; draft: boolean };
export type Group = { campaign: string | null; rows: Row[] };

/** Every open deal not already a to-do, grouped by campaign in the order the deals come. */
export function groupsOf(memos: Memo[], todos: Todo[]): Group[] {
  const busy = new Set(todos.map((t) => t.memoId));
  const groups = new Map<string | null, Row[]>();
  for (const m of memos) {
    const href = `/app/deals/${m.id}`;
    if (ENDED.has(m.stage) || busy.has(m.id)) continue;
    const key = m.campaign_title ?? null;
    const rows = groups.get(key) ?? [];
    rows.push({ id: m.id, name: m.counterparty_name ?? "", statusKey: statusKey(m), dueOn: WORK_AHEAD.has(m.stage) && !m.has_open_dispute ? m.work_due_on ?? m.content_due_on ?? null : null, amountPaise: amountOf(m), counter: counterNote(m), href, draft: m.stage === "draft" });
    groups.set(key, rows);
  }
  return [...groups].map(([campaign, rows]) => ({ campaign, rows }));
}

/** Finished, declined and cancelled deals, counted for the line at the foot. */
export const closedCount = (memos: Memo[]): number => memos.filter((m) => ENDED.has(m.stage)).length;
