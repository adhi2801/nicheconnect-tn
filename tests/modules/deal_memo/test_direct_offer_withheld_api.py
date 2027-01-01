"""A creator withheld for legal reasons reaches nobody new by a direct offer.

D-104: nothing new can start from a withheld item until it is lifted. The link
shows the creator to somebody who is not on the platform, so it is one of the
places a takedown has to reach.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import func, select

from app.main import app
from app.modules.admin import takedown_service
from app.modules.auth.models.account import Account
from app.modules.auth.models.creator import Creator
from app.modules.auth.sender import FakeOtpSender, get_otp_sender
from app.modules.deal_memo import direct_offer_service
from app.modules.deal_memo.direct_offer_models import DirectOffer, DirectOfferCode
from app.modules.deal_memo.models import DealMemo
from tests.deal_flow import creator_user
from tests.direct_offers import (
    ACCEPT_URL,
    CODE_URL,
    LINK_URL,
    OFFERS_URL,
    STOP_URL,
    accept_body,
    code_for,
    link,
    send,
    sent,
    switch_on,
)
from tests.factories import create_account, fake_phone


@pytest.fixture(autouse=True)
def on(monkeypatch):
    switch_on(monkeypatch)


@pytest.fixture
def sender(client) -> Iterator[FakeOtpSender]:
    fake = FakeOtpSender()
    app.dependency_overrides[get_otp_sender] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_otp_sender, None)


@pytest.fixture
def creator(db, clock):
    return creator_user(db, clock)


def withhold(db, clock, creator):
    admin = create_account(db, "admin")
    db.commit()
    return admin, takedown_service.withhold(
        db,
        admin,
        subject_kind="creator",
        subject_id=db.scalars(
            select(Creator.id).where(Creator.account_id == creator.account_id)
        ).one(),
        order=takedown_service.Order(
            basis="court_order",
            issued_by="High Court of Madras",
            order_reference="WP 1012 of 2026",
            legal_provision=None,
            reference_sealed=False,
            received_at=clock.now,
        ),
        report_id=None,
        note="The order names this profile.",
        now=clock.now,
    )


def lift(db, clock, admin, takedown):
    db.refresh(admin)
    takedown_service.lift(db, admin, takedown.id, note="Set aside.", now=clock.now)


def test_a_withheld_creator_sends_no_offer_until_it_is_lifted(client, db, clock, creator):
    admin, takedown = withhold(db, clock, creator)

    refused = send(client, creator)

    assert (refused.status_code, refused.json()["code"]) == (409, "own_content_withheld")
    assert db.scalar(select(func.count(DirectOffer.id))) == 0

    lift(db, clock, admin, takedown)
    assert send(client, creator).status_code == 201


def test_a_link_sent_before_shows_and_starts_nothing(client, db, clock, sender, creator):
    phone = fake_phone()
    offer = sent(client, creator, phone)
    code = code_for(client, sender, offer["link_token"], phone)
    shown = "Priya Eats" in client.get(LINK_URL, headers=link(offer["link_token"])).text
    admin, takedown = withhold(db, clock, creator)
    held = link(offer["link_token"])
    assert shown is True
    body = accept_body(code, offer["terms_sha256"])

    answers = [
        client.get(LINK_URL, headers=held),
        client.post(CODE_URL, headers=held),
        client.post(ACCEPT_URL, json=body, headers=held),
    ]

    for answer in answers:
        assert (answer.status_code, answer.json()["code"]) == (451, "content_withheld")
        assert "Priya Eats" not in answer.text
    assert db.scalar(select(func.count(DealMemo.id))) == 0
    assert db.scalar(select(Account.id).where(Account.phone == phone)) is None

    # The code was not spent: once lifted, the same one accepts it.
    lift(db, clock, admin, takedown)
    assert client.get(LINK_URL, headers=held).status_code == 200
    accepted = client.post(ACCEPT_URL, json=body, headers=held)
    assert accepted.status_code == 200, accepted.text


def test_both_sides_can_still_end_it(client, db, clock, creator):
    withdrawn, stopped = sent(client, creator), sent(client, creator)
    withhold(db, clock, creator)

    assert client.get(OFFERS_URL, headers=creator.headers).status_code == 200
    ended = client.post(
        f"{OFFERS_URL}/{withdrawn['id']}/withdraw", headers=creator.headers
    )
    assert ended.status_code == 200, ended.text
    answer = client.post(STOP_URL, headers=link(stopped["link_token"]))
    assert answer.status_code == 204


@pytest.mark.parametrize("act", ["ask for a code", "accept"])
def test_withheld_while_it_waited_for_the_locks(
    client, db, clock, sender, creator, monkeypatch, act
):
    """The takedown lands as the offer is locked: the look after it sees it."""
    phone = fake_phone()
    offer = sent(client, creator, phone)
    code = code_for(client, sender, offer["link_token"], phone)
    real = direct_offer_service._lock

    def then_withheld(*args, **kwargs):
        real(*args, **kwargs)
        withhold(db, clock, creator)

    monkeypatch.setattr(direct_offer_service, "_lock", then_withheld)
    codes = db.scalar(select(func.count(DirectOfferCode.id)))
    held = link(offer["link_token"])

    if act == "accept":
        body = accept_body(code, offer["terms_sha256"])
        answer = client.post(ACCEPT_URL, json=body, headers=held)
    else:
        answer = client.post(CODE_URL, headers=held)

    assert (answer.status_code, answer.json()["code"]) == (451, "content_withheld")
    assert db.scalar(select(func.count(DealMemo.id))) == 0
    assert db.scalar(select(func.count(DirectOfferCode.id))) == codes


def test_an_ended_offer_still_says_why(client, db, clock, creator):
    offer = sent(client, creator)
    client.post(f"{OFFERS_URL}/{offer['id']}/withdraw", headers=creator.headers)
    withhold(db, clock, creator)

    answer = client.get(LINK_URL, headers=link(offer["link_token"]))

    assert answer.status_code == 409
    assert answer.json()["code"] != "content_withheld"
