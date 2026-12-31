"""Who may end a dispute, and who hears of it (D-263).

Only the side that raised it ends it, and only the creator says the money
arrived. Confirming the payment says so for them; taking that back opens the
dispute again, since there is one for each payment.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.notifications.models import Notification
from tests.deal_flow import LINK, MEMOS_URL, accepted_memo, brand_user, creator_user

REASON = "The payment was marked sent and nothing has reached my account."
OPENED, ADDED, CLOSED = "dispute_opened", "dispute_entry_added", "dispute_closed"
OUTCOMES = ["resolved_paid", "resolved_withdrawn", "resolved_informally"]


class Deal:
    """A deal whose approved work the brand says it paid for."""

    def __init__(self, client, db, clock):
        self.client, self.db, self.clock = client, db, clock
        self.brand, self.creator = brand_user(db, clock), creator_user(db, clock)
        self.memo_id = accepted_memo(client, self.brand, self.creator)
        self.url = f"{MEMOS_URL}/{self.memo_id}"
        proof = client.post(
            f"{self.url}/proof",
            json={"content_url": LINK, "format": "reel", "disclosure_confirmed": True},
            headers=self.creator.headers,
        ).json()["id"]
        client.post(f"{self.url}/proof/{proof}/approve", headers=self.brand.headers)
        self.did(self.call("/mark-paid", "brand", method="cash", reference="cash"))

    def call(self, path, who, method_="POST", **body):
        self.clock.advance(timedelta(minutes=1))
        return self.client.request(
            method_,
            f"{self.url}/payment{path}",
            json=body or None,
            headers=getattr(self, who).headers,
        )

    def did(self, response):
        assert response.status_code in (200, 201), response.text
        return response.json()

    def raised_by(self, who):
        return self.did(self.call("/dispute", who, reason=REASON))

    def says(self, who, note="Here is my side of it."):
        return self.did(self.call("/dispute/entries", who, note=note))

    def close(self, who, outcome):
        return self.call("/dispute/close", who, outcome=outcome)

    def dispute(self, who="creator"):
        return self.did(self.call("/dispute", who, "GET"))

    def told(self, who):
        """The dispute notices this side has, oldest first."""
        return list(
            self.db.scalars(
                select(Notification.notification_type)
                .where(
                    Notification.account_id == getattr(self, who).account_id,
                    Notification.notification_type.in_([OPENED, ADDED, CLOSED]),
                )
                .order_by(Notification.created_at, Notification.id)
            )
        )


@pytest.fixture
def deal(client, db, clock):
    return Deal(client, db, clock)


def refused(response, code):
    assert (response.status_code, response.json()["code"]) == (403, code), response.text


# --- who may end it ----------------------------------------------------------


@pytest.mark.parametrize("outcome", OUTCOMES)
@pytest.mark.parametrize(
    ("opener", "other"), [("creator", "brand"), ("brand", "creator")]
)
def test_the_other_side_cannot_end_it_and_can_still_answer(deal, opener, other, outcome):
    deal.raised_by(opener)

    refused(deal.close(other, outcome), "dispute_not_yours_to_close")

    assert deal.dispute()["state"] == "open"
    deal.says(other)
    deal.says(opener)


@pytest.mark.parametrize(
    ("opener", "outcome"),
    [
        *(("creator", outcome) for outcome in OUTCOMES),
        ("brand", "resolved_withdrawn"),
        ("brand", "resolved_informally"),
    ],
)
def test_whoever_raised_it_ends_it_even_long_after(deal, opener, outcome):
    deal.raised_by(opener)
    deal.clock.advance(timedelta(days=45))

    assert deal.did(deal.close(opener, outcome))["state"] == outcome


def test_a_brand_never_says_the_money_arrived(deal):
    deal.raised_by("brand")

    refused(deal.close("brand", "resolved_paid"), "only_the_creator_says_paid")

    assert deal.dispute()["state"] == "open"


# --- the payment confirmed, and that taken back -----------------------------------


def test_confirming_the_payment_ends_the_creators_own(deal):
    deal.raised_by("creator")

    deal.did(deal.call("/confirm", "creator"))

    ended = deal.dispute()
    assert ended["state"] == "resolved_paid"
    last = ended["timeline"][-1]
    assert (last["kind"], last["actor_role"]) == ("closed", "creator")


def test_confirming_the_payment_leaves_the_brands_open(deal):
    """It is about something else: the work, perhaps."""
    deal.raised_by("brand")

    deal.did(deal.call("/confirm", "creator"))

    assert deal.dispute()["state"] == "open"


def test_confirming_keeps_how_it_ended_already(deal):
    deal.raised_by("creator")
    deal.did(deal.close("creator", "resolved_informally"))

    deal.did(deal.call("/confirm", "creator"))

    assert deal.dispute()["state"] == "resolved_informally"


def test_taking_the_confirmation_back_opens_it_again(db, deal):
    deal.raised_by("creator")
    deal.did(deal.call("/confirm", "creator"))

    deal.did(deal.call("/confirm", "creator", "DELETE"))

    again = deal.dispute()
    assert (again["state"], again["closed_at"]) == ("open", None)
    assert "no longer closed" in again["timeline"][-1]["note"]
    assert deal.told("brand") == [OPENED, CLOSED, OPENED]
    deal.says("creator")
    deal.did(deal.close("creator", "resolved_withdrawn"))
    withdrawn = "payment_confirmation_withdrawn"
    sealed = db.execute(
        select(DealRecordEntry.kind, DealRecordEntry.facts)
        .where(
            DealRecordEntry.deal_memo_id == uuid.UUID(deal.memo_id),
            DealRecordEntry.kind.in_([OPENED, ADDED, CLOSED, withdrawn]),
        )
        .order_by(DealRecordEntry.sequence)
    ).all()
    kinds = [kind for kind, _ in sealed]
    assert kinds == [OPENED, CLOSED, withdrawn, ADDED, ADDED, CLOSED]
    assert [facts.get("reopened") for _, facts in sealed[3:5]] == [True, None]


def test_one_opened_again_after_its_thirty_days_gains_none(deal):
    deal.raised_by("creator")
    deal.clock.advance(timedelta(days=29))
    deal.did(deal.call("/confirm", "creator"))
    deal.clock.advance(timedelta(hours=23))

    deal.did(deal.call("/confirm", "creator", "DELETE"))

    assert deal.dispute()["state"] == "unresolved"


@pytest.mark.parametrize("opener", ["brand", "creator"])
def test_taking_it_back_never_opens_one_that_ended_another_way(deal, opener):
    deal.raised_by(opener)
    deal.did(deal.close(opener, "resolved_informally"))
    deal.did(deal.call("/confirm", "creator"))

    deal.did(deal.call("/confirm", "creator", "DELETE"))

    assert deal.dispute()["state"] == "resolved_informally"


def test_a_confirmation_with_no_dispute_makes_none(deal):
    deal.did(deal.call("/confirm", "creator"))
    deal.did(deal.call("/confirm", "creator", "DELETE"))

    assert deal.call("/dispute", "creator", "GET").status_code == 404


# --- who hears of it ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("opener", "other"), [("creator", "brand"), ("brand", "creator")]
)
def test_the_other_side_hears_each_step_and_never_ones_own(deal, opener, other):
    deal.raised_by(opener)
    deal.says(other)
    deal.did(deal.close(opener, "resolved_withdrawn"))

    assert deal.told(other) == [OPENED, CLOSED]
    assert deal.told(opener) == [ADDED]


def test_many_entries_in_a_row_are_one_notice_a_day(deal):
    """Fifty entries are allowed a day; fifty rings of someone's phone are not."""
    deal.raised_by("creator")
    deal.says("creator")
    deal.says("creator")
    assert deal.told("brand") == [OPENED]

    deal.clock.advance(timedelta(days=1))
    deal.says("creator")
    deal.says("creator")
    assert deal.told("brand") == [OPENED, ADDED]

    # An answer starts it again.
    deal.says("brand")
    deal.says("creator")
    assert deal.told("brand") == [OPENED, ADDED, ADDED]
    assert deal.told("creator") == [ADDED]


def test_a_dispute_ended_by_confirming_is_told_too(deal):
    deal.raised_by("creator")

    deal.did(deal.call("/confirm", "creator"))

    assert deal.told("brand") == [OPENED, CLOSED]


def test_only_the_entries_can_be_muted(client, deal):
    def mute(kind):
        return client.put(
            "/api/v1/me/notification-preferences",
            json={
                "quiet_from": None,
                "quiet_until": None,
                "digest": "off",
                "digest_hour": 9,
                "muted_types": [kind],
            },
            headers=deal.brand.headers,
        )

    assert mute(ADDED).status_code == 200
    for urgent in (OPENED, CLOSED):
        refusal = mute(urgent)
        assert refusal.status_code == 422
        assert refusal.json()["code"] == "urgent_type_not_mutable"
