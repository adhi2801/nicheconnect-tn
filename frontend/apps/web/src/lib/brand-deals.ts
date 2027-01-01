import { hrefFor, type AttentionItem, type Kind } from "./attention.ts";
import { formatDayMonth } from "./format.ts";
import { amountOf, counterNote, type CounterKey, type Memo } from "./deals.ts";
import type { BrandDealsKey } from "./brand-deals-messages.ts";

// Brand: Deals (Figma "Colyv · Brands", HD-012): what needs the brand first, then every other deal by campaign.
// Words are message keys; names and amounts are data. Nothing here says more than the API knows.

/** The to-dos a brand answers on a deal, most serious first. Campaign-level and account items live elsewhere.
 * An offer written but never sent is one (Erode Harish, 16 December 2026): sending it is the brand's move.
 * payment_overdue is not here: the API sends it to creators only (payment_status/attention.py). */
export const TODO_KINDS = ["respond_to_dispute", "payment_not_received", "payment_received_less", "revise_memo", "draft_memo", "review_draft", "review_proof", "pay_creator"] as const satisfies readonly Kind[];
export type TodoKind = (typeof TODO_KINDS)[number];
const todoKind = (kind: Kind): TodoKind | undefined => TODO_KINDS.find((k) => k === kind);

export type Todo = {
  id: string;
  /** Null for a creator the brand accepted and has not written an offer to yet. */
  memoId: string | null;
  kind: TodoKind;
  name: string;
  campaign: string | null;
  amountPaise: number | null;
  href: string;
  /** The deal agreed a draft before posting, so finished work is checked against it. */
  afterDraft: boolean;
  /** A dispute is open on the deal and this to-do is about something else: the row says so, or nothing would. */
  disputed: boolean;
  /** When it is due, in words; tone "bad" once late, "warn" today or tomorrow. */
  due: { key: BrandDealsKey; vars: Record<string, string | number>; tone: "bad" | "warn" | "neutral" } | null;
};

// A draft and a post under review approve themselves at their deadline (D-025, D-140), and the line says so with the
// date (ux.md: "the approval window always visible"; Erode Harish, 16 December 2026, HD-032), with Figma's verbs.
const GROUP: Partial<Record<Kind, "look" | "check">> = { review_draft: "look", review_proof: "check" };
// A change request has no answer deadline in the API (its due_on is the content date, HD-017), and an unsent offer none.
// Money the creator says never came is not "late" by the brand's account: the two sides disagree (D-249).
const NO_DATE: Kind[] = ["revise_memo", "draft_memo", "payment_not_received", "payment_received_less"];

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
 * then the most serious, then the soonest. Each goes where Home's same item goes. `memos` are the deals they are about. */
export function todosOf(items: AttentionItem[], campaignId: string | null, memos: Memo[] = []): Todo[] {
  const byId = new Map(memos.map((m) => [m.id, m]));
  return items
    .flatMap((i) => {
      const kind = todoKind(i.kind);
      // Every one is about a deal, or about an accepted creator still waiting for an offer.
      const about = i.memo_id ?? (i.kind === "draft_memo" ? i.application_id : null);
      return kind && about && (campaignId === null || i.campaign_id === campaignId) ? [{ i, kind, about, memoId: i.memo_id ?? null, memo: byId.get(i.memo_id ?? "") }] : [];
    })
    .sort((a, b) => Number(isLate(b.i)) - Number(isLate(a.i)) || TODO_KINDS.indexOf(a.kind) - TODO_KINDS.indexOf(b.kind) || (a.i.days_left ?? 99) - (b.i.days_left ?? 99))
    .map(({ i, kind, about, memoId, memo }) => ({
      id: `${kind}:${about}`,
      memoId,
      kind,
      name: i.counterparty ?? "",
      campaign: i.campaign_title ?? null,
      amountPaise: i.amount_paise ?? null,
      href: hrefFor(i),
      afterDraft: memo?.draft_review ?? false,
      disputed: kind !== "respond_to_dispute" && (memo?.has_open_dispute ?? false),
      due: dueOf(i.kind, i.days_left, i.due_on),
    }));
}

const ENDED = new Set(["finished", "declined", "cancelled"]);
// A row shows the work's date only while the work is still ahead; once it is delivered the date is history.
const WORK_AHEAD = new Set(["memo_sent", "agreed", "draft_review", "in_progress"]);

/** One plain sentence for a deal that does not need the brand now, from its stage and whose move it is. */
export function statusKey(memo: Memo, expired: boolean | null = false): BrandDealsKey {
  if (memo.has_open_dispute) return "brandDeals.status.dispute";
  switch (memo.stage) {
    case "draft": return "brandDeals.status.draft";
    // memo_sent and the brand's move: the creator asked for a change (stage.py)
    case "memo_sent": if (expired) return "brandDeals.status.expired"; return memo.waiting_on === "brand" ? "brandDeals.status.changeAsked" : expired === null ? "brandDeals.status.sent" : "brandDeals.status.reading";
    case "agreed": return "brandDeals.status.agreed";
    case "draft_review": return memo.waiting_on === "brand" ? "brandDeals.status.draftToReview" : "brandDeals.status.drafting";
    case "in_progress": return memo.waiting_on === "brand" ? "brandDeals.status.yourReview" : "brandDeals.status.working";
    // Nobody's move: you have answered three times and they still say it never came (D-271).
    case "payment": if (!memo.waiting_on) return "brandDeals.status.notSettled"; return memo.waiting_on === "brand" ? "brandDeals.status.youPayNext" : "brandDeals.status.checkingPayment";
    default: return "brandDeals.status.working";
  }
}

// yours: the brand moves next, though no to-do says so yet (work the clock has just approved).
// daysLate: how long past its date the creator's work is. calm: it waits on the creator, on time and undisputed, so only then may
// the card say there is nothing to do.
// counter: the counter-offer's figure whenever it differs from the fee, so a lower fee is never a quiet one
// (the contract's MemoRead.agreed_amount_paise: "When the two differ, show both"; deals.ts counterNote).
export type Row = { id: string; name: string; statusKey: BrandDealsKey; dueOn: string | null; amountPaise: number | null; counter: { key: CounterKey; amount: number } | null; href: string; draft: boolean; daysLate: number; calm: boolean; yours: boolean };
export type CampaignOption = { id: string; title: string };
export type Group = CampaignOption & { rows: Row[] };

/** The campaigns the brand has deals on, or an offer still to write, for "Show", in the order they come. By ID: two may share a title (D-241). */
export function campaignsOf(memos: Memo[], items: AttentionItem[] = []): CampaignOption[] {
  const found = new Map<string, CampaignOption>();
  const add = (id: string | null | undefined, title: string | null | undefined) => { if (id && !found.has(id)) found.set(id, { id, title: title ?? "" }); };
  for (const m of memos) add(m.campaign_id, m.campaign_title);
  for (const i of items) if (todoKind(i.kind)) add(i.campaign_id, i.campaign_title);
  return [...found.values()];
}

const DAY_MS = 86_400_000;
/** Whole days `today` is past `due` (both dates in Tamil Nadu, from the API); 0 when it is not past. */
const daysPast = (due: string | null, today: string | null): number => (due && today ? Math.max(0, Math.round((Date.parse(today) - Date.parse(due)) / DAY_MS)) : 0);

/** Every open deal not already a to-do, grouped by campaign in the order the deals come. `today` is the API's own date. */
export function groupsOf(memos: Memo[], todos: Todo[], today: string | null = null): Group[] {
  const busy = new Set(todos.map((t) => t.memoId));
  const groups = new Map<string, Group>();
  for (const m of memos) {
    const href = `/app/deals/${m.id}`;
    if (ENDED.has(m.stage) || busy.has(m.id)) continue;
    const group = groups.get(m.campaign_id) ?? { id: m.campaign_id, title: m.campaign_title, rows: [] };
    const dueOn = WORK_AHEAD.has(m.stage) && !m.has_open_dispute ? m.work_due_on ?? m.content_due_on ?? null : null;
    // Once its date has passed an offer can no longer be accepted (deal_memo/service.py, DueDateHasPassed).
    // Null: the date did not load, so whether it has passed is not known.
    const expired = m.stage !== "memo_sent" || m.waiting_on !== "creator" || !m.content_due_on ? false : today === null ? null : daysPast(m.content_due_on, today) > 0;
    // Late only once the creator owes the work: before they agree, the date passing is nobody's lateness.
    const daysLate = m.waiting_on === "creator" && m.stage !== "memo_sent" ? daysPast(dueOn, today) : 0;
    group.rows.push({ id: m.id, name: m.counterparty_name ?? "", statusKey: statusKey(m, expired), dueOn, amountPaise: amountOf(m), counter: counterNote(m), href, draft: m.stage === "draft", daysLate, calm: m.waiting_on === "creator" && daysLate === 0 && !expired && !m.has_open_dispute, yours: m.waiting_on === "brand" });
    groups.set(m.campaign_id, group);
  }
  return [...groups.values()];
}

/** Finished, declined and cancelled deals, counted for the line at the foot. */
export const closedCount = (memos: Memo[]): number => memos.filter((m) => ENDED.has(m.stage)).length;
