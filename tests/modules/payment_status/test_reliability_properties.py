"""No brand can improve its own payment record by what it says (D-027, D-249).

Every mix of deals, then any the brand likes of the things it can do alone, on
one day: mark payments sent, answer that it sent the rest or paid in full, and
argue. Only a creator's word, or paying in time, may ever make it read better.
"""

import copy
import uuid
from datetime import UTC, date, datetime, time, timedelta

from hypothesis import given
from hypothesis import strategies as st

from app.modules.payment_status.models import PAID_IN_FULL, SENT_REST, PaymentStatus
from app.modules.payment_status.reliability import ReliabilityRecord, build_record

BRAND = uuid.uuid4()
TODAY = date(2026, 9, 20)
NOW = datetime.combine(TODAY, time(6, 0), tzinfo=UTC)


@st.composite
def deals(draw) -> PaymentStatus:
    """One approved deal, as far along as the two sides have taken it."""
    due_on = TODAY + timedelta(days=draw(st.integers(-60, 10)))
    opened = datetime.combine(due_on - timedelta(days=10), time(6, 0), tzinfo=UTC)
    payment = PaymentStatus(
        id=uuid.uuid4(),
        amount_paise=draw(st.sampled_from([1, 99_999, 100_000, 800_000])),
        due_on=due_on,
        created_at=opened,
        updated_at=opened,
    )
    said = draw(st.sampled_from(["nothing", "sent", "denied", "less", "confirmed"]))
    if said == "nothing" or opened >= NOW:
        return payment
    whole_days = (NOW - opened).days
    payment.marked_paid_at = opened + timedelta(days=draw(st.integers(0, whole_days)))
    payment.method = "cash"
    if said == "denied":
        payment.not_received_at = NOW
    elif said == "less":
        payment.received_less_at, payment.received_less_paise = NOW, 1
    elif said == "confirmed":
        payment.confirmed_at = NOW
    return payment


def after_the_brand_acts(payment: PaymentStatus, act: str) -> PaymentStatus:
    """The same deal once the brand has done `act`, where it may."""
    after = copy.deepcopy(payment)
    if act == "mark sent" and after.marked_paid_at is None:
        after.marked_paid_at, after.method = NOW, "cash"
    elif act in (SENT_REST, PAID_IN_FULL) and after.received_less_at is not None:
        after.brand_answer, after.brand_answered_at = act, NOW
    return after


def owed_or_unproven(record: ReliabilityRecord) -> int:
    """Deals nobody but the brand, or nobody at all, says were paid whole."""
    return (
        record.currently_overdue
        + record.deals_paid_unconfirmed
        + record.deals_not_received
        + record.deals_received_less
    )


books = st.lists(
    st.tuples(
        deals(), st.sampled_from(["nothing", "mark sent", SENT_REST, PAID_IN_FULL])
    ),
    max_size=8,
)


@given(books)
def test_nothing_a_brand_does_alone_improves_its_record(book):
    before = build_record([deal for deal, _ in book], BRAND, TODAY)
    after = build_record([after_the_brand_acts(d, act) for d, act in book], BRAND, TODAY)

    assert after.deals_paid == before.deals_paid
    assert after.deals_completed >= before.deals_completed
    assert after.median_days_to_pay == before.median_days_to_pay or (
        before.median_days_to_pay is None
    )
    assert owed_or_unproven(after) >= owed_or_unproven(before)
    if before.paid_on_time_share is not None:
        assert after.paid_on_time_share is not None
        assert after.paid_on_time_share <= before.paid_on_time_share


@given(st.lists(deals(), max_size=8), st.data())
def test_arguing_never_improves_the_share_or_hides_a_debt(payments, data):
    """Even when it is the creator's dispute that holds a debt short of unpaid."""
    argued = (
        data.draw(st.sets(st.sampled_from([p.id for p in payments])))
        if (payments)
        else set()
    )

    before = build_record(payments, BRAND, TODAY)
    after = build_record(payments, BRAND, TODAY, disputed=argued)

    assert after.deals_completed == before.deals_completed
    assert after.paid_on_time_share == before.paid_on_time_share
    assert after.currently_overdue == before.currently_overdue
