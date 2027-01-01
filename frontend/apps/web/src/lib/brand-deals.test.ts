import { test } from "node:test";
import assert from "node:assert/strict";
import en from "../messages/en.json" with { type: "json" };
import words from "../messages/brand-deals.en.json" with { type: "json" };
import type { AttentionItem } from "./attention.ts";
import type { Memo } from "./deals.ts";
import { campaignsOf, closedCount, groupsOf, statusKey, todosOf, TODO_KINDS } from "./brand-deals.ts";

const item = (kind: AttentionItem["kind"], extra: Partial<AttentionItem> = {}): AttentionItem => ({
  kind, memo_id: "m-1", application_id: null, campaign_id: "c-1", proof_id: null, session_id: null, counterparty: "priya", campaign_title: "Diwali sweets reel",
  amount_paise: null, currency: "INR", count: null, days_left: null, due_on: null, device_label: null, device_platform: null, domain: null, signed_in_at: null, signed_in_with: null, ...extra,
} as AttentionItem);

const memo = (id: string, stage: Memo["stage"], extra: Partial<Memo> = {}): Memo => ({
  id, stage, waiting_on: "creator", status: "accepted", fee_amount_paise: 500_000, agreed_amount_paise: null, content_due_on: "2026-11-06", work_due_on: null,
  campaign_id: "c-1", campaign_title: "Diwali sweets reel", counterparty_name: "priya", has_open_dispute: false, ...extra,
} as Memo);

const lookup = (key: string): unknown => key.split(".").reduce<unknown>((n, part) => (n as Record<string, unknown> | undefined)?.[part], { ...en, ...words });

test("only deal to-dos are kept: not campaign items, not account items, not a payment without a deal", () => {
  const items = [item("review_applications", { memo_id: null }), item("new_sign_in", { memo_id: null }), item("pay_creator", { memo_id: null }), item("review_proof")];
  assert.deepEqual(todosOf(items, null).map((t) => t.kind), ["review_proof"]);
});

test("to-dos come most serious first, then soonest first", () => {
  const items = [item("pay_creator", { memo_id: "a", days_left: 5 }), item("review_draft", { memo_id: "b", days_left: 3 }), item("respond_to_dispute", { memo_id: "c" }), item("pay_creator", { memo_id: "d", days_left: 1 })];
  assert.deepEqual(todosOf(items, null).map((t) => t.memoId), ["c", "b", "d", "a"]);
});

test("a campaign chosen in Show keeps only its to-dos", () => {
  const items = [item("review_draft", { memo_id: "a", campaign_id: "c-1" }), item("review_draft", { memo_id: "b", campaign_id: "c-2" })];
  assert.deepEqual(todosOf(items, "c-2").map((t) => t.href), ["/app/deals/b"]);
});

test("due dates in words: late is bad, today and tomorrow warn, later is plain, none says nothing", () => {
  const due = (days: number | null) => todosOf([item("pay_creator", { days_left: days })], null)[0]?.due;
  assert.deepEqual(due(-1), { key: "brandDeals.due.late.one", vars: { days: 1 }, tone: "bad" });
  assert.deepEqual(due(-3), { key: "brandDeals.due.late.other", vars: { days: 3 }, tone: "bad" });
  assert.equal(due(0)?.tone, "warn");
  assert.equal(due(1)?.key, "brandDeals.due.tomorrow");
  assert.deepEqual(due(4), { key: "brandDeals.due.inDays", vars: { days: 4 }, tone: "neutral" });
  assert.equal(due(null), null);
});

test("every to-do kind has its words and its button in the catalogue", () => {
  for (const kind of TODO_KINDS) {
    assert.equal(typeof lookup(`brandDeals.todo.${kind}.title`), "string", kind);
    assert.equal(typeof lookup(`brandDeals.todo.${kind}.button`), "string", kind);
  }
});

test("each stage says what is happening in plain words, and only what the API knows", () => {
  assert.equal(statusKey(memo("a", "draft", { waiting_on: "brand" })), "brandDeals.status.draft");
  assert.equal(statusKey(memo("a", "memo_sent")), "brandDeals.status.reading");
  assert.equal(statusKey(memo("a", "agreed")), "brandDeals.status.agreed");
  assert.equal(statusKey(memo("a", "in_progress")), "brandDeals.status.working");
  assert.equal(statusKey(memo("a", "in_progress", { waiting_on: "brand" })), "brandDeals.status.yourReview");
  assert.equal(statusKey(memo("a", "payment", { waiting_on: "brand" })), "brandDeals.status.youPayNext");
  assert.equal(statusKey(memo("a", "payment")), "brandDeals.status.checkingPayment");
  assert.equal(statusKey(memo("a", "payment", { waiting_on: null })), "brandDeals.status.notSettled");
  assert.equal(statusKey(memo("a", "payment", { has_open_dispute: true })), "brandDeals.status.dispute");
  for (const key of ["draft", "reading", "agreed", "working", "yourReview", "youPayNext", "checkingPayment", "notSettled", "dispute"]) assert.equal(typeof lookup(`brandDeals.status.${key}`), "string", key);
});

test("everything else leaves out ended deals and deals already a to-do, and groups by campaign in order", () => {
  const memos = [
    memo("a", "memo_sent", { campaign_id: "c-d", campaign_title: "December edit" }),
    memo("b", "in_progress", { campaign_id: "c-f", campaign_title: "Festive stories" }),
    memo("c", "agreed", { campaign_id: "c-d", campaign_title: "December edit" }),
    memo("d", "finished"), memo("e", "declined"), memo("f", "cancelled"),
    memo("g", "payment", { waiting_on: "brand", campaign_id: "c-f", campaign_title: "Festive stories" }),
    memo("h", "draft", { waiting_on: "brand", campaign_id: "c-d2", campaign_title: "December edit" }), // another campaign with the first one's title
  ];
  const todos = todosOf([item("pay_creator", { memo_id: "g" })], null);
  const groups = groupsOf(memos, todos);
  assert.deepEqual(groups.map((g) => [g.id, g.title, g.rows.map((r) => r.id)]), [["c-d", "December edit", ["a", "c"]], ["c-f", "Festive stories", ["b"]], ["c-d2", "December edit", ["h"]]]);
  assert.equal(groups[2]?.rows[0]?.draft, true);
  assert.equal(groups[2]?.rows[0]?.dueOn, null); // an offer not sent has no date to keep
  assert.equal(closedCount(memos), 3);
});

test("a row's date is the work's due date when there is one, else the content date", () => {
  const [row] = groupsOf([memo("a", "in_progress", { work_due_on: "2026-11-09", content_due_on: "2026-11-06" })], [])[0]?.rows ?? [];
  assert.equal(row?.dueOn, "2026-11-09");
});

test("a fee that differs from the counter-offer is said beside it, and an equal one is not", () => {
  const rows = groupsOf([memo("a", "memo_sent", { fee_amount_paise: 500_000, agreed_amount_paise: 450_000 }), memo("b", "agreed", { fee_amount_paise: 450_000, agreed_amount_paise: 450_000 }), memo("c", "in_progress", { fee_amount_paise: null, agreed_amount_paise: 550_000 })], [])[0]?.rows ?? [];
  assert.deepEqual(rows.map((r) => r.counter), [{ key: "deals.card.counterHigher", amount: 450_000 }, null, { key: "deals.card.counterNoFee", amount: 550_000 }]);
});

test("a row shows the work's date only while the work is ahead: not at payment, not in a dispute, not on a draft", () => {
  const rows = groupsOf([
    memo("a", "agreed"), memo("b", "payment"), memo("c", "in_progress", { has_open_dispute: true }), memo("d", "draft", { waiting_on: "brand" }), memo("e", "memo_sent"),
  ], [])[0]?.rows ?? [];
  assert.deepEqual(rows.map((r) => [r.id, r.dueOn]), [["a", "2026-11-06"], ["b", null], ["c", null], ["d", null], ["e", "2026-11-06"]]);
});

test("anything late comes first, whatever its kind (Erode Harish, 16 December 2026)", () => {
  const items = [item("review_draft", { memo_id: "a", days_left: 10 }), item("respond_to_dispute", { memo_id: "b" }), item("pay_creator", { memo_id: "c", days_left: -5 }), item("revise_memo", { memo_id: "d", days_left: -9 })];
  // revise_memo's date is the content date, not an answer deadline, so it is never "late"
  assert.deepEqual(todosOf(items, null).map((t) => t.memoId), ["c", "b", "d", "a"]);
});

test("the order of kinds: a dispute, money that never came, money that came to less, a change asked, an unsent offer, a draft, a post, a payment", () => {
  const kinds = ["pay_creator", "review_proof", "review_draft", "draft_memo", "revise_memo", "payment_received_less", "payment_not_received", "respond_to_dispute"] as const;
  const items = kinds.map((kind, i) => item(kind, { memo_id: `m${i}`, days_left: 3 }));
  assert.deepEqual(todosOf(items, null).map((t) => t.kind), [...kinds].reverse());
});

test("an offer never sent is a to-do, written or not, and a written one's deal is not listed again below", () => {
  const todos = todosOf([item("draft_memo", { memo_id: "h", application_id: "a-h" }), item("draft_memo", { memo_id: null, application_id: "a-x" })], null);
  assert.deepEqual(todos.map((t) => [t.kind, t.href, t.due]), [["draft_memo", "/app/applications/a-h/memo", null], ["draft_memo", "/app/applications/a-x/memo", null]]);
  assert.deepEqual(groupsOf([memo("h", "draft", { waiting_on: "brand" }), memo("i", "agreed")], todos)[0]?.rows.map((r) => r.id), ["i"]);
});

test("a change asked and an unsent offer show no date; a draft and a post say by when, and that they then approve themselves", () => {
  const due = (kind: AttentionItem["kind"], days: number) => todosOf([item(kind, { days_left: days, due_on: "2026-12-20" })], null)[0]?.due;
  assert.equal(due("revise_memo", -3), null);
  assert.equal(due("draft_memo", 2), null);
  assert.equal(due("payment_not_received", -9), null);
  assert.equal(due("payment_received_less", -9), null);
  assert.deepEqual(due("review_proof", 4), { key: "brandDeals.check.date", vars: { date: "20 Dec" }, tone: "neutral" });
  assert.equal(due("review_draft", 0)?.key, "brandDeals.look.today");
  assert.equal(due("pay_creator", 1)?.key, "brandDeals.due.tomorrow");
  for (const key of ["look.today", "look.tomorrow", "look.date", "check.today", "check.tomorrow", "check.date", "due.today", "due.tomorrow", "due.inDays"]) assert.equal(typeof lookup(`brandDeals.${key}`), "string", key);
});

test("a dispute opens the dispute, as Home's does", () => {
  assert.equal(todosOf([item("respond_to_dispute", { memo_id: "m-9" })], null)[0]?.href, "/app/deals/m-9/dispute");
});

test("the draft stage and a change asked each say what is happening, and the draft stage keeps its date", () => {
  assert.equal(statusKey(memo("a", "draft_review", { waiting_on: "brand" })), "brandDeals.status.draftToReview");
  assert.equal(statusKey(memo("a", "draft_review")), "brandDeals.status.drafting");
  assert.equal(statusKey(memo("a", "memo_sent", { waiting_on: "brand" })), "brandDeals.status.changeAsked");
  for (const key of ["draftToReview", "drafting", "changeAsked"]) assert.equal(typeof lookup(`brandDeals.status.${key}`), "string", key);
  assert.equal(groupsOf([memo("a", "draft_review")], [])[0]?.rows[0]?.dueOn, "2026-11-06");
});

test("the words say a draft or post approves itself, so silence is never mistaken for a pause", () => {
  for (const group of ["look", "check"]) for (const when of ["today", "tomorrow", "date"]) assert.match(String(lookup(`brandDeals.${group}.${when}`)), /approves itself/, `${group}.${when}`);
});

test("Show offers each campaign once, by its ID, so two with one title are two choices", () => {
  const memos = [memo("a", "agreed", { campaign_id: "c-1" }), memo("b", "finished", { campaign_id: "c-1" }), memo("c", "agreed", { campaign_id: "c-9" })];
  assert.deepEqual(campaignsOf(memos), [{ id: "c-1", title: "Diwali sweets reel" }, { id: "c-9", title: "Diwali sweets reel" }]);
});

test("an accepted creator with no offer written yet is a to-do, and it opens the offer", () => {
  const [todo] = todosOf([item("draft_memo", { memo_id: null, application_id: "a-2" })], null);
  assert.equal(todo?.memoId, null);
  assert.equal(todo?.href, "/app/applications/a-2/memo");
});

test("a to-do says when its deal agreed a draft, and when a dispute it is not about is open", () => {
  const memos = [memo("m-1", "payment", { waiting_on: "brand", has_open_dispute: true, draft_review: true })];
  const [dispute, pay] = todosOf([item("pay_creator"), item("respond_to_dispute")], null, memos);
  assert.deepEqual([dispute?.kind, dispute?.disputed, pay?.kind, pay?.disputed, pay?.afterDraft], ["respond_to_dispute", false, "pay_creator", true, true]);
  assert.deepEqual(todosOf([item("review_proof")], null).map((t) => [t.afterDraft, t.disputed]), [[false, false]]);
});

test("a row is calm only while it waits on the creator, on time and undisputed; late work says how late", () => {
  const row = (stage: Memo["stage"], extra: Partial<Memo>) => groupsOf([memo("a", stage, extra)], [], "2026-11-08")[0]?.rows[0];
  const seen = (stage: Memo["stage"], extra: Partial<Memo> = {}) => [row(stage, extra)?.calm, row(stage, extra)?.daysLate];
  assert.deepEqual(seen("in_progress", { content_due_on: "2026-11-08" }), [true, 0]); // due today is not late
  assert.deepEqual(seen("in_progress"), [false, 2]);
  assert.deepEqual(seen("in_progress", { work_due_on: "2026-11-07" }), [false, 1]); // the moved date is the one that counts
  assert.deepEqual(seen("memo_sent", { content_due_on: "2026-11-08" }), [true, 0]); // its last day: they can still accept
  assert.deepEqual(seen("memo_sent"), [false, 0]); // too late to accept, though nobody is late: nothing was agreed
  assert.equal(row("memo_sent", {})?.statusKey, "brandDeals.status.expired");
  assert.equal(row("memo_sent", { content_due_on: "2026-11-08" })?.statusKey, "brandDeals.status.reading");
  assert.equal(row("memo_sent", { waiting_on: "brand" })?.statusKey, "brandDeals.status.changeAsked"); // a change of date can be what they asked for
  assert.equal(row("payment", { waiting_on: "brand" })?.yours, true);
  // With today's date not loaded, it says neither that they can accept nor that they cannot.
  assert.equal(groupsOf([memo("a", "memo_sent")], [])[0].rows[0].statusKey, "brandDeals.status.sent");
  assert.equal(row("payment", {})?.yours, false);
  assert.deepEqual(seen("payment"), [true, 0]);
  assert.deepEqual(seen("payment", { waiting_on: "brand" }), [false, 0]); // approved by the clock, before any to-do says so
  assert.deepEqual(seen("payment", { has_open_dispute: true }), [false, 0]);
});

test("Show also offers a campaign whose only business is an offer still to write", () => {
  const items = [item("draft_memo", { memo_id: null, campaign_id: "c-7", campaign_title: "New launch" }), item("review_applications", { memo_id: null, campaign_id: "c-8" })];
  assert.deepEqual(campaignsOf([memo("a", "agreed")], items).map((c) => c.id), ["c-1", "c-7"]);
});
