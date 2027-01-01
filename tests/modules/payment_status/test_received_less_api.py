"""A creator saying less than agreed arrived, and a confirmation taken back (D-257).

Neither side's word is a finding: what creators say is
shown and marks nobody, and a brand cannot remove it by answering.
"""

import random
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.clock import india_date
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.creator import Creator
from app.modules.deal_memo import unfinished
from app.modules.notifications.models import Notification
from app.modules.payment_status import late_confirmation, reliability, service
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.paid_dates import sent_in_full_on, sent_in_full_on_sql
from tests.deal_flow import (
    MEMOS_URL,
    NOTIFICATIONS_URL,
    accepted_memo,
    brand_user,
    creator_user,
    link_for,
)
from tests.factories import create_account, fake_rrn

REST = {"answer": "sent_rest", "method": "upi", "reference": "412345678902"}
IN_FULL = {"answer": "paid_in_full"}
RECORD_FIELDS = ("deals_completed", "deals_received_less", "deals_paid")


class Deal:
    """One approved deal, its payment marked sent unless told otherwise."""

    def __init__(self, client, db, clock, brand, creator, *, sent=True):
        self.client, self.db, self.clock = client, db, clock
        self.brand, self.creator = brand, creator
        memo_id = self.memo_id = accepted_memo(client, brand, creator)
        proof = client.post(
            f"{MEMOS_URL}/{memo_id}/proof",
            json={
                "content_url": link_for(memo_id),
                "format": "reel",
                "disclosure_confirmed": True,
            },
            headers=creator.headers,
        ).json()
        self.url = f"{MEMOS_URL}/{memo_id}/payment"
        approved = client.post(
            f"{MEMOS_URL}/{memo_id}/proof/{proof['id']}/approve", headers=brand.headers
        )
        assert approved.status_code == 200, approved.text
        self.agreed = self.read()["amount_paise"]
        if sent:
            self.mark_sent()

    def call(self, method, path, who, body=None):
        self.clock.advance(timedelta(minutes=1))
        return self.client.request(
            method, f"{self.url}{path}", json=body, headers=who.headers
        )

    def mark_sent(self):
        body = {"method": "upi", "reference": fake_rrn()}
        assert self.call("POST", "/mark-paid", self.brand, body).status_code == 200

    def less(self, amount="most", who=None):
        amount = self.agreed - 100 if amount == "most" else amount
        return self.call(
            "POST", "/received-less", who or self.creator, {"amount_paise": amount}
        )

    def unsay(self, who=None):
        return self.call("DELETE", "/received-less", who or self.creator)

    def answer(self, body, who=None):
        about = self.read()["received_less_paise"] or 1
        return self.call(
            "POST",
            "/received-less/answer",
            who or self.brand,
            {"received_less_paise": about} | body,
        )

    def confirm(self):
        response = self.call("POST", "/confirm", self.creator)
        assert response.status_code == 200, response.text

    def unconfirm(self, who=None):
        return self.call("DELETE", "/confirm", who or self.creator)

    def not_received(self):
        return self.call("POST", "/not-received", self.creator)

    def get(self, url, who):
        response = self.client.get(url, headers=who.headers)
        assert response.status_code == 200, response.text
        return response.json()

    def read(self):
        return self.get(self.url, self.brand)

    def state(self):
        return self.read()["state"]

    def record(self):
        brand_id = self.db.scalar(
            select(Brand.id).where(Brand.account_id == self.brand.account_id)
        )
        return self.get(f"/api/v1/brands/{brand_id}/reliability", self.creator)

    def todos(self, who):
        return [i["kind"] for i in self.get("/api/v1/me/attention", who)["items"]]

    def waiting_on(self):
        return self.get(f"{MEMOS_URL}/{self.memo_id}", self.brand)["waiting_on"]

    def sealed(self):
        body = self.get(f"{MEMOS_URL}/{self.memo_id}/record", self.creator)
        return [entry["kind"] for entry in body["entries"]]

    def told(self, who, kind):
        items = self.get(NOTIFICATIONS_URL, who)["items"]
        return [item["notification_type"] for item in items].count(kind)


@pytest.fixture
def make(client, db, clock):
    def deal(brand=None, creator=None, **options):
        brand = brand or brand_user(db, clock)
        creator = creator or creator_user(db, clock)
        return Deal(client, db, clock, brand, creator, **options)

    return deal


@pytest.fixture
def deal(make):
    return make()


# --- the creator says it ------------------------------------------------------------


def test_the_creator_says_how_much_came_and_both_sides_read_it(deal):
    response = deal.less(100)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["state"], body["received_less_paise"]) == ("received_less", 100)
    assert body["brand_has_answered"] is False
    assert deal.read()["received_less_paise"] == 100
    assert deal.sealed()[-1] == "payment_received_less"
    assert deal.told(deal.brand, "payment_received_less") == 1
    assert deal.waiting_on() == "brand"
    assert "payment_received_less" in deal.todos(deal.brand)
    assert "confirm_payment" not in deal.todos(deal.creator)
    # Nor that the brand answered, before it has.
    assert "payment_less_answered" not in deal.todos(deal.creator)


@pytest.mark.parametrize("over", [0, 1])
def test_the_agreed_amount_or_more_is_not_less(deal, over):
    response = deal.less(deal.agreed + over)

    assert response.status_code == 409
    assert response.json()["code"] == "not_less_than_agreed"
    assert deal.state() == "paid"


@pytest.mark.parametrize("amount", [0, -1, None, 2**53])
def test_an_amount_that_is_none_is_refused(deal, amount):
    assert deal.less(amount).status_code == 422


def test_it_cannot_be_said_before_it_is_marked_sent_or_after_confirming(make):
    early = make(sent=False)
    assert early.less().json()["code"] == "payment_not_marked_paid"
    early.mark_sent()
    early.confirm()
    assert early.less().json()["code"] == "payment_already_confirmed"


def test_saying_the_same_twice_changes_nothing(deal):
    first = deal.less().json()

    assert deal.less().json() == first
    assert deal.sealed().count("payment_received_less") == 1


def test_a_new_amount_is_sealed_but_the_brand_is_not_told_again(deal):
    deal.less(100)
    assert deal.less(200).json()["received_less_paise"] == 200

    assert deal.sealed().count("payment_received_less") == 2
    assert deal.told(deal.brand, "payment_received_less") == 1


def test_the_brand_is_told_of_a_claim_taken_back_and_said_again_after_its_answer(deal):
    deal.less()
    deal.answer(IN_FULL)
    deal.unsay()
    for _ in range(2):
        deal.less()
        deal.unsay()

    assert deal.told(deal.brand, "payment_received_less") == 2


def test_a_clock_behind_never_dates_a_claim_or_an_answer_too_early(deal):
    """Two servers' clocks can differ by a moment."""
    deal.clock.advance(timedelta(minutes=-30))
    assert deal.less().status_code == 200
    deal.clock.advance(timedelta(minutes=-30))

    assert deal.answer(IN_FULL).json()["brand_has_answered"] is True


def test_a_clock_behind_never_leaves_a_second_claim_answered(deal):
    deal.less()
    deal.answer(IN_FULL)
    deal.clock.advance(timedelta(minutes=-30))

    assert deal.less(100).json()["brand_has_answered"] is False


def test_an_answer_never_lands_on_an_amount_the_brand_did_not_see(deal):
    deal.less(5000)
    seen = deal.read()["received_less_paise"]
    deal.less(100)

    refused = deal.answer(IN_FULL | {"received_less_paise": seen})

    assert (refused.status_code, refused.json()["code"]) == (409, "claim_changed")
    assert deal.read()["brand_answer"] is None


def test_it_replaces_not_received_and_not_received_replaces_it(deal):
    deal.not_received()
    assert deal.less().json()["not_received_at"] is None
    assert deal.state() == "received_less"

    body = deal.not_received().json()

    assert (body["state"], body["received_less_paise"]) == ("not_received", None)


def test_taking_it_back_is_not_a_confirmation(deal):
    deal.less()

    assert deal.unsay().status_code == 204

    assert deal.state() == "paid"
    assert deal.sealed()[-1] == "payment_received_less_withdrawn"
    sealed = deal.sealed()
    assert deal.unsay().status_code == 204
    assert deal.sealed() == sealed


# --- who may ------------------------------------------------------------------------


def test_each_side_says_only_its_own(deal):
    assert deal.less(who=deal.brand).status_code == 403
    deal.less()
    assert deal.unsay(deal.brand).status_code == 403
    assert deal.answer(IN_FULL, deal.creator).status_code == 403
    assert deal.unconfirm(deal.brand).status_code == 403
    assert deal.state() == "received_less"


def test_strangers_find_no_such_deal(deal):
    deal.less()
    creator = creator_user(deal.db, deal.clock)

    assert deal.less(who=creator).status_code == 404
    assert deal.unsay(creator).status_code == 404
    assert deal.unconfirm(creator).status_code == 404
    assert deal.answer(IN_FULL, brand_user(deal.db, deal.clock)).status_code == 404


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/received-less"),
        ("DELETE", "/received-less"),
        ("POST", "/received-less/answer"),
        ("DELETE", "/confirm"),
    ],
)
def test_all_need_a_login(deal, method, path):
    assert deal.client.request(method, f"{deal.url}{path}").status_code == 401


# --- the brand answers --------------------------------------------------------------


@pytest.mark.parametrize("body", [REST, IN_FULL])
def test_an_answer_is_kept_beside_what_the_creator_says(deal, body):
    deal.less(100)

    answered = deal.answer(body)

    assert answered.status_code == 200, answered.text
    read = answered.json()
    assert (read["state"], read["received_less_paise"]) == ("received_less", 100)
    assert (read["brand_answer"], read["brand_has_answered"]) == (body["answer"], True)
    assert read["rest_reference"] == body.get("reference")
    assert deal.sealed()[-1] == "payment_less_answered"
    assert deal.told(deal.creator, "payment_less_answered") == 1
    assert deal.waiting_on() == "creator"
    # Never nudged to confirm: the brand's answer settles nothing.
    assert "payment_less_answered" in deal.todos(deal.creator)
    assert "confirm_payment" not in deal.todos(deal.creator)
    assert "payment_received_less" not in deal.todos(deal.brand)


def test_only_what_the_creator_says_now_can_be_answered_and_once(deal):
    assert deal.answer(IN_FULL).json()["code"] == "nothing_to_answer"
    deal.less()
    deal.answer(IN_FULL)
    assert deal.answer(REST).json()["code"] == "nothing_to_answer"


def test_the_creator_can_say_the_answer_did_not_settle_it(deal):
    deal.less(100)
    deal.answer(REST)

    again = deal.less(100).json()

    assert again["brand_has_answered"] is False
    assert again["rest_reference"] == REST["reference"]
    assert deal.waiting_on() == "brand"
    assert deal.told(deal.brand, "payment_received_less") == 2
    assert deal.answer(IN_FULL).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"answer": "sent_rest"},
        {"answer": "sent_rest", "method": "upi"},
        {"answer": "sent_rest", "reference": "412345678902"},
        {"answer": "paid_in_full", "method": "upi", "reference": "412345678902"},
        {"answer": "never"},
        {"answer": "sent_rest", "method": "upi", "reference": "<b>1234</b>"},
    ],
)
def test_the_rest_needs_its_method_and_reference_and_nothing_else_does(deal, body):
    deal.less()

    assert deal.answer(body).status_code == 422
    assert deal.read()["brand_answer"] is None


def test_confirming_settles_it_and_keeps_the_brands_answer(deal):
    deal.less()
    deal.answer(REST)
    deal.confirm()

    read = deal.read()
    assert (read["state"], read["received_less_paise"]) == ("confirmed", None)
    assert read["rest_reference"] == REST["reference"]


# --- the brand's public record ----------------------------------------------------------


def test_one_creators_word_is_shown_and_marks_nobody(deal):
    deal.less()

    record = deal.record()

    assert [record[f] for f in RECORD_FIELDS] == [0, 1, 0]
    assert record["deals_paid_unconfirmed"] == 0


def test_one_creator_saying_it_of_two_deals_marks_nobody(make):
    first = make()
    second = make(first.brand, first.creator)
    first.less()
    second.less()

    assert [second.record()[f] for f in RECORD_FIELDS] == [0, 2, 0]


@pytest.mark.parametrize(
    ("taken_back", "completed", "share"), [(False, 4, 3 / 4), (True, 3, 1.0)]
)
def test_a_rupee_does_not_clear_one_that_never_came(make, taken_back, completed, share):
    """Never confirmed: a creator who was not paid has nothing to confirm."""
    deals = [make()]
    deals += [make(deals[0].brand) for _ in range(3)]
    for paid in deals[1:]:
        paid.confirm()
    denied = deals[0]
    denied.not_received()
    if taken_back:
        assert denied.call("DELETE", "/not-received", denied.creator).status_code == 204

    denied.less(100)

    record = denied.record()
    assert (record["deals_completed"], record["paid_on_time_share"]) == (completed, share)
    assert record["deals_received_less"] == 1


def test_no_answer_of_the_brands_removes_what_two_creators_say(make):
    first = make()
    second = make(first.brand)
    first.less()
    second.less()

    for answer in (None, IN_FULL, REST):
        if answer is not None:
            second.answer(answer)
            second.less()
        assert [second.record()[f] for f in RECORD_FIELDS] == [0, 2, 0]


# --- a confirmation taken back ----------------------------------------------------------


def test_a_mistaken_confirmation_can_be_taken_back_within_a_day(deal):
    deal.confirm()
    deal.clock.advance(timedelta(hours=23, minutes=58))

    response = deal.unconfirm()

    assert response.status_code == 200, response.text
    assert response.json()["state"] == "paid"
    assert deal.sealed()[-1] == "payment_confirmation_withdrawn"
    assert deal.told(deal.brand, "payment_confirmation_withdrawn") == 1
    assert deal.not_received().status_code == 200


def test_after_a_day_it_is_final(deal):
    deal.confirm()
    deal.clock.advance(timedelta(hours=23, minutes=59))

    response = deal.unconfirm()

    assert response.status_code == 409
    assert response.json()["code"] == "payment_confirmation_final"
    assert deal.state() == "confirmed"


def test_it_can_be_taken_back_only_once(deal):
    assert deal.unconfirm().json()["code"] == "payment_not_confirmed"
    deal.confirm()
    deal.unconfirm()
    deal.confirm()

    assert deal.unconfirm().json()["code"] == "payment_confirmation_final"


# --- the founders -----------------------------------------------------------------------


@pytest.fixture
def admins(db):
    """One who works here, one suspended."""
    here, gone = create_account(db, "admin"), create_account(db, "admin")
    db.flush()
    found = db.get(Account, gone.id)
    return here.id, found


def alerts(db, account_id):
    return db.scalars(
        select(Notification).where(
            Notification.account_id == account_id,
            Notification.notification_type == "payment_claims_disputed",
        )
    ).all()


def test_the_founders_hear_when_a_second_brand_denies_one_creator(make, db, admins):
    here, gone = admins
    gone.suspended_at, gone.suspension_reason = gone.created_at, "spam"
    db.commit()
    first = make()
    first.less()
    first.answer(IN_FULL)
    same = make(first.brand, first.creator)
    same.less()
    same.answer(IN_FULL)
    assert alerts(db, here) == []

    second = make(creator=first.creator)
    second.less()
    second.answer(IN_FULL)

    [told] = alerts(db, here)
    assert told.details["brands"] == 2
    assert uuid.UUID(told.details["creator_id"])
    assert alerts(db, gone.id) == []
    third = make(second.brand, first.creator)
    third.less()
    third.answer(IN_FULL)
    assert len(alerts(db, here)) == 1  # that brand was counted already


@pytest.mark.parametrize("settled", ["unsay", "confirm", "less", "rest"])
def test_a_claim_settled_or_said_again_is_not_a_denial(make, db, admins, settled):
    first = make()
    first.less()
    first.answer(REST if settled == "rest" else IN_FULL)
    if settled != "rest":
        getattr(first, settled)()
    second = make(creator=first.creator)
    second.less()
    second.answer(IN_FULL)

    assert alerts(db, admins[0]) == []


def test_two_brands_denying_different_creators_is_no_pattern(make, db, admins):
    for _ in range(2):
        deal = make()
        deal.less()
        deal.answer(IN_FULL)

    assert alerts(db, admins[0]) == []


def test_a_brand_that_sent_the_rest_denies_nobody(make, db, admins):
    first = make()
    first.less()
    first.answer(IN_FULL)
    second = make(creator=first.creator)
    second.less()
    second.answer(REST)

    assert alerts(db, admins[0]) == []


# --- everywhere else it is read -------------------------------------------------------


def test_the_lists_and_totals_say_the_same(deal):
    deal.less()

    for who in (deal.brand, deal.creator):
        page = deal.get("/api/v1/payments/mine?view=awaiting_confirmation", who)
        assert [row["state"] for row in page["items"]] == ["received_less"]
        totals = deal.get("/api/v1/payments/mine/totals", who)
        assert totals["received_less"]["count"] == 1
        assert totals["received_less"]["amount_paise"] == deal.agreed
        assert totals["not_received"]["count"] == 0


def test_it_does_not_hold_the_creators_own_deletion(deal):
    """The rest is the brand's to send; the creator may leave without
    confirming money that never came (D-249 point 11)."""
    db, now = deal.db, deal.clock.now
    creator = db.scalar(
        select(Creator.id).where(Creator.account_id == deal.creator.account_id)
    )
    brand = db.scalar(select(Brand.id).where(Brand.account_id == deal.brand.account_id))
    assert len(unfinished.deletion_holds(db, now, creator_id=creator)) == 1

    deal.less()

    assert unfinished.deletion_holds(db, now, creator_id=creator) == []
    assert len(unfinished.deletion_holds(db, now, brand_id=brand)) == 1


def test_the_answers_are_in_both_sides_export_row(deal):
    deal.less(100)
    deal.answer(REST)

    for who in (deal.brand, deal.creator):
        section, corrections, again = service.export_for_account(deal.db, who.account_id)
        [row] = section.records
        assert corrections.records == again.records == []
        assert row["received_less_paise"] == 100
        assert row["rest_reference"] == REST["reference"]


def test_the_database_itself_refuses_two_answers_at_once(deal, db):
    deal.less()
    memo_id = uuid.UUID(deal.memo_id) if isinstance(deal.memo_id, str) else deal.memo_id
    row = db.scalars(
        select(PaymentStatus).where(PaymentStatus.deal_memo_id == memo_id)
    ).one()
    row.not_received_at = row.received_less_at
    with pytest.raises(IntegrityError, match="received_less_unconfirmed"):
        db.flush()
    db.rollback()


def test_the_founders_hear_once_however_often_a_brand_repeats_it(make, db, admins):
    first = make()
    second = make(creator=first.creator)
    for deal in (first, second, second, first):
        deal.less()
        deal.answer(IN_FULL)

    assert len(alerts(db, admins[0])) == 1


def test_a_brand_that_denied_someone_else_before_is_still_news(make, db, admins):
    """What it said to another creator says nothing about this one."""
    third = make()
    third.less()
    third.answer(IN_FULL)
    first = make()
    first.less()
    first.answer(IN_FULL)
    for brand in (None, third.brand):
        deal = make(brand, first.creator)
        deal.less()
        deal.answer(IN_FULL)

    assert sorted(a.details["brands"] for a in alerts(db, admins[0])) == [2, 3]


def test_a_third_brand_is_news_too(make, db, admins):
    first = make()
    for deal in (first, make(creator=first.creator), make(creator=first.creator)):
        deal.less()
        deal.answer(IN_FULL)

    assert [n.details["brands"] for n in alerts(db, admins[0])] == [2, 3]


def test_a_repeat_is_news_when_the_founders_never_heard(make, db, admins):
    first = make()
    first.less()
    first.answer(IN_FULL)
    first.unsay()
    second = make(creator=first.creator)
    second.less()
    second.answer(IN_FULL)
    assert alerts(db, admins[0]) == []

    first.less()
    first.answer(IN_FULL)

    assert len(alerts(db, admins[0])) == 1


def test_an_admin_who_left_is_not_told(make, db, admins):
    _, gone = admins
    gone.phone = None
    gone.deletion_requested_at = gone.deleted_at = gone.created_at
    gone.deletion_takes_effect_at = gone.created_at + timedelta(days=30)
    db.commit()
    first = make()
    for deal in (first, make(creator=first.creator)):
        deal.less()
        deal.answer(IN_FULL)

    assert alerts(db, gone.id) == []


# --- the day it was paid ----------------------------------------------------------------


def payment_of(deal):
    deal.db.expire_all()
    memo_id = uuid.UUID(str(deal.memo_id))
    return deal.db.scalars(
        select(PaymentStatus).where(PaymentStatus.deal_memo_id == memo_id)
    ).one()


def unknown_day(deal):
    memo_id = uuid.UUID(str(deal.memo_id))
    found = deal.db.scalar(
        select(PaymentStatus.id).where(PaymentStatus.deal_memo_id == memo_id)
    )
    denied, no_day = late_confirmation.confirmed_late(deal.db, {found})
    assert denied == set()
    return found in no_day


@pytest.mark.parametrize(("days", "unknown"), [(3, False), (4, True)])
def test_the_full_amount_confirmed_late_leaves_the_day_unknown(deal, days, unknown):
    deal.less()
    deal.answer(IN_FULL)
    deal.clock.advance(timedelta(days=days))
    deal.confirm()

    assert unknown_day(deal) is unknown


def test_the_brands_own_day_for_the_rest_is_known(deal):
    deal.less()
    deal.answer(REST)
    deal.clock.advance(timedelta(days=9))
    deal.confirm()

    assert unknown_day(deal) is False


def test_a_rejected_rest_dates_nothing(deal):
    """A brand that lies must not end up better off than one that says nothing."""
    deal.less()
    deal.answer(REST)
    deal.less()
    deal.clock.advance(timedelta(days=9))
    deal.confirm()

    assert unknown_day(deal) is True


@pytest.mark.parametrize("then", ["less", "less and the rest", "rest rejected"])
def test_less_does_not_clear_never_came(deal, then):
    """Or one rupee would clear a brand's name."""
    deal.not_received()
    deal.less(100)
    if then != "less":
        deal.answer(REST)
    if then == "rest rejected":
        deal.less(100)
    deal.clock.advance(timedelta(days=9))
    deal.confirm()

    payment = payment_of(deal)
    found = late_confirmation.confirmed_late(deal.db, {payment.id})
    assert found == ({payment.id}, set())


@pytest.mark.parametrize("ended", ["unsay", "not_received"])
def test_a_rest_answered_to_a_claim_since_gone_dates_nothing(deal, ended):
    deal.less()
    marked = payment_of(deal).marked_paid_at
    deal.clock.advance(timedelta(days=5))
    deal.answer(REST)
    assert sent_in_full_on(payment_of(deal)) > india_date(marked)

    getattr(deal, ended)()

    payment = payment_of(deal)
    assert sent_in_full_on(payment) == india_date(marked)
    assert payment.rest_reference == REST["reference"]


def test_taking_it_back_first_leaves_the_brands_day(deal):
    deal.less()
    deal.unsay()
    deal.clock.advance(timedelta(days=9))
    deal.confirm()

    assert unknown_day(deal) is False


@pytest.mark.parametrize(("days", "unknown"), [(3, False), (4, True)])
def test_a_confirmation_undone_and_given_again_late_leaves_the_day_unknown(
    deal, days, unknown
):
    """Within three days it was a slip, and costs the brand nothing."""
    deal.confirm()
    assert unknown_day(deal) is False
    deal.unconfirm()
    assert unknown_day(deal) is False
    deal.clock.advance(timedelta(days=days))
    deal.confirm()

    assert unknown_day(deal) is unknown


@pytest.mark.parametrize(("since", "unknown"), [(False, True), (True, False)])
def test_only_a_rest_sent_since_the_undo_dates_it(deal, since, unknown):
    deal.less()
    deal.answer(REST)
    deal.confirm()
    deal.clock.advance(timedelta(minutes=1))
    deal.unconfirm()
    if since:
        deal.less()
        assert deal.answer(REST | {"reference": fake_rrn()}).status_code == 200
    deal.clock.advance(timedelta(days=9))
    deal.confirm()

    assert unknown_day(deal) is unknown


def test_an_undo_never_clears_one_that_never_came(deal):
    deal.confirm()
    deal.unconfirm()
    deal.not_received()
    deal.clock.advance(timedelta(days=9))
    deal.confirm()

    payment = payment_of(deal)
    found = late_confirmation.confirmed_late(deal.db, {payment.id})
    assert found == ({payment.id}, set())
    # The founders' numbers count by this mark: left out there, it would be neither
    # on time nor late, and the share paid on time would read better than it is.
    mark = select(late_confirmation.mark_sql()).where(PaymentStatus.id == payment.id)
    assert deal.db.scalar(mark) == late_confirmation.LATE


def test_the_record_and_the_report_count_the_rest_sent_late_apart(make):
    deal = make()
    deal.less()
    deal.clock.advance(timedelta(days=60))
    assert deal.answer(REST).status_code == 200
    assert deal.record()["deals_rest_sent_late"] == 1
    deal.confirm()

    memo = deal.get(f"{MEMOS_URL}/{deal.memo_id}", deal.brand)
    report = deal.get(f"/api/v1/campaigns/{memo['campaign_id']}/report", deal.brand)

    assert deal.record()["deals_rest_sent_late"] == 1
    assert report["deals"][0]["paid_on_time"] is None
    assert marks(deal) == "no day"


def test_the_campaign_report_gives_no_day_while_the_creator_says_less_came(deal):
    memo = deal.get(f"{MEMOS_URL}/{deal.memo_id}", deal.brand)
    url = f"/api/v1/campaigns/{memo['campaign_id']}/report"

    def on_time():
        return deal.get(url, deal.brand)["deals"][0]["paid_on_time"]

    assert on_time() is True
    deal.less()
    assert on_time() is None
    deal.clock.advance(timedelta(days=9))
    deal.confirm()
    assert on_time() is None


def test_the_report_calls_a_payment_the_brand_dated_late_late(make):
    deal = make(sent=False)
    deal.clock.advance(timedelta(days=60))
    deal.mark_sent()
    deal.less()
    memo = deal.get(f"{MEMOS_URL}/{deal.memo_id}", deal.brand)
    url = f"/api/v1/campaigns/{memo['campaign_id']}/report"
    assert deal.get(url, deal.brand)["deals"][0]["paid_on_time"] is False

    deal.clock.advance(timedelta(days=9))
    deal.confirm()

    assert deal.get(url, deal.brand)["deals"][0]["paid_on_time"] is False


@pytest.mark.parametrize(
    ("wrong", "rule"),
    [
        ({"brand_answer": "maybe"}, "brand_answer_allowed"),
        ({"brand_answered_at": None}, "brand_answer_dated"),
        ({"rest_method": None}, "rest_needs_method_and_reference"),
        ({"rest_method": "crypto"}, "rest_needs_method_and_reference"),
        (
            {"rest_method": None, "rest_reference": None},
            "rest_needs_method_and_reference",
        ),
    ],
)
def test_the_database_itself_refuses_half_an_answer(deal, wrong, rule):
    deal.less()
    deal.answer(REST)
    row = payment_of(deal)
    for column, value in wrong.items():
        setattr(row, column, value)

    with pytest.raises(IntegrityError, match=rule):
        deal.db.flush()
    deal.db.rollback()


# --- a slip costs nobody, and wipes nothing ------------------------------------------


def report_line(deal) -> bool | None:
    memo = deal.get(f"{MEMOS_URL}/{deal.memo_id}", deal.brand)
    url = f"/api/v1/campaigns/{memo['campaign_id']}/report"
    return deal.get(url, deal.brand)["deals"][0]["paid_on_time"]


def marks(deal) -> str:
    denied, no_day = late_confirmation.confirmed_late(deal.db, {payment_of(deal).id})
    return "late" if denied else "no day" if no_day else "none"


@pytest.mark.parametrize("said", ["not_received", "less"])
def test_a_slip_after_it_was_settled_in_time_costs_the_brand_nothing(deal, said):
    """Confirmed on the third day, taken back by mistake, confirmed again on the
    fourth: the first confirmation's day stands (D-257 point 4)."""
    getattr(deal, said)()
    deal.clock.advance(timedelta(days=3))
    deal.confirm()
    assert (marks(deal), report_line(deal)) == ("none", True)

    deal.clock.advance(timedelta(hours=23))
    assert deal.unconfirm().status_code == 200
    assert marks(deal) == "none"
    deal.confirm()

    assert (marks(deal), report_line(deal)) == ("none", True)


@pytest.mark.parametrize(
    ("said", "expected"), [("not_received", "late"), ("less", "no day")]
)
def test_a_claim_made_after_the_undo_is_no_slip(deal, said, expected):
    deal.confirm()
    deal.unconfirm()
    getattr(deal, said)()
    deal.clock.advance(timedelta(days=3, hours=1))
    # Within three days of the undo by the calendar, and past three of the mark.
    payment = payment_of(deal)
    payment.marked_paid_at -= timedelta(days=2)
    deal.db.commit()
    deal.confirm()

    assert marks(deal) == expected


def test_confirming_long_after_the_undo_is_no_slip(deal):
    """Nothing new was claimed, but "never came" stood all that time."""
    deal.not_received()
    deal.confirm()
    deal.unconfirm()
    assert marks(deal) == "none"
    deal.clock.advance(timedelta(days=20))
    deal.confirm()

    assert (marks(deal), report_line(deal)) == ("late", False)


def test_taking_back_a_late_confirmation_wipes_no_mark(deal):
    deal.not_received()
    deal.clock.advance(timedelta(days=9))
    deal.confirm()
    assert (marks(deal), deal.record()["deals_completed"]) == ("late", 1)

    deal.unconfirm()
    assert (marks(deal), deal.record()["deals_completed"]) == ("late", 1)
    # It never came, once more: the record counts it, the report gives no day.
    assert (deal.state(), report_line(deal)) == ("not_received", None)
    assert deal.record()["deals_not_received"] == 1

    # Only the creator taking back "never came" does.
    assert deal.call("DELETE", "/not-received", deal.creator).status_code == 204
    assert marks(deal) == "none"


def test_never_came_can_be_taken_back_after_less_came_replaced_it(deal):
    deal.not_received()
    deal.less()
    for _ in range(2):  # safe to repeat
        response = deal.call("DELETE", "/not-received", deal.creator)
        assert response.status_code == 204
    assert deal.sealed().count("payment_not_received_withdrawn") == 1
    assert deal.state() == "received_less"

    deal.clock.advance(timedelta(days=9))
    deal.confirm()

    assert marks(deal) == "no day"


def test_never_came_cannot_be_taken_back_once_confirmed(deal):
    deal.not_received()
    deal.clock.advance(timedelta(days=9))
    deal.confirm()

    deal.call("DELETE", "/not-received", deal.creator)

    assert "payment_not_received_withdrawn" not in deal.sealed()
    assert marks(deal) == "late"


def test_the_report_marks_no_rest_sent_late_whether_confirmed_or_not(deal):
    deal.less()
    deal.clock.advance(timedelta(days=60))
    assert deal.answer(REST).status_code == 200
    deal.confirm()
    assert report_line(deal) is None

    deal.unconfirm()

    assert report_line(deal) is None
    assert deal.record()["deals_rest_sent_late"] == 1


@pytest.mark.parametrize("amount", [100, 200])
def test_the_brand_is_told_of_less_said_again_after_an_undo(deal, amount):
    deal.less(100)
    deal.confirm()
    deal.unconfirm()
    assert deal.told(deal.brand, "payment_received_less") == 1

    for _ in range(2):  # a repeated tap is still one claim
        deal.less(amount)

    assert deal.told(deal.brand, "payment_received_less") == 2
    assert deal.sealed().count("payment_received_less") == 2


@pytest.mark.parametrize("seed", range(12))
def test_the_record_the_report_and_the_founders_numbers_never_disagree(
    make, monkeypatch, seed
):
    """Whatever both sides say, in any order, of one payment."""
    monkeypatch.setattr(reliability, "MIN_DEALS_FOR_HISTORY", 1)
    rng = random.Random(seed)
    deal = make()
    moves = {
        "less": lambda: deal.less(rng.choice([100, 200])),
        "rest": lambda: deal.answer(REST),
        "in full": lambda: deal.answer(IN_FULL),
        "unsay": deal.unsay,
        "never came": deal.not_received,
        "unsay never": lambda: deal.call("DELETE", "/not-received", deal.creator),
        "confirm": lambda: deal.call("POST", "/confirm", deal.creator),
        "undo": deal.unconfirm,
        "wait": lambda: deal.clock.advance(timedelta(days=rng.choice([1, 4, 10]))),
    }
    done: list[str] = []
    for _ in range(10):
        done.append(rng.choice([*moves, "wait", "less", "rest", "confirm", "undo"]))
        moves[done[-1]]()
        payment = payment_of(deal)
        mark, in_time = deal.db.execute(
            select(
                late_confirmation.mark_sql(),
                sent_in_full_on_sql() <= PaymentStatus.due_on,
            ).where(PaymentStatus.id == payment.id)
        ).one()
        late, no_day = late_confirmation.confirmed_late(deal.db, {payment.id})
        share = reliability.build_record(
            [payment],
            payment.id,
            india_date(deal.clock.now),
            denied_until_late=late,
            day_unknown=no_day,
        ).paid_on_time_share
        record = None if share is None else share == 1.0
        if payment.confirmed_at is not None:
            founders = None if mark == late_confirmation.NO_DAY else in_time and not mark
            assert founders == record == report_line(deal), done
        elif report_line(deal) is False:
            assert record is False, done


def test_never_came_stands_again_when_less_came_is_taken_back(deal):
    deal.not_received()
    said_at = payment_of(deal).not_received_at
    deal.clock.advance(timedelta(days=1))
    deal.less(100)

    deal.unsay()

    assert deal.state() == "not_received"
    assert payment_of(deal).not_received_at == said_at
    assert "payment_not_received" in deal.todos(deal.brand)
    record = deal.record()
    assert (record["deals_not_received"], record["deals_completed"]) == (1, 1)
    assert report_line(deal) is None


def test_a_late_mark_outlives_an_undo_and_less_taken_back(deal):
    deal.not_received()
    deal.clock.advance(timedelta(days=9))
    deal.confirm()
    deal.unconfirm()
    deal.less(100)

    deal.unsay()

    assert deal.state() == "not_received"
    assert deal.record()["deals_completed"] == 1


def test_less_came_taken_back_after_both_were_leaves_nothing_said(deal):
    deal.less()
    deal.not_received()
    deal.call("DELETE", "/not-received", deal.creator)
    assert deal.state() == "paid"
    deal.clock.advance(timedelta(days=9))
    deal.confirm()

    assert marks(deal) == "none"


def test_the_rest_sent_late_clears_no_denial_in_the_report(deal):
    deal.not_received()
    deal.less(100)
    deal.clock.advance(timedelta(days=60))
    assert deal.answer(REST).status_code == 200
    assert (marks(deal), report_line(deal)) == ("late", False)

    deal.confirm()

    assert (marks(deal), report_line(deal)) == ("late", False)


def test_the_brand_is_told_it_never_came_again_after_an_undo_only(deal):
    deal.not_received()
    deal.call("DELETE", "/not-received", deal.creator)
    deal.not_received()
    deal.less()
    assert deal.told(deal.brand, "payment_not_received") == 1
    deal.confirm()
    deal.unconfirm()

    deal.not_received()

    assert deal.told(deal.brand, "payment_not_received") == 2


def test_an_undo_puts_never_came_back(deal):
    """Tricked into confirming, the creator loses nothing by undoing it."""
    deal.not_received()
    before = payment_of(deal).not_received_at
    deal.clock.advance(timedelta(hours=1))
    deal.confirm()

    assert deal.unconfirm().json()["state"] == "not_received"

    assert payment_of(deal).not_received_at == before
    assert "payment_not_received" in deal.todos(deal.brand)
    assert deal.record()["deals_not_received"] == 1
    assert report_line(deal) is None
    # A slip made good at once still costs the brand nothing.
    deal.confirm()
    assert (marks(deal), report_line(deal)) == ("none", True)


@pytest.mark.parametrize("answered", [False, True])
def test_an_undo_puts_less_came_back_with_its_amount_and_answer(deal, answered):
    deal.not_received()
    deal.less(100)
    deal.less(200)
    if answered:
        deal.answer(IN_FULL)
    before = deal.read()
    deal.confirm()

    after = deal.unconfirm().json()

    for name in ("state", "received_less_paise", "received_less_at", "not_received_at"):
        assert after[name] == before[name], name
    assert after["brand_has_answered"] is answered


@pytest.mark.parametrize("said", ["not_received", "less"])
def test_an_undo_brings_back_nothing_the_creator_took_back(deal, said):
    getattr(deal, said)()
    path = "/not-received" if said == "not_received" else "/received-less"
    assert deal.call("DELETE", path, deal.creator).status_code == 204
    deal.confirm()

    assert deal.unconfirm().json()["state"] == "paid"


@pytest.mark.parametrize(
    ("said", "expected"),
    [("not_received", ("late", False)), ("less", ("no day", None))],
)
def test_the_same_claim_made_again_after_an_undo_is_no_slip(deal, said, expected):
    """Confirmed on a false screenshot, undone and said again; then it came."""
    getattr(deal, said)()
    deal.clock.advance(timedelta(days=3))
    deal.confirm()
    deal.unconfirm()
    for _ in range(2):
        assert getattr(deal, said)().status_code == 200
    assert deal.sealed().count(f"payment_{SEALED_AS[said]}") == 2
    assert deal.told(deal.brand, f"payment_{SEALED_AS[said]}") == 2
    deal.clock.advance(timedelta(days=3))
    deal.confirm()

    assert (marks(deal), report_line(deal)) == expected


SEALED_AS = {"not_received": "not_received", "less": "received_less"}


def test_the_founders_hear_of_a_denial_an_undo_brings_back(make, db, admins):
    first = make()
    first.less()
    first.answer(IN_FULL)
    first.confirm()
    second = make(creator=first.creator)
    second.less()
    second.answer(IN_FULL)
    assert alerts(db, admins[0]) == []

    first.unconfirm()

    assert [n.details["brands"] for n in alerts(db, admins[0])] == [2]
    second.confirm()
    second.unconfirm()
    assert len(alerts(db, admins[0])) == 1  # they have heard
