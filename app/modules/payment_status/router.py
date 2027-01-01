"""Payment endpoints: the brand says it paid, the creator says it arrived.

The handshake is deliberately two-sided and asymmetric, because the two
statements are different in kind. "I sent it" is a claim only the brand can
make; "it arrived" is a fact only the creator can confirm. Neither side can
make the other's statement, and the record shows which of the two has
happened (security.md section 2).

NicheConnect TN never receives or holds this money. These endpoints record
what the two sides say happened.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.errors import ResponseDocs, problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.rate_limit import per_account, rate_limit, shared_rate_limit
from app.db.session import get_db
from app.modules.auth.dependencies import CurrentAccount, LimitedSince, get_now
from app.modules.deal_memo.dependencies import (
    BrandMemo,
    CreatorMemo,
    party_memo,
)
from app.modules.disputes import service as disputes
from app.modules.payment_status import corrections, same_reference, service
from app.modules.payment_status.exceptions import PaymentRecordNotFound
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.schemas import MarkPaidRequest, PaymentRead, to_read
from app.modules.payment_status.sent_again_reads import for_payments

WRITE_LIMIT = "30 per minute"
# Each answer, and each one taken back, is sealed on the deal for good (D-249),
# so nobody may add them all day. One count for both.
ANSWER_LIMIT = "30 per minute;40 per day"
ANSWER_SCOPE = "payment-answers"
READ_LIMIT = "60 per minute"

# route_class: marking a payment is exactly what backend.md section 2 means
# by a POST that must accept an Idempotency-Key. A creator's phone losing
# signal mid-request must never turn one payment into two records.
router = APIRouter(
    prefix="/api/v1/deal-memos", tags=["payment"], route_class=IdempotentRoute
)

MemoId = Annotated[uuid.UUID, Path(description="The memo's id")]

_COMMON_ERRORS: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    403: problem_doc("This account type cannot use this endpoint"),
    404: problem_doc("No such memo, or it is not yours, or it has no payment record"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


def read_of(
    db: Session,
    payment: PaymentStatus,
    now: datetime,
    *,
    limited_since: datetime | None = None,
) -> PaymentRead:
    """One payment as its two sides read it. Only the reading route can be
    reached by a limited sign-in, so only it says when that began."""
    today = india_date(now)
    disputed = disputes.open_on(db, {payment.id}, today)
    answers = for_payments(db, [payment])
    return to_read(
        payment,
        today,
        has_open_dispute=payment.id in disputed.payments,
        creator_disputes=payment.id in disputed.by_creator,
        same_reference=same_reference.on_payments(
            db, [payment], answers=answers, limited_since=limited_since
        ).get(payment.id),
        corrections=corrections.for_payments(db, [payment]).get(payment.id, []),
        sent_again=answers.get(payment.id, []),
    )


def payment_or_404(db: Session, memo_id: uuid.UUID) -> PaymentStatus:
    payment = service.get_for_memo(db, memo_id)
    if payment is None:
        raise PaymentRecordNotFound(
            "A payment record is opened when the work is approved. "
            "This deal has no approved work yet, or it is a barter deal."
        )
    return payment


@router.get(
    "/{memo_id}/payment",
    response_model=PaymentRead,
    summary="Read the payment record for a deal",
    description=(
        "Both sides of a deal see the same record: what is owed, by when, "
        "what the brand says it sent and whether the creator confirmed it "
        "arrived. `state` is worked out from the dates, so it is never stale."
    ),
    responses=_COMMON_ERRORS,
)
@rate_limit(READ_LIMIT)
def read_payment(
    request: Request,
    memo_id: MemoId,
    account: CurrentAccount,
    limited_since: LimitedSince,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> PaymentRead:
    """Either party may read it. Nobody else can."""
    memo = party_memo(db, request, memo_id, account)
    payment = payment_or_404(db, memo.id)
    return read_of(db, payment, now, limited_since=limited_since)


@router.post(
    "/{memo_id}/payment/mark-paid",
    response_model=PaymentRead,
    summary="Mark this payment as sent",
    description=(
        "The brand records that it has paid the creator directly, and how. "
        "NicheConnect TN never handles the money; this is the record of it. "
        "Only the brand on the deal can do this, and only once. A UPI reference "
        "the brand already gave for another creator's payment is asked about first "
        "(`reference_already_used`); `reference_checked` sends it anyway."
    ),
    responses={
        **_COMMON_ERRORS,
        409: problem_doc(
            "This payment is already marked as sent, or its UPI reference was given "
            "for another creator's payment (`reference_already_used`)"
        ),
        422: problem_doc("The method or reference is not usable"),
    },
)
@rate_limit(WRITE_LIMIT)
def mark_paid(
    request: Request,
    memo_id: MemoId,
    body: MarkPaidRequest,
    memo: BrandMemo,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> PaymentRead:
    """Only the brand can say it sent the money."""
    payment = payment_or_404(db, memo.id)
    service.mark_paid(
        db,
        payment,
        method=body.method,
        reference=body.reference,
        reference_checked=body.reference_checked,
        now=now,
    )
    return read_of(db, payment, now)


@router.post(
    "/{memo_id}/payment/confirm",
    response_model=PaymentRead,
    summary="Confirm the payment arrived",
    description=(
        "The creator confirms the full amount reached them. Check the bank app "
        "first: a screenshot can be faked. It can be taken back once, within 24 "
        "hours (`DELETE`, the same path): what you last said of the money, "
        "that it never came or came to less, then stands again. A dispute you raised "
        "about it ends as paid. Only the creator on "
        "the deal can do this, and only after the brand has marked it sent."
    ),
    responses={
        **_COMMON_ERRORS,
        409: problem_doc("Already confirmed, or the brand has not marked it as sent yet"),
    },
)
@rate_limit(WRITE_LIMIT)
def confirm_received(
    request: Request,
    memo_id: MemoId,
    memo: CreatorMemo,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> PaymentRead:
    """Only the creator can say the money arrived."""
    payment = payment_or_404(db, memo.id)
    service.confirm_received(db, payment, now=now)
    return read_of(db, payment, now)


@router.post(
    "/{memo_id}/payment/not-received",
    response_model=PaymentRead,
    summary="Say the payment has not arrived",
    description=(
        "The creator says the money the brand marked as sent has not reached "
        "them. `state` becomes `not_received` and stays so until the creator "
        "confirms the payment or takes this back; nothing the brand does ends "
        "it. It needs no dispute. It is what the creator says, not a finding "
        "about the brand. Saying it twice changes nothing, but after the brand has "
        "answered it is said anew, and the brand is asked again."
    ),
    responses={
        **_COMMON_ERRORS,
        409: problem_doc("Already confirmed, or the brand has not marked it as sent yet"),
    },
)
@shared_rate_limit(ANSWER_LIMIT, scope=ANSWER_SCOPE, key=per_account)
def say_not_received(
    request: Request,
    memo_id: MemoId,
    memo: CreatorMemo,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> PaymentRead:
    """Only the creator can say the money has not arrived."""
    payment = payment_or_404(db, memo.id)
    service.say_not_received(db, payment, now=now)
    return read_of(db, payment, now)


@router.delete(
    "/{memo_id}/payment/not-received",
    status_code=204,
    summary="Take back that the payment has not arrived",
    description=(
        "The creator no longer says the money has not arrived. This is not a "
        "confirmation: use `confirm` for that. Safe to repeat."
    ),
    responses=_COMMON_ERRORS,
)
@shared_rate_limit(ANSWER_LIMIT, scope=ANSWER_SCOPE, key=per_account)
def take_back_not_received(
    request: Request,
    memo_id: MemoId,
    memo: CreatorMemo,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> None:
    """Only the creator can take it back."""
    service.take_back_not_received(db, payment_or_404(db, memo.id), now=now)
