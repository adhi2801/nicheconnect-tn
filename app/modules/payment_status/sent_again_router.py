"""A payment the creator says never came, answered (item 160). Rules: `sent_again`."""

from fastapi import APIRouter, Request

from app.core.errors import problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.rate_limit import per_account, shared_rate_limit
from app.modules.deal_memo.dependencies import BrandMemo, CreatorMemo
from app.modules.payment_status import sent_again as service
from app.modules.payment_status.received_less_router import Db, MemoId, Now, errors
from app.modules.payment_status.router import (
    ANSWER_LIMIT,
    ANSWER_SCOPE,
    payment_or_404,
    read_of,
)
from app.modules.payment_status.schemas import PaymentRead, SentAgainRequest

router = APIRouter(
    prefix="/api/v1/deal-memos", tags=["payment"], route_class=IdempotentRoute
)

_NOTHING_TO_ANSWER = (
    "The creator does not say it never came, or it is answered already "
    "(`nothing_to_answer`), answered three times (`no_answers_left`)"
)


@router.post(
    "/{memo_id}/payment/sent-again",
    response_model=PaymentRead,
    summary="Say the money was sent again",
    description=(
        "After the creator says a payment never came, the brand pays again and "
        "records the second payment's own method and reference. Before paying, "
        "check in the bank or UPI app that the first one failed or came back. The "
        "creator is told, and looks again. It settles nothing and changes nothing "
        "in the brand's record: only the creator's confirmation does. Once for "
        "each time the creator says it, three times at most, `bank-says-arrived` "
        "included. NicheConnect TN never receives the money."
    ),
    responses={
        **errors(
            f"{_NOTHING_TO_ANSWER}, a reference already given for this deal "
            "(`same_as_an_earlier_payment`), a UPI reference given for another "
            "creator (`reference_already_used`), or a second UPI payment "
            "with no UPI ID here from before the first (`check_where_to_pay`)"
        ),
        422: problem_doc("The method, reference or `earlier_payment` is not usable"),
    },
)
@shared_rate_limit(ANSWER_LIMIT, scope=ANSWER_SCOPE, key=per_account)
def say_sent_again(
    request: Request,
    memo_id: MemoId,
    body: SentAgainRequest,
    memo: BrandMemo,
    db: Db,
    now: Now,
) -> PaymentRead:
    """Only the brand can say what it sent."""
    payment = payment_or_404(db, memo.id)
    service.sent_again(
        db,
        memo,
        payment,
        method=body.method,
        reference=body.reference,
        earlier_payment=body.earlier_payment,
        reference_checked=body.reference_checked,
        details_checked=body.details_checked,
        now=now,
    )
    return read_of(db, payment, now)


@router.post(
    "/{memo_id}/payment/bank-says-arrived",
    response_model=PaymentRead,
    summary="Say the bank shows the payment arrived",
    description=(
        "The brand's other answer to a payment the creator says never came: its "
        "bank or UPI app shows the payment completed. The creator is told to ask "
        "their own bank with the reference and date. It settles nothing. Not for "
        "cash."
    ),
    responses=errors(f"{_NOTHING_TO_ANSWER}, or paid in cash (`bank_cannot_say`)"),
)
@shared_rate_limit(ANSWER_LIMIT, scope=ANSWER_SCOPE, key=per_account)
def say_bank_says_arrived(
    request: Request, memo_id: MemoId, memo: BrandMemo, db: Db, now: Now
) -> PaymentRead:
    """Only the brand can say what its bank shows."""
    payment = payment_or_404(db, memo.id)
    service.bank_says_arrived(db, memo, payment, now=now)
    return read_of(db, payment, now)


@router.post(
    "/{memo_id}/payment/received-twice",
    response_model=PaymentRead,
    summary="Say both payments came",
    description=(
        "After confirming, a creator whose brand sent the money again can say both "
        "payments arrived. Check the bank app, never a screenshot or a message. "
        "The brand is told and the two settle it directly. Safe to repeat."
    ),
    responses=errors(
        "Not confirmed yet (`payment_not_confirmed`), or the brand never said it sent "
        "the money again (`not_sent_again`)"
    ),
)
@shared_rate_limit(ANSWER_LIMIT, scope=ANSWER_SCOPE, key=per_account)
def say_received_twice(
    request: Request, memo_id: MemoId, memo: CreatorMemo, db: Db, now: Now
) -> PaymentRead:
    """Only the creator can say what reached them."""
    payment = payment_or_404(db, memo.id)
    service.say_received_twice(db, memo, payment, now=now)
    return read_of(db, payment, now)


@router.delete(
    "/{memo_id}/payment/received-twice",
    status_code=204,
    summary="Take back that both payments came",
    description="The payment stays confirmed. Safe to repeat.",
    responses=errors("The same key was sent with another request"),
)
@shared_rate_limit(ANSWER_LIMIT, scope=ANSWER_SCOPE, key=per_account)
def take_back_received_twice(
    request: Request, memo_id: MemoId, memo: CreatorMemo, db: Db, now: Now
) -> None:
    """Only the creator can take it back."""
    service.take_back_received_twice(db, payment_or_404(db, memo.id), now=now)
