"""What "less than agreed arrived" may and may not do to a record (D-257).

Tried over any mix of payments: creators' word never moves a brand's
share paid on time, and "paid in full" changes nothing.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

from hypothesis import given
from hypothesis import strategies as st

from app.modules.payment_status import reliability
from app.modules.payment_status.models import PAID_IN_FULL, PaymentStatus

BRAND = uuid.uuid4()
START = datetime(2026, 9, 1, 9, 0, tzinfo=UTC)
TODAY = date(2026, 11, 30)
CREATORS = [uuid.UUID(int=n) for n in range(1, 5)]

days = st.integers(0, 40)


@st.composite
def payments(draw):
    """One payment marked sent, and what its creator says of it."""
    marked = START + timedelta(days=draw(days))
    row = PaymentStatus(
        id=uuid.uuid4(),
        amount_paise=1000,
        due_on=(START + timedelta(days=draw(days))).date(),
        created_at=START,
        method="upi",
        reference="412345678901",
        marked_paid_at=marked,
    )
    said = draw(st.sampled_from(["nothing", "confirmed", "not_received", "less"]))
    later = marked + timedelta(days=draw(days))
    if said == "confirmed":
        row.confirmed_at = later
    elif said == "not_received":
        row.not_received_at = later
    elif said == "less":
        row.received_less_at, row.received_less_paise = later, 1
    return row, draw(st.sampled_from(CREATORS))


histories = st.lists(payments(), min_size=3, max_size=12)


def record(found):
    return reliability.build_record(
        [row for row, _ in found],
        BRAND,
        TODAY,
        creator_of={row.id: creator for row, creator in found},
    )


@given(histories)
def test_creators_word_never_moves_the_share_however_many_say_it(found):
    others = [(r, c) for r, c in found if r.received_less_at is None]
    theirs = [(r, c) for r, c in found if r.received_less_at is not None]
    with_word = record(others + theirs)
    for row, _ in theirs:
        row.received_less_at = row.received_less_paise = None
    without = record(others + theirs)

    assert with_word.paid_on_time_share == without.paid_on_time_share
    assert with_word.deals_received_less == len(theirs)
    assert with_word.currently_overdue == without.currently_overdue


@given(histories)
def test_saying_it_was_paid_in_full_changes_nothing(found):
    before = record(found)
    for row, _ in found:
        if row.received_less_at is not None:
            row.brand_answer = PAID_IN_FULL
            row.brand_answered_at = row.received_less_at

    assert record(found) == before


@given(histories)
def test_every_payment_is_counted_somewhere_and_the_share_is_a_share(found):
    read = record(found)

    assert (
        read.deals_paid
        + read.deals_not_received
        + read.deals_received_less
        + read.deals_paid_unconfirmed
        == len(found)
    )
    assert read.deals_completed <= len(found)
    assert read.paid_on_time_share is None or 0 <= read.paid_on_time_share <= 1
