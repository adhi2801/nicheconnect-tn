"""Reading the brand's answers to "it never came" (item 160).

Apart from `sent_again`, whose rules need the whole payment service: the deal's
stage and the to-do lists read these, and that service reads the stage.
"""

import uuid
from collections.abc import Iterable

from sqlalchemy import ColumnElement, exists, or_, select
from sqlalchemy.orm import Session

from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.sent_again_models import (
    MAX_ANSWERS,
    SENT_AGAIN,
    PaymentSentAgain,
)

ANSWERED, NO_ANSWERS_LEFT = "answered", "no_answers_left"


def answered_sql() -> ColumnElement[bool]:
    """Whether the brand has answered what the creator says now. Never null."""
    return exists().where(
        PaymentSentAgain.payment_id == PaymentStatus.id,
        PaymentSentAgain.answered_at >= PaymentStatus.not_received_at,
    )


def sent_again_sql() -> ColumnElement[bool]:
    """Whether it answered that by paying again, rather than asking the bank."""
    return exists().where(
        PaymentSentAgain.payment_id == PaymentStatus.id,
        PaymentSentAgain.answered_at >= PaymentStatus.not_received_at,
        PaymentSentAgain.answer == SENT_AGAIN,
    )


def no_answers_left_sql() -> ColumnElement[bool]:
    return exists().where(
        PaymentSentAgain.payment_id == PaymentStatus.id,
        PaymentSentAgain.number == MAX_ANSWERS,
    )


def answered_among(
    db: Session, payments: Iterable[PaymentStatus]
) -> dict[uuid.UUID, str]:
    """Whose "it never came" the brand has answered (ANSWERED), or can answer no
    more (NO_ANSWERS_LEFT). One query however many, none when no creator says it."""
    denied = [p.id for p in payments if p.not_received_at is not None]
    if not denied:
        return {}
    rows = db.execute(
        select(PaymentStatus.id, answered_sql()).where(
            PaymentStatus.id.in_(denied), or_(answered_sql(), no_answers_left_sql())
        )
    ).tuples()
    return {
        payment_id: ANSWERED if answered else NO_ANSWERS_LEFT
        for payment_id, answered in rows
    }


def for_payments(
    db: Session, payments: Iterable[PaymentStatus]
) -> dict[uuid.UUID, list[PaymentSentAgain]]:
    """The brand's answers on each payment, oldest first; a payment with none is
    left out. One query however many, none before one is marked."""
    marked = [p.id for p in payments if p.marked_paid_at is not None]
    if not marked:
        return {}
    found: dict[uuid.UUID, list[PaymentSentAgain]] = {}
    for row in db.scalars(
        select(PaymentSentAgain)
        .where(PaymentSentAgain.payment_id.in_(marked))
        .order_by(PaymentSentAgain.payment_id, PaymentSentAgain.number)
    ):
        found.setdefault(row.payment_id, []).append(row)
    return found
