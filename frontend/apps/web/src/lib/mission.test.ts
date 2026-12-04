import { strict as assert } from "node:assert";
import { test } from "node:test";
import type { DealMemo, DealPayment, DealProof, DealRecord } from "./deal.ts";
import { actionKey, countdown, dueFor, isLate, missionOf } from "./mission.ts";

const memo = (stage: string, over: Partial<DealMemo> = {}) => ({ stage, status: "accepted", waiting_on: "creator", sent_at: "2026-11-01T00:00:00Z", accepted_at: null, work_due_on: null, content_due_on: null, fee_amount_paise: 500_000, agreed_amount_paise: null, draft_review: false, ...over }) as DealMemo;
const marks = (m: ReturnType<typeof missionOf>) => m.checkpoints.map((c) => c.state[0]).join("");
const proof = (status: string, over: Partial<DealProof> = {}) => ({ status, created_at: "2026-11-10T00:00:00Z", approved_at: status === "approved" ? "2026-11-12T00:00:00Z" : null, ...over }) as DealProof;
const intact = { intact: true } as DealRecord;
const pay = (state: string, due_on = "2026-12-09") => ({ state, due_on }) as DealPayment;

test("each checkpoint is done only when the API says it happened", () => {
  assert.equal(marks(missionOf({ memo: memo("memo_sent") })), "dcaaaa");
  assert.equal(marks(missionOf({ memo: memo("agreed", { accepted_at: "2026-11-02T00:00:00Z" }) })), "ddcaaa");
  assert.equal(marks(missionOf({ memo: memo("in_progress", { accepted_at: "x", waiting_on: "brand" }), proofs: [proof("submitted")] })), "dddcaa", "work sent, not yet approved");
  assert.equal(marks(missionOf({ memo: memo("payment", { accepted_at: "x" }), proofs: [proof("approved")], payment: pay("paid") })), "ddddca", "marked paid is not confirmed");
  assert.equal(marks(missionOf({ memo: memo("finished", { accepted_at: "x" }), record: intact })), "dddddd");
});

test("work sent back for changes is to be sent again, not counted as submitted", () => {
  const sentBack = missionOf({ memo: memo("in_progress", { accepted_at: "x" }), proofs: [proof("submitted", { created_at: "2026-11-09T00:00:00Z" }), proof("revision_requested", { created_at: "2026-11-11T00:00:00Z" })] });
  assert.equal(marks(sentBack), "ddcaaa");
  assert.equal(sentBack.current, "submitted");
  // Sent again after that: the latest submission counts.
  const resent = missionOf({ memo: memo("in_progress", { accepted_at: "x", waiting_on: "brand" }), proofs: [proof("revision_requested", { created_at: "2026-11-11T00:00:00Z" }), proof("submitted", { created_at: "2026-11-13T00:00:00Z" })] });
  assert.equal(marks(resent), "dddcaa");
  assert.equal(resent.checkpoints[2]?.on, "2026-11-13T00:00:00Z");
});

test("a record is sealed only once it has been read and holds together: unread or broken is never sealed", () => {
  const broken = missionOf({ memo: memo("finished", { accepted_at: "x" }), record: { intact: false } as DealRecord });
  assert.equal(broken.checkpoints.at(-1)?.state, "current");
  const unread = missionOf({ memo: memo("finished", { accepted_at: "x" }) }); // still loading, or the read failed
  assert.equal(marks(unread), "dddddc");
  assert.equal(unread.current, "sealed");
});

test("a barter deal has no payment checkpoint, and never shows a payment as confirmed", () => {
  const finished = missionOf({ memo: memo("finished", { accepted_at: "x", fee_amount_paise: null }), record: intact });
  assert.equal(finished.barter, true);
  assert.deepEqual(finished.checkpoints.map((c) => c.key), ["memoSent", "agreed", "submitted", "approved", "sealed"]);
  assert.equal(marks(finished), "ddddd");
  assert.equal(finished.progress, 1);
  // A counter-offer that agreed a fee makes it a paid deal, whatever the first memo said.
  assert.equal(missionOf({ memo: memo("agreed", { fee_amount_paise: null, agreed_amount_paise: 300_000 }) }).barter, false);
});

test("progress counts what is done; the dates come from the API", () => {
  const m = missionOf({ memo: memo("in_progress", { accepted_at: "2026-11-02T00:00:00Z", waiting_on: "brand" }), proofs: [proof("submitted")] });
  assert.equal(m.progress, 3 / 6);
  assert.equal(m.current, "approved");
  assert.equal(m.checkpoints[1]?.on, "2026-11-02T00:00:00Z");
  assert.equal(m.checkpoints[2]?.on, "2026-11-10T00:00:00Z");
});

test("a brand's unsent memo has nothing done; an ended deal has no objective; a draft cancelled unsent was never sent", () => {
  assert.equal(marks(missionOf({ memo: memo("draft", { sent_at: null }) })), "caaaaa");
  const declined = missionOf({ memo: memo("declined", { waiting_on: null }) });
  assert.equal(declined.ended, "declined");
  assert.equal(declined.current, null);
  assert.ok(!declined.checkpoints.some((c) => c.state === "current"));
  assert.equal(marks(missionOf({ memo: memo("cancelled", { sent_at: null, waiting_on: null }) })), "aaaaaa");
  assert.equal(marks(missionOf({ memo: memo("cancelled", { waiting_on: null }) })), "daaaaa");
  assert.equal(marks(missionOf({ memo: memo("cancelled", { accepted_at: "x", waiting_on: null }), proofs: [proof("approved")] })), "ddaaaa");
});

test("a mission reads in order: a later checkpoint is never ticked before an earlier one", () => {
  const m = missionOf({ memo: memo("memo_sent", { status: "sent" }), proofs: [proof("approved")] });
  assert.equal(marks(m), "dcaaaa");
  assert.equal(m.current, "agreed");
  // Within what the stage allows, too: a memo agreed but (by the facts) never sent shows neither ticked.
  assert.equal(marks(missionOf({ memo: memo("cancelled", { sent_at: null, accepted_at: "x", waiting_on: null }) })), "aaaaaa");
});

test("a mission never runs past the deal's stage, whatever the other reads say", () => {
  // Work approved on a deal the API still has in progress: the stage wins, so the objective stays the approval, not the payment.
  const m = missionOf({ memo: memo("in_progress", { accepted_at: "x", waiting_on: "brand" }), proofs: [proof("approved")] });
  assert.equal(marks(m), "dddcaa");
  assert.equal(m.current, "approved");
  assert.equal(marks(missionOf({ memo: memo("draft_review", { accepted_at: "x", waiting_on: "brand" }), proofs: [proof("approved")] })), "dddcaa");
  assert.equal(marks(missionOf({ memo: memo("agreed", { accepted_at: "x" }), proofs: [proof("submitted")] })), "ddcaaa");
  // A payment confirmed before the memo list caught up: the memo still says payment, so the payment is not shown as confirmed yet.
  assert.equal(marks(missionOf({ memo: memo("payment", { accepted_at: "x" }), payment: { state: "confirmed", confirmed_at: "2026-11-20T00:00:00Z" } as DealPayment })), "ddddca");
  assert.equal(marks(missionOf({ memo: memo("some_new_stage", { accepted_at: "x" }), proofs: [proof("approved")] })), "dcaaaa", "a stage this client does not know is never shown as further along");
});

test("the one action shows only when it is the reader's move, and fits the step", () => {
  assert.equal(actionKey(memo("memo_sent", { status: "sent", waiting_on: "creator" }), "creator"), "mission.action.reviewAgree");
  assert.equal(actionKey(memo("memo_sent", { status: "sent", waiting_on: "creator" }), "brand"), null);
  assert.equal(actionKey(memo("memo_sent", { status: "change_requested", waiting_on: "brand" }), "brand"), "mission.action.sendAgain");
  assert.equal(actionKey(memo("memo_sent", { status: "change_requested", waiting_on: "brand" }), "creator"), null);
  assert.equal(actionKey(memo("in_progress", { waiting_on: "brand" }), "creator"), null, "not the reader's move: nothing to press");
  assert.equal(actionKey(memo("in_progress", { waiting_on: "brand" }), "brand"), "mission.action.reviewWork");
  assert.equal(actionKey(memo("agreed", { waiting_on: "creator" }), "creator"), "mission.action.sendWork");
  assert.equal(actionKey(memo("agreed", { waiting_on: "creator", draft_review: true }), "creator"), "mission.action.sendDraft");
  assert.equal(actionKey(memo("draft_review", { waiting_on: "creator" }), "creator"), "mission.action.sendDraft");
  assert.equal(actionKey(memo("draft_review", { waiting_on: "brand" }), "brand"), "mission.action.reviewDraft");
  assert.equal(actionKey(memo("payment", { waiting_on: "brand" }), "brand"), "mission.action.markPaid");
  assert.equal(actionKey(memo("payment", { waiting_on: "creator" }), "creator"), "mission.action.confirmPaid");
  assert.equal(actionKey(memo("finished", { waiting_on: null }), "creator"), null);
});

test("the countdown is to the work while the creator owes it, to the payment while the money is owed, and otherwise to nothing", () => {
  assert.equal(dueFor(memo("in_progress", { work_due_on: "2026-12-05", content_due_on: "2026-12-01" }), null), "2026-12-05");
  assert.equal(dueFor(memo("agreed", { content_due_on: "2026-12-01" }), null), "2026-12-01", "no work date: the content date");
  assert.equal(dueFor(memo("draft_review", { work_due_on: "2026-12-05" }), null), "2026-12-05");
  assert.equal(dueFor(memo("in_progress", { waiting_on: "brand", work_due_on: "2026-11-25" }), null), null, "the work is with the brand");
  assert.equal(dueFor(memo("payment"), pay("due")), "2026-12-09");
  assert.equal(dueFor(memo("payment"), pay("late")), "2026-12-09");
  assert.equal(dueFor(memo("payment"), pay("paid")), null, "marked paid: late for nobody");
  assert.equal(dueFor(memo("payment"), pay("unconfirmed")), null);
  assert.equal(dueFor(memo("payment"), null), null);
  assert.equal(dueFor(memo("memo_sent"), null), null);
});

test("the countdown's words", () => {
  assert.deepEqual(countdown("2026-12-06", "2026-12-03"), { key: "days", days: 3 });
  assert.deepEqual(countdown("2026-12-04", "2026-12-03"), { key: "tomorrow", days: 1 });
  assert.deepEqual(countdown("2026-12-03", "2026-12-03"), { key: "today", days: 0 });
  assert.deepEqual(countdown("2026-12-01", "2026-12-03"), { key: "late", days: 2 });
  assert.deepEqual(countdown("2026-12-02", "2026-12-03"), { key: "lateOne", days: 1 });
  assert.equal(isLate(countdown("2026-12-02", "2026-12-03")), true);
  assert.equal(isLate(countdown("2026-12-03", "2026-12-03")), false);
});
