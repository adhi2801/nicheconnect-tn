"""A new owner accepts before a brand is theirs (D-251).

The rules worth proving: an offer changes nothing by itself; only the member
it was made to can answer it, once, within 7 days; they accept exactly the
unfinished deals they were shown, on the terms shown; they choose whether the
former owner stays; and it ends when withdrawn, declined, lapsed, or when
either side leaves or can no longer own a brand.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import BrandHandover, BrandHandoverOffer
from app.modules.deal_memo.models import DealMemo
from app.modules.me import export_service, handover_service
from tests.deal_flow import accepted_memo, creator_user
from tests.modules.me import test_account_deletion_erasure as erasing
from tests.modules.me import test_team_api as team
from tests.modules.me.test_team_piece2_api import (
    MY_OFFERS,
    OWNERSHIP,
    accept,
    kinds_for,
    offer,
    shown_to,
)
from tests.query_counts import queries_for

owner = team.owner
problem = team.problem
WEEK = timedelta(days=7)
NOTHING_ON = handover_service._taking_on([]).seen
YES = {"seen": NOTHING_ON, "keep_former_owner_as_admin": True}


@pytest.fixture
def taker(client, db, clock, owner):
    return team.join(client, db, clock, owner, "campaigns", "Kavi")


@pytest.fixture
def offered(client, owner, taker) -> str:
    made = offer(client, owner, taker.member_id)
    assert made.status_code == 201, made.text
    return made.json()["id"]


def owner_of(db, member) -> uuid.UUID | None:
    db.expire_all()
    return db.scalar(select(Brand.id).where(Brand.account_id == member.account_id))


def say(client, user, offer_id: str, answer: str, **body):
    return client.post(
        f"{MY_OFFERS}/{offer_id}/{answer}", json=body or None, headers=user.headers
    )


def test_an_offer_changes_nothing_until_it_is_accepted(
    client, db, clock, owner, taker, offered
):
    accepted_memo(client, owner, creator_user(db, clock))

    assert owner_of(db, taker) is None
    assert owner_of(db, owner) is not None
    assert "team_role_changed" not in kinds_for(db, taker)
    # The offer names who made it; the notice does not, or erasing them would
    # leave their name behind.
    assert "Adhi" not in str(shown_to(client, taker, "brand_offer_received"))
    (mine,) = client.get(MY_OFFERS, headers=taker.headers).json()
    assert (mine["id"], mine["offered_by_first_name"], mine["unfinished_deals"]) == (
        offered,
        "Adhi",
        1,
    )
    waiting = client.get(OWNERSHIP, headers=owner.headers).json()["offer"]
    assert (waiting["id"], waiting["member_id"]) == (offered, taker.member_id)

    assert accept(client, taker).status_code == 200

    assert owner_of(db, taker) is not None
    # The proof that they agreed.
    kept = db.get_one(BrandHandoverOffer, uuid.UUID(offered))
    assert (kept.accepted_at, kept.withdrawn_at) == (clock.now, None)
    assert client.get(MY_OFFERS, headers=taker.headers).json() == []


@pytest.mark.parametrize("keep", [True, False])
def test_the_new_owner_chooses_whether_the_former_one_stays(
    client, db, owner, taker, offered, keep
):
    accepted = accept(client, taker, keep=keep)

    assert accepted.status_code == 200, accepted.text
    names = [m["first_name"] for m in accepted.json()["members"]]
    assert names == (["Adhi"] if keep else [])
    told = {"team_role_changed", "team_removed"} & set(kinds_for(db, owner))
    assert told == {"team_role_changed" if keep else "team_removed"}
    if not keep:
        assert shown_to(client, owner, "team_removed")["reason"] == "handed_over"
    acting = client.get(team.TEAM, headers=owner.headers)
    assert acting.status_code == (200 if keep else 409)


def test_nobody_is_made_to_choose_by_default(client, taker, offered):
    unsaid = say(client, taker, offered, "accept", seen=NOTHING_ON)
    assert unsaid.status_code == 422


def unanswered(client, db, owner, creator) -> DealMemo:
    """A memo sent to a creator who has not answered."""
    memo = db.get(DealMemo, uuid.UUID(accepted_memo(client, owner, creator)))
    memo.status, memo.accepted_at = "sent", None
    db.commit()
    return memo


def test_deals_added_after_they_looked_must_be_looked_at_again(
    client, db, clock, owner, taker, offered
):
    accepted_memo(client, owner, creator_user(db, clock))

    problem(accept(client, taker, seen=NOTHING_ON), 409, "handover_deals_changed")
    assert owner_of(db, taker) is None

    assert accept(client, taker).status_code == 200


def test_deals_still_waiting_for_a_creator_are_shown_too(
    client, db, clock, owner, taker, offered
):
    """Sent before, accepted after: they would be the new owner's to pay."""
    unanswered(client, db, owner, creator_user(db, clock))

    (mine,) = client.get(MY_OFFERS, headers=taker.headers).json()

    assert (mine["unfinished_deals"], mine["not_agreed_yet"]) == (0, 1)
    problem(accept(client, taker, seen=NOTHING_ON), 409, "handover_deals_changed")


def test_one_deal_swapped_for_another_is_a_change(
    client, db, clock, owner, taker, offered
):
    creator = creator_user(db, clock)
    first = unanswered(client, db, owner, creator)
    (before,) = client.get(MY_OFFERS, headers=taker.headers).json()
    declined = client.post(
        f"/api/v1/deal-memos/{first.id}/decline", json={}, headers=creator.headers
    )
    assert declined.status_code == 200, declined.text
    unanswered(client, db, owner, creator_user(db, clock))
    (after,) = client.get(MY_OFFERS, headers=taker.headers).json()

    assert before["not_agreed_yet"] == after["not_agreed_yet"] == 1
    problem(accept(client, taker, seen=before["seen"]), 409, "handover_deals_changed")


def test_a_fee_raised_after_they_looked_is_a_change(
    client, db, clock, owner, taker, offered
):
    """The same deal, still not agreed, sent again for far more."""
    creator = creator_user(db, clock)
    memo_id = unanswered(client, db, owner, creator).id
    url = f"/api/v1/deal-memos/{memo_id}"
    (before,) = client.get(MY_OFFERS, headers=taker.headers).json()
    asked = client.post(
        f"{url}/request-change",
        json={"message": "Could the fee be higher, please?"},
        headers=creator.headers,
    )
    assert asked.status_code == 200, asked.text
    raised = client.patch(
        url, json={"fee_amount_paise": 9_000_000}, headers=owner.headers
    )
    assert raised.status_code == 200, raised.text
    assert client.post(f"{url}/send", headers=owner.headers).status_code == 200
    (after,) = client.get(MY_OFFERS, headers=taker.headers).json()

    assert before["not_agreed_yet"] == after["not_agreed_yet"] == 1
    problem(accept(client, taker, seen=before["seen"]), 409, "handover_deals_changed")
    assert accept(client, taker, seen=after["seen"]).status_code == 200


def test_a_deal_agreed_after_they_looked_is_a_change(
    client, db, clock, owner, taker, offered
):
    creator = creator_user(db, clock)
    memo = unanswered(client, db, owner, creator)
    (before,) = client.get(MY_OFFERS, headers=taker.headers).json()
    agreed = client.post(f"/api/v1/deal-memos/{memo.id}/accept", headers=creator.headers)
    assert agreed.status_code == 200, agreed.text

    problem(accept(client, taker, seen=before["seen"]), 409, "handover_deals_changed")


def test_erasing_the_member_erases_the_offer_made_to_them(
    client, db, clock, taker, offered
):
    # They own no brand, so the member's own account is all there is.
    account = db.get_one(Account, taker.account_id)
    assert account.phone is not None
    erasing.due(db, erasing.Person(taker, account.id, account.id, account.phone), clock)
    assert erasing.run(db, clock).erased == 1

    assert db.scalars(select(BrandHandoverOffer.id)).all() == []


def test_many_offers_cost_no_query_each(client, db, clock, unlimited):
    member, phone = team.person(db, clock)

    def offered_by(brands: int) -> None:
        for _ in range(brands):
            giver = team.brand_user(db, clock)
            made = client.post(
                team.INVITES,
                json={"phone": phone, "role": "campaigns", "first_name": "Kavi"},
                headers=giver.headers,
            )
            joined = client.post(
                f"{team.MY_INVITES}/{made.json()['id']}/accept",
                json={},
                headers=member.headers,
            )
            accepted_memo(client, giver, creator_user(db, clock))
            assert offer(client, giver, joined.json()["id"]).status_code == 201

    offered_by(1)
    few = queries_for(client, MY_OFFERS, member.headers)
    offered_by(4)

    assert len(client.get(MY_OFFERS, headers=member.headers).json()) == 5
    assert queries_for(client, MY_OFFERS, member.headers) == few


def test_an_owner_whose_account_is_closing_cannot_offer(client, db, clock, owner, taker):
    leaving = db.get_one(Account, owner.account_id)
    leaving.deletion_requested_at = clock.now
    leaving.deletion_takes_effect_at = clock.now + timedelta(days=30)
    db.commit()

    problem(offer(client, owner, taker.member_id), 409, "cannot_offer_brand")


def test_each_side_s_export_says_which_they_were(
    client, db, clock, owner, taker, offered
):
    def sections(user) -> dict:
        account = db.get_one(Account, user.account_id)
        return {
            s.name: s.records
            for s in export_service._account_sections(db, account)
            if "offers" in s.name
        }

    ((name, (made,)),) = sections(owner).items()
    assert (name, made["first_name"]) == ("brand_offers_made", "Adhi")
    ((name, (received,)),) = sections(taker).items()
    assert name == "brand_offers_received"
    assert "first_name" not in received


def test_only_the_member_it_was_made_to_can_answer(
    client, db, clock, owner, taker, offered
):
    other = team.join(client, db, clock, owner, "campaigns", "Ravi")
    outsider = team.person(db, clock)[0]
    for user in (owner, other, outsider):
        assert client.get(MY_OFFERS, headers=user.headers).json() == []
        for answer, body in (("accept", YES), ("decline", {})):
            refused = say(client, user, offered, answer, **body)
            problem(refused, 404, "handover_offer_not_found")
    assert say(client, taker, str(uuid.uuid4()), "decline").status_code == 404
    assert client.post(f"{MY_OFFERS}/{offered}/accept", json=YES).status_code == 401


@pytest.mark.parametrize(
    ("wait", "status"), [(WEEK - timedelta(seconds=1), 200), (WEEK, 404)]
)
def test_it_lapses_after_a_week(client, clock, taker, offered, wait, status):
    clock.advance(wait)
    assert say(client, taker, offered, "accept", **YES).status_code == status


def test_a_declined_offer_is_over_and_the_owner_is_told(
    client, db, owner, taker, offered
):
    assert say(client, taker, offered, "decline").status_code == 204

    assert "brand_offer_declined" in kinds_for(db, owner)
    problem(say(client, taker, offered, "accept", **YES), 404, "handover_offer_not_found")
    # Still on the team as they were, and can be asked again.
    assert client.get(team.TEAM, headers=taker.headers).json()["your_role"] == "campaigns"
    assert offer(client, owner, taker.member_id).status_code == 201


def test_the_owner_takes_it_back(client, db, clock, owner, taker, offered):
    admin = team.join(client, db, clock, owner, "admin", "Mani")
    problem(
        client.delete(OWNERSHIP, headers=admin.headers), 403, "brand_role_not_allowed"
    )
    assert client.delete(OWNERSHIP, headers=owner.headers).status_code == 204

    problem(say(client, taker, offered, "accept", **YES), 404, "handover_offer_not_found")
    problem(
        client.delete(OWNERSHIP, headers=owner.headers), 404, "handover_offer_not_found"
    )


def test_one_open_offer_a_brand_and_a_lapsed_one_makes_room(
    client, db, clock, owner, taker, offered
):
    other = team.join(client, db, clock, owner, "campaigns", "Ravi")
    problem(offer(client, owner, other.member_id), 409, "handover_offer_exists")

    clock.advance(WEEK)

    assert offer(client, owner, other.member_id).status_code == 201


def test_it_ends_when_the_member_leaves(client, db, owner, taker, offered):
    brand_id = owner_of(db, owner)
    left = client.delete(f"/api/v1/me/teams/{brand_id}", headers=taker.headers)
    assert left.status_code == 204

    assert client.get(MY_OFFERS, headers=taker.headers).json() == []
    problem(say(client, taker, offered, "accept", **YES), 404, "handover_offer_not_found")
    assert client.get(OWNERSHIP, headers=owner.headers).json()["offer"] is None


@pytest.mark.parametrize(
    ("side", "status", "code"),
    [
        ("owner", 404, "handover_offer_not_found"),
        ("taker", 409, "cannot_take_brand"),
    ],
)
def test_neither_side_may_be_deleting_their_account(
    client, db, clock, owner, taker, offered, side, status, code
):
    leaving = db.get_one(Account, {"owner": owner, "taker": taker}[side].account_id)
    leaving.deletion_requested_at = clock.now
    leaving.deletion_takes_effect_at = clock.now + timedelta(days=30)
    db.commit()

    problem(say(client, taker, offered, "accept", **YES), status, code)
    assert owner_of(db, taker) is None
    if side == "owner":
        assert client.get(MY_OFFERS, headers=taker.headers).json() == []


def test_someone_who_made_a_brand_meanwhile_cannot_take_another(
    client, db, owner, taker, offered
):
    from tests.factories import build_brand

    db.add(build_brand(db, account_id=taker.account_id, email="kavi@example.com"))
    db.commit()

    problem(say(client, taker, offered, "accept", **YES), 409, "owns_a_brand")


def test_a_failure_halfway_leaves_everything_as_it_was(
    client, db, owner, taker, offered, monkeypatch
):
    def fail(*args, **kwargs):
        raise RuntimeError("the last step failed")

    monkeypatch.setattr(handover_service.takedowns, "move_owner", fail)
    account = db.get_one(Account, taker.account_id)
    with pytest.raises(RuntimeError), db.begin_nested():
        handover_service.accept(
            db, account, uuid.UUID(offered), NOTHING_ON, True, taker.clock.now
        )

    assert owner_of(db, taker) is None
    assert db.scalars(select(BrandHandover.id)).all() == []
    assert db.get_one(BrandHandoverOffer, uuid.UUID(offered)).accepted_at is None


@pytest.mark.parametrize(
    ("column", "value", "rule"),
    [
        ("first_name", " Adhi", "ck_brand_handover_offer_first_name_shape"),
        ("expires_at", 8, "ck_brand_handover_offer_lifetime_within_limit"),
        ("declined_at", 0, "ck_brand_handover_offer_ends_once"),
    ],
)
def test_the_database_refuses_a_bad_offer(db, clock, offered, column, value, rule):
    """Raw SQL, past the model: an offer already accepted, then changed."""
    if isinstance(value, int):
        value = clock.now + timedelta(days=value)
    table = BrandHandoverOffer.__table__
    changes = {"accepted_at": clock.now, column: value}
    with pytest.raises(IntegrityError, match=rule), db.begin_nested():
        db.execute(
            table.update().where(table.c.id == uuid.UUID(offered)).values(**changes)
        )


def test_the_database_holds_one_open_offer_a_brand(db, offered):
    with (
        pytest.raises(IntegrityError, match="uq_brand_handover_offer_open"),
        db.begin_nested(),
    ):
        db.execute(
            text(
                "INSERT INTO brand_handover_offer (brand_id, member_id,"
                " offered_by_account_id, first_name, expires_at, created_at)"
                " SELECT brand_id, member_id, offered_by_account_id, first_name,"
                " expires_at, created_at FROM brand_handover_offer WHERE id = :i"
            ),
            {"i": offered},
        )
