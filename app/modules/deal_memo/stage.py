"""Where a deal stands, and whose move it is (D-076).

The website's deal pass and campaign board show every deal as one of five
stages, Memo sent, Agreed, In progress, Payment, Finished, with the side
whose move it is; a deal agreed with a draft review passes a sixth, Draft
review, between Agreed and In progress (item 27, D-140). Without this the screen would read the memo, its proof
and its payment and work the stage out itself, once per card, and the web
and both apps would each be free to work it out differently.

A stage is never stored. It is worked out from the memo, its proof and its
payment as of `now`, with the same rules the rest of the backend uses:

- approval counts the clock (D-025), through `is_approved`, so a deal whose
  review window ran out is at Payment even before anybody reads its proof;
- a barter deal has no payment, so it is Finished once its work is approved
  (D-026);
- a paid deal is Finished only when the creator confirms the money arrived,
  never when the brand says it sent it (D-027);
- a deal with a draft review is in Draft review from its first draft until
  one is approved, by the brand or by the clock (`draft_rules`).

`draft`, `declined` and `cancelled` sit outside the five: a draft has not
started, and the other two ended without finishing.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.modules.deal_memo.delivery_record import is_approved
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.draft_rules import approved_among, delivery_due_on
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from app.modules.disputes import service as disputes
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.sent_again_reads import (
    ANSWERED,
    NO_ANSWERS_LEFT,
    answered_among,
)

DRAFT = "draft"
MEMO_SENT = "memo_sent"
AGREED = "agreed"
DRAFT_REVIEW = "draft_review"
IN_PROGRESS = "in_progress"
PAYMENT = "payment"
FINISHED = "finished"
DECLINED = "declined"
CANCELLED = "cancelled"
DEAL_STAGES: tuple[str, ...] = (
    DRAFT,
    MEMO_SENT,
    AGREED,
    DRAFT_REVIEW,
    IN_PROGRESS,
    PAYMENT,
    FINISHED,
    DECLINED,
    CANCELLED,
)
# The stages a deal passes through on the way to done, in order; Draft
# review only on a deal agreed with one.
MAIN_STAGES: tuple[str, ...] = (
    MEMO_SENT,
    AGREED,
    DRAFT_REVIEW,
    IN_PROGRESS,
    PAYMENT,
    FINISHED,
)
# Nothing more will happen to a deal at one of these.
ENDED: frozenset[str] = frozenset({FINISHED, DECLINED, CANCELLED})

BRAND = "brand"
CREATOR = "creator"
DEAL_SIDES: tuple[str, ...] = (BRAND, CREATOR)


@dataclass(frozen=True)
class DealStage:
    stage: str
    # The side whose move it is, or None when nobody owes the deal anything.
    waiting_on: str | None
    has_open_dispute: bool
    # The date the work is due by: the agreed one, moved a day for every
    # calendar day the brand held a draft (D-140). Left out of equality
    # so a stage compares as a stage; tests assert it on its own.
    work_due_on: date | None = field(default=None, compare=False)
    # A cancelled paid deal whose proof was approved before it ended, by the
    # brand or by the clock, and whose payment is not yet confirmed: it ended,
    # but money is still owed, so it holds account deletion (D-147).
    money_owed: bool = False
    # The creator says the money marked sent has not arrived (D-249), or that
    # less than agreed did (D-257). It is
    # the brand's to settle, so it does not hold the creator's own deletion.
    # Left out of equality, as `work_due_on` is.
    not_received: bool = field(default=False, compare=False)
    # The agreed date of a payment not yet confirmed as arrived; None before
    # its record opens, and once it is confirmed.
    payment_due_on: date | None = field(default=None, compare=False)
    # The payment record this was read from, for rules that need its dates.
    payment: PaymentStatus | None = field(default=None, compare=False, repr=False)


def _latest(proofs: list[DeliverableProof]) -> DeliverableProof | None:
    return max(proofs, key=lambda proof: (proof.created_at, proof.id), default=None)


def stage_of(
    memo: DealMemo,
    proofs: list[DeliverableProof],
    payment: PaymentStatus | None,
    now: datetime,
    *,
    has_open_dispute: bool = False,
    never_came: str | None = None,
    drafts: Sequence[ContentDraft] = (),
) -> DealStage:
    """The stage of one deal as of `now`. Pure: everything is passed in.

    `drafts` matter only on a deal agreed with a draft review; every other
    caller may leave them out. `never_came`: what `answered_among` says of a
    payment the creator says never came (item 160).
    """

    due_on = delivery_due_on(memo, drafts, now)
    denied = payment is not None and (
        payment.not_received_at is not None or payment.received_less_at is not None
    )
    # An answer to what the creator says puts the next move back with them.
    brands_move = (
        denied
        and payment is not None
        and not (
            never_came == ANSWERED
            if payment.not_received_at
            else payment.brand_has_answered
        )
    )
    pay_by = None
    if payment is not None and payment.confirmed_at is None:
        pay_by = payment.due_on

    def at(stage: str, waiting_on: str | None) -> DealStage:
        return DealStage(
            stage,
            waiting_on,
            has_open_dispute,
            due_on,
            not_received=denied,
            payment_due_on=pay_by,
            payment=payment,
        )

    if memo.status == "draft":
        return at(DRAFT, BRAND)
    if memo.status == "sent":
        return at(MEMO_SENT, CREATOR)
    if memo.status == "change_requested":
        return at(MEMO_SENT, BRAND)
    if memo.status == "declined":
        return at(DECLINED, None)
    if memo.status == "cancelled":
        owed = (
            bool(memo.fee_amount_paise)
            and any(is_approved(memo, proof, proofs, now) for proof in proofs)
            and (payment is None or payment.confirmed_at is None)
        )
        return replace(at(CANCELLED, None), money_owed=owed)

    # Accepted from here on.
    if any(is_approved(memo, proof, proofs, now) for proof in proofs):
        if not memo.fee_amount_paise:
            return at(FINISHED, None)  # barter: nothing to pay (D-026)
        if payment is not None and payment.confirmed_at is not None:
            return at(FINISHED, None)
        if payment is not None and payment.marked_paid_at is not None:
            # Said to be sent; is it there? If the creator says not, the next
            # move is the brand's (D-249), until it has answered three times: then
            # nobody is asked for anything, and only the creator can change it.
            if brands_move and never_came == NO_ANSWERS_LEFT:
                return at(PAYMENT, None)
            return at(PAYMENT, BRAND if brands_move else CREATOR)
        return at(PAYMENT, BRAND)

    if memo.draft_review and approved_among(memo, drafts, now) is None:
        last_draft = max(drafts, key=lambda d: (d.created_at, d.id), default=None)
        if last_draft is None:
            return at(AGREED, CREATOR)
        if last_draft.status == "submitted":
            return at(DRAFT_REVIEW, BRAND)  # inside its answer window
        return at(DRAFT_REVIEW, CREATOR)  # making the changes asked

    latest = _latest(proofs)
    if latest is not None and latest.status == "submitted":
        return at(IN_PROGRESS, BRAND)  # inside the review window
    if latest is not None or memo.work_started_at is not None:
        return at(IN_PROGRESS, CREATOR)  # making it, or making the change
    return at(AGREED, CREATOR)


def stages_for(
    db: Session, memos: list[DealMemo], now: datetime
) -> dict[uuid.UUID, DealStage]:
    """The stage of every memo given, in three queries whatever their number.

    One more reads drafts, only when a memo given has a draft review, and one the
    brand's answers, only when a creator says a payment never came.
    """
    ids = [memo.id for memo in memos]
    if not ids:
        return {}
    proofs: dict[uuid.UUID, list[DeliverableProof]] = defaultdict(list)
    for proof in db.scalars(
        select(DeliverableProof).where(DeliverableProof.deal_memo_id.in_(ids))
    ):
        proofs[proof.deal_memo_id].append(proof)
    payments = {
        payment.deal_memo_id: payment
        for payment in db.scalars(
            select(PaymentStatus).where(PaymentStatus.deal_memo_id.in_(ids))
        )
    }
    disputed = disputes.open_on(
        db, {payment.id for payment in payments.values()}, india_date(now)
    )
    never_came = answered_among(db, payments.values())
    drafts: dict[uuid.UUID, list[ContentDraft]] = defaultdict(list)
    reviewed = [memo.id for memo in memos if memo.draft_review]
    if reviewed:
        for draft in db.scalars(
            select(ContentDraft).where(ContentDraft.deal_memo_id.in_(reviewed))
        ):
            drafts[draft.deal_memo_id].append(draft)
    return {
        memo.id: stage_of(
            memo,
            proofs[memo.id],
            payments.get(memo.id),
            now,
            has_open_dispute=(
                memo.id in payments and payments[memo.id].id in disputed.payments
            ),
            never_came=(
                never_came.get(payments[memo.id].id) if memo.id in payments else None
            ),
            drafts=drafts[memo.id],
        )
        for memo in memos
    }
