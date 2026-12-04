import { test } from "node:test";
import assert from "node:assert/strict";
import { amountOf, moveOf, paymentPill, type Memo, type Payment } from "./deals.ts";

const memo = (id: string, extra: Partial<Memo> = {}): Memo => ({ id, stage: "in_progress", waiting_on: "creator", content_due_on: "2026-11-10", updated_at: "2026-10-20T10:00:00Z", fee_amount_paise: 500_000, agreed_amount_paise: null, has_open_dispute: false, ...extra } as Memo);

test("whose move it is, from the API's waiting_on", () => {
  assert.equal(moveOf(memo("a", { waiting_on: "creator" }), "creator"), "yours");
  assert.equal(moveOf(memo("a", { waiting_on: "brand" }), "creator"), "theirs");
  assert.equal(moveOf(memo("a", { waiting_on: null }), "creator"), "ended");
  assert.equal(moveOf(memo("a", { waiting_on: "brand" }), "brand"), "yours");
});

test("the figure is what was agreed once there is an agreement", () => {
  assert.equal(amountOf(memo("a", { fee_amount_paise: 500_000, agreed_amount_paise: 450_000 })), 450_000);
  assert.equal(amountOf(memo("a", { fee_amount_paise: 500_000, agreed_amount_paise: null })), 500_000);
});

test("each payment state says who did what, in the right colour", () => {
  const day = (iso: string) => iso;
  const pill = (state: Payment["state"], days = 0) => paymentPill({ state, due_on: "2026-11-02", days_overdue: days }, day);
  assert.deepEqual(pill("due"), { tone: "neutral", key: "deals.payments.state.due", vars: { date: "2026-11-02" } });
  assert.equal(pill("late", 1).key, "deals.payments.state.late.one");
  assert.deepEqual(pill("late", 4), { tone: "bad", key: "deals.payments.state.late.other", vars: { days: 4 } });
  assert.equal(pill("unpaid", 12).tone, "bad");
  assert.equal(pill("paid").tone, "warn");
  assert.equal(pill("unconfirmed").key, "deals.payments.state.unconfirmed");
  assert.equal(pill("confirmed").tone, "ok");
});

