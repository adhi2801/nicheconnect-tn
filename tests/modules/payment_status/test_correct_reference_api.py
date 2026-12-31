"""A mistyped payment reference corrected by the brand (D-261).

It changes the method and reference and nothing else, shows both sides what it
said before, and never touches what the creator says of the money.
"""

import uuid

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.modules.deal_memo import record_service
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.notifications.models import Notification
from app.modules.payment_status import service as payment_service
from app.modules.payment_status.correction_models import PaymentReferenceCorrection
from app.modules.payment_status.models import PaymentStatus
from app.modules.payment_status.schemas import CorrectReferenceRequest
from tests.deal_flow import MEMOS_URL, brand_user, creator_user
from tests.factories import fake_rrn
from tests.modules.payment_status.test_same_reference_api import Deal
from tests.query_counts import count_queries

MINE_URL = "/api/v1/payments/mine"
TYPED, MEANT = "412345678901", "412345678910"
CORRECTED = "payment_reference_corrected"
# All a correction may change.
CHANGES = {"method", "reference", "corrections", "updated_at"}


class Paid(Deal):
    def correct(self, reference, *, who=None, part="payment", method="upi", **extra):
        body = {"part": part, "method": method, "reference": reference} | extra
        return self.call("/correct-reference", who or self.brand, body)

    def corrected(self, reference, **extra):
        response = self.correct(reference, **extra)
        assert response.status_code == 200, response.text
        return response.json()


@pytest.fixture
def brand(db, clock):
    return brand_user(db, clock)


@pytest.fixture
def make(client, db, clock, brand):
    def deal(creator=None, reference=TYPED):
        made = Paid(client, clock, brand, creator or creator_user(db, clock))
        if reference is not None:
            assert made.send(reference).status_code == 200
        return made

    return deal


@pytest.fixture
def deal(make):
    return make()


def refused(response, status, code):
    assert (response.status_code, response.json()["code"]) == (status, code), (
        response.text
    )


def test_it_says_the_new_one_and_keeps_the_old(deal):
    said = deal.corrected(MEANT, method="bank_transfer")

    assert (said["method"], said["reference"]) == ("bank_transfer", MEANT)
    (before,) = said["corrections"]
    assert before == {
        "number": 1,
        "part": "payment",
        "previous_method": "upi",
        "previous_reference": TYPED,
        "corrected_at": before["corrected_at"],
    }
    assert deal.read(deal.creator)["corrections"] == [before]
    assert deal.read(deal.brand)["corrections"] == [before]


@pytest.mark.parametrize("creator_said", ["nothing", "not_received", "less"])
def test_it_changes_nothing_else(deal, creator_said):
    if creator_said == "not_received":
        assert deal.call("/not-received", deal.creator).status_code == 200
    elif creator_said == "less":
        deal.less()
    before = deal.read()

    after = deal.corrected(MEANT)

    assert {key for key in after if after[key] != before[key]} == CHANGES - {"method"}


def test_one_whose_confirmation_was_taken_back_is_corrected_and_nothing_else(deal):
    assert deal.call("/confirm", deal.creator).status_code == 200
    refused(deal.correct(MEANT), 409, "payment_already_confirmed")
    undone = deal.client.delete(
        f"{MEMOS_URL}/{deal.memo_id}/payment/confirm", headers=deal.creator.headers
    )
    assert undone.status_code == 200, undone.text
    before = deal.read()

    after = deal.corrected(MEANT)

    assert {key for key in after if after[key] != before[key]} == CHANGES - {"method"}


def test_a_new_answer_is_not_a_correction(deal):
    """Only what a correction replaced is listed (D-261 point 3)."""
    deal.less()
    assert deal.send_rest("512345678902").status_code == 200
    deal.corrected("512345678903", part="rest")
    deal.less()
    assert deal.send_rest("512345678904").status_code == 200

    said = deal.read(deal.creator)

    assert said["rest_reference"] == "512345678904"
    assert [one["previous_reference"] for one in said["corrections"]] == ["512345678902"]


def test_the_rest_is_corrected_on_its_own(deal):
    deal.less()
    assert deal.send_rest("512345678901").status_code == 200
    before = deal.read()

    after = deal.corrected("512345678910", part="rest", method="bank_transfer")

    assert (after["rest_method"], after["rest_reference"]) == (
        "bank_transfer",
        "512345678910",
    )
    assert (after["method"], after["reference"]) == ("upi", TYPED)
    assert (after["state"], after["brand_answered_at"]) == (
        before["state"],
        before["brand_answered_at"],
    )
    (kept,) = after["corrections"]
    assert (kept["part"], kept["previous_reference"]) == ("rest", "512345678901")


def test_the_creator_is_told_and_it_is_sealed(db, deal):
    deal.corrected(MEANT)

    told = db.scalar(
        select(func.count()).where(
            Notification.account_id == deal.creator.account_id,
            Notification.notification_type == CORRECTED,
        )
    )
    assert told == 1
    entry = db.scalars(
        select(DealRecordEntry).where(
            DealRecordEntry.deal_memo_id == uuid.UUID(deal.memo_id),
            DealRecordEntry.kind == CORRECTED,
        )
    ).one()
    assert entry.actor_role == "brand"
    assert entry.facts == {
        "payment_id": deal.read()["id"],
        "number": 1,
        "part": "payment",
        "previous_method": "upi",
        "previous_reference_sha256": record_service.fingerprint(TYPED),
        "method": "upi",
        "reference_sha256": record_service.fingerprint(MEANT),
    }


def test_three_times_at_most_over_both_references(deal):
    deal.less()
    assert deal.send_rest("512345678901").status_code == 200
    deal.corrected("412345678911")
    deal.corrected("512345678910", part="rest")
    last = deal.corrected("412345678912")

    refused(deal.correct("412345678913"), 409, "no_corrections_left")
    refused(deal.correct("512345678914", part="rest"), 409, "no_corrections_left")
    now = deal.read()
    assert now["corrections"] == last["corrections"]
    assert [c["number"] for c in now["corrections"]] == [1, 2, 3]
    assert [c["previous_reference"] for c in now["corrections"]] == [
        TYPED,
        "512345678901",
        "412345678911",
    ]
    assert (now["reference"], now["rest_reference"]) == ("412345678912", "512345678910")


def test_the_same_again_is_refused_and_not_counted(db, deal):
    refused(deal.correct(f" {TYPED} "), 409, "correction_changes_nothing")

    assert deal.read()["corrections"] == []


def test_a_confirmed_payment_is_not_corrected(deal):
    assert deal.call("/confirm", deal.creator).status_code == 200

    refused(deal.correct(MEANT), 409, "payment_already_confirmed")


def test_one_never_marked_sent_is_not_corrected(make):
    refused(make(reference=None).correct(MEANT), 409, "payment_not_marked_paid")


def test_there_must_be_a_rest_to_correct(deal):
    refused(deal.correct(MEANT, part="rest"), 409, "no_rest_to_correct")


def test_the_creator_cannot_correct_it(deal):
    assert deal.correct(MEANT, who=deal.creator).status_code == 403


def test_another_brand_cannot_correct_it(db, clock, deal):
    refused(deal.correct(MEANT, who=brand_user(db, clock)), 404, "memo_not_found")


@pytest.mark.parametrize(
    "change",
    [
        {"part": "fee"},
        {"method": "cheque"},
        {"reference": "abc"},
        {"reference": "4" * 33},
        {"reference": "4123<script>"},
        {"amount_paise": 1},
        {"marked_paid_at": "2026-01-01T00:00:00Z"},
    ],
)
def test_what_it_cannot_say_is_refused(deal, change):
    body = {"part": "payment", "method": "upi", "reference": MEANT} | change

    assert deal.call("/correct-reference", deal.brand, body).status_code == 422
    assert deal.read()["corrections"] == []


# --- and one reference on two payments (D-260) --------------------------------------


def test_one_given_for_another_creator_is_asked_about_and_can_be_sent(make, deal):
    make(reference=MEANT)

    refused(deal.correct(MEANT), 409, "reference_already_used")
    assert deal.read()["corrections"] == []
    sent = deal.corrected(MEANT, reference_checked=True)

    assert sent["same_reference"]["also_for"] == "another_creator"


def test_correcting_a_slip_ends_the_notice_on_both(make, deal):
    other = make(reference=None)
    assert other.send(TYPED, reference_checked=True).status_code == 200
    assert deal.told() is not None

    other.corrected(MEANT)

    assert (deal.told(), other.told()) == (None, None)


def test_a_label_on_the_same_number_asks_nothing(deal):
    assert deal.corrected(f"UPI {TYPED}")["reference"] == f"UPI {TYPED}"


@pytest.mark.parametrize("part", ["payment", "rest"])
def test_the_other_references_number_is_asked_about(deal, part):
    deal.less()
    assert deal.send_rest("512345678901").status_code == 200
    beside = "512345678901" if part == "payment" else TYPED

    refused(deal.correct(beside, part=part), 409, "reference_already_used")


# --- lists, retries and the database ------------------------------------------------


def test_the_list_shows_them_with_no_query_each(client, db, clock, make, brand):
    creator = creator_user(db, clock)

    def corrected():
        made = make(creator, reference=fake_rrn())
        made.corrected(fake_rrn())
        return made

    first = corrected()
    with count_queries() as one:
        listed = client.get(MINE_URL, headers=creator.headers).json()["items"]
    assert [len(item["corrections"]) for item in listed] == [1]
    more = [corrected(), corrected()]
    with count_queries() as many:
        listed = client.get(MINE_URL, headers=creator.headers).json()["items"]

    assert {i["deal_memo_id"]: i["corrections"] for i in listed} == {
        d.memo_id: d.read()["corrections"] for d in [first, *more]
    }
    assert len(many) == len(one)


def test_a_retry_with_its_key_is_one_correction(client, clock, deal):
    url = f"{MEMOS_URL}/{deal.memo_id}/payment/correct-reference"
    headers = deal.brand.headers | {"Idempotency-Key": str(uuid.uuid4())}
    body = {"part": "payment", "method": "upi", "reference": MEANT}

    first = client.post(url, json=body, headers=headers)
    again = client.post(url, json=body, headers=headers)

    assert first.status_code == again.status_code == 200, again.text
    assert first.json() == again.json()
    assert len(deal.read()["corrections"]) == 1


@pytest.mark.parametrize(
    ("wrong", "rule"),
    [
        ({"number": 4}, "number_allowed"),
        ({"number": 0}, "number_allowed"),
        ({"part": "fee"}, "part_allowed"),
        ({"previous_method": "cheque"}, "previous_method_allowed"),
        ({"previous_reference": " "}, "previous_reference_not_blank"),
        ({}, "uq_payment_reference_correction_number"),
    ],
)
def test_the_database_holds_the_rules_too(db, clock, deal, wrong, rule):
    deal.corrected(MEANT)
    payment_id = db.scalars(
        select(PaymentStatus.id).where(
            PaymentStatus.deal_memo_id == uuid.UUID(deal.memo_id)
        )
    ).one()
    row = {
        "payment_id": payment_id,
        "number": 1,
        "part": "payment",
        "previous_method": "upi",
        "previous_reference": TYPED,
        "corrected_at": clock.now,
    }
    with pytest.raises(IntegrityError, match=rule), db.begin_nested():
        db.add(PaymentReferenceCorrection(**(row | wrong)))
        db.flush()


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE payment_reference_correction SET previous_reference = '1'",
        "DELETE FROM payment_reference_correction",
        "TRUNCATE payment_reference_correction",
    ],
)
def test_what_it_said_before_can_never_be_changed(db, deal, change):
    deal.corrected(MEANT)

    with (
        pytest.raises(DBAPIError, match=r"append-only|permission denied"),
        db.begin_nested(),
    ):
        db.execute(text(change))
    assert deal.read()["corrections"][0]["previous_reference"] == TYPED


def test_the_export_holds_what_it_said_before(db, deal):
    deal.corrected(MEANT)

    for who in (deal.brand, deal.creator):
        sections = {
            section.name: section.records
            for section in payment_service.export_for_account(db, who.account_id)
        }
        (row,) = sections["payment_reference_corrections"]
        assert (row["previous_reference"], row["number"]) == (TYPED, 1)


@given(st.sampled_from(["payment", "rest"]), st.booleans())
def test_the_request_never_ticks_checked_by_itself(part, given_it):
    extra = {"reference_checked": True} if given_it else {}
    body = CorrectReferenceRequest(part=part, method="upi", reference=MEANT, **extra)

    assert body.reference_checked is given_it
