"""Deals a brand cancelled after work had started are counted (item 163, D-272).

The rules worth proving: what counts and what does not, at the exact day; the
brand is told before, never after; how it pays is untouched; a creator who left
a deal undelivered cannot be cleared by a cancellation, nor mark the brand with
one; the count follows an owner; and while it is switched off, nothing of it
shows, is asked, or is read.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import storage
from app.core.clock import india_date
from app.core.config import settings
from app.modules.auth.models.creator import Creator
from app.modules.deal_memo import proof_cleaning_service as cleaning
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.time_to_deliver import (
    NOT_DELIVERED_AFTER_DUE_DAYS,
    time_to_deliver,
)
from app.modules.payment_status import reliability
from tests.deal_flow import (
    MEMOS_URL,
    User,
    accepted_memo,
    brand_user,
    creator_user,
    finish_deal,
)
from tests.modules.auth.test_suspension_api import restore, suspend
from tests.modules.deal_memo import test_draft_files_api as drafts
from tests.modules.deal_memo.test_barter_shipment_api import (
    accepted_application,
    draft_memo,
)
from tests.modules.deal_memo.test_cancel_with_proof_api import assert_problem, send_proof
from tests.modules.deal_memo.test_proof_cleaning import submitted
from tests.modules.me import test_team_api as team
from tests.modules.me import test_team_piece2_api as piece2
from tests.modules.payment_status.test_debts_follow_the_owner_api import (
    handed_back,
    handed_over,
    new_brand,
)
from tests.modules.payment_status.test_reliability_api import (
    brand_id_of,
    reliability_url,
)
from tests.query_counts import count_queries
from tests.step_up import download_export

owner = team.owner
FIX_TIME = timedelta(days=8)
PAYS = ("deals_completed", "paid_on_time_share", "deals_unpaid", "currently_overdue")


@pytest.fixture(autouse=True)
def counted(monkeypatch):
    monkeypatch.setattr(settings, "brand_cancellations_counted", True)


@pytest.fixture
def brand(db, clock) -> User:
    return brand_user(db, clock)


@pytest.fixture
def creator(db, clock) -> User:
    return creator_user(db, clock)


def cancel(client, brand: User, memo_id: str, *, understood: bool = True):
    return client.post(
        f"{MEMOS_URL}/{memo_id}/cancel",
        params={"count_understood": True} if understood else {},
        headers=brand.headers,
    )


def asked_for_a_fix(client, brand: User, creator: User, memo_id: str) -> str:
    """Work sent, and asked for again: the brand may cancel a week later."""
    proof_id = send_proof(client, creator, memo_id)
    asked = client.post(
        f"{MEMOS_URL}/{memo_id}/proof/{proof_id}/request-revision",
        json={"note": "Please add the paid-partnership label to the reel."},
        headers=brand.headers,
    )
    assert asked.status_code == 200, asked.text
    return memo_id


def started(client, brand: User, creator: User, **terms) -> str:
    """A draft shown, which the brand may walk away from at any time."""
    memo_id = accepted_memo(client, brand, creator, draft_review=True, **terms)
    drafts.shown(client, creator, memo_id, [])
    return memo_id


def withdraw(client, creator: User, memo_id: str) -> None:
    gone = client.post(f"{MEMOS_URL}/{memo_id}/withdraw", headers=creator.headers)
    assert gone.status_code == 200, gone.text


def record(client, db, brand: User, brand_id: str | None = None) -> dict:
    response = client.get(
        reliability_url(brand_id or brand_id_of(db, brand)), headers=brand.headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def count(client, db, brand: User, brand_id: str | None = None) -> tuple[int, ...]:
    found = record(client, db, brand, brand_id)["cancellations"]
    return (
        found["deals_cancelled"],
        found["deals_started"],
        found["distinct_creators"],
        found["barter_deals_cancelled"],
    )


def delivery(client, db, creator: User) -> dict:
    creator_id = db.scalar(
        select(Creator.id).where(Creator.account_id == creator.account_id)
    )
    response = client.get(
        f"/api/v1/creators/{creator_id}/delivery-record", headers=creator.headers
    )
    assert response.status_code == 200, response.text
    return response.json()


# --- what counts ------------------------------------------------------------------


def test_a_cancellation_after_work_is_counted_apart_from_how_it_pays(
    client, db, clock, brand, creator
):
    finish_deal(client, brand, creator, accepted_memo(client, brand, creator))
    before = record(client, db, brand)
    assert count(client, db, brand) == (0, 1, 0, 0)
    first, second = (started(client, brand, creator) for _ in range(2))
    third = started(client, brand, creator_user(db, clock))
    clock.advance(FIX_TIME)

    for memo_id in (first, second, third):
        assert cancel(client, brand, memo_id).status_code == 200

    assert count(client, db, brand) == (3, 4, 2, 0)
    after = record(client, db, brand)
    assert [after[key] for key in PAYS] == [before[key] for key in PAYS]


def test_one_cancelled_before_any_work_is_not(client, db, brand, creator):
    memo_id = accepted_memo(client, brand, creator)

    assert cancel(client, brand, memo_id, understood=False).status_code == 200

    assert count(client, db, brand) == (0, 0, 0, 0)


def test_one_whose_work_was_approved_is_not(client, db, brand, creator):
    """The payment record shows that debt."""
    memo_id = accepted_memo(client, brand, creator)
    proof_id = send_proof(client, creator, memo_id)
    client.post(f"{MEMOS_URL}/{memo_id}/proof/{proof_id}/approve", headers=brand.headers)

    assert cancel(client, brand, memo_id, understood=False).status_code == 200

    assert count(client, db, brand) == (0, 1, 0, 0)


def test_nor_one_the_clock_approved(client, db, clock, brand, creator):
    memo_id = accepted_memo(client, brand, creator)
    send_proof(client, creator, memo_id)
    clock.advance(FIX_TIME)

    assert cancel(client, brand, memo_id, understood=False).status_code == 200

    assert count(client, db, brand) == (0, 1, 0, 0)


def test_nor_one_the_creator_cancelled(client, db, brand, creator):
    memo_id = started(client, brand, creator)

    withdraw(client, creator, memo_id)

    assert count(client, db, brand) == (0, 1, 0, 0)


def test_barter_is_shown_apart(client, db, clock, brand, creator):
    memo_id = draft_memo(
        client,
        brand,
        accepted_application(client, brand, creator, "barter"),
        fee_amount_paise=None,
        content_due_on=None,
        draft_review=True,
    )["id"]
    client.post(f"{MEMOS_URL}/{memo_id}/send", headers=brand.headers)
    client.post(f"{MEMOS_URL}/{memo_id}/accept", headers=creator.headers)
    drafts.shown(client, creator, memo_id, [])

    assert_problem(
        cancel(client, brand, memo_id, understood=False), 409, "cancellation_counts"
    )
    assert cancel(client, brand, memo_id).status_code == 200

    assert count(client, db, brand) == (0, 0, 0, 1)


@pytest.mark.parametrize(
    ("day", "brands", "creators"), [(13, 1, 0), (14, 1, 0), (15, 0, 1), (30, 0, 1)]
)
def test_a_deal_left_undelivered_is_the_creators_not_the_brands(
    client, db, clock, brand, creator, day, brands, creators
):
    """Its draft was approved on the due date, which moves that date by one."""
    memo_id = accepted_memo(
        client,
        brand,
        creator,
        draft_review=True,
        content_due_on=india_date(clock.now).isoformat(),
    )
    draft_id = drafts.shown(client, creator, memo_id, [])["id"]
    drafts.approve(client, brand, memo_id, draft_id)
    clock.advance(timedelta(days=day))

    asked = cancel(client, brand, memo_id, understood=False)
    assert asked.status_code == (409 if brands else 200), asked.text
    if brands:
        assert cancel(client, brand, memo_id).status_code == 200

    assert count(client, db, brand)[0] == brands
    assert delivery(client, db, creator)["deals_not_delivered"] == creators


@pytest.mark.parametrize(
    ("due_in", "asked", "day", "creators"),
    [
        (0, 0, 8, 0),
        (0, 0, 13, 0),
        (0, 0, 14, 1),
        # Asked late: the 14 days run from the request.
        (0, 7, 15, 0),
        (0, 7, 20, 0),
        (0, 7, 21, 1),
        # Asked early: never before 14 days past the agreed date.
        (30, 0, 43, 0),
        (30, 0, 44, 1),
    ],
)
def test_silence_after_a_change_was_asked_for_is_never_the_brands(
    client, db, clock, brand, creator, due_in, asked, day, creators
):
    due = india_date(clock.now) + timedelta(days=due_in)
    memo_id = accepted_memo(client, brand, creator, content_due_on=due.isoformat())
    clock.advance(timedelta(days=asked))
    asked_for_a_fix(client, brand, creator, memo_id)
    clock.advance(timedelta(days=day - asked))

    assert cancel(client, brand, memo_id, understood=False).status_code == 200

    assert count(client, db, brand) == (0, 1, 0, 0)
    assert delivery(client, db, creator)["deals_not_delivered"] == creators


@pytest.mark.parametrize(("on", "expected"), [(True, [0, 0, 1]), (False, [1, 1, 1])])
def test_while_the_fix_is_still_in_time_the_deal_is_late_and_not_lost(
    client, db, clock, brand, creator, monkeypatch, on, expected
):
    monkeypatch.setattr(settings, "brand_cancellations_counted", on)
    due = india_date(clock.now)
    memo_id = accepted_memo(client, brand, creator, content_due_on=due.isoformat())
    clock.advance(timedelta(days=10))
    asked_for_a_fix(client, brand, creator, memo_id)
    lost = []
    for days in (4, 9, 1):
        clock.advance(timedelta(days=days))
        lost.append(delivery(client, db, creator)["deals_not_delivered"])

    assert lost == expected


@pytest.mark.parametrize(("day", "lost"), [(13, 0), (14, 1)])
@pytest.mark.parametrize("on", [True, False])
def test_a_creator_who_sent_nothing_cannot_cancel_it_away(
    client, db, clock, brand, creator, monkeypatch, day, lost, on
):
    monkeypatch.setattr(settings, "brand_cancellations_counted", on)
    due = india_date(clock.now)
    memo_id = accepted_memo(client, brand, creator, content_due_on=due.isoformat())
    clock.advance(timedelta(days=day))

    withdraw(client, creator, memo_id)

    assert delivery(client, db, creator)["deals_not_delivered"] == (lost if on else 0)


@pytest.mark.parametrize(("came_back", "creators"), [(13, 0), (14, 1), (20, 1)])
def test_a_second_chance_never_marks_the_brand_that_gave_it(
    client, db, clock, brand, creator, came_back, creators
):
    """A draft after the 14 days, and a change asked for, undo nothing."""
    due = india_date(clock.now)
    memo_id = accepted_memo(
        client, brand, creator, draft_review=True, content_due_on=due.isoformat()
    )
    clock.advance(timedelta(days=came_back))
    draft_id = drafts.shown(client, creator, memo_id, [])["id"]
    assert delivery(client, db, creator)["deals_not_delivered"] == creators
    drafts.ask_changes(client, brand, memo_id, draft_id)
    clock.advance(timedelta(days=3))
    drafts.shown(client, creator, memo_id, [])
    assert delivery(client, db, creator)["deals_not_delivered"] == creators

    asked = cancel(client, brand, memo_id, understood=False)

    assert asked.status_code == (200 if creators else 409), asked.text
    if not creators:
        assert cancel(client, brand, memo_id).status_code == 200
    assert delivery(client, db, creator)["deals_not_delivered"] == creators
    assert count(client, db, brand)[0] == 1 - creators


@pytest.mark.parametrize(("held", "creators"), [(4, 0), (None, 1)])
def test_the_brands_wait_is_added_to_the_time_to_change(
    client, db, clock, brand, creator, held, creators
):
    """Asked on day 13, answered on day 26: on day 30 it waits on the brand."""
    due = india_date(clock.now)
    memo_id = accepted_memo(
        client, brand, creator, draft_review=True, content_due_on=due.isoformat()
    )
    clock.advance(timedelta(days=13))
    draft_id = drafts.shown(client, creator, memo_id, [])["id"]
    drafts.ask_changes(client, brand, memo_id, draft_id)
    clock.advance(timedelta(days=13))
    if held is not None:
        drafts.shown(client, creator, memo_id, [])
    clock.advance(timedelta(days=4))

    assert delivery(client, db, creator)["deals_not_delivered"] == creators


def test_work_that_is_approved_in_the_end_does_undo_it(client, db, clock, brand, creator):
    due = india_date(clock.now)
    memo_id = accepted_memo(client, brand, creator, content_due_on=due.isoformat())
    clock.advance(timedelta(days=20))
    proof_id = send_proof(client, creator, memo_id)
    before = delivery(client, db, creator)["deals_not_delivered"]

    client.post(f"{MEMOS_URL}/{memo_id}/proof/{proof_id}/approve", headers=brand.headers)

    after = delivery(client, db, creator)
    assert (before, after["deals_not_delivered"], after["deals_delivered"]) == (1, 0, 1)


@pytest.fixture
def broken_file(db, clock):
    """Sends a proof nobody can open, which we send straight back."""
    storage.memory_store().clear()

    def send(client, creator: User, memo_id: str) -> None:
        broken = (b"this is not a picture", "image/jpeg")
        submitted(client, clock, creator, memo_id, broken)
        cleaning.clean_attached(db, storage.memory_store(), lambda: clock.now)

    yield send
    storage.memory_store().clear()


def test_a_broken_file_never_takes_a_lost_deal_off_the_creators_record(
    client, db, clock, brand, creator, broken_file
):
    due = india_date(clock.now)
    memo_id = accepted_memo(client, brand, creator, content_due_on=due.isoformat())
    clock.advance(timedelta(days=20))
    broken_file(client, creator, memo_id)
    assert delivery(client, db, creator)["deals_not_delivered"] == 1
    clock.advance(FIX_TIME)

    assert cancel(client, brand, memo_id, understood=False).status_code == 200

    assert delivery(client, db, creator)["deals_not_delivered"] == 1
    assert count(client, db, brand)[0] == 0


@pytest.mark.parametrize(("took", "not_delivered"), [(3, 0), (0, 1)])
def test_a_slow_check_of_ours_never_marks_the_creator(
    client, db, clock, brand, creator, took, not_delivered
):
    """Sent on day 12 and sent back days later, the time is ours (D-255)."""
    storage.memory_store().clear()
    due = india_date(clock.now)
    memo_id = accepted_memo(client, brand, creator, content_due_on=due.isoformat())
    clock.advance(timedelta(days=12))
    broken = (b"this is not a picture", "image/jpeg")
    submitted(client, clock, creator, memo_id, broken)
    clock.advance(timedelta(days=took))
    cleaning.clean_attached(db, storage.memory_store(), lambda: clock.now)
    clock.advance(timedelta(days=4 - took))

    assert delivery(client, db, creator)["deals_not_delivered"] == not_delivered
    storage.memory_store().clear()


def test_broken_files_sent_again_and_again_buy_no_time(
    client, db, clock, brand, creator, broken_file
):
    due = india_date(clock.now)
    memo_id = accepted_memo(client, brand, creator, content_due_on=due.isoformat())
    for _ in range(7):
        broken_file(client, creator, memo_id)
        clock.advance(timedelta(days=2))

    assert delivery(client, db, creator)["deals_not_delivered"] == 1


def test_a_deal_of_hundreds_of_rounds_is_still_read(clock):
    """Two accounts could make one, and every list its creator is in reads it."""
    start = clock.now
    memo = DealMemo(
        id=uuid.uuid4(),
        status="accepted",
        draft_review=True,
        content_due_on=india_date(start),
        approval_window_days=7,
    )
    rounds = [
        ContentDraft(
            id=uuid.uuid4(),
            round=number,
            status="changes_requested",
            auto_approved=False,
            created_at=start + timedelta(hours=2 * number),
            answered_at=start + timedelta(hours=2 * number + 1),
        )
        for number in range(1, 1201)
    ]

    last_day = india_date(rounds[-1].answered_at)
    time = time_to_deliver(memo, [], rounds, rounds[-1].answered_at)

    assert time is not None and not time.had_run_out
    assert time.ends_on >= last_day + timedelta(days=NOT_DELIVERED_AFTER_DUE_DAYS)


def test_a_late_file_undoes_nothing_even_while_we_check_it(
    client, db, clock, brand, creator
):
    storage.memory_store().clear()
    due = india_date(clock.now)
    memo_id = accepted_memo(client, brand, creator, content_due_on=due.isoformat())
    clock.advance(timedelta(days=20))
    submitted(client, clock, creator, memo_id, (b"not checked yet", "image/jpeg"))

    assert delivery(client, db, creator)["deals_not_delivered"] == 1
    storage.memory_store().clear()


def test_silence_after_a_broken_file_is_not_the_brands(
    client, db, clock, brand, creator, broken_file
):
    """It had to wait the same week for a file it could open (D-252)."""
    memo_id = accepted_memo(client, brand, creator, draft_review=True)
    draft_id = drafts.shown(client, creator, memo_id, [])["id"]
    drafts.approve(client, brand, memo_id, draft_id)
    broken_file(client, creator, memo_id)
    clock.advance(FIX_TIME)

    assert cancel(client, brand, memo_id, understood=False).status_code == 200

    assert count(client, db, brand) == (0, 1, 0, 0)


# --- a creator who was suspended ---------------------------------------------------


@pytest.mark.parametrize("on", [True, False])
def test_a_creator_locked_out_is_no_mark_on_the_brand_even_once_let_back(
    client, db, brand, creator, monkeypatch, on
):
    """Kept while the count is switched off too: it cannot be read later."""
    monkeypatch.setattr(settings, "brand_cancellations_counted", on)
    memo_id = started(client, brand, creator)
    suspend(db, creator.account_id)

    assert cancel(client, brand, memo_id, understood=False).status_code == 200

    restore(db, creator.account_id)
    monkeypatch.setattr(settings, "brand_cancellations_counted", True)
    assert count(client, db, brand) == (0, 1, 0, 0)


def test_a_creator_let_back_before_the_brand_cancels_changes_nothing(
    client, db, brand, creator
):
    memo_id = started(client, brand, creator)
    suspend(db, creator.account_id)
    restore(db, creator.account_id)

    assert_problem(
        cancel(client, brand, memo_id, understood=False), 409, "cancellation_counts"
    )


def test_only_the_creators_own_file_says_they_were_suspended(client, db, brand, creator):
    memo_id = started(client, brand, creator)
    suspend(db, creator.account_id)
    assert cancel(client, brand, memo_id).status_code == 200
    restore(db, creator.account_id)

    def deal(user: User) -> dict:
        response = download_export(client, user.headers)
        assert response.status_code == 200, response.text
        (found,) = response.json()["data"]["deal_memos"]
        return found

    assert deal(creator)["cancelled_while_suspended"] is True
    assert "cancelled_while_suspended" not in deal(brand)


def test_a_no_show_with_nothing_sent_stays_the_creators(
    client, db, clock, brand, creator
):
    due = india_date(clock.now)
    memo_id = accepted_memo(client, brand, creator, content_due_on=due.isoformat())
    clock.advance(timedelta(days=14))
    shown = delivery(client, db, creator)
    assert (shown["deals_not_delivered"], shown["currently_overdue"]) == (1, 1)

    assert cancel(client, brand, memo_id, understood=False).status_code == 200

    shown = delivery(client, db, creator)
    assert (shown["deals_not_delivered"], shown["currently_overdue"]) == (1, 0)
    assert count(client, db, brand) == (0, 0, 0, 0)


def test_time_passing_after_a_cancellation_marks_nobody_else(
    client, db, clock, brand, creator
):
    """It is judged on the day it ended, for ever."""
    due = india_date(clock.now)
    memo_id = started(client, brand, creator, content_due_on=due.isoformat())
    clock.advance(FIX_TIME)
    assert cancel(client, brand, memo_id).status_code == 200

    clock.advance(timedelta(days=60))

    assert count(client, db, brand)[0] == 1
    assert delivery(client, db, creator)["deals_not_delivered"] == 0


# --- the brand is told first -------------------------------------------------------


def test_the_brand_is_told_before_it_counts(client, db, clock, brand, creator):
    memo_id = started(client, brand, creator)
    clock.advance(FIX_TIME)

    assert_problem(
        cancel(client, brand, memo_id, understood=False), 409, "cancellation_counts"
    )

    read = client.get(f"{MEMOS_URL}/{memo_id}", headers=brand.headers).json()
    assert (read["status"], read["cancelled_at"]) == ("accepted", None)
    assert count(client, db, brand)[0] == 0
    assert cancel(client, brand, memo_id).status_code == 200


# --- it follows the owner ----------------------------------------------------------


def test_it_follows_an_owner_who_hands_the_brand_over(client, db, clock, owner):
    old = brand_id_of(db, owner)
    memo_id = started(client, owner, creator_user(db, clock))
    later = started(client, owner, creator_user(db, clock))
    clock.advance(FIX_TIME)
    assert cancel(client, owner, memo_id).status_code == 200
    taker = handed_over(client, db, clock, owner)
    fresh = new_brand(db, owner)

    clock.advance(timedelta(days=1))
    # The next owner's own cancellation is not the last one's.
    assert cancel(client, taker, later).status_code == 200

    assert count(client, db, owner, fresh) == (1, 2, 1, 0)
    assert count(client, db, owner, old) == (2, 2, 2, 0)


def test_the_good_deals_follow_an_owner_too(client, db, clock, owner):
    """Or what follows them would always read as every deal cancelled."""
    creator = creator_user(db, clock)
    for _ in range(2):
        finish_deal(client, owner, creator, accepted_memo(client, owner, creator))
    memo_id = started(client, owner, creator)
    clock.advance(FIX_TIME)
    assert cancel(client, owner, memo_id).status_code == 200
    handed_over(client, db, clock, owner)

    assert count(client, db, owner, new_brand(db, owner)) == (1, 3, 1, 0)


def test_each_owner_in_a_chain_carries_only_their_own(client, db, clock, owner):
    first = started(client, owner, creator_user(db, clock))
    left_over = started(client, owner, creator_user(db, clock))
    clock.advance(FIX_TIME)
    assert cancel(client, owner, first).status_code == 200
    clock.advance(timedelta(minutes=1))
    middle = handed_over(client, db, clock, owner)
    clock.advance(timedelta(minutes=1))
    assert cancel(client, middle, left_over).status_code == 200
    last = team.join(client, db, clock, middle, "campaigns", "Mani")
    done = piece2.hand_over(client, middle, last.member_id, "Kavi")  # type: ignore[attr-defined]
    assert done.status_code == 200, done.text

    # The middle owner cancelled one they were handed started: in both numbers.
    assert count(client, db, middle, new_brand(db, middle)) == (1, 1, 1, 0)
    assert count(client, db, owner, new_brand(db, owner)) == (1, 2, 1, 0)


def test_a_brand_handed_back_counts_each_once(client, db, clock, owner):
    old = brand_id_of(db, owner)
    memo_id = started(client, owner, creator_user(db, clock))
    clock.advance(FIX_TIME)
    assert cancel(client, owner, memo_id).status_code == 200
    taker = handed_over(client, db, clock, owner)
    clock.advance(timedelta(minutes=1))

    handed_back(client, taker, "Adhi", "Kavi", owner)

    assert count(client, db, owner, old) == (1, 1, 1, 0)


def test_a_list_gives_each_brand_its_own(client, db, clock, brand, creator):
    other, third = brand_user(db, clock), brand_user(db, clock)
    made = [started(client, who, creator) for who in (brand, other)]
    clock.advance(FIX_TIME)
    assert cancel(client, brand, made[0]).status_code == 200

    ids = [uuid.UUID(brand_id_of(db, who)) for who in (brand, other, third)]
    found = reliability.for_brands(db, set(ids), india_date(clock.now))

    numbers = [found[one].cancellations for one in ids]
    assert [(n.deals_cancelled, n.deals_started) for n in numbers if n] == [
        (1, 1),
        (0, 1),
        (0, 0),
    ]


@pytest.mark.parametrize(
    ("day", "brands", "creators"),
    [(6, 1, 0), (12, 1, 0), (13, 0, 0), (19, 0, 0), (20, 0, 1)],
)
def test_a_change_asked_for_on_a_draft_counts_the_same_days(
    client, db, clock, brand, creator, day, brands, creators
):
    """Asked on day 5. Held from the due date to then, so the date moves by six."""
    due = india_date(clock.now)
    memo_id = accepted_memo(
        client, brand, creator, draft_review=True, content_due_on=due.isoformat()
    )
    draft_id = drafts.shown(client, creator, memo_id, [])["id"]
    clock.advance(timedelta(days=5))
    drafts.ask_changes(client, brand, memo_id, draft_id)
    clock.advance(timedelta(days=day - 5))

    assert cancel(client, brand, memo_id).status_code == 200

    assert count(client, db, brand)[0] == brands
    assert delivery(client, db, creator)["deals_not_delivered"] == creators


def test_a_new_draft_ends_the_silence(client, db, clock, brand, creator):
    memo_id = accepted_memo(client, brand, creator, draft_review=True)
    draft_id = drafts.shown(client, creator, memo_id, [])["id"]
    drafts.ask_changes(client, brand, memo_id, draft_id)
    clock.advance(timedelta(days=8))
    drafts.shown(client, creator, memo_id, [])

    assert cancel(client, brand, memo_id).status_code == 200

    assert count(client, db, brand)[0] == 1


def test_no_other_brand_is_touched(client, db, clock, brand, creator):
    other = brand_user(db, clock)
    memo_id = started(client, brand, creator)
    clock.advance(FIX_TIME)
    assert cancel(client, brand, memo_id).status_code == 200

    assert count(client, db, other) == (0, 0, 0, 0)


# --- switched off ------------------------------------------------------------------


def test_switched_off_nothing_is_asked_shown_or_moved(
    client, db, clock, brand, creator, monkeypatch
):
    monkeypatch.setattr(settings, "brand_cancellations_counted", False)
    due = india_date(clock.now)
    memo_id = started(client, brand, creator, content_due_on=due.isoformat())
    clock.advance(timedelta(days=14))

    assert cancel(client, brand, memo_id, understood=False).status_code == 200

    assert record(client, db, brand)["cancellations"] is None
    assert delivery(client, db, creator)["deals_not_delivered"] == 0
    # Nor is one asked about that would be counted.
    other = started(client, brand, creator)
    clock.advance(FIX_TIME)
    assert cancel(client, brand, other, understood=False).status_code == 200


def test_as_many_queries_for_many_cancellations_as_for_one(
    client, db, clock, brand, creator, monkeypatch
):
    url = reliability_url(brand_id_of(db, brand))

    def _with_proof() -> str:
        # The dearest case: proof and its files are read as well.
        creator = creator_user(db, clock)
        memo_id = accepted_memo(client, brand, creator, content_due_on="2027-06-30")
        return asked_for_a_fix(client, brand, creator, memo_id)

    def queries(deals: int) -> int:
        made = [_with_proof() for _ in range(deals)]
        clock.advance(FIX_TIME)
        for memo_id in made:
            assert cancel(client, brand, memo_id).status_code == 200
        db.expire_all()
        with count_queries() as seen:
            assert client.get(url, headers=brand.headers).status_code == 200
        return len(seen)

    first = queries(1)
    assert queries(4) == first
    monkeypatch.setattr(settings, "brand_cancellations_counted", False)
    with count_queries() as off:
        assert client.get(url, headers=brand.headers).status_code == 200
    assert first - len(off) == 7
