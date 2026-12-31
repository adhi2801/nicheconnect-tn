"""Each side may raise one dispute about a payment, in turn (D-263).

One for both let a brand raise the only one, withdraw it, and leave the creator
unable to raise theirs.
"""

import uuid
from datetime import timedelta

import pytest

from app.modules.disputes.models import UNRESOLVED_AFTER_DAYS
from tests.modules.disputes.test_dispute_closing_api import REASON, Deal
from tests.query_counts import queries_for

SIDES = [("brand", "creator"), ("creator", "brand")]


@pytest.fixture
def deal(client, db, clock):
    return Deal(client, db, clock)


def not_now(response, says):
    body = response.json()
    assert (response.status_code, body["code"]) == (409, "dispute_already_open")
    assert says in body["detail"]


@pytest.mark.parametrize(("first", "second"), SIDES)
def test_raising_one_first_never_uses_up_the_other_sides(deal, first, second):
    mine = deal.raised_by(first)
    not_now(deal.call("/dispute", second, reason=REASON), "is open")
    deal.did(deal.close(first, "resolved_withdrawn"))

    theirs = deal.raised_by(second)

    assert (theirs["opened_by"], theirs["state"]) == (second, "open")
    assert theirs["other"]["id"] == mine["id"]
    assert theirs["other"]["outcome"] == "resolved_withdrawn"
    assert theirs["other"]["timeline"][0]["actor_role"] == first
    assert deal.dispute(first) == deal.dispute(second) == theirs


@pytest.mark.parametrize(("first", "second"), SIDES)
def test_one_never_closed_holds_the_other_side_back_thirty_days_only(deal, first, second):
    deal.raised_by(first)
    deal.clock.advance(timedelta(days=UNRESOLVED_AFTER_DAYS - 1))
    not_now(deal.call("/dispute", second, reason=REASON), "is open")
    deal.clock.advance(timedelta(days=1))

    assert deal.raised_by(second)["other"]["state"] == "unresolved"


@pytest.mark.parametrize("ended", [True, False])
def test_nobody_raises_two(deal, ended):
    deal.raised_by("creator")
    if ended:
        deal.did(deal.close("creator", "resolved_informally"))

    not_now(deal.call("/dispute", "creator", reason=REASON), "each side has one")


def test_one_alone_has_no_other(deal):
    assert deal.raised_by("creator")["other"] is None


def test_each_side_closes_its_own_whatever_was_raised_since(deal):
    old = deal.raised_by("brand")
    deal.clock.advance(timedelta(days=UNRESOLVED_AFTER_DAYS))
    deal.raised_by("creator")

    closed = deal.did(deal.close("brand", "resolved_withdrawn"))

    assert (closed["id"], closed["outcome"]) == (old["id"], "resolved_withdrawn")
    assert (closed["other"]["opened_by"], closed["other"]["outcome"]) == ("creator", None)


def test_an_entry_goes_on_the_current_one_or_the_one_named(deal):
    old = deal.raised_by("brand")
    deal.clock.advance(timedelta(days=UNRESOLVED_AFTER_DAYS))
    deal.raised_by("creator")

    deal.says("brand", note="About the creator's dispute.")
    late = {"note": "A late account of the first.", "dispute_id": old["id"]}
    deal.did(deal.call("/dispute/entries", "creator", **late))

    now = deal.dispute()
    assert now["timeline"][-1]["note"] == "About the creator's dispute."
    assert now["other"]["timeline"][-1]["note"] == "A late account of the first."
    assert now["other"]["timeline"][-1]["kind"] == "response"


def test_an_entry_goes_on_one_that_still_takes_them(deal):
    """The brand's ran out but was never closed; the creator's, newer, was."""
    old = deal.raised_by("brand")
    deal.clock.advance(timedelta(days=UNRESOLVED_AFTER_DAYS))
    deal.raised_by("creator")
    deal.did(deal.close("creator", "resolved_informally"))

    deal.says("creator", note="One more thing, late.")

    shown = deal.dispute()
    assert shown["opened_by"] == "creator"
    assert shown["other"]["id"] == old["id"]
    assert shown["other"]["timeline"][-1]["note"] == "One more thing, late."


def test_an_entry_never_reaches_another_deals_dispute(client, db, clock, deal):
    stranger = Deal(client, db, clock)
    theirs = stranger.raised_by("creator")
    deal.raised_by("creator")

    for named in (theirs["id"], str(uuid.uuid4())):
        body = {"note": "Not mine to write on.", "dispute_id": named}
        answer = deal.call("/dispute/entries", "creator", **body)
        assert (answer.status_code, answer.json()["code"]) == (404, "dispute_not_found")
    assert len(stranger.dispute()["timeline"]) == 1


def test_the_open_one_comes_before_a_newer_one_that_ended(deal):
    """Taking a confirmation back opens the creator's again, while the brand's,
    raised after it, may have ended meanwhile."""
    mine = deal.raised_by("creator")
    deal.did(deal.call("/confirm", "creator"))
    deal.raised_by("brand")
    deal.did(deal.close("brand", "resolved_informally"))
    assert deal.dispute()["opened_by"] == "brand"

    deal.did(deal.call("/confirm", "creator", "DELETE"))

    assert (deal.dispute()["id"], deal.dispute()["state"]) == (mine["id"], "open")


def test_a_second_dispute_costs_the_reader_no_more_queries(client, deal):
    def reading():
        return queries_for(client, f"{deal.url}/payment/dispute", deal.brand.headers)

    deal.raised_by("brand")
    deal.did(deal.close("brand", "resolved_withdrawn"))
    one = reading()
    deal.raised_by("creator")

    assert reading() == one
