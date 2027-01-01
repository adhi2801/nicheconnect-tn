"""Debts follow the person who ran up the brand's deals (item 160, part 0).

A brand's owner could hand it, debts and all, to an account of their own and
open a clean brand the same minute. The rules worth proving: every brand the
former owner has counts the deals they agreed and left unsettled; one agreed
after the hand-over never does; a settled one leaves; the handed-over brand
keeps its whole record; no other brand is touched; and what the brand marks
sent late does not lift the debt, since only the creator can say it came.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.clock import india_date
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import BrandHandover
from app.modules.campaigns.models import Campaign
from app.modules.deal_memo.models import DealMemo
from app.modules.payment_status import reliability
from tests.deal_flow import User, accepted_memo, creator_user
from tests.deal_flow import brand_user as new_brand_user
from tests.factories import build_brand
from tests.modules.me import test_team_api as team
from tests.modules.me import test_team_piece2_api as piece2
from tests.modules.payment_status.test_reliability_api import (
    approved_deal,
    brand_id_of,
    confirm,
    pay,
    reliability_url,
)
from tests.query_counts import count_queries

owner = team.owner
LONG_UNPAID = timedelta(days=40)


def new_brand(db, user: User) -> str:
    made = build_brand(
        db, account_id=user.account_id, email=f"{uuid.uuid4().hex}@example.com"
    )
    db.add(made)
    db.commit()
    return str(made.id)


def handed_over(client, db, clock, owner: User) -> User:
    taker = team.join(client, db, clock, owner, "campaigns", "Kavi")
    done = piece2.hand_over(client, owner, taker.member_id)  # type: ignore[attr-defined]
    assert done.status_code == 200, done.text
    return taker


def record(client, reader: User, brand_id: str) -> dict:
    response = client.get(reliability_url(brand_id), headers=reader.headers)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("kind", "said"),
    [("paid", True), ("local_business", True), ("direct", True), ("commission", None)],
)
def test_the_deals_that_follow_an_owner_keep_the_kind_they_were(
    client, db, clock, owner, kind, said
):
    """Only the fixed part of a commission is on the record (D-268)."""
    for _ in range(3):
        approved_deal(client, db, clock, owner, fee_amount_paise=50_000)
    db.execute(update(Campaign).values(campaign_type=kind))
    clock.advance(LONG_UNPAID)
    handed_over(client, db, clock, owner)

    seen = record(client, creator_user(db, clock), new_brand(db, owner))

    assert (seen["deals_unpaid"], seen["mostly_very_small"]) == (3, said)


def test_a_new_brand_carries_the_debts_its_owner_handed_away(client, db, clock, owner):
    creator = creator_user(db, clock)
    old = brand_id_of(db, owner)
    for _ in range(3):
        approved_deal(client, db, clock, owner)
    clock.advance(LONG_UNPAID)
    handed_over(client, db, clock, owner)

    seen = record(client, creator, new_brand(db, owner))

    assert (seen["deals_unpaid"], seen["currently_overdue"]) == (3, 3)
    assert (seen["status"], seen["paid_on_time_share"]) == ("has_payment_history", 0.0)
    assert seen["distinct_creators"] == 3
    assert seen["mostly_very_small"] is False
    assert record(client, creator, old)["deals_unpaid"] == 3


def test_a_debt_that_falls_due_after_the_hand_over_still_follows(
    client, db, clock, owner
):
    approved_deal(client, db, clock, owner)
    handed_over(client, db, clock, owner)
    brand_id = new_brand(db, owner)
    assert record(client, owner, brand_id)["currently_overdue"] == 0

    clock.advance(timedelta(days=10))

    assert record(client, owner, brand_id)["currently_overdue"] == 1


def test_a_deal_the_new_owner_agreed_is_theirs_alone(client, db, clock, owner):
    taker = handed_over(client, db, clock, owner)
    clock.advance(timedelta(minutes=1))
    approved_deal(client, db, clock, taker)
    clock.advance(LONG_UNPAID)

    seen = record(client, owner, new_brand(db, owner))

    assert (seen["deals_unpaid"], seen["currently_overdue"]) == (0, 0)
    assert record(client, owner, brand_id_of(db, taker))["deals_unpaid"] == 1


def test_only_the_creator_s_word_lifts_a_debt(client, db, clock, owner):
    creator = creator_user(db, clock)
    memo = approved_deal(client, db, clock, owner, creator)
    clock.advance(LONG_UNPAID)
    taker = handed_over(client, db, clock, owner)
    brand_id = new_brand(db, owner)

    pay(client, taker, memo)
    marked = record(client, creator, brand_id)
    assert (marked["deals_completed"], marked["deals_paid_unconfirmed"]) == (1, 1)

    confirm(client, creator, memo)
    settled = record(client, creator, brand_id)
    assert (settled["deals_completed"], settled["deals_paid"]) == (0, 0)


def test_a_payment_the_creator_denies_follows_too(client, db, clock, owner):
    creator = creator_user(db, clock)
    memo = approved_deal(client, db, clock, owner, creator)
    pay(client, owner, memo)
    handed_over(client, db, clock, owner)
    brand_id = new_brand(db, owner)
    # Only the brand says it was sent: shown as that, and held against nobody.
    seen = record(client, creator, brand_id)
    assert (seen["deals_paid_unconfirmed"], seen["deals_completed"]) == (1, 0)

    clock.advance(timedelta(days=3))
    denied = client.post(
        f"/api/v1/deal-memos/{memo}/payment/not-received", headers=creator.headers
    )
    assert denied.status_code == 200, denied.text

    assert record(client, creator, brand_id)["deals_not_received"] == 1


def test_a_brand_received_from_someone_else_carries_its_new_owner_s_debts(
    client, db, clock, owner
):
    """The way round it: have a friend open the clean brand and hand it back."""
    approved_deal(client, db, clock, owner)
    clock.advance(LONG_UNPAID)
    handed_over(client, db, clock, owner)
    friend = team.person(db, clock)[0]
    clean = new_brand(db, friend)
    db.get(Brand, uuid.UUID(clean)).account_id = owner.account_id
    db.commit()

    assert record(client, friend, clean)["deals_unpaid"] == 1


def test_a_brand_handed_back_counts_each_debt_once(client, db, clock, owner):
    approved_deal(client, db, clock, owner)
    clock.advance(LONG_UNPAID)
    brand_id = brand_id_of(db, owner)
    taker = handed_over(client, db, clock, owner)
    member = next(
        m
        for m in client.get(team.TEAM, headers=taker.headers).json()["members"]
        if m["first_name"] == "Adhi"
    )
    back = piece2.hand_over(client, taker, member["id"], "Kavi", taker=owner)
    assert back.status_code == 200, back.text
    assert record(client, owner, brand_id)["deals_unpaid"] == 1

    second = team.join(client, db, clock, owner, "campaigns", "Mani")
    again = piece2.hand_over(client, owner, second.member_id)  # type: ignore[attr-defined]
    assert again.status_code == 200, again.text
    # Handed over twice: two rows, and the debt is within only the first.
    assert record(client, owner, new_brand(db, owner))["deals_unpaid"] == 1


def handed_back(client, taker: User, to: str, name: str, back_to: User) -> None:
    team_now = client.get(team.TEAM, headers=taker.headers).json()["members"]
    member = next(m["id"] for m in team_now if m["first_name"] == to)
    back = piece2.hand_over(client, taker, member, name, taker=back_to)
    assert back.status_code == 200, back.text


def test_an_indebted_brand_cannot_be_dumped_on_someone(client, db, clock, owner):
    """Made its owner without being asked, they hand it straight back."""
    approved_deal(client, db, clock, owner)
    clock.advance(LONG_UNPAID)
    taker = handed_over(client, db, clock, owner)
    clock.advance(timedelta(minutes=1))
    handed_back(client, taker, "Adhi", "Kavi", owner)

    seen = record(client, owner, new_brand(db, taker))

    assert (seen["deals_unpaid"], seen["currently_overdue"]) == (0, 0)


def test_each_owner_in_a_chain_carries_only_the_deals_of_their_time(
    client, db, clock, owner
):
    first = creator_user(db, clock)
    approved_deal(client, db, clock, owner, first)
    clock.advance(timedelta(minutes=1))
    middle = handed_over(client, db, clock, owner)
    clock.advance(timedelta(minutes=1))
    for _ in range(2):
        approved_deal(client, db, clock, middle)
    # Theirs to be told of: the two they agreed, not the one they were handed.
    told = client.get(piece2.OWNERSHIP, headers=middle.headers).json()
    assert told["unsettled_deals"] == 2
    clock.advance(timedelta(minutes=1))
    last = team.join(client, db, clock, middle, "campaigns", "Mani")
    done = piece2.hand_over(client, middle, last.member_id, "Kavi")  # type: ignore[attr-defined]
    assert done.status_code == 200, done.text
    clock.advance(LONG_UNPAID)

    unpaid = {
        who: record(client, first, new_brand(db, user))["deals_unpaid"]
        for who, user in (("first", owner), ("middle", middle))
    }

    assert unpaid == {"first": 1, "middle": 2}
    assert record(client, first, brand_id_of(db, last))["deals_unpaid"] == 3


def test_a_carried_debt_under_dispute_is_not_called_unpaid(client, db, clock, owner):
    creator = creator_user(db, clock)
    memo = approved_deal(client, db, clock, owner, creator)
    clock.advance(LONG_UNPAID)
    raised = client.post(
        f"/api/v1/deal-memos/{memo}/payment/dispute",
        json={"reason": "It has not arrived in my bank."},
        headers=creator.headers,
    )
    assert raised.status_code == 201, raised.text
    handed_over(client, db, clock, owner)

    seen = record(client, creator, new_brand(db, owner))

    assert (seen["deals_unpaid"], seen["currently_overdue"]) == (0, 1)


def test_an_unrelated_brand_is_untouched_and_a_list_reads_the_same(
    client, db, clock, owner
):
    approved_deal(client, db, clock, owner)
    clock.advance(LONG_UNPAID)
    old = uuid.UUID(brand_id_of(db, owner))
    handed_over(client, db, clock, owner)
    carrying = uuid.UUID(new_brand(db, owner))
    bystander = uuid.UUID(new_brand(db, team.person(db, clock)[0]))
    today = india_date(clock.now)

    listed = reliability.for_brands(db, {old, carrying, bystander}, today)

    assert {b: r.deals_unpaid for b, r in listed.items()} == {
        old: 1,
        carrying: 1,
        bystander: 0,
    }
    for brand_id, found in listed.items():
        assert found == reliability.for_brand(db, brand_id, today)


def test_many_carrying_brands_cost_no_query_each(client, db, clock, owner, unlimited):
    approved_deal(client, db, clock, owner)
    clock.advance(LONG_UNPAID)
    old = uuid.UUID(brand_id_of(db, owner))
    handed_over(client, db, clock, owner)
    today = india_date(clock.now)
    one = {uuid.UUID(new_brand(db, owner))}
    many = set(one)
    for _ in range(5):
        user = team.person(db, clock)[0]
        many.add(uuid.UUID(new_brand(db, user)))
        db.add(
            BrandHandover(
                brand_id=old,
                former_owner_account_id=user.account_id,
                created_at=clock.now,
                updated_at=clock.now,
            )
        )
    db.commit()

    with count_queries() as few:
        reliability.for_brands(db, one, today)
    with count_queries() as more:
        records = reliability.for_brands(db, many, today)

    assert [r.deals_unpaid for r in records.values()] == [1] * 6
    # The savepoint the test's own commit opens is not a read.
    reads = [[s for s in run if s.startswith("SELECT")] for run in (few, more)]
    assert len(reads[0]) == len(reads[1]) == 4


def test_a_refused_hand_over_leaves_no_trace(client, db, clock, owner):
    taker = team.join(client, db, clock, owner, "campaigns", "Kavi")
    new_brand(db, taker)
    refused = piece2.hand_over(client, owner, taker.member_id)  # type: ignore[attr-defined]
    team.problem(refused, 409, "owns_a_brand")
    assert db.scalars(select(BrandHandover.id)).all() == []


# --- told before confirming -------------------------------------------------------


def test_the_owner_is_told_how_many_deals_stay_with_them(client, db, clock, owner):
    done = creator_user(db, clock)
    memo = approved_deal(client, db, clock, owner, done)
    pay(client, owner, memo)
    confirm(client, done, memo)
    for _ in range(2):
        approved_deal(client, db, clock, owner)

    told = client.get(piece2.OWNERSHIP, headers=owner.headers)

    assert (told.status_code, told.json()) == (200, {"unsettled_deals": 2, "offer": None})


def test_a_memo_nobody_has_accepted_is_not_a_deal_that_stays(client, db, clock, owner):
    memo = db.get(
        DealMemo, uuid.UUID(accepted_memo(client, owner, creator_user(db, clock)))
    )
    memo.status, memo.accepted_at = "sent", None
    db.commit()

    told = client.get(piece2.OWNERSHIP, headers=owner.headers)

    assert told.json()["unsettled_deals"] == 0


def test_the_team_may_read_it_and_nobody_else(client, db, clock, owner):
    approved_deal(client, db, clock, owner)
    member = team.join(client, db, clock, owner, "finance")
    outsider = new_brand_user(db, clock)

    assert client.get(piece2.OWNERSHIP, headers=member.headers).json() == {
        "unsettled_deals": 1,
        "offer": None,
    }
    assert client.get(piece2.OWNERSHIP, headers=outsider.headers).json() == {
        "unsettled_deals": 0,
        "offer": None,
    }
    creator = creator_user(db, clock)
    team.problem(
        client.get(piece2.OWNERSHIP, headers=creator.headers), 403, "role_not_allowed"
    )
    assert client.get(piece2.OWNERSHIP).status_code == 401


def test_reading_it_is_rate_limited(client, owner):
    answers = [
        client.get(piece2.OWNERSHIP, headers=owner.headers).status_code for _ in range(61)
    ]
    assert (answers[59], answers[60]) == (200, 429)
