"""A payment confirmed only long after the creator said it never came (D-249).

The day a payment was sent is the brand's own word. When the creator says it
has not arrived and confirms it more than three days after the brand marked it
sent, that day is not believed: the deal counts as paid, never as on time. A
slow transfer that arrives within the three days costs the brand nothing, and
nor does an answer the creator took back before confirming.

Confirming clears `not_received_at`, so this reads what the creator said from
the deal's sealed record, which nobody can edit. Written once, here, because
the brand's record, the campaign report and the founders' numbers must never
call the same payment on time in one place and late in another.
"""

import uuid

from sqlalchemy import ColumnElement, and_, select
from sqlalchemy.orm import Session

from app.core.clock import india_date_sql
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.payment_status.models import PaymentStatus

# A bank transfer can take this long to show, weekends included.
DAYS_TO_ARRIVE = 3


def confirmed_long_after_denial() -> ColumnElement[bool]:
    """In SQL, for a query that reads `PaymentStatus`. Never null."""
    last_answer = (
        select(DealRecordEntry.kind)
        .where(
            DealRecordEntry.deal_memo_id == PaymentStatus.deal_memo_id,
            DealRecordEntry.kind.in_(
                ("payment_not_received", "payment_not_received_withdrawn")
            ),
        )
        .order_by(DealRecordEntry.sequence.desc())
        .limit(1)
        .correlate(PaymentStatus)
        .scalar_subquery()
    )
    return and_(
        PaymentStatus.confirmed_at.is_not(None),
        india_date_sql(PaymentStatus.confirmed_at)
        > india_date_sql(PaymentStatus.marked_paid_at) + DAYS_TO_ARRIVE,
        last_answer.is_not_distinct_from("payment_not_received"),
    )


def among(db: Session, payment_ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """Which of these payments were, in one query."""
    if not payment_ids:
        return set()
    return set(
        db.scalars(
            select(PaymentStatus.id).where(
                PaymentStatus.id.in_(payment_ids), confirmed_long_after_denial()
            )
        )
    )
