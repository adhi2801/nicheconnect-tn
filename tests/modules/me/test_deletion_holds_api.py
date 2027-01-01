"""No deal keeps an account for good because the other side is silent or gone (D-270).

Each way a hold ends, on the last day it holds and the first it does not; and
what must not end one: paying nothing and saying nothing, a late "sent", or a
brand changing hands.
"""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.clock import india_date
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.deal_memo.unfinished import creators_waiting_on
from app.modules.me import account_deletion_service as service
from app.modules.notifications.models import Notification
from tests.deal_flow import (
    LINK,
    MEMOS_URL,
    User,
    accepted_memo,
    brand_user,
    creator_user,
)
from tests.modules.me.test_account_deletion_erasure import due, person, run
from tests.modules.test_attention_api import items_of
from tests.query_counts import queries_for

DELETION = "/api/v1/me/deletion"


class Owed:
    """A deal whose work was approved; what follows is each test's."""

    def __init__(self, client, db, clock):
        self.client, self.db, self.clock = client, db, clock
        self.brand, self.creator = brand_user(db, clock), creator_user(db, clock)
        self.memo_id = accepted_memo(client, self.brand, self.creator)
        self.url = f"{MEMOS_URL}/{self.memo_id}"
        proof = self.post(
            "creator",
            "/proof",
            content_url=LINK,
            format="reel",
            disclosure_confirmed=True,
        )
        self.post("brand", f"/proof/{proof['id']}/approve")
        self.due_on = date.fromisoformat(self.get("brand", "/payment")["due_on"])

    def post(self, who, path, **body):
        answer = self.client.post(
            f"{self.url}{path}", json=body or None, headers=getattr(self, who).headers
        )
        assert answer.status_code in (200, 201), answer.text
        return answer.json()

    def get(self, who, path):
        answer = self.client.get(f"{self.url}{path}", headers=getattr(self, who).headers)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def say_sent(self):
        self.post("brand", "/payment/mark-paid", method="cash", reference="cash")
        return india_date(self.clock.now)

    def go_to(self, day: date) -> None:
        self.clock.advance(day - india_date(self.clock.now))
        assert india_date(self.clock.now) == day

    def holds(self, who) -> list[tuple[str, str | None]]:
        state = self.client.get(DELETION, headers=getattr(self, who).headers).json()
        assert state["unfinished_deals"] == len(state["holds"])
        assert state["unfinished_deal_ids"] == [h["memo_id"] for h in state["holds"]]
        return [(h["memo_id"], h["ends_on"]) for h in state["holds"]]

    def asks_to_leave(self, who) -> None:
        account = self.db.get_one(Account, getattr(self, who).account_id)
        service.ensure_may_request(self.db, account, self.clock.now)
        account.deletion_requested_at = self.clock.now
        account.deletion_takes_effect_at = self.clock.now + service.DELETION_WAIT
        self.db.commit()

    def erased(self, who) -> bool:
        run(self.db, self.clock)
        account = self.db.get_one(Account, getattr(self, who).account_id)
        self.db.refresh(account)
        return account.deleted_at is not None


@pytest.fixture
def deal(client, db, clock):
    return Owed(client, db, clock)


def days(n: int) -> timedelta:
    return timedelta(days=n)


# --- a brand that says it paid ------------------------------------------------------


@pytest.mark.parametrize("answer", ["silent", "never came", "less came"])
def test_a_brand_that_paid_is_let_go_ninety_days_on(deal, answer):
    sent_on = deal.say_sent()
    if answer == "never came":
        deal.post("creator", "/payment/not-received")
    elif answer == "less came":
        deal.post("creator", "/payment/received-less", amount_paise=100)
    ends_on = sent_on + days(90)
    assert deal.holds("brand") == [(deal.memo_id, ends_on.isoformat())]

    # It may ask once the thirty days of waiting would end on that day.
    deal.go_to(ends_on - days(31))
    assert deal.holds("brand") == [(deal.memo_id, ends_on.isoformat())]
    deal.go_to(ends_on - days(30))
    assert deal.holds("brand") == []
    deal.asks_to_leave("brand")
    assert deal.holds("brand") == []
    deal.go_to(ends_on - days(1))
    assert not deal.erased("brand")
    deal.go_to(ends_on)
    assert deal.erased("brand")


def test_a_hold_still_running_when_the_wait_is_over_holds_it(deal):
    """Asking ahead is only asking: the erasure looks at the day itself."""
    sent_on = deal.say_sent()
    due(deal.db, person(deal.db, deal.brand), deal.clock)

    deal.go_to(sent_on + days(89))
    assert not deal.erased("brand")
    deal.go_to(sent_on + days(90))
    assert deal.erased("brand")


def test_a_brand_that_never_says_it_paid_is_held(deal):
    deal.clock.advance(days(400))

    assert deal.holds("brand") == [(deal.memo_id, None)]


def test_saying_the_rest_was_sent_gives_the_creator_a_week(deal):
    sent_on = deal.say_sent()
    deal.post("creator", "/payment/received-less", amount_paise=100)
    deal.go_to(sent_on + days(88))
    deal.post(
        "brand",
        "/payment/received-less/answer",
        answer="sent_rest",
        received_less_paise=100,
        method="cash",
        reference="cash",
    )

    assert deal.holds("brand") == []  # asking today, it would be gone in thirty
    due(deal.db, person(deal.db, deal.brand), deal.clock)
    deal.go_to(sent_on + days(94))
    assert not deal.erased("brand")
    deal.go_to(sent_on + days(95))
    assert deal.erased("brand")


@pytest.mark.parametrize("answer", ["sent-again", "bank-says-arrived"])
def test_so_does_saying_the_money_was_sent_again(deal, answer):
    sent_on = india_date(deal.clock.now)
    deal.post(
        "brand", "/payment/mark-paid", method="bank_transfer", reference="HDFC000012345"
    )
    deal.post("creator", "/payment/not-received")
    deal.go_to(sent_on + days(88))
    body = {
        "method": "bank_transfer",
        "reference": "HDFCR52027010912345678",
        "earlier_payment": "unsettled",
    }
    deal.post("brand", f"/payment/{answer}", **(body if answer == "sent-again" else {}))

    due(deal.db, person(deal.db, deal.brand), deal.clock)
    deal.go_to(sent_on + days(94))
    # Asking the bank sends nothing new to look for.
    assert deal.erased("brand") is (answer == "bank-says-arrived")


@pytest.mark.parametrize("reply", ["still less", "never came", "took it back"])
def test_the_week_is_the_creators_whatever_they_reply(deal, reply):
    """The payment forgets the brand's answer once they do; the week must not go."""
    sent_on = deal.say_sent()
    deal.post("creator", "/payment/received-less", amount_paise=100)
    deal.go_to(sent_on + days(88))
    deal.post(
        "brand",
        "/payment/received-less/answer",
        answer="sent_rest",
        received_less_paise=100,
        method="cash",
        reference="cash",
    )
    deal.go_to(sent_on + days(89))
    if reply == "still less":
        deal.post("creator", "/payment/received-less", amount_paise=200)
    elif reply == "never came":
        deal.post("creator", "/payment/not-received")
    else:
        gone = deal.client.delete(
            f"{deal.url}/payment/received-less", headers=deal.creator.headers
        )
        assert gone.status_code == 204, gone.text
    due(deal.db, person(deal.db, deal.brand), deal.clock)

    deal.go_to(sent_on + days(94))
    assert not deal.erased("brand")
    deal.go_to(sent_on + days(95))
    assert deal.erased("brand")


def test_the_week_is_from_the_last_time_it_says_so(deal):
    sent_on = deal.say_sent()
    for day, amount in [(80, 100), (88, 200)]:
        deal.go_to(sent_on + days(day))
        deal.post("creator", "/payment/received-less", amount_paise=amount)
        deal.post(
            "brand",
            "/payment/received-less/answer",
            answer="sent_rest",
            received_less_paise=amount,
            method="cash",
            reference="cash",
        )
    due(deal.db, person(deal.db, deal.brand), deal.clock)

    deal.go_to(sent_on + days(94))
    assert not deal.erased("brand")
    deal.go_to(sent_on + days(95))
    assert deal.erased("brand")


def test_it_is_the_first_of_the_two_days_that_counts(deal):
    """Paid on day 0 and the creator gone on day 40: day 90, not day 130."""
    sent_on = deal.say_sent()
    deal.post("creator", "/payment/not-received")
    due(deal.db, person(deal.db, deal.creator), deal.clock)
    deal.go_to(sent_on + days(40))
    assert deal.erased("creator")

    assert deal.holds("brand") == [(deal.memo_id, (sent_on + days(90)).isoformat())]


def test_saying_it_paid_after_the_creator_left_starts_nothing_again(deal):
    deal.go_to(deal.due_on + days(14))
    due(deal.db, person(deal.db, deal.creator), deal.clock)
    assert deal.erased("creator")
    ends_on = india_date(deal.clock.now) + days(90)
    deal.go_to(ends_on - days(40))
    deal.say_sent()

    assert deal.holds("brand") == [(deal.memo_id, ends_on.isoformat())]


def test_the_days_are_indias(deal):
    """Said at 20:00 in London's winter, it is already tomorrow in Tamil Nadu."""
    deal.clock.now = deal.clock.now.replace(hour=20)
    sent_on = deal.say_sent()
    assert sent_on == deal.clock.now.date() + days(1)
    due(deal.db, person(deal.db, deal.brand), deal.clock)

    midnight = deal.clock.now.replace(hour=18, minute=30) + days(90)
    deal.clock.now = midnight - timedelta(minutes=1)
    assert not deal.erased("brand")
    deal.clock.now = midnight
    assert deal.erased("brand")


def test_a_held_brand_past_its_thirty_days_sees_what_still_holds_it(deal):
    sent_on = deal.say_sent()
    due(deal.db, person(deal.db, deal.brand), deal.clock)

    deal.go_to(sent_on + days(89))
    assert deal.holds("brand") == [(deal.memo_id, (sent_on + days(90)).isoformat())]
    deal.go_to(sent_on + days(90))
    assert deal.holds("brand") == []


def test_a_cancelled_deal_that_still_owes_ends_the_same_way(deal):
    sent_on = deal.say_sent()
    memo = deal.db.get_one(DealMemo, deal.memo_id)
    memo.status, memo.cancelled_at = "cancelled", deal.clock.now
    memo.cancellation_kind = "cancelled_by_brand"
    deal.db.commit()

    assert deal.holds("brand") == [(deal.memo_id, (sent_on + days(90)).isoformat())]
    deal.go_to(sent_on + days(60))
    assert deal.holds("brand") == []


def test_an_open_dispute_still_stops_a_brand_asking(deal):
    sent_on = deal.say_sent()
    deal.go_to(sent_on + days(70))
    assert deal.holds("brand") == []

    deal.post("creator", "/payment/dispute", reason="Nothing has reached my account.")

    assert deal.holds("brand") == [(deal.memo_id, None)]


def test_a_dispute_raised_once_they_asked_keeps_no_brand_past_its_day(deal):
    """Or a creator could hold a brand for good by arguing (D-263)."""
    sent_on = deal.say_sent()
    deal.go_to(sent_on + days(60))
    deal.asks_to_leave("brand")
    deal.go_to(sent_on + days(85))
    deal.post("creator", "/payment/dispute", reason="Nothing has reached my account.")

    deal.go_to(sent_on + days(90))
    assert deal.erased("brand")


def test_nor_an_unpaid_creator(deal):
    deal.go_to(deal.due_on + days(14))
    deal.asks_to_leave("creator")
    deal.post("brand", "/payment/dispute", reason="The post was taken down early.")

    assert deal.holds("creator") == []
    deal.clock.advance(service.DELETION_WAIT)
    assert deal.erased("creator")


# --- a creator who was never paid --------------------------------------------------------


def test_an_unpaid_creator_is_let_go_two_weeks_after_it_was_due(deal):
    ends_on = deal.due_on + days(14)
    deal.go_to(ends_on - days(1))
    assert deal.holds("creator") == [(deal.memo_id, ends_on.isoformat())]
    deal.go_to(ends_on)
    assert deal.holds("creator") == []


def test_a_late_sent_never_holds_them_again(deal):
    deal.go_to(deal.due_on + days(14))
    deal.asks_to_leave("creator")
    deal.say_sent()

    assert deal.holds("creator") == []
    deal.clock.advance(service.DELETION_WAIT)
    assert deal.erased("creator")


def test_the_last_day_to_mark_it_sent_in_time_is_indias(deal):
    """Marked at 18:30 UTC, the day it is late has already begun in Tamil Nadu."""
    late = deal.clock.now.replace(hour=18, minute=30)
    late += deal.due_on + days(13) - late.date()
    deal.clock.now = late
    assert deal.say_sent() == deal.due_on + days(14)

    assert deal.holds("creator") == []


def test_a_debt_outlives_the_creator_it_is_owed_to(deal):
    """Only memos waiting on a brand end with them, never the deal it owes on."""
    deal.go_to(deal.due_on + days(14))
    due(deal.db, person(deal.db, deal.creator), deal.clock)
    assert deal.erased("creator")

    assert deal.get("brand", "")["status"] == "accepted"
    assert len(items_of(deal.client, deal.brand, "pay_creator")) == 1
    deal.say_sent()


def test_one_marked_sent_in_time_is_theirs_to_answer(deal):
    deal.go_to(deal.due_on + days(13))
    deal.say_sent()
    deal.clock.advance(days(200))

    assert deal.holds("creator") == [(deal.memo_id, None)]


def test_their_brand_is_shown_the_day_they_go_and_then_let_go_in_turn(deal):
    [item] = items_of(deal.client, deal.brand, "pay_creator")
    assert item["counterparty_leaves_on"] is None
    deal.go_to(deal.due_on + days(14))
    deal.asks_to_leave("creator")
    leaves_on = india_date(deal.clock.now) + days(30)

    [item] = items_of(deal.client, deal.brand, "pay_creator")
    assert item["counterparty_leaves_on"] == leaves_on.isoformat()

    deal.go_to(leaves_on)
    assert deal.erased("creator")
    ends_on = leaves_on + days(90)
    assert deal.holds("brand") == [(deal.memo_id, ends_on.isoformat())]
    deal.go_to(ends_on - days(30))
    assert deal.holds("brand") == []


def test_nor_after_saying_it_never_came_is_their_brand_left_to_find_out(deal):
    """Where to pay again goes with them."""
    deal.say_sent()
    deal.post("creator", "/payment/not-received")
    deal.asks_to_leave("creator")

    [item] = items_of(deal.client, deal.brand, "payment_not_received")

    leaves_on = india_date(deal.clock.now) + days(30)
    assert item["counterparty_leaves_on"] == leaves_on.isoformat()


def test_the_brand_is_shown_no_day_that_has_passed(deal):
    """Another deal can keep a creator here past their day; it is not too late."""
    other = accepted_memo(deal.client, brand_user(deal.db, deal.clock), deal.creator)
    due(deal.db, person(deal.db, deal.creator), deal.clock)
    assert deal.holds("creator") != []
    assert not deal.erased("creator")

    [item] = items_of(deal.client, deal.brand, "pay_creator")
    assert item["counterparty_leaves_on"] is None

    # It ends, and they go days after the day they first gave.
    deal.db.get_one(DealMemo, other).status = "declined"
    deal.db.commit()
    deal.go_to(deal.due_on + days(14))
    assert deal.erased("creator")
    gone_on = india_date(deal.clock.now)
    deal.clock.advance(days(3))
    [item] = items_of(deal.client, deal.brand, "pay_creator")
    assert item["counterparty_leaves_on"] == gone_on.isoformat()


def test_a_to_do_nobody_can_finish_goes_with_the_creator(deal):
    deal.say_sent()
    deal.post("creator", "/payment/not-received")
    assert len(items_of(deal.client, deal.brand, "payment_not_received")) == 1

    due(deal.db, person(deal.db, deal.creator), deal.clock)
    assert deal.erased("creator")

    assert items_of(deal.client, deal.brand, "payment_not_received") == []


# --- a memo that waits on the brand ----------------------------------------------------


def waiting_memo(client, db, clock, status) -> tuple[User, User, DealMemo]:
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memo = db.get_one(DealMemo, accepted_memo(client, brand, creator))
    memo.status, memo.accepted_at = status, None
    if status == "draft":
        memo.sent_at = None
    db.commit()
    return brand, creator, memo


@pytest.mark.parametrize(("status", "sealed"), [("draft", 0), ("change_requested", 1)])
def test_a_memo_only_the_brand_can_move_never_holds_the_creator(
    client, db, clock, status, sealed
):
    brand, creator, memo = waiting_memo(client, db, clock, status)
    assert client.get(DELETION, headers=creator.headers).json()["holds"] == []
    assert len(client.get(DELETION, headers=brand.headers).json()["holds"]) == 1
    told = select(Notification.id).where(Notification.account_id == brand.account_id)
    before = len(db.scalars(told).all())
    due(db, person(db, creator), clock)

    assert run(db, clock).erased == 1

    db.refresh(memo)
    assert (memo.status, memo.cancellation_kind) == ("cancelled", "withdrawn_early")
    assert memo.cancelled_at == clock.now
    entries = db.scalars(
        select(DealRecordEntry.actor_role).where(
            DealRecordEntry.deal_memo_id == memo.id,
            DealRecordEntry.kind == "memo_cancelled",
        )
    ).all()
    assert entries == ["creator"] * sealed
    assert len(db.scalars(told).all()) == before
    assert client.get(DELETION, headers=brand.headers).json()["holds"] == []


def test_a_memo_waiting_for_their_answer_still_holds_them(client, db, clock):
    _, creator, memo = waiting_memo(client, db, clock, "sent")

    [hold] = client.get(DELETION, headers=creator.headers).json()["holds"]
    assert hold == {"memo_id": str(memo.id), "ends_on": None}


# --- what it leaves alone ------------------------------------------------------------------


def test_handing_a_brand_over_still_counts_every_unfinished_deal(deal):
    """Its new owner takes on old deals too, so they are shown them (D-251)."""
    deal.say_sent()
    deal.clock.advance(days(300))
    brand_id = deal.db.scalars(
        select(Brand.id).where(Brand.account_id == deal.brand.account_id)
    ).one()

    assert deal.holds("brand") == []
    assert creators_waiting_on(deal.db, deal.clock.now, brand_id) == {
        deal.creator.account_id: 1
    }


def test_asking_is_refused_with_the_day_the_last_hold_ends(deal):
    ends_on = deal.say_sent() + days(90)

    refused = deal.client.post(
        DELETION, headers={**deal.brand.headers, "Step-Up-Code": "000000"}
    )

    assert (refused.status_code, refused.json()["code"]) == (
        409,
        "deletion_held_by_deals",
    )
    assert "the day each lets go" in refused.json()["detail"]
    assert f"lets go on {ends_on:%d %B %Y}." in refused.json()["detail"]

    accepted_memo(deal.client, deal.brand, creator_user(deal.db, deal.clock))
    refused = deal.client.post(
        DELETION, headers={**deal.brand.headers, "Step-Up-Code": "000000"}
    )
    assert "If nothing changes" not in refused.json()["detail"]


def test_more_deals_cost_no_more_queries(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    accepted_memo(client, brand, creator)
    one = queries_for(client, DELETION, brand.headers)
    for _ in range(3):
        accepted_memo(client, brand, creator_user(db, clock))

    assert queries_for(client, DELETION, brand.headers) == one


def test_a_hand_over_tells_no_creator_of_a_memo_never_sent_to_them(client, db, clock):
    """It is the brand's own until it is sent, and the notice would give it away."""
    brand, _, _ = waiting_memo(client, db, clock, "draft")
    brand_id = db.scalars(
        select(Brand.id).where(Brand.account_id == brand.account_id)
    ).one()

    assert creators_waiting_on(db, clock.now, brand_id) == {}


def test_a_hand_over_tells_a_creator_of_a_memo_sent_to_them(client, db, clock):
    brand, creator, _ = waiting_memo(client, db, clock, "sent")
    brand_id = db.scalars(
        select(Brand.id).where(Brand.account_id == brand.account_id)
    ).one()

    assert creators_waiting_on(db, clock.now, brand_id) == {creator.account_id: 1}
