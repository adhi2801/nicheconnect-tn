"""A payment the creator says never came, answered by the brand (item 160).

Nothing the brand answers may settle the payment or improve its record; the
attackers' tests at the end say who tries what.
"""

import uuid
from datetime import timedelta

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.config import settings as app_settings
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.notifications.models import Notification
from app.modules.payment_status import late_confirmation
from app.modules.payment_status import service as payment_service
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.sent_again_models import PaymentSentAgain
from tests.deal_flow import MEMOS_URL, brand_user, creator_user
from tests.factories import fake_rrn
from tests.modules.payment_status.test_same_reference_api import Deal
from tests.modules.payment_status.test_upi_api import NOTICE, give_and_wait
from tests.query_counts import count_queries

FIRST, SECOND, THIRD = "412345678901", "512345678902", "612345678903"
SAID = "payment_sent_again"
DENIED = "payment_not_received"


class Denied(Deal):
    def deny(self):
        response = self.call("/not-received", self.creator)
        assert response.status_code == 200, response.text
        return response.json()

    def again(self, reference=SECOND, *, who=None, method="upi", **extra):
        # These creators mostly gave no UPI ID, so the brand is asked to check.
        body = {
            "method": method,
            "reference": reference,
            "earlier_payment": "came_back",
            "details_checked": True,
        }
        return self.call("/sent-again", who or self.brand, body | extra)

    def bank(self, who=None):
        return self.call("/bank-says-arrived", who or self.brand)

    def confirm(self):
        response = self.call("/confirm", self.creator)
        assert response.status_code == 200, response.text
        return response.json()

    def take_back(self, what, who=None):
        self.clock.advance(timedelta(minutes=1))
        return self.client.delete(
            f"{MEMOS_URL}/{self.memo_id}/payment{what}",
            headers=(who or self.creator).headers,
        )

    def to_dos(self, who):
        items = self.client.get("/api/v1/me/attention", headers=who.headers).json()
        return [
            one["kind"]
            for one in items["items"]
            if one["kind"].startswith("payment_") and one["memo_id"] == self.memo_id
        ]

    def next_move(self):
        return self.client.get(
            f"{MEMOS_URL}/{self.memo_id}", headers=self.creator.headers
        ).json()["waiting_on"]

    def where_to_pay(self, who=None, **asked):
        return self.client.get(
            f"{MEMOS_URL}/{self.memo_id}/payment/pay-details",
            params=asked,
            headers=(who or self.brand).headers,
        )


@pytest.fixture
def brand(db, clock):
    return brand_user(db, clock)


@pytest.fixture
def make(client, db, clock, brand):
    def deal(creator=None, *, method="upi", reference=FIRST, denied=True):
        made = Denied(client, clock, brand, creator or creator_user(db, clock))
        assert made.send(reference, method=method).status_code == 200
        if denied:
            made.deny()
        return made

    return deal


@pytest.fixture
def deal(make):
    return make()


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def refused(response, status, code):
    assert (response.status_code, response.json()["code"]) == (status, code), (
        response.text
    )


def notices(db, user, kind):
    return db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.account_id == user.account_id,
            Notification.notification_type == kind,
        )
    )


# --- the answer ---------------------------------------------------------------------


def test_the_creator_sees_what_the_brand_sent_again(db, deal):
    said = ok(deal.again(earlier_payment="unsettled"))

    (one,) = said["sent_again"]
    assert one == {
        "number": 1,
        "answer": "sent_again",
        "method": "upi",
        "reference": SECOND,
        "earlier_payment": "unsettled",
        "answered_at": one["answered_at"],
    }
    assert said["never_came_answered"] is True
    assert deal.read(deal.creator)["sent_again"] == [one]
    assert notices(db, deal.creator, SAID) == 1


def test_it_changes_nothing_else_about_the_payment(deal):
    before = deal.read()

    after = ok(deal.again())

    assert {key for key in after if after[key] != before[key]} == {
        "sent_again",
        "never_came_answered",
        "updated_at",
    }


def test_the_bank_says_it_arrived(deal):
    said = ok(deal.bank())

    (one,) = said["sent_again"]
    assert (one["answer"], one["reference"]) == ("bank_says_arrived", None)
    assert said["state"] == "not_received"


@pytest.mark.parametrize("answer", ["again", "bank"])
def test_one_answer_for_each_time_the_creator_says_it(db, deal, answer):
    give_answer = (lambda: deal.again(THIRD)) if answer == "again" else deal.bank
    ok(deal.again())
    refused(give_answer(), 409, "nothing_to_answer")

    deal.deny()

    assert ok(give_answer())["sent_again"][1]["number"] == 2
    assert notices(db, deal.brand, DENIED) == 2


def test_never_came_said_after_less_came(deal):
    """Found by the random orders below: the row was written half changed."""
    deal.less()

    assert deal.deny()["state"] == "not_received"


def test_two_servers_clocks_never_make_a_new_claim_read_as_answered(deal):
    ok(deal.again())
    deal.clock.advance(timedelta(minutes=-30))

    said = deal.deny()

    assert said["never_came_answered"] is False
    assert deal.to_dos(deal.brand) == [DENIED]


def test_nor_does_taking_back_a_confirmation(deal):
    """The undo puts the claim back from the record, which keeps the real time."""
    ok(deal.again())
    deal.clock.advance(timedelta(minutes=-30))
    deal.deny()
    deal.confirm()
    ok(deal.take_back("/confirm"))

    assert deal.read()["never_came_answered"] is False
    assert deal.to_dos(deal.brand) == [DENIED]


def test_said_twice_before_an_answer_the_brand_hears_once(db, deal):
    deal.deny()

    assert notices(db, deal.brand, DENIED) == 1


def test_three_answers_and_no_more(deal):
    ok(deal.again())
    for reference in (THIRD, "712345678904"):
        deal.deny()
        ok(deal.again(reference))
    said = deal.deny()

    refused(deal.again("812345678905"), 409, "no_answers_left")
    refused(deal.bank(), 409, "no_answers_left")
    assert len(said["sent_again"]) == 3
    assert deal.to_dos(deal.brand) == []
    assert deal.to_dos(deal.creator) == []
    assert deal.next_move() is None  # Never a move its side cannot make.
    refused(deal.where_to_pay(), 409, "payment_already_marked_paid")


@pytest.mark.parametrize("answer", ["again", "bank"])
@pytest.mark.parametrize("state", ["only sent", "confirmed", "less came", "taken back"])
def test_only_while_the_creator_says_it_never_came(make, answer, state):
    deal = make(denied=state != "only sent")
    if state == "confirmed":
        deal.confirm()
    elif state == "less came":
        deal.less()
    elif state == "taken back":
        assert deal.take_back("/not-received").status_code == 204

    refused(deal.again() if answer == "again" else deal.bank(), 409, "nothing_to_answer")


def test_a_bank_says_nothing_of_cash(make):
    refused(
        make(method="cash", reference="given at the shop").bank(), 409, "bank_cannot_say"
    )


def test_a_bank_says_nothing_of_cash_given_the_second_time(deal):
    ok(deal.again("given at the shop", method="cash"))
    deal.deny()

    refused(deal.bank(), 409, "bank_cannot_say")


@pytest.mark.parametrize(
    "wrong",
    [
        {"earlier_payment": "sent"},
        {"earlier_payment": None},
        {"method": "cheque"},
        {"reference": "  "},
        {"surprise": True},
    ],
)
def test_what_cannot_be_used_is_refused(deal, wrong):
    assert deal.again(**wrong).status_code == 422
    assert deal.read()["sent_again"] == []


@pytest.mark.parametrize("path", ["again", "bank"])
def test_only_this_brand_answers(db, clock, deal, path):
    send = getattr(deal, path)
    assert send(who=deal.creator).status_code == 403
    assert send(who=brand_user(db, clock)).status_code == 404


# --- whose move it is ------------------------------------------------------------------


def test_the_next_move_passes_to_whoever_has_something_to_do(deal):
    assert (deal.next_move(), deal.to_dos(deal.brand), deal.to_dos(deal.creator)) == (
        "brand",
        [DENIED],
        [],
    )

    ok(deal.again())
    assert (deal.next_move(), deal.to_dos(deal.brand), deal.to_dos(deal.creator)) == (
        "creator",
        [],
        [SAID],
    )

    deal.deny()
    assert (deal.next_move(), deal.to_dos(deal.brand), deal.to_dos(deal.creator)) == (
        "brand",
        [DENIED],
        [],
    )


def test_the_campaign_report_says_the_same_move(client, deal):
    campaign = client.get("/api/v1/payments/mine", headers=deal.brand.headers).json()[
        "items"
    ][0]["campaign_id"]
    ok(deal.again())

    report = client.get(
        f"/api/v1/campaigns/{campaign}/report", headers=deal.brand.headers
    )

    assert report.status_code == 200, report.text
    (line,) = report.json()["deals"]
    assert line["waiting_on"] == "creator"


# --- where to pay ------------------------------------------------------------------------


@pytest.fixture
def notice(monkeypatch):
    monkeypatch.setattr(app_settings, "upi_notice_version", NOTICE)


def test_where_to_pay_opens_again_until_the_brand_answers(
    client, clock, make, db, notice
):
    creator = creator_user(db, clock)
    give_and_wait(client, clock, creator, "first@okaxis")
    deal = make(creator, denied=False)
    refused(deal.where_to_pay(), 409, "payment_already_marked_paid")

    deal.deny()
    shown = ok(deal.where_to_pay())
    assert shown["upi_id"] == "first@okaxis"
    assert shown["paying_again"] is True
    assert shown["upi_id_changed_since_first_sent"] is False

    ok(deal.again())
    refused(deal.where_to_pay(), 409, "payment_already_marked_paid")


def test_a_first_payment_is_not_paying_again(client, db, clock, brand, notice):
    creator = creator_user(db, clock)
    give_and_wait(client, clock, creator, "first@okaxis")
    shown = ok(Denied(client, clock, brand, creator).where_to_pay())

    assert shown["paying_again"] is False
    assert shown["upi_id_changed_since_first_sent"] is False


# --- both came ---------------------------------------------------------------------------


def test_the_creator_says_both_came(db, deal):
    ok(deal.again(earlier_payment="unsettled"))
    deal.confirm()

    said = ok(deal.call("/received-twice", deal.creator))

    assert said["received_twice_at"] is not None
    assert said["state"] == "confirmed"
    ok(deal.call("/received-twice", deal.creator))
    assert notices(db, deal.brand, "payment_received_twice") == 1


def test_it_can_be_taken_back_and_the_brand_is_not_flooded(db, deal):
    ok(deal.again())
    deal.confirm()
    for _ in range(3):
        ok(deal.call("/received-twice", deal.creator))
        assert deal.take_back("/received-twice").status_code == 204

    assert deal.take_back("/received-twice").status_code == 204
    assert deal.read()["received_twice_at"] is None
    assert notices(db, deal.brand, "payment_received_twice") == 1


def test_not_before_the_creator_confirms(deal):
    ok(deal.again())

    refused(deal.call("/received-twice", deal.creator), 409, "payment_not_confirmed")


@pytest.mark.parametrize("answer", [None, "bank"])
def test_not_when_the_brand_never_said_it_paid_twice(deal, answer):
    if answer:
        ok(deal.bank())
    deal.confirm()

    refused(deal.call("/received-twice", deal.creator), 409, "not_sent_again")


def test_taking_back_the_confirmation_takes_back_both(db, deal):
    ok(deal.again())
    deal.confirm()
    ok(deal.call("/received-twice", deal.creator))

    undone = deal.take_back("/confirm")

    assert undone.status_code == 200, undone.text
    assert undone.json()["received_twice_at"] is None
    assert undone.json()["never_came_answered"] is True
    kinds = db.scalars(
        select(DealRecordEntry.kind)
        .where(DealRecordEntry.deal_memo_id == uuid.UUID(deal.memo_id))
        .order_by(DealRecordEntry.sequence)
    ).all()
    assert kinds[-2:] == [
        "payment_received_twice_withdrawn",
        "payment_confirmation_withdrawn",
    ]


def test_a_brand_never_says_it_for_the_creator(deal):
    ok(deal.again())
    deal.confirm()

    assert deal.call("/received-twice", deal.brand).status_code == 403
    assert deal.take_back("/received-twice", deal.brand).status_code == 403


# --- kept, and never edited ----------------------------------------------------------------


def test_the_record_keeps_a_fingerprint_and_never_the_reference(db, deal):
    ok(deal.again())

    entry = db.scalars(select(DealRecordEntry).where(DealRecordEntry.kind == SAID)).one()

    assert entry.actor_role == "brand"
    assert set(entry.facts) == {
        "payment_id",
        "number",
        "answer",
        "method",
        "reference_sha256",
        "earlier_payment",
    }
    assert SECOND not in str(entry.facts)


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE payment_sent_again SET reference = '1'",
        "DELETE FROM payment_sent_again",
        "TRUNCATE payment_sent_again",
    ],
)
def test_an_answer_can_never_be_changed(db, deal, change):
    ok(deal.again())

    with (
        pytest.raises(DBAPIError, match=r"append-only|permission denied"),
        db.begin_nested(),
    ):
        db.execute(text(change))


@pytest.mark.parametrize(
    ("wrong", "constraint"),
    [
        ({"number": 4}, "ck_payment_sent_again_number_allowed"),
        ({"number": 0}, "ck_payment_sent_again_number_allowed"),
        ({"number": 1}, "uq_payment_sent_again_number"),
        ({"reference": None}, "ck_payment_sent_again_sent_again_says_how"),
        ({"earlier_payment": None}, "ck_payment_sent_again_sent_again_says_how"),
        ({"answer": "bank_says_arrived"}, "ck_payment_sent_again_sent_again_says_how"),
        ({"reference": "  "}, "ck_payment_sent_again_reference_not_blank"),
        ({"method": "cheque"}, "ck_payment_sent_again_method_allowed"),
        ({"earlier_payment": "lost"}, "ck_payment_sent_again_earlier_payment_allowed"),
    ],
)
def test_the_database_refuses_what_the_rules_do(db, clock, deal, wrong, constraint):
    payment_id = ok(deal.again())["id"]
    row = {
        "payment_id": payment_id,
        "number": 2,
        "answer": "sent_again",
        "method": "upi",
        "reference": THIRD,
        "earlier_payment": "came_back",
        "answered_at": clock.now,
    }

    with pytest.raises(IntegrityError, match=constraint), db.begin_nested():
        db.add(PaymentSentAgain(**(row | wrong)))
        db.flush()


def test_the_database_keeps_twice_to_a_confirmed_payment(db, clock, deal):
    with (
        pytest.raises(IntegrityError, match="received_twice_confirmed"),
        db.begin_nested(),
    ):
        db.execute(
            text("UPDATE payment_status SET received_twice_at = :now"), {"now": clock.now}
        )


def test_both_sides_get_the_answers_in_their_export(db, deal):
    ok(deal.again())

    for who in (deal.brand, deal.creator):
        sections = {
            one.name: one.records
            for one in payment_service.export_for_account(db, who.account_id)
        }
        (row,) = sections["payments_sent_again"]
        assert (row["reference"], row["earlier_payment"]) == (SECOND, "came_back")


def test_a_list_reads_the_answers_in_one_query(client, db, make):
    def read(deal):
        with count_queries() as queries:
            page = client.get(
                "/api/v1/payments/mine?limit=50", headers=deal.brand.headers
            )
        assert all(len(one["sent_again"]) == 1 for one in page.json()["items"])
        return len(page.json()["items"]), len(queries)

    def answered():
        deal = make(reference=fake_rrn())
        ok(deal.again(fake_rrn()))
        return deal

    deal = answered()
    one, before = read(deal)
    for _ in range(3):
        answered()
    four, after = read(deal)

    assert (one, four) == (1, 4)
    assert after == before


# --- the attackers (the eight of step 5) -------------------------------------------------------


def reliability(deal):
    brand_id = deal.client.get("/api/v1/brands/me", headers=deal.brand.headers).json()[
        "id"
    ]
    return ok(
        deal.client.get(
            f"/api/v1/brands/{brand_id}/reliability", headers=deal.creator.headers
        )
    )


@pytest.mark.parametrize("answer", ["again", "bank"])
def test_a_liar_gains_nothing_by_claiming_a_second_payment(deal, answer):
    before = reliability(deal)

    ok(getattr(deal, answer)())

    assert reliability(deal) == before
    assert before["deals_not_received"] == 1


def test_a_liar_is_still_late_when_the_money_really_comes_late(db, deal):
    payment_id = uuid.UUID(ok(deal.again())["id"])
    deal.clock.advance(timedelta(days=5))
    deal.confirm()

    after = reliability(deal)

    assert after["deals_paid"] == 1
    assert after["deals_not_received"] == 0
    assert late_confirmation.confirmed_late(db, [payment_id])[0] == {payment_id}


@pytest.mark.parametrize(
    "same", [FIRST, "4123 4567 8901", "UPI Ref: 412345678901", "4123-4567-8901 second"]
)
@pytest.mark.parametrize("method", ["upi", "bank_transfer"])
def test_a_liar_cannot_give_the_first_payment_again(deal, same, method):
    refused(
        deal.again(same, method=method, reference_checked=True),
        409,
        "same_as_an_earlier_payment",
    )


@pytest.mark.parametrize(
    "same", ["NEFT HDFCR52027010112345678", "hdfcr5202-7010112345678 x"]
)
def test_nor_a_banks_reference_with_words_beside_it(make, same):
    deal = make(method="bank_transfer", reference="HDFCR52027010112345678")

    refused(deal.again(same, method="bank_transfer"), 409, "same_as_an_earlier_payment")
    ok(deal.again("HDFCR52027010912345678", method="bank_transfer"))


def test_cash_given_twice_in_the_same_words_is_no_lie(make):
    deal = make(method="cash", reference="given at the shop")

    ok(deal.again("given at the shop", method="cash"))


def test_a_short_note_two_payments_share_is_not_a_reference(make):
    deal = make(method="bank_transfer", reference="2 March 2027")

    ok(deal.again("2 March 2027 second", method="bank_transfer"))


def test_nor_is_a_date_written_in_numbers(make):
    deal = make(method="bank_transfer", reference="paid 02-01-2027")

    ok(deal.again("paid 02-01-2027 second", method="bank_transfer"))


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("50100234567890 NEFT 1", "50100234567890 NEFT 2"),
        ("IMPS 50100234567890 P2A", "NEFT 50100234567890 HD77"),
    ],
)
def test_two_transfers_naming_one_account_are_not_one(make, first, second):
    deal = make(method="bank_transfer", reference=first)

    ok(deal.again(second, method="bank_transfer"))


def test_a_brand_wrong_about_its_bank_can_still_pay_again(deal):
    ok(deal.call("/bank-says-arrived", deal.brand))
    ok(deal.where_to_pay())

    ok(deal.again())

    refused(deal.call("/bank-says-arrived", deal.brand), 409, "nothing_to_answer")
    assert [one["answer"] for one in deal.read()["sent_again"]] == [
        "bank_says_arrived",
        "sent_again",
    ]


def test_nor_by_another_name_and_other_words(deal):
    ok(deal.again("UPI 412345678921"))
    deal.deny()

    refused(
        deal.again("412345678921 second", method="bank_transfer"),
        409,
        "same_as_an_earlier_payment",
    )


def test_nor_a_rest_another_rest_has_replaced(make):
    """Only its sealed fingerprint is left on the deal."""
    deal = make(denied=False)
    for reference in ("HDFC000011112222", "HDFC000033334444"):
        ok(deal.call("/received-less", deal.creator, {"amount_paise": 100}))
        body = {
            "answer": "sent_rest",
            "received_less_paise": 100,
            "method": "bank_transfer",
            "reference": reference,
        }
        ok(deal.call("/received-less/answer", deal.brand, body))
    deal.deny()

    for reference in ("HDFC000011112222", "HDFC000033334444"):
        refused(
            deal.again(reference, method="bank_transfer"),
            409,
            "same_as_an_earlier_payment",
        )


def rest_sent(deal, method, reference):
    ok(deal.call("/received-less", deal.creator, {"amount_paise": 100}))
    return deal.call(
        "/received-less/answer",
        deal.brand,
        {
            "answer": "sent_rest",
            "received_less_paise": 100,
            "method": method,
            "reference": reference,
        },
    )


def test_nor_a_rest_corrected_and_then_replaced(make):
    deal = make(denied=False)
    ok(rest_sent(deal, "bank_transfer", "HDFC000011112222"))
    body = {
        "part": "rest",
        "method": "bank_transfer",
        "reference": "HDFC000055556666",
    }
    ok(deal.call("/correct-reference", deal.brand, body))
    ok(rest_sent(deal, "bank_transfer", "HDFC000033334444"))
    deal.deny()

    refused(
        deal.again("HDFC000055556666", method="bank_transfer"),
        409,
        "same_as_an_earlier_payment",
    )


def test_a_rest_in_cash_may_read_as_the_second_payment_does(make):
    deal = make(denied=False)
    ok(rest_sent(deal, "cash", "given at the shop"))
    deal.deny()

    ok(deal.again("given at the shop", method="cash"))


def test_money_sent_again_is_not_the_rest_by_another_name(deal):
    ok(deal.again(SECOND))

    refused(rest_sent(deal, "bank_transfer", SECOND), 409, "same_as_an_earlier_payment")
    ok(rest_sent(deal, "bank_transfer", "HDFC000011112222"))


def test_two_different_notes_in_tamil_are_not_one(make):
    deal = make(method="bank_transfer", reference="அகரம")

    refused(
        deal.again("அகரம.", method="bank_transfer"), 409, "same_as_an_earlier_payment"
    )
    ok(deal.again("பகலவன", method="bank_transfer"))


def test_nor_one_it_corrected_away(deal):
    body = {"part": "payment", "method": "upi", "reference": "412345678910"}
    ok(deal.call("/correct-reference", deal.brand, body))

    refused(deal.again(FIRST), 409, "same_as_an_earlier_payment")


def test_nor_an_earlier_answer(deal):
    ok(deal.again())
    deal.deny()

    refused(deal.again(SECOND), 409, "same_as_an_earlier_payment")


def test_a_fake_brand_is_asked_about_another_creators_number(make):
    make(reference=THIRD)
    deal = make()

    refused(deal.again(THIRD), 409, "reference_already_used")
    ok(deal.again(THIRD, reference_checked=True))

    assert deal.told()["also_for"] == "another_creator"


def test_and_a_number_sent_again_is_seen_from_every_other_deal(make):
    ok(make().again())
    later = make(reference=THIRD)

    refused(later.again(SECOND), 409, "reference_already_used")


def test_one_reference_never_comes_to_stand_for_both_payments(deal):
    ok(deal.again())
    body = {"part": "payment", "method": "upi", "reference": SECOND}

    refused(
        deal.call("/correct-reference", deal.brand, body | {"reference_checked": True}),
        409,
        "same_as_an_earlier_payment",
    )


def test_a_thief_who_changed_the_upi_id_is_checked_first(client, clock, db, make, notice):
    creator = creator_user(db, clock)
    give_and_wait(client, clock, creator, "first@okaxis")
    deal = make(creator)
    give_and_wait(client, clock, creator, "thief@okaxis")
    # Held back before the money goes, not only asked about after.
    shown = ok(deal.where_to_pay())
    assert shown["upi_id_changed_since_first_sent"] is True
    assert (shown["upi_id"], shown["qr_text"]) == (None, None)
    assert shown["unavailable_reason"] == "check_where_to_pay"
    checked = ok(deal.where_to_pay(details_checked=True))
    assert checked["upi_id"] == "thief@okaxis"

    refused(deal.again(details_checked=False), 409, "check_where_to_pay")
    assert deal.read()["sent_again"] == []

    ok(deal.again())


def test_the_same_upi_id_as_before_asks_nothing(client, clock, db, make, notice):
    creator = creator_user(db, clock)
    give_and_wait(client, clock, creator, "first@okaxis")

    ok(make(creator).again(details_checked=False))


def test_the_same_upi_id_given_again_is_no_change(client, clock, db, make, notice):
    """A warning about nothing teaches a brand to pass over the one that matters."""
    creator = creator_user(db, clock)
    give_and_wait(client, clock, creator, "first@okaxis")
    deal = make(creator)
    give_and_wait(client, clock, creator, "first@okaxis")

    shown = ok(deal.where_to_pay())

    assert shown["upi_id"] == "first@okaxis"
    assert shown["upi_id_changed_since_first_sent"] is False


def test_with_no_upi_id_here_the_brand_is_asked(deal):
    """Its details came from somewhere we cannot vouch for."""
    refused(deal.again(details_checked=False), 409, "check_where_to_pay")


def test_paying_another_way_asks_nothing_about_the_upi_id(
    client, clock, db, make, notice
):
    creator = creator_user(db, clock)
    deal = make(creator)
    give_and_wait(client, clock, creator, "new@okaxis")

    ok(deal.again("HDFC0000123456789", method="bank_transfer", details_checked=False))


def test_an_honest_tap_twice_records_one_answer(client, deal):
    headers = deal.brand.headers | {"Idempotency-Key": "one-tap-sent-again"}
    body = {
        "method": "upi",
        "reference": SECOND,
        "earlier_payment": "came_back",
        "details_checked": True,
    }
    url = f"{MEMOS_URL}/{deal.memo_id}/payment/sent-again"

    first, second = (client.post(url, json=body, headers=headers) for _ in range(2))

    assert ok(first) == ok(second)
    assert len(deal.read()["sent_again"]) == 1


STEPS = (
    "deny",
    "again",
    "bank",
    "confirm",
    "undo",
    "withdraw",
    "less",
    "twice",
    "not twice",
)


@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(steps=st.lists(st.sampled_from(STEPS), min_size=4, max_size=14))
def test_whole_payments_played_in_any_order_never_break_a_rule(client, db, clock, steps):
    """Everybody tries everything: no order settles a payment but the creator's
    word, gives a fourth answer, or leaves both sides waiting on the other."""
    # A brand of its own each time, or the daily limits answer instead.
    deal = Denied(client, clock, brand_user(db, clock), creator_user(db, clock))
    ok(deal.send(fake_rrn()))
    for step in steps:
        before = deal.read()
        response = {
            "deny": lambda: deal.call("/not-received", deal.creator),
            "again": lambda: deal.again(fake_rrn()),
            "bank": deal.bank,
            "confirm": lambda: deal.call("/confirm", deal.creator),
            "undo": lambda: deal.take_back("/confirm"),
            "withdraw": lambda: deal.take_back("/not-received"),
            "less": lambda: deal.call(
                "/received-less", deal.creator, {"amount_paise": 100}
            ),
            "twice": lambda: deal.call("/received-twice", deal.creator),
            "not twice": lambda: deal.take_back("/received-twice"),
        }[step]()
        after = deal.read()

        assert response.status_code in (200, 204, 409), (step, response.text)
        if step in ("again", "bank"):
            # Paying again may follow "the bank says it arrived", nothing else may.
            wrong_about_the_bank = (
                step == "again"
                and before["never_came_answered"]
                and before["sent_again"][-1]["answer"] == "bank_says_arrived"
            )
            could = (
                before["state"] == "not_received"
                and (not before["never_came_answered"] or wrong_about_the_bank)
                and len(before["sent_again"]) < 3
            )
            assert (response.status_code == 200) is could, response.text
            for settled in ("state", "confirmed_at", "not_received_at", "marked_paid_at"):
                assert after[settled] == before[settled]
        assert len(after["sent_again"]) <= 3
        assert after["sent_again"][: len(before["sent_again"])] == before["sent_again"]
        if after["received_twice_at"]:
            assert after["confirmed_at"] is not None
        if after["state"] == "not_received":
            waiting = [deal.to_dos(deal.brand), deal.to_dos(deal.creator)]
            if after["never_came_answered"]:
                assert waiting == [[], [SAID]]
            elif len(after["sent_again"]) < 3:
                assert waiting == [[DENIED], []]
            else:
                assert waiting == [[], []]
    assert db.scalar(select(func.count()).select_from(PaymentStatus)) >= 1
