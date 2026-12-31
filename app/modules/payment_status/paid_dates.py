"""The day the whole amount was sent, by the brand's own word (D-257).

Written once, here, so the brand's record, the campaign report and the
founders' numbers never date the same payment differently. A brand that says it
sent the rest later dates the payment by that, not by the first part.
"""

from datetime import date, datetime

from sqlalchemy import ColumnElement, and_, case

from app.core.clock import india_date, india_date_sql
from app.modules.payment_status.models import SENT_REST, PaymentStatus


def sent_in_full_on(payment: PaymentStatus) -> date:
    """The Tamil Nadu date. Only for a payment marked sent."""
    sent: datetime | None = payment.marked_paid_at
    if payment.brand_answer == SENT_REST:
        sent = payment.brand_answered_at
    if sent is None:
        raise ValueError("Only a payment marked as sent has a paid date")
    return india_date(sent)


def marked_on_time(payment: PaymentStatus) -> bool:
    """The brand's own first date, whatever came after it."""
    if payment.marked_paid_at is None:
        raise ValueError("Only a payment marked as sent has a paid date")
    return india_date(payment.marked_paid_at) <= payment.due_on


def marked_on_time_sql() -> ColumnElement[bool]:
    return india_date_sql(PaymentStatus.marked_paid_at) <= PaymentStatus.due_on


def rest_sent_late(payment: PaymentStatus) -> bool:
    """Marked sent on time, and the rest sent after the due date. No late mark
    until the accountant says how tax and bank charges must read, or a brand
    that makes it up fares worse than one that denies it: a number of its own
    (Adhi, 31 December 2026)."""
    return (
        payment.marked_paid_at is not None
        and payment.brand_answer == SENT_REST
        and marked_on_time(payment)
        and sent_in_full_on(payment) > payment.due_on
    )


def rest_sent_late_sql() -> ColumnElement[bool]:
    """The same in SQL. Never null for a payment marked sent."""
    return and_(
        PaymentStatus.brand_answer.is_not_distinct_from(SENT_REST),
        marked_on_time_sql(),
        sent_in_full_on_sql() > PaymentStatus.due_on,
    )


def sent_in_full_on_sql() -> ColumnElement[date]:
    """The same in SQL, for a query that reads `PaymentStatus`."""
    return case(
        (
            PaymentStatus.brand_answer == SENT_REST,
            india_date_sql(PaymentStatus.brand_answered_at),
        ),
        else_=india_date_sql(PaymentStatus.marked_paid_at),
    )
