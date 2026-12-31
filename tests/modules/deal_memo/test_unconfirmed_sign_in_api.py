"""The other side of a deal is told of an unconfirmed sign-in (AU1), through the API.

A plain yes or no on the deal, for whoever deals with the account, only while
a session a return limits is live. The account itself is never told by it.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.modules.auth import return_service, service, sessions
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.brand_team import BrandMember
from app.modules.auth.models.passkey import Passkey
from tests.deal_flow import MEMOS_URL, User
from tests.factories import create_account
from tests.modules.deal_memo.test_older_deals_api import DEALS, JUST_NOW, Pair
from tests.query_counts import count_queries, queries_for

FIELD = "counterparty_sign_in_unconfirmed"
MINE = f"{MEMOS_URL}/mine"
SIDES = [("brand", "creator"), ("creator", "brand")]


@pytest.fixture
def pair(db, clock) -> Pair:
    return Pair(db, clock)


def one(client, user: User | dict, memo_id: str) -> bool:
    headers = user if isinstance(user, dict) else user.headers
    answer = client.get(f"{MEMOS_URL}/{memo_id}", headers=headers)
    assert answer.status_code == 200, answer.text
    return answer.json()[FIELD]


def listed(client, user: User | dict) -> dict[str, bool]:
    headers = user if isinstance(user, dict) else user.headers
    answer = client.get(MINE, headers=headers, params={"limit": 50})
    assert answer.status_code == 200, answer.text
    return {item["id"]: item[FIELD] for item in answer.json()["items"]}


# --- who is told, and of which deals -----------------------------------------------------


@pytest.mark.parametrize(("limited", "other"), SIDES)
def test_the_other_side_is_told_on_every_open_deal_and_no_ended_one(
    client, pair, limited, other
):
    made = {name: pair.deal(**rows) for name, (rows, _) in DEALS.items()}
    reader = getattr(pair, other)
    assert not any(listed(client, reader).values())

    pair.limited(getattr(pair, limited))

    told = listed(client, reader)
    for name, (_, card) in DEALS.items():
        if name == "draft" and other == "creator":
            assert made[name] not in told  # Not theirs to see.
            continue
        assert told[made[name]] is (card is not None), name
        assert one(client, reader, made[name]) is (card is not None), name


@pytest.mark.parametrize(("limited", "other"), SIDES)
def test_a_deal_begun_since_the_return_is_told_too(client, pair, limited, other):
    since = pair.deal(before=-JUST_NOW)

    pair.limited(getattr(pair, limited))

    assert one(client, getattr(pair, other), since) is True


@pytest.mark.parametrize(("limited", "other"), SIDES)
def test_the_limited_side_is_told_nothing_about_itself(client, pair, limited, other):
    """Neither the limited session nor the owner's own reads it of
    themselves: theirs says how the other side signed in."""
    since = pair.deal(before=-JUST_NOW)
    own = getattr(pair, limited)
    headers = pair.limited(own)

    assert listed(client, headers) == {since: False}
    assert listed(client, own) == {since: False}
    assert one(client, headers, since) is one(client, own, since) is False


@pytest.mark.parametrize(("limited", "other"), SIDES)
def test_only_deals_with_that_account_are_told(client, db, clock, pair, limited, other):
    mine = pair.deal()
    stranger = Pair(db, clock)
    theirs = stranger.deal()

    pair.limited(getattr(pair, limited))

    assert one(client, getattr(pair, other), mine) is True
    assert one(client, getattr(stranger, other), theirs) is False
    # And someone on neither side is told nothing at all.
    for user in (stranger.brand, stranger.creator):
        assert client.get(f"{MEMOS_URL}/{mine}", headers=user.headers).status_code == 404
    assert client.get(f"{MEMOS_URL}/{mine}").status_code == 401


def test_a_brands_side_is_its_owners_sign_ins_and_the_whole_team_is_told(
    client, db, clock, pair
):
    memo_id = pair.deal()
    member = create_account(db, "brand")
    db.add(
        BrandMember(
            brand_id=pair.brand_id,
            account_id=member.id,
            role="admin",
            first_name="Ravi",
            created_at=clock.now,
            updated_at=clock.now,
        )
    )
    db.commit()
    ravi = User(member.id, "brand", clock)

    # A limited member cannot reach the brand, so the creator has nothing to
    # be told; the creator's own limited sign-in, every member reads.
    pair.limited(ravi)
    assert one(client, pair.creator, memo_id) is False
    assert one(client, ravi, memo_id) is False
    pair.limited(pair.creator)
    assert one(client, ravi, memo_id) is True


# --- while, and only while, that session is live --------------------------------------------


def row_of(db, user: User) -> AuthSession:
    return db.scalars(
        select(AuthSession).where(AuthSession.account_id == user.account_id)
    ).one()


@pytest.mark.parametrize("ended", ["logged_out", "ran_out", "vouched_for"])
@pytest.mark.parametrize(("limited", "other"), SIDES)
def test_it_goes_when_that_session_does(client, db, clock, pair, limited, other, ended):
    memo_id = pair.deal()
    user, reader = getattr(pair, limited), getattr(pair, other)
    pair.limited(user)
    session = row_of(db, user)
    assert one(client, reader, memo_id) is True

    if ended == "logged_out":
        sessions.end_one(db, user.account_id, session.family_id, clock.now)
    elif ended == "ran_out":
        session.expires_at = clock.now + timedelta(minutes=1)
        db.flush()
        assert one(client, reader, memo_id) is True
        clock.advance(timedelta(minutes=1))
    else:
        # What vouching for one session will do to it: trust it, and no other.
        db.execute(
            update(AuthSession)
            .where(AuthSession.id == session.id)
            .values(untrusted_return_id=None)
        )
    db.commit()

    assert one(client, reader, memo_id) is False
    assert listed(client, reader) == {memo_id: False}


def test_it_goes_when_the_owner_proves_the_account_is_theirs(client, db, clock, pair):
    memo_id = pair.deal()
    pair.limited(pair.creator)
    owner = db.get_one(Account, pair.creator.account_id)

    assert return_service.on_passkey_sign_in(db, owner, Passkey(), clock.now) is None
    db.commit()

    assert one(client, pair.brand, memo_id) is False


def test_a_refresh_keeps_it_and_two_limited_sessions_outlive_one(client, db, clock, pair):
    memo_id = pair.deal()
    pair.limited(pair.creator)
    opened = db.scalars(select(AccountReturn)).one()
    first = row_of(db, pair.creator).family_id
    second = service.issue_session(
        db,
        db.get_one(Account, pair.creator.account_id),
        uuid.uuid4(),
        clock.now,
        untrusted_return_id=opened.id,
    )
    db.commit()

    sessions.end_one(db, pair.creator.account_id, first, clock.now)
    refreshed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": second.refresh_token}
    )
    assert refreshed.status_code == 200, refreshed.text

    assert one(client, pair.brand, memo_id) is True


def test_an_ordinary_sign_in_never_sets_it(client, db, clock, pair):
    memo_id = pair.deal()
    for user in (pair.brand, pair.creator):
        account = db.get_one(Account, user.account_id)
        service.issue_session(db, account, uuid.uuid4(), clock.now)
    db.commit()

    for user in (pair.brand, pair.creator):
        assert one(client, user, memo_id) is False
        assert listed(client, user) == {memo_id: False}


# --- where the brand pays --------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["owed", "ended_owed"])
def test_the_pay_screen_says_it_too(client, db, pair, kind):
    memo_id = pair.deal(**DEALS[kind][0])
    url = f"{MEMOS_URL}/{memo_id}/payment/pay-details"

    def pay() -> dict:
        answer = client.get(url, headers=pair.brand.headers)
        assert answer.status_code == 200, answer.text
        return answer.json()

    before = pay()
    assert before[FIELD] is False
    pair.limited(pair.brand)  # The brand's own says nothing of the creator.
    assert pay() == before
    pair.limited(pair.creator)

    assert pay() == before | {FIELD: True}
    assert client.get(url, headers=pair.creator.headers).status_code == 403


# --- the cost ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("limited", "other"), SIDES)
def test_a_longer_list_costs_no_more_queries(client, db, pair, limited, other):
    pair.deal(**DEALS["owed"][0])
    pair.limited(getattr(pair, limited))
    headers = getattr(pair, other).headers

    def cost() -> int:
        db.commit()
        db.expunge_all()
        return queries_for(client, MINE, headers, {"limit": 50})

    short = cost()
    for rows, _ in DEALS.values():
        pair.deal(**rows)

    assert cost() == short
    db.expunge_all()
    with count_queries() as statements:
        assert len(listed(client, headers)) > 10
    assert len([s for s in statements if "untrusted_return_id IS NOT NULL" in s]) == 1


def test_nothing_is_kept_on_the_deal(client, db, pair):
    """Worked out on each read, which writes nothing."""
    memo_id = pair.deal(**DEALS["owed"][0])
    pair.limited(pair.creator)

    with count_queries() as statements:
        assert one(client, pair.brand, memo_id) is True

    assert not [s for s in statements if s.startswith(("INSERT", "UPDATE", "DELETE"))]
