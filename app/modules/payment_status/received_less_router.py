"""Less than agreed arrived, and a confirmation taken back (D-257).

The rules are in `received_less`. We never handle this money: these routes
record what each side says.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.errors import ResponseDocs, problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.rate_limit import per_account, shared_rate_limit
from app.db.session import get_db
from app.modules.auth.dependencies import get_now
from app.modules.campaigns.dependencies import CurrentBrandProfile
from app.modules.deal_memo.dependencies import BrandMemo, CreatorMemo
from app.modules.payment_status import received_less
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.router import (
    ANSWER_LIMIT,
    ANSWER_SCOPE,
    disputed,
    payment_or_404,
)
from app.modules.payment_status.schemas import (
    AnswerLessRequest,
    PaymentRead,
    ReceivedLessRequest,
    to_read,
)

router = APIRouter(
    prefix="/api/v1/deal-memos", tags=["payment"], route_class=IdempotentRoute
)

MemoId = Annotated[uuid.UUID, Path(description="The memo's id")]
Db = Annotated[Session, Depends(get_db)]
Now = Annotated[datetime, Depends(get_now)]

_ERRORS: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    403: problem_doc("This account type cannot use this endpoint"),
    404: problem_doc("No such memo, or it is not yours, or it has no payment record"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


def _errors(why: str) -> dict[int | str, dict[str, Any]]:
    return {**_ERRORS, 409: problem_doc(why)}


def _read(db: Session, payment: PaymentStatus, now: datetime) -> PaymentRead:
    today = india_date(now)
    return to_read(payment, today, has_open_dispute=disputed(db, payment, today))


@router.post(
    "/{memo_id}/payment/received-less",
    response_model=PaymentRead,
    summary="Say less than the agreed amount arrived",
    description=(
        "The creator says how much of the payment has reached them in all. "
        "`state` becomes `received_less` until the creator confirms the full "
        "amount or takes this back. Check the bank app first: a screenshot can "
        "be faked. Said again after the brand's answer, it asks the brand again; "
        "said twice before one, it changes nothing."
    ),
    responses=_errors("Already confirmed, not marked as sent yet, or not less"),
)
@shared_rate_limit(ANSWER_LIMIT, scope=ANSWER_SCOPE, key=per_account)
def say_received_less(
    request: Request,
    memo_id: MemoId,
    body: ReceivedLessRequest,
    memo: CreatorMemo,
    db: Db,
    now: Now,
) -> PaymentRead:
    """Only the creator can say how much arrived."""
    payment = payment_or_404(db, memo.id)
    received_less.say_received_less(db, payment, amount_paise=body.amount_paise, now=now)
    return _read(db, payment, now)


@router.delete(
    "/{memo_id}/payment/received-less",
    status_code=204,
    summary="Take back that less arrived",
    description=(
        "Not a confirmation: use `confirm` for that. If the creator said before "
        "that the payment never came, and has not taken that back, it reads as "
        "`not_received` again: `DELETE .../not-received` takes that back too. "
        "Safe to repeat."
    ),
    responses=_ERRORS,
)
@shared_rate_limit(ANSWER_LIMIT, scope=ANSWER_SCOPE, key=per_account)
def take_back_received_less(
    request: Request, memo_id: MemoId, memo: CreatorMemo, db: Db, now: Now
) -> None:
    """Only the creator can take it back."""
    received_less.take_back(db, payment_or_404(db, memo.id), now=now)


@router.post(
    "/{memo_id}/payment/received-less/answer",
    response_model=PaymentRead,
    summary="Answer a creator who says less arrived",
    description=(
        "The brand says it has sent the rest, with its method and reference, or "
        "that it paid in full. Once for each time the creator says it. It never "
        "removes what the creator said."
    ),
    responses={
        **_errors(
            "The creator says nothing unanswered about this payment, or has since "
            "said another amount (`claim_changed`)"
        ),
        422: problem_doc("The answer, method or reference is not usable"),
    },
)
@shared_rate_limit(ANSWER_LIMIT, scope=ANSWER_SCOPE, key=per_account)
def answer_received_less(
    request: Request,
    memo_id: MemoId,
    body: AnswerLessRequest,
    memo: BrandMemo,
    brand: CurrentBrandProfile,
    db: Db,
    now: Now,
) -> PaymentRead:
    """Only the brand can answer."""
    payment = payment_or_404(db, memo.id)
    received_less.answer(
        db,
        payment,
        brand_id=brand.id,
        said=body.answer,
        about_paise=body.received_less_paise,
        method=body.method,
        reference=body.reference,
        now=now,
    )
    return _read(db, payment, now)


@router.delete(
    "/{memo_id}/payment/confirm",
    response_model=PaymentRead,
    summary="Take back a confirmation made by mistake",
    description=(
        "For 24 hours after confirming, and once for each payment, the creator "
        "can take it back. What they last said stands again: that it never came, "
        "or came to less, with any answer the brand gave. If they had said "
        "neither, it reads as sent and unconfirmed. The brand is told."
    ),
    responses=_errors("Not confirmed, more than 24 hours ago, or taken back before"),
)
@shared_rate_limit(ANSWER_LIMIT, scope=ANSWER_SCOPE, key=per_account)
def take_back_confirmation(
    request: Request, memo_id: MemoId, memo: CreatorMemo, db: Db, now: Now
) -> PaymentRead:
    """Only the creator who confirmed can take it back."""
    payment = payment_or_404(db, memo.id)
    received_less.take_back_confirmation(db, payment, now=now)
    return _read(db, payment, now)
