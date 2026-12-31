"""Correcting a mistyped payment reference (D-261). The rules are in `corrections`."""

from fastapi import APIRouter, Request

from app.core.errors import problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.rate_limit import per_account, shared_rate_limit
from app.modules.deal_memo.dependencies import BrandMemo
from app.modules.payment_status import corrections
from app.modules.payment_status.received_less_router import Db, MemoId, Now, errors
from app.modules.payment_status.router import (
    ANSWER_LIMIT,
    ANSWER_SCOPE,
    payment_or_404,
    read_of,
)
from app.modules.payment_status.schemas import CorrectReferenceRequest, PaymentRead

router = APIRouter(
    prefix="/api/v1/deal-memos", tags=["payment"], route_class=IdempotentRoute
)


@router.post(
    "/{memo_id}/payment/correct-reference",
    response_model=PaymentRead,
    summary="Correct a mistyped payment reference",
    description=(
        "The brand corrects the method and reference it gave, for the payment or "
        "for the rest, until the creator confirms and three times at most. Both "
        "sides keep seeing what it said before (`corrections`), and the creator is "
        "told. No date, amount or deadline changes, and what the creator says of "
        "the money stands. A UPI reference given before is asked about, as when "
        "marking a payment sent."
    ),
    responses={
        **errors(
            "Already confirmed, not marked as sent yet, no reference for the rest "
            "(`no_rest_to_correct`), the same as before (`correction_changes_nothing`), "
            "corrected three times (`no_corrections_left`), or a UPI reference given "
            "before (`reference_already_used`)"
        ),
        422: problem_doc("The method or reference is not usable"),
    },
)
@shared_rate_limit(ANSWER_LIMIT, scope=ANSWER_SCOPE, key=per_account)
def correct_reference(
    request: Request,
    memo_id: MemoId,
    body: CorrectReferenceRequest,
    memo: BrandMemo,
    db: Db,
    now: Now,
) -> PaymentRead:
    """Only the brand can correct what it said."""
    payment = payment_or_404(db, memo.id)
    corrections.correct(
        db,
        payment,
        part=body.part,
        method=body.method,
        reference=body.reference,
        reference_checked=body.reference_checked,
        now=now,
    )
    return read_of(db, payment, now)
