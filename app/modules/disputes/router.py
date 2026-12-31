"""Dispute endpoints. Either side may raise one; neither side wins one here.

Everything hangs off the payment record, because that is what a dispute is
about. Both parties read the same timeline, including the words the other one
wrote — a one-sided record would be no use to anybody trying to show what
happened, which is the only thing this is for.

There is no endpoint that decides who was right, and there is not going to
be one (D-028).
"""

import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, status
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.errors import ResponseDocs, problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth.dependencies import CurrentAccount, get_now
from app.modules.auth.models.account import Account
from app.modules.deal_memo.dependencies import party_memo
from app.modules.deal_memo.models import DealMemo
from app.modules.disputes import service
from app.modules.disputes.exceptions import NothingToRecord
from app.modules.disputes.models import Dispute
from app.modules.disputes.schemas import (
    DisputeClose,
    DisputeEntryCreate,
    DisputeEventRead,
    DisputeOpen,
    DisputeWithOther,
    to_event_read,
    to_read,
)
from app.modules.payment_status import service as payments
from app.modules.payment_status.exceptions import PaymentRecordNotFound
from app.modules.payment_status.models import PaymentStatus

WRITE_LIMIT = "30 per minute"
READ_LIMIT = "60 per minute"
# A ceiling per day as well as per minute (trust-and-safety.md rule 2, item 58):
# a per-minute limit stops a script, not a person spamming by hand all day.
OPEN_LIMIT = "30 per minute;10 per day"
ENTRY_LIMIT = "30 per minute;50 per day"

# Raising a dispute is a POST that must not fire twice from one tap.
router = APIRouter(
    prefix="/api/v1/deal-memos", tags=["disputes"], route_class=IdempotentRoute
)

MemoId = Annotated[uuid.UUID, Path(description="The memo's id")]

_COMMON_ERRORS: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    403: problem_doc("You are not a party to this deal"),
    404: problem_doc("No such memo, no payment record, or no dispute"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


def _memo_and_payment(
    db: Session, request: Request, memo_id: uuid.UUID, account: Account
) -> tuple[DealMemo, PaymentStatus]:
    """The deal and its payment record, seen from whichever side is asking."""
    memo = party_memo(db, request, memo_id, account)
    payment = payments.get_for_memo(db, memo.id)
    if payment is None:
        raise PaymentRecordNotFound(
            "There is nothing to dispute yet: a payment record opens when "
            "the work is approved."
        )
    return memo, payment


def _rendered(db: Session, dispute: Dispute, today: date) -> DisputeWithOther:
    """This dispute, with the other side's about the same payment, if any."""
    others = [
        one
        for one in service.all_for_payment(db, dispute.payment_status_id, today)
        if one.id != dispute.id
    ]
    entries = service.timelines(db, [dispute, *others])
    shown, *other = [
        to_read(one, service.derive_state(one, today), entries[one.id])
        for one in (dispute, *others)
    ]
    return DisputeWithOther(**shown.model_dump(), other=other[0] if other else None)


@router.post(
    "/{memo_id}/payment/dispute",
    status_code=status.HTTP_201_CREATED,
    response_model=DisputeWithOther,
    summary="Raise a dispute about this payment",
    description=(
        "Either side may raise one, once for each payment, and not while the other "
        "side's is open: a creator saying the money never came, "
        "or a brand saying the work was not what was agreed. Your reason "
        "becomes the first entry on the timeline. The other side has seven "
        "days to put their account on the record, and after thirty days with "
        "nothing agreed it is recorded as unresolved — which is a fact about "
        "the dispute, not a finding about either of you. "
        "NicheConnect TN does not decide who is right."
    ),
    responses={
        **_COMMON_ERRORS,
        409: problem_doc(
            "You raised one on this payment already, or the other side's is open"
        ),
        422: problem_doc("The reason is missing or too short"),
    },
)
@rate_limit(OPEN_LIMIT)
def open_dispute(
    request: Request,
    memo_id: MemoId,
    body: DisputeOpen,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> DisputeWithOther:
    """Raise it. Either party, once each per payment."""
    _, payment = _memo_and_payment(db, request, memo_id, account)
    dispute = service.open_for_payment(
        db, payment.id, opened_by=account.role, reason=body.reason, now=now
    )
    db.commit()
    db.refresh(dispute)
    return _rendered(db, dispute, india_date(now))


@router.get(
    "/{memo_id}/payment/dispute",
    response_model=DisputeWithOther,
    summary="Read the dispute and its timeline",
    description=(
        "Both sides see the same record, including what the other one wrote. "
        "The order entries were made in is usually the only thing two people "
        "afterwards agree on, so it is preserved exactly. When each side has raised "
        "one, the one being argued about now is shown, with the other in `other`."
    ),
    responses=_COMMON_ERRORS,
)
@rate_limit(READ_LIMIT)
def read_dispute(
    request: Request,
    memo_id: MemoId,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> DisputeWithOther:
    """Either party may read it. Nobody else can."""
    _, payment = _memo_and_payment(db, request, memo_id, account)
    today = india_date(now)
    current = service.for_payment_or_404(db, payment.id, today)[0]
    return _rendered(db, current, today)


@router.post(
    "/{memo_id}/payment/dispute/entries",
    status_code=status.HTTP_201_CREATED,
    response_model=DisputeEventRead,
    summary="Put something on the record",
    description=(
        "Add your account of what happened, a link that supports it, or "
        "both. It goes on the dispute being argued about now, unless "
        "`dispute_id` names the other side's or your earlier one. Late entries are accepted, including after the seven days and "
        "after the thirty: a late account is still an account. Nothing can "
        "be added once the dispute is closed. The other side is told, once a "
        "day for entries in a row."
    ),
    responses={
        **_COMMON_ERRORS,
        409: problem_doc("This dispute has already been closed"),
        422: problem_doc("An entry must carry a note, a link, or both"),
    },
)
@rate_limit(ENTRY_LIMIT)
def add_entry(
    request: Request,
    memo_id: MemoId,
    body: DisputeEntryCreate,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> DisputeEventRead:
    """Either party adds to their own record."""
    if body.note is None and body.evidence_url is None:
        raise NothingToRecord()

    _, payment = _memo_and_payment(db, request, memo_id, account)
    dispute = service.to_add_to(db, payment.id, body.dispute_id, india_date(now))
    # The side that did not raise it is answering; the side that did is
    # adding to what they already said.
    kind = "response" if account.role != dispute.opened_by else "evidence"
    event = service.add_entry(
        db,
        dispute,
        actor_role=account.role,
        note=body.note,
        evidence_url=body.evidence_url,
        kind=kind,
        now=now,
    )
    return to_event_read(event)


@router.post(
    "/{memo_id}/payment/dispute/close",
    response_model=DisputeWithOther,
    summary="Record how the dispute ended",
    description=(
        "Only the side that raised it may close it, at any point, including long "
        "after the thirty days; the other side adds an entry instead. That the "
        "money arrived (`resolved_paid`) is the creator's to say, and confirming "
        "the payment says it for them. Most of these end with a phone call, and the record "
        "should be allowed to catch up with what really happened. None of "
        "the outcomes says who was right."
    ),
    responses={
        **_COMMON_ERRORS,
        403: problem_doc(
            "You are not a party to this deal, you did not raise this dispute "
            "(`dispute_not_yours_to_close`), or only the creator can say the money "
            "arrived (`only_the_creator_says_paid`)"
        ),
        409: problem_doc("This dispute has already been closed"),
        422: problem_doc("That is not an outcome we record"),
    },
)
@rate_limit(WRITE_LIMIT)
def close_dispute(
    request: Request,
    memo_id: MemoId,
    body: DisputeClose,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> DisputeWithOther:
    """Whoever raised it may close it."""
    _, payment = _memo_and_payment(db, request, memo_id, account)
    dispute = service.to_close(db, payment.id, account.role, india_date(now))
    service.close(
        db,
        dispute,
        outcome=body.outcome,
        actor_role=account.role,
        note=body.note,
        now=now,
    )
    return _rendered(db, dispute, india_date(now))
