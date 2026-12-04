import { strict as assert } from "node:assert";
import { test } from "node:test";
import { campaignsOf, figuresOf, groupsOf, pipelineOf, stepOf } from "./deal-list.ts";
import type { Memo, Payment } from "./deals.ts";

const memo = (id: string, stage: string, over: Partial<Memo> = {}) => ({ id, stage, waiting_on: "creator", updated_at: "2026-11-01T00:00:00Z", fee_amount_paise: 500_000, agreed_amount_paise: null, work_due_on: null, content_due_on: null, accepted_at: null, campaign_title: "Launch", ...over }) as Memo;
const payment = (memoId: string, state: string, due_on: string) => ({ deal_memo_id: memoId, state, due_on }) as Payment;
const none = new Map<string, Payment>();
const ids = (memos: Memo[]) => memos.map((m) => m.id);

test("each deal sits at its current step; a draft under review is in progress; ended deals are off the pipeline", () => {
  assert.equal(stepOf(memo("a", "memo_sent")), "memo_sent");
  assert.equal(stepOf(memo("a", "draft_review")), "in_progress");
  assert.equal(stepOf(memo("a", "finished")), "finished");
  assert.equal(stepOf(memo("a", "draft")), "draft");
  assert.equal(stepOf(memo("a", "declined")), null);
  assert.equal(stepOf(memo("a", "cancelled", { accepted_at: "x" })), null);
});

test("the pipeline counts each stage and the reader's moves; a brand's drafts are a stage only when there are some", () => {
  const memos = [memo("d", "draft", { waiting_on: "brand" }), memo("i1", "in_progress", { waiting_on: "brand" }), memo("i2", "in_progress"), memo("f", "finished", { waiting_on: null }), memo("x", "declined", { waiting_on: null })];
  const brand = pipelineOf(memos, "brand");
  assert.deepEqual(brand.map((c) => c.step), ["draft", "memo_sent", "agreed", "in_progress", "payment", "finished"]);
  assert.deepEqual(brand.find((c) => c.step === "in_progress"), { step: "in_progress", count: 2, yours: 1 });
  assert.deepEqual(brand.find((c) => c.step === "draft"), { step: "draft", count: 1, yours: 1 });
  assert.equal(brand.reduce((n, c) => n + c.count, 0), 4, "the declined deal is not on the pipeline");
  // The badges add up to the "Need you" figure.
  assert.equal(brand.reduce((n, c) => n + c.yours, 0), figuresOf(memos, "brand").yours);
  assert.deepEqual(pipelineOf(memos.filter((m) => m.stage !== "draft"), "creator").map((c) => c.step), ["memo_sent", "agreed", "in_progress", "payment", "finished"]);
});

test("the list: the reader's moves, then the other side's, then finished; nearest date first, undated last, then newest", () => {
  const payments = new Map([["p-owed", payment("p-owed", "late", "2026-11-28")], ["p-marked", payment("p-marked", "paid", "2026-11-01")]]);
  const memos = [
    memo("far", "in_progress", { work_due_on: "2026-12-20" }),
    memo("undated-old", "memo_sent", { updated_at: "2026-10-01T00:00:00Z" }),
    memo("undated-new", "memo_sent", { updated_at: "2026-11-20T00:00:00Z" }),
    memo("p-owed", "payment", { waiting_on: "brand" }),
    memo("p-marked", "payment"), // marked paid: the creator confirms, with no date against it
    memo("near", "agreed", { work_due_on: "2026-12-05" }),
    memo("brand-review", "in_progress", { waiting_on: "brand", work_due_on: "2026-11-01" }), // with the brand: no work date counts
    memo("f-old", "finished", { waiting_on: null, updated_at: "2026-10-01T00:00:00Z" }),
    memo("f-new", "finished", { waiting_on: null, updated_at: "2026-11-25T00:00:00Z" }),
    memo("gone", "cancelled", { waiting_on: null }),
  ];
  const groups = groupsOf(memos, "creator", payments);
  assert.deepEqual(groups.map((g) => g.key), ["yours", "theirs", "finished"]);
  assert.deepEqual(ids(groups[0]!.memos), ["near", "far", "undated-new", "p-marked", "undated-old"]);
  assert.deepEqual(ids(groups[1]!.memos), ["p-owed", "brand-review"]);
  assert.deepEqual(ids(groups[2]!.memos), ["f-new", "f-old"]);
  assert.deepEqual(groupsOf([memo("gone", "declined", { waiting_on: null })], "creator", none), [], "nothing open: no groups");
});

test("the figures: moves on each side, and the open value counts deals still going, never a draft or a barter as ₹0", () => {
  const memos = [memo("a", "in_progress"), memo("b", "payment", { waiting_on: "brand", agreed_amount_paise: 300_000 }), memo("d", "draft", { waiting_on: "brand", fee_amount_paise: 900_000 }), memo("f", "finished", { waiting_on: null }), memo("x", "declined", { waiting_on: null })];
  assert.deepEqual(figuresOf(memos, "creator"), { yours: 1, theirs: 2, value: 800_000 });
  assert.deepEqual(figuresOf(memos, "brand"), { yours: 2, theirs: 1, value: 800_000 }, "the brand's unsent draft needs it, but is not open value");
  assert.equal(figuresOf([memo("t", "agreed", { fee_amount_paise: null })], "creator").value, null, "barter only: no sum to show");
  assert.equal(figuresOf([memo("t", "agreed", { fee_amount_paise: null }), memo("u", "agreed")], "creator").value, 500_000);
  assert.equal(figuresOf([memo("f", "finished", { waiting_on: null })], "creator").value, 0, "nothing open: nothing in motion");
});

test("a brand's campaigns group its deals by title", () => {
  const groups = campaignsOf([memo("a", "agreed"), memo("b", "agreed", { campaign_title: "Diwali" }), memo("c", "finished")]);
  assert.deepEqual(groups.map((g) => [g.title, ids(g.memos)]), [["Launch", ["a", "c"]], ["Diwali", ["b"]]]);
});
