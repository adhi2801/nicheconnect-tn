"""A creator saying the money never arrived, everywhere that is read (D-249).

The brand marks its payment sent; the creator says it has not come. From then
on every screen says what each side says, until the creator, and only the
creator, confirms it or takes it back. No dispute is needed, and none the brand
raises or closes gets in the way.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.modules.auth.brand_acts import NOTICE_ACTS
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.auth.tokens import create_access_token
from app.modules.deal_memo import service as deal_memos
from app.modules.deal_memo import unfinished
from app.modules.deal_memo.models import DealMemo
from app.modules.me import account_deletion_service
from app.modules.notifications.models import Notification
from app.modules.notifications.preference_models import URGENT_TYPES
from app.modules.payment_status import late_confirmation, reliability
from app.modules.payment_status.models import PaymentStatus
from tests.deal_flow import (
    LINK,
    MEMOS_URL,
    NOTIFICATIONS_URL,
    accepted_memo,
    brand_user,
    creator_user,
)
from tests.step_up import with_code

REASON = "Nothing has reached my account, and the bank shows no such transfer."


@pytest.fixture
def deal(client, db, clock):
    """A deal with approved work. Nothing said about the money yet."""
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memo_id = accepted_memo(client, brand, creator)
    proof = client.post(
        f"{MEMOS_URL}/{memo_id}/proof",
        json={"content_url": LINK, "format": "reel", "disclosure_confirmed": True},
        headers=creator.headers,
    ).json()
    approved = client.post(
        f"{MEMOS_URL}/{memo_id}/proof/{proof['id']}/approve", headers=brand.headers
    )
    assert approved.status_code == 200, approved.text
    return Deal(client, db, clock, brand, creator, memo_id)


class Deal:
    def __init__(self, client, db, clock, brand, creator, memo_id):
        self.client, self.db, self.clock = client, db, clock
        self.brand, self.creator, self.memo_id = brand, creator, memo_id
        self.url = f"{MEMOS_URL}/{memo_id}/payment"

    def _post(self, path, who, body=None):
        self.clock.advance(timedelta(minutes=1))
        response = self.client.post(f"{self.url}/{path}", json=body, headers=who.headers)
        assert response.status_code in (200, 201), response.text

    def mark_paid(self):
        self._post("mark-paid", self.brand, {"method": "cash", "reference": "cash"})

    def dispute(self, who):
        self._post("dispute", who, {"reason": REASON})

    def answer(self, who):
        self._post("dispute/entries", who, {"note": "The bank shows it left us."})

    def close(self, who, outcome="resolved_paid"):
        self._post("dispute/close", who, {"outcome": outcome})

    def confirm(self):
        self._post("confirm", self.creator)

    def not_received(self, who=None):
        self.clock.advance(timedelta(minutes=1))
        return self.client.post(
            f"{self.url}/not-received", headers=(who or self.creator).headers
        )

    def take_back(self, who=None):
        self.clock.advance(timedelta(minutes=1))
        return self.client.delete(
            f"{self.url}/not-received", headers=(who or self.creator).headers
        )

    def get(self, url, who):
        response = self.client.get(url, headers=who.headers)
        assert response.status_code == 200, response.text
        return response.json()

    def state(self):
        return self.get(self.url, self.brand)["state"]

    def record(self):
        brand_id = self.db.scalar(
            select(Brand.id).where(Brand.account_id == self.brand.account_id)
        )
        return self.get(f"/api/v1/brands/{brand_id}/reliability", self.creator)

    def todos(self, who):
        return [i["kind"] for i in self.get("/api/v1/me/attention", who)["items"]]

    def sealed(self):
        body = self.get(f"{MEMOS_URL}/{self.memo_id}/record", self.creator)
        return [entry["kind"] for entry in body["entries"]]

    def told(self, who):
        items = self.get(NOTIFICATIONS_URL, who)["items"]
        return [item["notification_type"] for item in items]

    def waiting_on(self):
        return self.get(f"{MEMOS_URL}/{self.memo_id}", self.brand)["waiting_on"]


def test_the_brands_word_alone_is_not_a_paid_deal(deal):
    """The fault this closes: "cash", and a perfect record."""
    deal.mark_paid()

    record = deal.record()

    assert record["deals_paid"] == 0
    assert record["deals_completed"] == 0
    assert record["deals_paid_unconfirmed"] == 1
    assert record["deals_not_received"] == 0


def test_a_creator_saying_it_never_came_shows_on_the_deal_and_the_record(deal):
    deal.mark_paid()

    response = deal.not_received()

    assert response.status_code == 200, response.text
    assert response.json()["state"] == "not_received"
    assert response.json()["not_received_at"] is not None
    assert deal.state() == "not_received"
    record = deal.record()
    assert record["deals_not_received"] == 1
    assert record["deals_paid_unconfirmed"] == 0
    assert record["deals_completed"] == 1
    assert record["status"] == "new_brand_no_history_yet"  # and still shown


def test_it_is_sealed_on_the_deals_record_and_the_brand_is_told(deal):
    deal.mark_paid()
    deal.not_received()

    assert deal.sealed()[-1] == "payment_not_received"
    assert "payment_not_received" in deal.told(deal.brand)
    assert "payment_not_received" not in deal.told(deal.creator)


def test_saying_it_twice_changes_nothing(deal):
    deal.mark_paid()
    first = deal.not_received().json()

    again = deal.not_received()

    assert again.status_code == 200
    assert again.json() == first
    assert deal.sealed().count("payment_not_received") == 1
    assert deal.told(deal.brand).count("payment_not_received") == 1


def test_it_cannot_be_said_before_the_brand_says_it_paid(deal):
    response = deal.not_received()

    assert response.status_code == 409
    assert response.json()["code"] == "payment_not_marked_paid"


def test_it_cannot_be_said_after_confirming(deal):
    deal.mark_paid()
    deal.confirm()

    response = deal.not_received()

    assert response.status_code == 409
    assert response.json()["code"] == "payment_already_confirmed"
    assert deal.state() == "confirmed"


def test_the_brand_can_neither_say_it_nor_take_it_back(deal):
    deal.mark_paid()
    assert deal.not_received(deal.brand).status_code == 403
    assert deal.state() == "paid"

    deal.not_received()

    assert deal.take_back(deal.brand).status_code == 403
    assert deal.state() == "not_received"


def test_another_creator_finds_no_such_deal(deal):
    deal.mark_paid()
    stranger = creator_user(deal.db, deal.clock)

    assert deal.not_received(stranger).status_code == 404
    assert deal.take_back(stranger).status_code == 404
    assert deal.state() == "paid"


def test_both_need_a_login(deal):
    deal.mark_paid()

    assert deal.client.post(f"{deal.url}/not-received").status_code == 401
    assert deal.client.delete(f"{deal.url}/not-received").status_code == 401


def test_a_deal_with_no_payment_yet_has_nothing_to_answer(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    early = Deal(client, db, clock, brand, creator, accepted_memo(client, brand, creator))

    assert early.not_received().status_code == 404
    assert early.take_back().status_code == 404


@pytest.mark.parametrize(
    ("opener", "outcome"),
    [
        ("brand", "resolved_withdrawn"),
        ("brand", "resolved_informally"),
        ("creator", "resolved_paid"),
        ("creator", "resolved_withdrawn"),
        ("creator", "resolved_informally"),
    ],
)
def test_no_dispute_raised_or_closed_stops_or_ends_it(deal, opener, outcome):
    """A deal has one dispute. While the answer hung on it, a brand that raised
    it first kept the creator from ever answering."""
    deal.mark_paid()
    deal.dispute(getattr(deal, opener))
    assert deal.not_received().status_code == 200
    deal.close(getattr(deal, opener), outcome)

    assert deal.state() == "not_received"
    assert deal.record()["deals_not_received"] == 1
    assert "payment_not_received" in deal.todos(deal.brand)


def test_a_year_passing_does_not_end_it(deal):
    deal.mark_paid()
    deal.not_received()
    deal.clock.advance(timedelta(days=365))

    assert deal.state() == "not_received"


def test_a_dispute_alone_does_not_say_it_never_came(deal):
    """It may be about the amount, or raised before the brand paid."""
    deal.dispute(deal.creator)
    deal.mark_paid()

    assert deal.state() == "paid"
    assert deal.waiting_on() == "creator"
    assert "confirm_payment" in deal.todos(deal.creator)


def test_taking_it_back_ends_it_but_is_not_a_confirmation(deal):
    deal.mark_paid()
    deal.not_received()

    assert deal.take_back().status_code == 204

    assert deal.state() == "paid"
    record = deal.record()
    assert (record["deals_not_received"], record["deals_paid_unconfirmed"]) == (0, 1)
    assert record["deals_paid"] == 0
    assert deal.sealed()[-1] == "payment_not_received_withdrawn"


def test_taking_back_what_was_never_said_changes_nothing(deal):
    deal.mark_paid()
    before = deal.sealed()

    assert deal.take_back().status_code == 204
    assert deal.sealed() == before


def test_confirming_later_ends_it(deal):
    deal.mark_paid()
    deal.not_received()
    deal.confirm()

    payment = deal.get(deal.url, deal.brand)
    assert (payment["state"], payment["not_received_at"]) == ("confirmed", None)
    record = deal.record()
    assert (record["deals_not_received"], record["deals_paid"]) == (0, 1)
    assert "payment_not_received" not in deal.todos(deal.brand)


def test_the_next_move_is_the_brands_and_the_creator_is_not_asked_to_confirm(deal):
    deal.mark_paid()
    assert deal.waiting_on() == "creator"
    assert "confirm_payment" in deal.todos(deal.creator)
    assert "payment_not_received" not in deal.todos(deal.brand)

    deal.not_received()

    assert deal.waiting_on() == "brand"
    assert "confirm_payment" not in deal.todos(deal.creator)
    assert "payment_not_received" in deal.todos(deal.brand)
    assert "pay_creator" not in deal.todos(deal.brand)


def test_the_list_of_payments_says_the_same(deal):
    deal.mark_paid()
    deal.not_received()

    for who in (deal.brand, deal.creator):
        page = deal.get("/api/v1/payments/mine?view=awaiting_confirmation", who)
        assert [row["state"] for row in page["items"]] == ["not_received"]
        assert deal.get("/api/v1/payments/mine?view=finished", who)["items"] == []


def test_marking_a_long_unpaid_debt_does_not_clear_it_from_the_record(deal):
    """The review's finding: 37.5% on time became 100% by marking old debts."""
    deal.clock.advance(timedelta(days=60))
    before = deal.record()
    assert (before["deals_unpaid"], before["deals_completed"]) == (1, 1)

    deal.mark_paid()

    after = deal.record()
    assert (after["deals_unpaid"], after["deals_completed"]) == (0, 1)
    assert (after["deals_paid"], after["deals_paid_unconfirmed"]) == (0, 1)


def test_said_again_after_taking_it_back_the_brand_is_not_told_again(deal):
    """Or a creator could send a stream of notices the brand cannot mute."""
    deal.mark_paid()
    for _ in range(3):
        assert deal.not_received().status_code == 200
        assert deal.take_back().status_code == 204
    deal.not_received()

    assert deal.told(deal.brand).count("payment_not_received") == 1
    assert deal.sealed().count("payment_not_received") == 4
    assert deal.state() == "not_received"


def test_the_brand_cannot_mute_it_and_whoever_pays_on_the_team_is_told():
    assert "payment_not_received" in URGENT_TYPES
    assert NOTICE_ACTS["payment_not_received"] == "payments"


def test_the_totals_say_how_much_the_creator_says_never_came(deal):
    deal.mark_paid()
    for who in (deal.brand, deal.creator):
        body = deal.get("/api/v1/payments/mine/totals", who)
        assert body["not_received"]["count"] == 0
    deal.not_received()

    for who in (deal.brand, deal.creator):
        body = deal.get("/api/v1/payments/mine/totals", who)
        assert body["not_received"] == body["awaiting_confirmation"]
        assert (body["not_received"]["count"], body["finished"]["count"]) == (1, 0)


@pytest.mark.parametrize("answer", ["not_received", "confirm"])
def test_a_clock_a_moment_behind_the_marking_is_not_an_error(deal, answer):
    """Two servers' clocks differ; the answer is dated no earlier than the
    marking, which the database insists on."""
    deal.mark_paid()
    deal.clock.advance(timedelta(minutes=-1, seconds=-2))

    if answer == "confirm":
        deal.confirm()
        assert deal.state() == "confirmed"
    else:
        assert deal.not_received().status_code == 200
        assert deal.state() == "not_received"


# --- confirmed only long after it was denied ------------------------------


def signed_in(deal, who) -> dict[str, str]:
    """A token good at the clock's own moment, however far it was moved."""
    role = "brand" if who is deal.brand else "creator"
    token, _ = create_access_token(who.account_id, role, deal.clock.now)
    return {"Authorization": f"Bearer {token}"}


def on_time(deal) -> bool:
    """What the one rule says of this deal's payment, as every reader gets it."""
    payment_id = deal.db.scalar(
        select(PaymentStatus.id).where(PaymentStatus.deal_memo_id == deal.memo_id)
    )
    return payment_id not in late_confirmation.confirmed_late(deal.db, {payment_id})[0]


def test_money_confirmed_months_after_the_creator_said_it_never_came(deal):
    deal.mark_paid()
    deal.not_received()
    deal.clock.advance(timedelta(days=90))
    deal.confirm()

    assert not on_time(deal)
    record = deal.record()
    assert (record["deals_paid"], record["deals_not_received"]) == (1, 0)


@pytest.mark.parametrize(("days", "expected"), [(3, True), (4, False)])
def test_a_slow_transfer_has_three_days_to_arrive(deal, days, expected):
    deal.mark_paid()
    deal.not_received()
    deal.clock.advance(timedelta(days=days))
    deal.confirm()

    assert on_time(deal) is expected


def test_a_creator_slow_to_confirm_costs_the_brand_nothing(deal):
    deal.mark_paid()
    deal.clock.advance(timedelta(days=90))
    deal.confirm()

    assert on_time(deal)


def test_an_answer_taken_back_before_confirming_costs_the_brand_nothing(deal):
    deal.mark_paid()
    deal.not_received()
    deal.take_back()
    deal.clock.advance(timedelta(days=90))
    deal.confirm()

    assert on_time(deal)


def test_said_again_after_taking_it_back_it_counts(deal):
    deal.mark_paid()
    deal.not_received()
    deal.take_back()
    deal.not_received()
    deal.clock.advance(timedelta(days=90))
    deal.confirm()

    assert not on_time(deal)


def test_the_brands_record_reads_it_as_paid_and_not_on_time(deal, monkeypatch):
    """Through both readers: the brand's own page, and a list of brands."""
    monkeypatch.setattr(reliability, "MIN_DEALS_FOR_HISTORY", 1)
    deal.mark_paid()
    deal.not_received()
    deal.clock.advance(timedelta(days=90))
    deal.confirm()

    record = deal.record()
    assert (record["deals_paid"], record["paid_on_time_share"]) == (1, 0.0)
    assert record["median_days_to_pay"] is None
    brand_id = uuid.UUID(record["brand_id"])
    listed = reliability.for_brands(deal.db, {brand_id}, date(2030, 1, 1))[brand_id]
    assert (listed.paid_on_time_share, listed.median_days_to_pay) == (0.0, None)


# --- leaving ----------------------------------------------------------------


def held(deal, who) -> int:
    return deal.get("/api/v1/me/deletion", who)["unfinished_deals"]


def leaves(deal) -> str | None:
    """The creator deletes their account, and the 30 days pass."""
    asked = deal.client.post(
        "/api/v1/me/deletion",
        headers=with_code(deal.client, deal.creator.headers, "delete_account"),
    )
    assert asked.status_code == 202, asked.text
    deal.clock.advance(timedelta(days=31))
    return account_deletion_service.erase(
        deal.db, deal.creator.account_id, deal.clock.now
    )


def test_a_creator_never_paid_may_leave_and_the_brand_may_not(deal):
    """Before, only confirming money they never got let the creator go."""
    deal.mark_paid()
    assert (held(deal, deal.creator), held(deal, deal.brand)) == (1, 1)

    deal.not_received()

    assert (held(deal, deal.creator), held(deal, deal.brand)) == (0, 1)


def test_taking_the_answer_back_holds_the_creator_again(deal):
    deal.mark_paid()
    deal.not_received()
    deal.take_back()

    assert held(deal, deal.creator) == 1


def test_an_open_dispute_still_holds_both(deal):
    deal.mark_paid()
    deal.not_received()
    deal.dispute(deal.brand)

    assert (held(deal, deal.creator), held(deal, deal.brand)) == (1, 1)


def test_the_creator_leaves_and_the_brands_record_still_says_it(deal):
    """All the way through the erasure, not only the count that allows it."""
    deal.mark_paid()
    deal.not_received()

    assert leaves(deal) == "erased"

    brand_id = deal.db.scalar(
        select(Brand.id).where(Brand.account_id == deal.brand.account_id)
    )
    record = reliability.for_brand(deal.db, brand_id, date(2030, 1, 1))
    assert record.deals_not_received == 1


def test_saying_it_and_taking_it_back_are_one_count(deal):
    """Counted apart, a creator could seal twice the entries in a day."""
    deal.mark_paid()

    codes = []
    for _ in range(15):
        codes += [deal.not_received().status_code, deal.take_back().status_code]

    assert codes == [200, 204] * 15
    assert deal.not_received().status_code == 429
    assert deal.take_back().status_code == 429


def test_the_three_days_are_tamil_nadus(deal):
    """23:00 on the 1st to 00:30 on the 5th there is four dates apart, and
    three in London."""
    deal.clock.now = datetime(2026, 12, 1, 17, 30, tzinfo=UTC)
    deal.client.post(
        f"{deal.url}/mark-paid",
        json={"method": "cash", "reference": "cash"},
        headers=signed_in(deal, deal.brand),
    )
    said = deal.client.post(
        f"{deal.url}/not-received", headers=signed_in(deal, deal.creator)
    )
    assert said.status_code == 200, said.text
    deal.clock.now = datetime(2026, 12, 4, 19, 0, tzinfo=UTC)
    confirmed = deal.client.post(
        f"{deal.url}/confirm", headers=signed_in(deal, deal.creator)
    )
    assert confirmed.status_code == 200, confirmed.text

    assert not on_time(deal)


def test_nobody_writes_to_a_creator_who_has_left(deal):
    """Their notices were erased with the account; no new one may start."""
    deal.mark_paid()
    deal.not_received()
    assert leaves(deal) == "erased"
    account = deal.db.get_one(Account, deal.creator.account_id)
    memo = deal.db.get_one(DealMemo, uuid.UUID(deal.memo_id))
    before = notices_of(deal, account)

    deal_memos.notify_party(
        deal.db,
        memo,
        to="creator",
        notification_type="memo_cancelled",
        now=deal.clock.now,
    )
    deal_memos.notify_creators(
        deal.db, [memo.id], notification_type="proof_approved", now=deal.clock.now
    )

    assert notices_of(deal, account) == before
    brand_id = deal.db.scalar(
        select(Brand.id).where(Brand.account_id == deal.brand.account_id)
    )
    waiting = unfinished.creators_waiting_on(deal.db, deal.clock.now, brand_id)
    assert waiting == {}


def notices_of(deal, account) -> int:
    return deal.db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.account_id == account.id)
    )
