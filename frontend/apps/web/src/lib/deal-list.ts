import { isOpenDeal } from "./dashboard.ts";
import { JOURNEY, journeyOf, type JourneyStep } from "./deal.ts";
import { amountOf, moveOf, type Memo, type Payment } from "./deals.ts";
import { dueFor } from "./mission.ts";
import type { Role } from "./session.ts";

// The Deals page's rules (HD-011, D-213: the pipeline over one list in order of urgency), kept apart from the page so each is tested.

export const ENDED: readonly string[] = ["declined", "cancelled"];
export const isEnded = (memo: Memo): boolean => ENDED.includes(memo.stage);

/** Where a deal sits on the pipeline: its current journey step, "finished", or "draft" for a brand's memo not yet sent. A draft under
 *  review is work in progress. Declined and cancelled deals are not on the pipeline. */
export type Step = JourneyStep | "draft";
export function stepOf(memo: Memo): Step | null {
  if (memo.stage === "draft") return "draft";
  if (memo.stage === "finished") return "finished";
  if (isEnded(memo)) return null;
  return journeyOf(memo).steps.find((s) => s.state === "current")?.step ?? null;
}

export type PipelineCount = { step: Step; count: number; yours: number };
/** Each stage's deals and how many are the reader's move. A brand with unsent drafts sees them as the first stage, so every deal that
 *  needs the reader is counted somewhere on the pipeline, and the "n yours" badges add up to the "Need you" figure. */
export function pipelineOf(memos: Memo[], role: Role): PipelineCount[] {
  const live = memos.filter((m) => !isEnded(m));
  const steps: Step[] = live.some((m) => m.stage === "draft") ? ["draft", ...JOURNEY] : [...JOURNEY];
  return steps.map((step) => {
    const at = live.filter((m) => stepOf(m) === step);
    return { step, count: at.length, yours: at.filter((m) => m.stage !== "finished" && moveOf(m, role) === "yours").length };
  });
}

/** The date a row counts down to: the payment's while the money is owed, the work's while the creator owes it (lib/mission.ts). */
export const dueOf = (memo: Memo, payments: ReadonlyMap<string, Payment>): string | null => dueFor(memo, payments.get(memo.id) ?? null);

/** Nearest date first; a deal with no date after every dated one; then the most recently changed first. Never two deals "equal" unless
 *  they truly are, so the order is the same on every render. */
function byUrgency(payments: ReadonlyMap<string, Payment>) {
  return (a: Memo, b: Memo): number => {
    const da = dueOf(a, payments) ?? "9999-12-31";
    const db = dueOf(b, payments) ?? "9999-12-31";
    if (da !== db) return da < db ? -1 : 1;
    return newestFirst(a, b);
  };
}
const newestFirst = (a: Memo, b: Memo): number => (a.updated_at < b.updated_at ? 1 : a.updated_at > b.updated_at ? -1 : a.id < b.id ? -1 : a.id > b.id ? 1 : 0);

export type GroupKey = "yours" | "theirs" | "finished";
/** The list's three groups, in this order: what needs the reader, what waits on the other side, what is finished (newest first). */
export function groupsOf(memos: Memo[], role: Role, payments: ReadonlyMap<string, Payment>): { key: GroupKey; memos: Memo[] }[] {
  const live = memos.filter((m) => !isEnded(m));
  const open = live.filter((m) => m.stage !== "finished");
  return [
    { key: "yours" as const, memos: open.filter((m) => moveOf(m, role) === "yours").sort(byUrgency(payments)) },
    { key: "theirs" as const, memos: open.filter((m) => moveOf(m, role) !== "yours").sort(byUrgency(payments)) },
    { key: "finished" as const, memos: live.filter((m) => m.stage === "finished").sort(newestFirst) },
  ].filter((g) => g.memos.length > 0);
}

export type Figures = { yours: number; theirs: number; value: number | null };
/** The summary's figures. The open value is the fees of the deals still going (dashboard's isOpenDeal: not a draft, not over); null when
 *  every one of them is barter, so the page says "Barter only" rather than a ₹0 that is not a sum of anything. With no open deal, 0. */
export function figuresOf(memos: Memo[], role: Role): Figures {
  const open = memos.filter((m) => !isEnded(m) && m.stage !== "finished");
  const valued = memos.filter(isOpenDeal);
  const fees = valued.map(amountOf).filter((a): a is number => a !== null);
  return {
    yours: open.filter((m) => moveOf(m, role) === "yours").length,
    theirs: open.filter((m) => moveOf(m, role) !== "yours").length,
    value: valued.length > 0 && fees.length === 0 ? null : fees.reduce((n, a) => n + a, 0),
  };
}

/** A brand's campaigns, from the memos' titles. A memo carries no campaign id yet (request R14), so two campaigns with the same title
 *  share a group until it does. */
export function campaignsOf(memos: Memo[]): { title: string; memos: Memo[] }[] {
  const groups = new Map<string, Memo[]>();
  for (const m of memos) {
    const title = m.campaign_title ?? "";
    groups.set(title, [...(groups.get(title) ?? []), m]);
  }
  return [...groups.entries()].map(([title, list]) => ({ title, memos: list }));
}
