"""The one card a limited session gets for each older open deal (AU1).

Rows are written straight to the database, so that each deal is at one known
stage and began at a known moment.
"""

import uuid
from datetime import date, timedelta

import pytest

from app.modules.auth.models.brand_team import BrandMember
from app.modules.campaigns.models import Application
from app.modules.deal_memo.deal_card_router import READ_LIMIT
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from app.modules.payment_status.models import PaymentStatus
from tests.deal_flow import LINK, MEMOS_URL, User
from tests.factories import (
    build_brand,
    build_campaign,
    build_creator,
    create_account,
    fake_rrn,
)
from tests.limited_sessions import limited_headers
from tests.query_counts import count_queries, queries_for

URL = "/api/v1/me/older-deals"
FEE = 800_000
WORK_ON, PAY_ON = date(2026, 12, 31), date(2027, 1, 7)
WORK = {"kind": "work", "due_on": "2026-12-31"}
PAY = {"kind": "payment", "due_on": "2027-01-07"}
BRANDS_NAME, CREATORS_NAME = "Thendral Sweets", "Priya Eats"
LONG_AGO, JUST_NOW = timedelta(days=60), timedelta(hours=1)

# Each deal's rows, and the stage and next date its card says; None: no card.
DEALS = {
    "draft": ({"status": "draft"}, ("draft", WORK)),
    "sent": ({"status": "sent"}, ("memo_sent", WORK)),
    "sent_back": ({"status": "change_requested"}, ("memo_sent", WORK)),
    "undated": ({"status": "sent", "content_due_on": None}, ("memo_sent", None)),
    "agreed": ({"status": "accepted"}, ("agreed", WORK)),
    "waiting": ({"status": "accepted", "proof": "submitted"}, ("in_progress", WORK)),
    "owed": (
        {"status": "accepted", "proof": "approved", "payment": "due"},
        ("payment", PAY),
    ),
    "said_sent": (
        {"status": "accepted", "proof": "approved", "payment": "marked"},
        ("payment", PAY),
    ),
    # Approved by the clock and not read since: no payment record to date it.
    "by_the_clock": (
        {"status": "accepted", "proof": "submitted", "proof_age": LONG_AGO},
        ("payment", None),
    ),
    "barter": ({"status": "accepted", "fee": None}, ("agreed", WORK)),
    "ended_owed": (
        {"status": "cancelled", "proof": "approved", "payment": "due"},
        ("cancelled", PAY),
    ),
    # Its window ran out before it was cancelled, so its work is still owed.
    "ended_after_the_clock": (
        {"status": "cancelled", "proof": "submitted", "proof_age": LONG_AGO},
        ("cancelled", None),
    ),
    "finished": (
        {"status": "accepted", "proof": "approved", "payment": "confirmed"},
        None,
    ),
    "declined": ({"status": "declined"}, None),
    "cancelled": ({"status": "cancelled"}, None),
    # Handed in, and cancelled before the window ran out: nothing approved.
    "ended_unanswered": ({"status": "cancelled", "proof": "submitted"}, None),
    "ended_paid": (
        {"status": "cancelled", "proof": "approved", "payment": "confirmed"},
        None,
    ),
    "barter_done": ({"status": "accepted", "fee": None, "proof": "approved"}, None),
    "barter_by_the_clock": (
        {
            "status": "accepted",
            "fee": None,
            "proof": "submitted",
            "proof_age": LONG_AGO,
        },
        None,
    ),
}


class Pair:
    """A brand and a creator, and the deals between them."""

    def __init__(self, db, clock):
        self.db, self.clock = db, clock
        self.opened = clock.now - timedelta(hours=2)
        brand = build_brand(
            db, name=BRANDS_NAME, email=f"b-{uuid.uuid4().hex[:12]}@example.com"
        )
        creator = build_creator(
            db, display_name=CREATORS_NAME, handle=f"c{uuid.uuid4().hex[:12]}"
        )
        db.add_all([brand, creator])
        db.flush()
        self.brand_id, self.creator_id = brand.id, creator.id
        self.brand = User(brand.account_id, "brand", clock)
        self.creator = User(creator.account_id, "creator", clock)

    def deal(
        self,
        *,
        status="accepted",
        fee=FEE,
        content_due_on=WORK_ON,
        proof=None,
        proof_age=JUST_NOW,
        payment=None,
        before=timedelta(days=70),
    ) -> str:
        """A deal begun that long before the return opened. The id."""
        db, now, began = self.db, self.clock.now, self.opened - before
        campaign = build_campaign(db, brand_id=self.brand_id, created_at=began)
        db.add(campaign)
        db.flush()
        application = Application(
            campaign_id=campaign.id,
            creator_id=self.creator_id,
            pitch="I film street food in Madurai.",
            status="accepted",
            status_changed_at=began,
            created_at=began,
        )
        db.add(application)
        db.flush()
        ended = status == "cancelled"
        memo = DealMemo(
            application_id=application.id,
            deliverables="3 Instagram reels.",
            fee_amount_paise=fee,
            content_due_on=content_due_on,
            status=status,
            sent_at=None if status == "draft" else began,
            accepted_at=began if status in {"accepted", "cancelled"} else None,
            cancelled_at=now if ended else None,
            cancellation_kind="cancelled_by_creator" if ended else None,
            created_at=began,
        )
        db.add(memo)
        db.flush()
        if proof is not None:
            db.add(
                DeliverableProof(
                    deal_memo_id=memo.id,
                    content_url=LINK,
                    format="reel",
                    status=proof,
                    approved_at=now if proof == "approved" else None,
                    created_at=now - proof_age,
                )
            )
        if payment is not None:
            marked = payment in {"marked", "confirmed"}
            db.add(
                PaymentStatus(
                    deal_memo_id=memo.id,
                    amount_paise=fee,
                    due_on=PAY_ON,
                    method="upi" if marked else None,
                    reference=fake_rrn() if marked else None,
                    marked_paid_at=now if marked else None,
                    confirmed_at=now if payment == "confirmed" else None,
                )
            )
        db.commit()
        return str(memo.id)

    def limited(self, user: User) -> dict[str, str]:
        return limited_headers(
            self.db, user.account_id, opened=self.opened, now=self.clock.now
        )


@pytest.fixture
def pair(db, clock) -> Pair:
    return Pair(db, clock)


def page(client, headers, **params) -> dict:
    answer = client.get(URL, headers=headers, params=params)
    assert answer.status_code == 200, answer.text
    return answer.json()


def ids(found: dict) -> list[str]:
    return [card["id"] for card in found["items"]]


# --- which deals, and what each card says ------------------------------------------------


@pytest.mark.parametrize("side", ["brand", "creator"])
def test_each_open_deal_has_one_card_and_an_ended_one_none(client, pair, side):
    made = {name: pair.deal(**rows) for name, (rows, _) in DEALS.items()}
    limited = pair.limited(getattr(pair, side))

    cards = {card["id"]: card for card in page(client, limited, limit=50)["items"]}

    expected = {
        made[name]: {
            "id": made[name],
            "campaign_title": "Pongal sweets launch",
            "stage": said[0],
            "counterparty_name": CREATORS_NAME if side == "brand" else BRANDS_NAME,
            "fee_amount_paise": rows.get("fee", FEE),
            "currency": "INR",
            "due_next": said[1],
        }
        for name, (rows, said) in DEALS.items()
        # A draft is not the creator's to see.
        if said is not None and (side == "brand" or name != "draft")
    }
    assert cards == expected


def test_only_deals_begun_before_the_return_have_a_card(client, pair):
    """Every deal is in this list or in the ordinary one, never in both."""
    before = pair.deal(before=timedelta(microseconds=1))
    at_it = pair.deal(before=timedelta(0))
    since = pair.deal(before=-timedelta(hours=1))
    for user in (pair.brand, pair.creator):
        limited = pair.limited(user)
        listed = client.get(f"{MEMOS_URL}/mine", headers=limited).json()

        assert ids(page(client, limited)) == [before]
        assert ids(listed) == [since, at_it]


def test_a_trusted_session_needs_no_cards(client, pair):
    pair.deal()

    for user in (pair.brand, pair.creator):
        assert page(client, user.headers) == {"items": [], "next_cursor": None}


def test_only_the_accounts_own_deals_have_cards(client, db, clock, pair):
    pair.deal()
    other = Pair(db, clock)
    theirs = other.deal()

    assert ids(page(client, other.limited(other.brand))) == [theirs]
    assert ids(page(client, other.limited(other.creator))) == [theirs]


def test_a_team_members_limited_session_gets_none_of_the_brands(client, db, clock, pair):
    pair.deal()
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
    limited = pair.limited(User(member.id, "brand", clock))

    assert client.get(URL, headers=limited).status_code == 409
    named = limited | {"Brand-Id": str(pair.brand_id)}
    assert client.get(URL, headers=named).status_code == 404


# --- pages, limits and cost -----------------------------------------------------------------


def test_the_cards_come_newest_first_a_page_at_a_time(client, pair):
    made = [pair.deal(before=timedelta(days=age)) for age in (5, 1, 3)]
    limited = pair.limited(pair.creator)

    first = page(client, limited, limit=2)
    second = page(client, limited, limit=2, cursor=first["next_cursor"])

    assert ids(first) == [made[1], made[2]]
    assert ids(second) == [made[0]]
    assert second["next_cursor"] is None


def test_a_deal_whose_rows_say_it_ended_takes_no_place_on_a_page(client, pair):
    still_open = pair.deal(before=timedelta(days=9))
    for name in ("finished", "declined", "cancelled", "ended_paid", "barter_done"):
        pair.deal(**DEALS[name][0], before=timedelta(days=2))

    found = page(client, pair.limited(pair.brand), limit=1)

    assert ids(found) == [still_open]
    assert found["next_cursor"] is None


def test_a_deal_the_clock_ended_leaves_a_short_page_and_loses_none(client, pair):
    """Barter work nobody answered: only the clock knows that it is done."""
    oldest = pair.deal(before=timedelta(days=9))
    pair.deal(**DEALS["barter_by_the_clock"][0], before=timedelta(days=2))
    limited = pair.limited(pair.brand)

    first = page(client, limited, limit=1)
    second = page(client, limited, limit=1, cursor=first["next_cursor"])

    assert ids(first) == []
    assert ids(second) == [oldest]


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"cursor": "no"}])
def test_a_bad_page_is_refused(client, pair, params):
    limited = pair.limited(pair.brand)

    assert client.get(URL, headers=limited, params=params).status_code == 422


def test_a_profile_and_a_login_are_needed(client, db, clock, pair):
    assert client.get(URL).status_code == 401
    bare = User(create_account(db, "creator").id, "creator", clock)
    assert client.get(URL, headers=pair.limited(bare)).status_code == 409


def test_the_route_is_rate_limited(client, pair):
    limited = pair.limited(pair.brand)
    allowed = int(READ_LIMIT.split()[0])

    codes = [client.get(URL, headers=limited).status_code for _ in range(allowed + 1)]

    assert codes == [200] * allowed + [429]


@pytest.mark.parametrize("side", ["brand", "creator"])
def test_a_longer_list_costs_no_more_queries(client, db, pair, side):
    pair.deal(**DEALS["owed"][0])
    limited = pair.limited(getattr(pair, side))

    def cost() -> int:
        db.commit()
        db.expunge_all()
        return queries_for(client, URL, limited)

    short = cost()
    for rows, _ in DEALS.values():
        pair.deal(**rows)

    assert cost() == short
    db.expunge_all()
    with count_queries() as statements:
        page(client, limited)
    assert not [s for s in statements if "memo_deliverable" in s]
