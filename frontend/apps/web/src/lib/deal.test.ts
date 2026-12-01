import { strict as assert } from "node:assert";
import { test } from "node:test";
import { feeOf, journeyOf, moveFor, nextKey, shortSeal, type DealMemo } from "./deal.ts";

const memo = (stage: string, over: Partial<DealMemo> = {}) => ({ stage, accepted_at: null, waiting_on: "creator", status: "sent", ...over }) as DealMemo;
const states = (stage: string, over: Partial<DealMemo> = {}) => journeyOf(memo(stage, over)).steps.map((s) => s.state[0]).join("");

test("the journey marks steps done, current and ahead from the API's stage", () => {
  assert.equal(states("memo_sent"), "caaaa");
  assert.equal(states("agreed"), "dcaaa");
  assert.equal(states("in_progress"), "ddcaa");
  assert.equal(states("draft_review"), "ddcaa", "a draft under review is part of the work");
  assert.equal(states("payment"), "dddca");
  assert.equal(states("finished"), "ddddd", "a finished deal has every step done, none current");
  assert.equal(states("draft"), "aaaaa");
  assert.equal(journeyOf(memo("draft")).notSent, true);
});

test("an ended deal stops where it ended, and says how", () => {
  assert.equal(states("declined"), "caaaa");
  assert.equal(journeyOf(memo("declined")).ended, "declined");
  assert.equal(states("cancelled", { accepted_at: "2026-11-01T00:00:00Z" }), "dcaaa", "cancelled after it was agreed");
  assert.equal(states("cancelled"), "caaaa", "cancelled before it was agreed");
  assert.equal(states("a_stage_from_the_future"), "caaaa", "an unknown stage is never shown as finished");
});

test("whose move it is, and the words for what happens next, by role", () => {
  assert.equal(moveFor(memo("in_progress", { waiting_on: "creator" }), "creator"), "yours");
  assert.equal(moveFor(memo("in_progress", { waiting_on: "creator" }), "brand"), "theirs");
  assert.equal(moveFor(memo("finished", { waiting_on: null }), "brand"), "none");
  assert.equal(nextKey(memo("in_progress", { waiting_on: "creator" }), "creator"), "deal.next.inProgress.creator.yours");
  assert.equal(nextKey(memo("payment", { waiting_on: "brand" }), "creator"), "deal.next.payment.creator.theirs");
  assert.equal(nextKey(memo("memo_sent", { waiting_on: "brand", status: "change_requested" }), "brand"), "deal.next.changeRequested.brand");
  assert.equal(nextKey(memo("draft_review", { waiting_on: "brand" }), "brand"), "deal.next.draftReview.brand.yours");
  assert.equal(nextKey(memo("cancelled", { waiting_on: null }), "creator"), "deal.next.cancelled");
});

test("the fee that holds, and a seal shortened for reading", () => {
  assert.equal(feeOf({ agreed_amount_paise: 700_000, fee_amount_paise: 650_000 }), 700_000);
  assert.equal(feeOf({ agreed_amount_paise: null, fee_amount_paise: 650_000 }), 650_000);
  assert.equal(feeOf({ agreed_amount_paise: null, fee_amount_paise: null }), null, "a barter deal has no fee, not ₹0");
  assert.equal(shortSeal("abcdef0123456789abcdef0123456789"), "abcdef01…456789");
  assert.equal(shortSeal(null), null);
});
