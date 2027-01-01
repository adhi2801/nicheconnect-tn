"""A brand's payment record: what it says, and what it refuses to hide.

A creator reads this before deciding to spend a week filming for someone. The
tests below are mostly about the ways a record like this misleads people if
it is built carelessly.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.modules.payment_status import reliability
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.paid_dates import sent_in_full_on
from app.modules.payment_status.service import unpaid_date_for

BRAND = uuid.uuid4()
RRN = "412345678901"
APPROVED = datetime(2026, 9, 1, 9, 0, tzinfo=UTC)
DUE_ON = date(2026, 9, 8)  # approval + the default 7-day window
TODAY = date(2026, 9, 20)


def record(**overrides) -> PaymentStatus:
    """One payment row. Unsaved: the calculation is pure."""
    fields = {
        "amount_paise": 800_000,
        "due_on": DUE_ON,
        "created_at": APPROVED,
        "updated_at": APPROVED,
    }
    fields.update(overrides)
    return PaymentStatus(**fields)


def paid_on(day: int, **overrides) -> PaymentStatus:
    """A payment the brand marked sent on that day of September."""
    return record(
        method="upi",
        reference=RRN,
        marked_paid_at=datetime(2026, 9, day, 10, 0, tzinfo=UTC),
        **overrides,
    )


def confirmed_on(day: int, **overrides) -> PaymentStatus:
    """Marked sent on that day of September, and confirmed by the creator."""
    return paid_on(day, confirmed_at=datetime(2026, 9, 19, 9, 0, tzinfo=UTC), **overrides)


def denied_on(day: int, **overrides) -> PaymentStatus:
    """Marked sent on that day of September; the creator says it never came."""
    return paid_on(
        day, not_received_at=datetime(2026, 9, 19, 9, 0, tzinfo=UTC), **overrides
    )


def never_paid(due_on: date = date(2026, 8, 1), **overrides) -> PaymentStatus:
    """Long past due and past the silence window: an unpaid record."""
    return record(
        due_on=due_on, created_at=datetime(2026, 7, 25, 9, 0, tzinfo=UTC), **overrides
    )


def build(payments, today=TODAY):
    return reliability.build_record(payments, BRAND, today)


# --- the floor ------------------------------------------------------------


def test_a_paid_date_is_never_invented_for_an_unpaid_record():
    # Speed and on-time figures read the paid date. Asking for one on a
    # record nobody marked paid is a bug in the caller, and must say so.
    with pytest.raises(ValueError, match="marked as sent"):
        sent_in_full_on(never_paid())


def test_a_brand_with_no_deals_has_nothing_to_report():
    result = build([])

    assert result.status == reliability.NO_HISTORY_YET
    assert result.deals_completed == 0
    assert result.paid_on_time_share is None
    assert result.median_days_to_pay is None


def test_figures_are_withheld_below_three_completed_deals():
    """D-027. Two out of two is not evidence of anything."""
    result = build([confirmed_on(5), confirmed_on(6)])

    assert result.status == reliability.NO_HISTORY_YET
    assert result.deals_completed == 2
    assert result.paid_on_time_share is None


def test_withheld_is_not_the_same_as_zero():
    """None must never be rendered as 0%. It means 'not enough to say'."""
    result = build([confirmed_on(5)])

    assert result.paid_on_time_share is None
    assert result.deals_paid == 1


def test_three_completed_deals_is_enough_to_speak():
    result = build([confirmed_on(5), confirmed_on(6), confirmed_on(7)])

    assert result.status == reliability.HAS_HISTORY
    assert result.deals_completed == 3
    assert result.paid_on_time_share == 1.0


# --- silence must not launder a bad record --------------------------------


def test_a_brand_that_never_paid_is_counted_without_anyone_complaining():
    """The central point.

    A creator who was never paid is the least likely person to come back and
    report it. The calendar reports it instead.
    """
    result = build([never_paid(), never_paid(), never_paid()])

    assert result.deals_completed == 3
    assert result.deals_unpaid == 3
    assert result.status == reliability.HAS_HISTORY
    assert result.paid_on_time_share == 0.0


def test_paying_none_of_them_reads_as_zero_not_as_no_figure():
    """Dividing by the paid deals would have let this brand show nothing."""
    result = build([never_paid(), never_paid(), never_paid()])

    assert result.paid_on_time_share == 0.0
    assert result.paid_on_time_share is not None


def test_never_paying_leaves_the_speed_figure_undefined():
    """ "Pays in 0 days" would be a lie in the brand's favour."""
    result = build([never_paid(), never_paid(), never_paid()])

    assert result.median_days_to_pay is None


def test_one_unpaid_deal_drags_the_share_down():
    result = build([confirmed_on(5), confirmed_on(6), confirmed_on(7), never_paid()])

    assert result.deals_completed == 4
    assert result.paid_on_time_share == 0.75


# --- "new brand" must not be a hiding place -------------------------------


def test_a_brand_owing_money_right_now_never_simply_reads_as_new():
    """Reputation systems get gamed by starting again. A brand with nothing
    completed but two creators waiting must not look like a clean slate."""
    result = build([record(due_on=date(2026, 9, 15)), record(due_on=date(2026, 9, 16))])

    assert result.status == reliability.NO_HISTORY_YET
    assert result.currently_overdue == 2


def test_overdue_is_reported_above_the_floor_too():
    result = build(
        [
            confirmed_on(5),
            confirmed_on(6),
            confirmed_on(7),
            record(due_on=date(2026, 9, 15)),
        ]
    )

    assert result.status == reliability.HAS_HISTORY
    assert result.currently_overdue == 1


def test_a_payment_still_inside_its_deadline_is_not_overdue():
    result = build([record(due_on=date(2026, 9, 30))])

    assert result.currently_overdue == 0
    assert result.deals_completed == 0


def test_a_settled_record_is_not_counted_as_overdue():
    result = build([confirmed_on(5), confirmed_on(6), confirmed_on(7)])

    assert result.currently_overdue == 0


# --- what counts as settled -----------------------------------------------


def test_a_payment_that_is_merely_late_is_not_yet_a_failure():
    """Four days overdue is not the same as never paying. It shows in
    `currently_overdue`, and waits to be settled."""
    result = build([record(due_on=date(2026, 9, 18))])

    assert result.deals_completed == 0
    assert result.deals_unpaid == 0
    assert result.currently_overdue == 1


def test_a_payment_only_the_brand_vouches_for_is_counted_apart():
    """D-249. Until 25 December 2026 marking every payment sent, and sending
    none, read as paying everyone on time."""
    word_only = [paid_on(5), paid_on(6), paid_on(7)]

    for today in (TODAY, date(2026, 10, 30)):  # inside the window, and long after
        result = build(word_only, today=today)

        assert result.deals_paid_unconfirmed == 3
        assert result.deals_completed == 0
        assert result.deals_paid == 0
        assert result.status == reliability.NO_HISTORY_YET
        assert result.paid_on_time_share is None
        assert result.median_days_to_pay is None


def test_a_confirmed_payment_counts():
    result = build([confirmed_on(5), paid_on(6), paid_on(7)])

    assert result.deals_paid == 1
    assert result.deals_completed == 1
    assert result.deals_paid_unconfirmed == 2


def test_a_payment_the_creator_says_never_came_counts_as_answered_and_not_paid():
    result = build([denied_on(5), confirmed_on(6), confirmed_on(7), paid_on(8)])

    assert result.deals_not_received == 1
    assert result.deals_paid == 2
    assert result.deals_unpaid == 0
    assert result.deals_paid_unconfirmed == 1
    assert result.deals_completed == 3
    assert result.paid_on_time_share == pytest.approx(2 / 3)
    assert result.median_days_to_pay == 5.5  # 5 and 6 days; the denied one in neither


def test_what_a_creator_denies_shows_below_the_floor_too():
    result = build([denied_on(5)])

    assert result.status == reliability.NO_HISTORY_YET
    assert result.deals_not_received == 1


def test_a_payment_denied_until_long_after_it_was_marked_is_paid_but_not_on_time():
    """The brand's date is on time; the creator said otherwise for months."""
    late = confirmed_on(5, id=uuid.uuid4())
    others = [confirmed_on(6), confirmed_on(7)]

    result = reliability.build_record(
        [late, *others], BRAND, TODAY, denied_until_late={late.id}
    )

    assert (result.deals_paid, result.deals_completed) == (3, 3)
    assert result.paid_on_time_share == pytest.approx(2 / 3)
    assert result.median_days_to_pay == 5.5  # 5 and 6 days; its own is unknown


def test_with_no_day_anybody_stands_behind_there_is_no_usual_speed():
    late = [confirmed_on(5, id=uuid.uuid4()) for _ in range(3)]

    result = reliability.build_record(
        late, BRAND, TODAY, denied_until_late={payment.id for payment in late}
    )

    assert (result.deals_paid, result.paid_on_time_share) == (3, 0.0)
    assert result.median_days_to_pay is None


# --- disputing a debt does not wipe it off --------------------------------


def test_disputing_old_debts_does_not_improve_the_share():
    """Three confirmed and five long unpaid is 37.5%. Disputing the five read
    100% for a month until the second review of 25 December 2026."""
    confirmed = [confirmed_on(5), confirmed_on(6), confirmed_on(7)]
    debts = [never_paid() for _ in range(5)]
    for debt in debts:
        debt.id = uuid.uuid4()

    result = reliability.build_record(
        [*confirmed, *debts], BRAND, TODAY, {debt.id for debt in debts}
    )

    assert (result.paid_on_time_share, result.deals_completed) == (0.375, 8)
    assert result.deals_unpaid == 0  # never called unpaid while they argue
    assert result.currently_overdue == 5


def test_a_disputed_debt_counts_from_the_day_it_would_have_read_unpaid():
    debt = record(id=uuid.uuid4())
    day = unpaid_date_for(DUE_ON)

    def completed(today):
        return reliability.build_record([debt], BRAND, today, {debt.id}).deals_completed

    assert completed(day - timedelta(days=1)) == 0
    assert completed(day) == 1


# --- marking a debt does not wipe it off ----------------------------------


def test_marking_old_unpaid_debts_sent_does_not_improve_the_share():
    """Three confirmed and five long unpaid is 37.5%. Marking the five sent
    read 100% until the independent review of 25 December 2026."""
    confirmed = [confirmed_on(5), confirmed_on(6), confirmed_on(7)]
    unpaid = [never_paid() for _ in range(5)]
    assert build([*confirmed, *unpaid]).paid_on_time_share == 0.375

    for debt in unpaid:
        debt.method, debt.reference = "cash", "cash"
        debt.marked_paid_at = datetime(2026, 9, 20, 9, 0, tzinfo=UTC)
    result = build([*confirmed, *unpaid])

    assert result.paid_on_time_share == 0.375
    assert result.deals_completed == 8
    assert result.deals_paid == 3
    assert result.deals_paid_unconfirmed == 5
    assert result.deals_unpaid == 0


def test_marked_on_the_due_date_waits_for_the_creator_and_a_day_later_counts():
    on_the_day, a_day_late = build([paid_on(8)]), build([paid_on(9)])

    assert (on_the_day.deals_completed, a_day_late.deals_completed) == (0, 1)
    assert on_the_day.deals_paid_unconfirmed == a_day_late.deals_paid_unconfirmed == 1


# --- being on time --------------------------------------------------------


def test_paying_on_the_due_date_is_on_time():
    result = build([confirmed_on(8), confirmed_on(8), confirmed_on(8)])

    assert result.paid_on_time_share == 1.0


def test_paying_the_day_after_is_not():
    result = build([confirmed_on(9), confirmed_on(8), confirmed_on(8)])

    assert result.paid_on_time_share == pytest.approx(2 / 3)


def test_the_median_is_the_usual_wait_not_the_worst_one():
    """One slow payment among three should not read as though every payment
    is slow."""
    result = build([confirmed_on(3), confirmed_on(4), confirmed_on(30)])

    assert result.median_days_to_pay == 3  # 2, 3 and 29 days


def test_days_are_counted_from_approval():
    """The question a creator asks is "how long after I finished?"."""
    result = build([confirmed_on(5), confirmed_on(5), confirmed_on(5)])

    assert result.median_days_to_pay == 4  # approved 1 Sep, paid 5 Sep


def test_the_indian_calendar_decides_whether_a_payment_was_on_time():
    """The deadline is a date in Tamil Nadu, so that is where it is read.

    19:00 UTC on the due date is already 00:30 the next morning in India:
    the brand missed the day. Reading the server's clock instead would have
    recorded it as on time, quietly crediting the brand with a day it did
    not have and telling creators something untrue.
    """
    just_past_midnight_in_india = datetime(2026, 9, 8, 19, 0, tzinfo=UTC)
    missed_it = record(
        method="upi",
        reference=RRN,
        marked_paid_at=just_past_midnight_in_india,
        confirmed_at=datetime(2026, 9, 19, 9, 0, tzinfo=UTC),
    )

    result = build([missed_it, confirmed_on(8), confirmed_on(8)])

    assert result.paid_on_time_share == pytest.approx(2 / 3)


# --- nothing is smoothed --------------------------------------------------


def test_the_figure_is_what_happened_not_a_number_pulled_toward_average():
    """Shrinkage is right for opinions and wrong for records. Three out of
    four is reported as three out of four."""
    result = build([confirmed_on(5), confirmed_on(6), confirmed_on(7), never_paid()])

    assert result.paid_on_time_share == 0.75
    assert result.deals_completed == 4


def test_the_count_always_travels_with_the_figures():
    """People ignore sample size unless it is in front of them, so it is."""
    result = build([confirmed_on(5), confirmed_on(6), confirmed_on(7)])

    assert result.deals_completed == 3
    assert result.deals_paid == 3
    assert result.has_history is True


# --- different creators (item 61) ---------------------------------------------------------


def test_the_record_says_how_many_different_creators_it_rests_on():
    payments = [confirmed_on(5), confirmed_on(6), never_paid()]
    for payment in payments:
        payment.id = uuid.uuid4()  # pure rows: give them the ids a database would
    first, second = uuid.uuid4(), uuid.uuid4()
    creator_of = {payments[0].id: first, payments[1].id: first, payments[2].id: second}

    record = reliability.build_record(payments, BRAND, TODAY, None, creator_of)

    assert record.deals_completed == 3
    assert record.distinct_creators == 2


def test_a_payment_not_yet_settled_does_not_count_a_creator():
    pending = record(due_on=date(2026, 10, 30), id=uuid.uuid4())
    creator_of = {pending.id: uuid.uuid4()}

    assert (
        reliability.build_record(
            [pending], BRAND, TODAY, None, creator_of
        ).distinct_creators
        == 0
    )


# --- less than agreed arrived (D-257) -------------------------------------------


def less_on(day: int, answer: str | None = None, answered: int = 19) -> PaymentStatus:
    """Marked sent that day; the creator says less came, on the 18th."""
    said = {"brand_answer": answer} if answer else {}
    if answer:
        said["brand_answered_at"] = datetime(2026, 9, answered, 9, 0, tzinfo=UTC)
    return paid_on(
        day,
        received_less_paise=100,
        received_less_at=datetime(2026, 9, 18, 9, 0, tzinfo=UTC),
        **said,
    )


def build_with(payments, creators, unknown=(), denied=()):
    """The record, each payment with a creator named by a letter."""
    names = {letter: uuid.uuid4() for letter in set(creators)}
    for payment in payments:
        payment.id = uuid.uuid4()
    of = {p.id: names[c] for p, c in zip(payments, creators, strict=True)}
    return reliability.build_record(
        payments,
        BRAND,
        TODAY,
        creator_of=of,
        denied_until_late={p.id for p in denied},
        day_unknown={p.id for p in unknown},
    )


GOOD = 3


def three_good():
    return [confirmed_on(5) for _ in range(GOOD)]


@pytest.mark.parametrize("creators", ["a", "aa", "ab", "abc"])
def test_less_came_is_always_shown_and_marks_nobody_however_many_say_it(creators):
    short = [less_on(5) for _ in creators]

    record = build_with([*three_good(), *short], "xyz" + creators)

    assert record.paid_on_time_share == 1.0
    assert record.deals_received_less == len(creators)
    assert record.deals_paid == GOOD


@pytest.mark.parametrize(("dated", "share"), [(1, None), (2, None), (3, 1.0)])
def test_a_share_needs_three_deals_whose_day_we_can_state(dated, share):
    """Paid deals of no known day fill the count, never the share (D-027)."""
    plain = [confirmed_on(5) for _ in range(dated)]
    unknown = [confirmed_on(5) for _ in range(3)]

    everyone = [*plain, *unknown]
    record = build_with(everyone, "abcdef"[: len(everyone)], unknown=unknown)

    assert record.deals_completed == dated + 3
    assert (record.paid_on_time_share, record.median_days_to_pay is None) == (
        share,
        share is None,
    )


def test_one_denied_before_it_came_to_less_still_counts():
    short = less_on(5)

    record = build_with([*three_good(), short], "xyza", denied=[short])

    assert (record.paid_on_time_share, record.deals_paid) == (3 / 4, GOOD)


def test_marked_late_and_said_less_is_late_whoever_says_it():
    record = build_with([*three_good(), less_on(9)], "xyza")

    assert record.paid_on_time_share == 3 / 4


@pytest.mark.parametrize(("answered", "late"), [(8, 0), (9, 1)])
def test_the_rest_sent_after_the_due_date_is_counted_apart_not_late(answered, late):
    settled = confirmed_on(
        5,
        brand_answer="sent_rest",
        brand_answered_at=datetime(2026, 9, answered, 9, 0, tzinfo=UTC),
    )

    payments = [*three_good(), settled]
    for payment in payments:
        payment.id = uuid.uuid4()
    record = build(payments)

    # No late mark until the accountant answers: a number of its own instead.
    assert (record.paid_on_time_share, record.deals_rest_sent_late) == (1.0, late)
    assert (record.deals_paid, record.deals_completed) == (4, 4)


def test_the_rest_sent_late_never_clears_one_marked_late_or_denied():
    answered = {
        "brand_answer": "sent_rest",
        "brand_answered_at": datetime(2026, 9, 12, 9, 0, tzinfo=UTC),
    }
    marked_late, denied = confirmed_on(9, **answered), confirmed_on(5, **answered)
    payments = [*three_good(), marked_late, denied]
    for payment in payments:
        payment.id = uuid.uuid4()

    record = reliability.build_record(
        payments, BRAND, TODAY, denied_until_late={denied.id}
    )

    assert record.paid_on_time_share == 3 / 5


def test_a_day_nobody_can_state_is_left_out_of_the_share_and_the_usual_days():
    unknown = confirmed_on(1)
    payments = [*three_good(), unknown]
    for payment in payments:
        payment.id = uuid.uuid4()

    record = reliability.build_record(payments, BRAND, TODAY, day_unknown={unknown.id})

    assert (record.deals_paid, record.deals_completed) == (4, 4)
    assert record.paid_on_time_share == 1.0
    assert record.median_days_to_pay == 4


def test_a_day_nobody_can_state_never_clears_one_marked_late():
    late = confirmed_on(9)
    payments = [*three_good(), late]
    for payment in payments:
        payment.id = uuid.uuid4()

    record = reliability.build_record(payments, BRAND, TODAY, day_unknown={late.id})

    assert record.paid_on_time_share == 3 / 4


def test_when_no_day_is_known_there_is_no_share_to_give():
    payments = three_good()
    for payment in payments:
        payment.id = uuid.uuid4()

    record = reliability.build_record(
        payments, BRAND, TODAY, day_unknown={p.id for p in payments}
    )

    assert record.has_history
    assert (record.paid_on_time_share, record.median_days_to_pay) == (None, None)


# --- a record built on very small deals (D-268) ------------------------------------


@pytest.mark.parametrize(
    ("rupees", "said"),
    [
        ([1, 1, 1], True),
        ([1, 999, 50_000], True),
        # A thousand is not under a thousand.
        ([1, 1_000, 50_000], False),
        ([1, 8_000, 8_000], False),
        # Half of them is not most of them.
        ([1, 1, 8_000, 8_000], False),
        ([500, 500, 1_200, 1_200], False),
        ([1, 1, 1, 8_000], True),
    ],
)
def test_a_record_resting_mostly_on_very_small_deals_says_so(rupees, said):
    deals = [confirmed_on(5, amount_paise=amount * 100) for amount in rupees]

    seen = build(deals)

    assert seen.mostly_very_small is said
    # Said beside the record, never taken off it.
    assert (seen.deals_paid, seen.paid_on_time_share) == (len(deals), 1.0)


def test_one_paisa_under_a_thousand_rupees_is_very_small():
    assert build([confirmed_on(5, amount_paise=99_999)] * 3).mostly_very_small is True


def test_two_small_deals_are_too_few_to_say_it():
    assert build([confirmed_on(5, amount_paise=100)] * 2).mostly_very_small is None


def test_only_settled_deals_say_what_the_record_rests_on():
    """Neither a payment not yet due nor one only the brand vouches for, or
    large ones could be opened to hide it."""
    small = [confirmed_on(5, amount_paise=100)] * 3
    large = [
        record(due_on=TODAY, amount_paise=9_000_000),
        paid_on(5, amount_paise=9_000_000),
    ]

    assert build(small + large * 3).mostly_very_small is True

    settled = [confirmed_on(5)] * 3
    not_yet = [record(due_on=TODAY, amount_paise=100)] * 4

    assert build(settled + not_yet).mostly_very_small is False


def test_unpaid_deals_are_among_them():
    small = [confirmed_on(5, amount_paise=100)] * 2

    assert build([*small, never_paid(), never_paid()]).mostly_very_small is False


def test_small_deals_never_paid_are_said_beside_the_debt_not_in_its_place():
    seen = build([never_paid(amount_paise=90_000) for _ in range(3)])

    assert seen.mostly_very_small is True
    assert (seen.deals_unpaid, seen.paid_on_time_share) == (3, 0.0)


def test_a_deal_with_no_day_we_can_state_is_still_a_deal():
    deals = [confirmed_on(5, id=uuid.uuid4(), amount_paise=100) for _ in range(3)]

    seen = reliability.build_record(deals, BRAND, TODAY, day_unknown={deals[0].id})

    assert seen.paid_on_time_share is None
    assert seen.mostly_very_small is True


def test_a_deal_paid_by_commission_is_never_called_small():
    """We hold only its fixed part. It is still one of the deals the line is about,
    or "most of these" would be false."""
    small = [confirmed_on(5, id=uuid.uuid4(), amount_paise=100) for _ in range(3)]
    large = [confirmed_on(5, id=uuid.uuid4()) for _ in range(3)]

    def said(payments, commission):
        return reliability.build_record(
            payments, BRAND, TODAY, fee_is_part={deal.id for deal in commission}
        ).mostly_very_small

    assert said(small, small[:1]) is None
    assert said(small + large, small) is False
    assert said(small + large[:2], large[:2]) is True
    assert said(small + large, large) is False
