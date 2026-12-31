"""A payment confirmed only long after the creator said it never came (D-249).

The day a payment was sent is the brand's own word. When the creator says it
has not arrived and confirms it more than three days after the brand marked it
sent, that day is not believed: the deal counts as paid, never as on time. A
slow transfer that arrives within the three days costs the brand nothing, and
nor does an answer the creator took back before confirming. Only taking it back
does that: "less came" after "never came" changes nothing, or a brand could send
one rupee to clear its name.

A creator who said less than agreed came (D-257), and confirmed the full amount
as late, leaves the day unknown in the same way, unless the brand said when it
sent the rest: then that day stands. One creator's word marks nobody, so such a
payment is left out of the share paid on time rather than counted as late
(`confirmed_late`).

A confirmation taken back and given again within the same three days, with
nothing said in between, was a slip: the first one's day stands (`_settled_on`).
And taking one back never wipes a mark it had already earned.

Confirming clears `not_received_at`, so this reads what the creator said from
the deal's sealed record, which nobody can edit. Written once, here, because
the brand's record, the campaign report and the founders' numbers must never
call the same payment on time in one place and late in another.
"""

import uuid
from datetime import date
from functools import cache

from sqlalchemy import ColumnElement, and_, case, exists, false, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.clock import india_date_sql
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.payment_status.models import SENT_REST, PaymentStatus
from app.modules.payment_status.paid_dates import marked_on_time_sql, rest_sent_late_sql

# A bank transfer can take this long to show, weekends included.
DAYS_TO_ARRIVE = 3
# What the creator said, then the taking back of it.
NEVER_CAME = ("payment_not_received", "payment_not_received_withdrawn")
CONFIRMED_ONCE = "payment_confirmed"
UNDONE = "payment_confirmation_withdrawn"
# What a payment is marked with (`mark_sql`).
LATE = "late"
NO_DAY = "no_day"
LESS_CAME = ("payment_received_less", "payment_received_less_withdrawn")


def confirmed_long_after_denial() -> ColumnElement[bool]:
    """In SQL, for a query that reads `PaymentStatus`. Never null. One the
    creator now says came to less is still denied: some of it came, on a day the
    brand's word cannot date, and they may never confirm the rest. So is one
    confirmed that late and then taken back."""
    return and_(
        or_(_confirmed_late(), PaymentStatus.received_less_at.is_not(None)),
        _last_said(NEVER_CAME) == NEVER_CAME[0],
    )


def confirmed_long_after_less() -> ColumnElement[bool]:
    """The same for "less than agreed", when the brand never said it sent the
    rest, or the creator said that did not settle it. Never both this and
    `confirmed_long_after_denial`, and never null."""
    return and_(
        _confirmed_late(),
        # Not the taking back of "never came", which leaves "less came" said.
        _last_said((NEVER_CAME[0], *LESS_CAME)) == LESS_CAME[0],
        _last_said(NEVER_CAME) != NEVER_CAME[0],
        PaymentStatus.brand_answer.is_distinct_from(SENT_REST),
    )


def confirmed_long_after_undo() -> ColumnElement[bool]:
    """Confirmed, taken back, and confirmed again more than DAYS_TO_ARRIVE after
    that: the money came some time between, unless the brand dated the rest since.
    Within them it was a slip, and costs the brand nothing. Never null."""
    return and_(
        PaymentStatus.confirmed_at.is_not(None),
        exists().where(
            DealRecordEntry.deal_memo_id == PaymentStatus.deal_memo_id,
            DealRecordEntry.kind == UNDONE,
            india_date_sql(PaymentStatus.confirmed_at)
            > india_date_sql(DealRecordEntry.occurred_at) + DAYS_TO_ARRIVE,
            or_(
                PaymentStatus.brand_answer.is_distinct_from(SENT_REST),
                PaymentStatus.brand_answered_at < DealRecordEntry.occurred_at,
            ),
        ),
    )


@cache
def mark_sql() -> ColumnElement[str]:
    """LATE, NO_DAY or an empty string, for each payment. LATE wins (D-249).
    Built once: it never changes, and building it took longer than running it."""
    return case((confirmed_long_after_denial(), LATE), (_day_unknown(), NO_DAY), else_="")


def _day_unknown() -> ColumnElement[bool]:
    """Paid, and neither on time nor late: marked sent on time, but on no day we
    can state for the whole amount, or with the rest sent after the due date.
    Left out of the share paid on time. Never null."""
    return and_(
        PaymentStatus.confirmed_at.is_not(None),
        marked_on_time_sql(),
        or_(
            confirmed_long_after_less(),
            confirmed_long_after_undo(),
            rest_sent_late_sql(),
        ),
    )


def _confirmed_late() -> ColumnElement[bool]:
    """Never null: no day at all is not a late one."""
    return func.coalesce(
        _settled_on() > india_date_sql(PaymentStatus.marked_paid_at) + DAYS_TO_ARRIVE,
        false(),
    )


def _settled_on() -> ColumnElement[date]:
    """The day the creator said it had come. After a slip, the first day they
    said so: taken back, and given again within DAYS_TO_ARRIVE or not yet, with
    no claim made since. Null when they never have."""
    first, undo, since = (aliased(DealRecordEntry) for _ in range(3))
    slipped = (
        select(func.max(first.occurred_at))
        .select_from(undo)
        .join(
            first,
            and_(
                first.deal_memo_id == undo.deal_memo_id,
                first.kind == CONFIRMED_ONCE,
                first.sequence < undo.sequence,
            ),
        )
        .where(
            undo.deal_memo_id == PaymentStatus.deal_memo_id,
            undo.kind == UNDONE,
            or_(
                PaymentStatus.confirmed_at.is_(None),
                india_date_sql(PaymentStatus.confirmed_at)
                <= india_date_sql(undo.occurred_at) + DAYS_TO_ARRIVE,
            ),
            ~exists().where(
                since.deal_memo_id == undo.deal_memo_id,
                since.kind.in_((NEVER_CAME[0], LESS_CAME[0])),
                since.sequence > undo.sequence,
            ),
        )
        .correlate(PaymentStatus)
        .scalar_subquery()
    )
    return india_date_sql(func.coalesce(slipped, PaymentStatus.confirmed_at))


def _last_said(kinds: tuple[str, ...]) -> ColumnElement[str]:
    """The last of these the creator said of the deal, or an empty string."""
    last = (
        select(DealRecordEntry.kind)
        .where(
            DealRecordEntry.deal_memo_id == PaymentStatus.deal_memo_id,
            DealRecordEntry.kind.in_(kinds),
        )
        .order_by(DealRecordEntry.sequence.desc())
        .limit(1)
        .correlate(PaymentStatus)
        .scalar_subquery()
    )
    return func.coalesce(last, "")


def confirmed_late(
    db: Session, payment_ids: set[uuid.UUID]
) -> tuple[set[uuid.UUID], set[uuid.UUID]]:
    """Which of these payments were denied until late, or were denied and now
    said to be less; and which are left out of the share. One query, and no
    payment is in both."""
    if not payment_ids:
        return set(), set()
    rows = db.execute(
        select(PaymentStatus.id, mark_sql()).where(PaymentStatus.id.in_(payment_ids))
    ).tuples()
    marks = {payment_id: mark for payment_id, mark in rows}
    return (
        {payment_id for payment_id, mark in marks.items() if mark == LATE},
        {payment_id for payment_id, mark in marks.items() if mark == NO_DAY},
    )
