"""What a limited session sees of a creator's direct offers (AU1).

Only those sent at or after the moment its return opened. An older one is
answered as one that does not exist; a trusted session sees every one.
"""

import uuid
from collections.abc import Iterator
from datetime import timedelta

import pytest

from app.main import app
from app.modules.auth.dependencies import get_otp_sender
from app.modules.auth.models.account_return import HOLDS_LIFT_AFTER
from app.modules.auth.sender import FakeOtpSender
from app.modules.deal_memo.direct_offer_models import DirectOffer
from tests.deal_flow import MEMOS_URL, creator_user
from tests.direct_offers import OFFERS_URL, accept, sent, switch_on
from tests.factories import fake_phone
from tests.limited_sessions import limited_headers
from tests.query_counts import queries_for

BEGAN = {
    "old": -timedelta(microseconds=1),
    "edge": timedelta(0),
    "new": timedelta(hours=1),
}
SHOWN = ["new", "edge"]


class Offers:
    def __init__(self, client, db, clock):
        self.client, self.db, self.clock = client, db, clock
        self.opened = clock.now
        self.creator = creator_user(db, clock)
        self.ids = {name: self.offer(after) for name, after in BEGAN.items()}
        clock.advance(timedelta(hours=2))

    def offer(self, after: timedelta) -> str:
        """The id of an offer sent that long after the return opened."""
        before, self.clock.now = self.clock.now, self.opened + after
        made = sent(self.client, self.creator)
        self.clock.now = before
        return made["id"]

    def limited(self, band: str = "stranger_possible") -> dict[str, str]:
        return limited_headers(
            self.db,
            self.creator.account_id,
            opened=self.opened,
            now=self.clock.now,
            band=band,
        )

    def page(self, headers, **params) -> dict:
        answer = self.client.get(OFFERS_URL, headers=headers, params=params)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def of(self, *names: str) -> list[str]:
        return [self.ids[name] for name in names]


@pytest.fixture
def offers(client, db, clock, unlimited, monkeypatch) -> Offers:
    switch_on(monkeypatch)
    return Offers(client, db, clock)


def ids(page: dict) -> list[str]:
    return [item["id"] for item in page["items"]]


def test_only_offers_sent_since_are_listed(offers):
    limited = offers.limited()

    assert ids(offers.page(limited)) == offers.of(*SHOWN)
    assert ids(offers.page(offers.creator.headers)) == offers.of(*SHOWN, "old")


def test_the_last_page_never_says_an_older_one_exists(offers):
    limited = offers.limited()

    first = offers.page(limited, limit=1)
    second = offers.page(limited, limit=1, cursor=first["next_cursor"])

    assert ids(first) + ids(second) == offers.of(*SHOWN)
    assert second["next_cursor"] is None
    # A cursor the owner was given opens nothing.
    trusted = offers.page(offers.creator.headers, limit=2)
    assert trusted["next_cursor"] is not None
    assert offers.page(limited, cursor=trusted["next_cursor"])["items"] == []


def test_an_older_offer_reads_as_one_that_never_was(client, offers):
    limited = offers.limited()

    def ask(offer_id, headers):
        answer = client.get(f"{OFFERS_URL}/{offer_id}", headers=headers)
        said = answer.json()
        said.pop("request_id", None)
        return answer.status_code, said

    trusted = offers.creator.headers
    assert ask(offers.ids["old"], limited)[0] == 404
    assert ask(offers.ids["old"], limited) == ask(uuid.uuid4(), limited)
    assert ask(offers.ids["old"], trusted)[0] == 200
    for name in SHOWN:
        assert ask(offers.ids[name], limited)[0] == 200, name
        assert ask(offers.ids[name], limited) == ask(offers.ids[name], trusted), name


@pytest.fixture
def sender(client) -> Iterator[FakeOtpSender]:
    fake = FakeOtpSender()
    app.dependency_overrides[get_otp_sender] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_otp_sender, None)


def test_the_deal_an_older_offer_became_is_sealed_with_it(client, offers, clock, sender):
    """Its memo is made on acceptance, after the return opened, but the terms
    went out before it."""
    now, deals = clock.now, {}
    for name in ("old", "new"):
        phone = fake_phone()
        clock.now = offers.opened + BEGAN[name]
        offer = sent(client, offers.creator, phone)
        clock.now = now
        accepted = accept(client, sender, offer, phone)
        assert accepted.status_code in {200, 201}, accepted.text
        deals[name] = f"{MEMOS_URL}/{accepted.json()['deal_memo_id']}/record"
    limited = offers.limited()

    assert client.get(deals["old"], headers=limited).status_code == 404
    assert client.get(deals["new"], headers=limited).status_code == 200
    assert client.get(deals["old"], headers=offers.creator.headers).status_code == 200


def test_day_30_does_not_let_an_older_offer_be_withdrawn(client, db, offers, clock):
    clock.advance(HOLDS_LIFT_AFTER)
    limited = offers.limited("stranger_unlawful")

    def withdraw(name):
        url = f"{OFFERS_URL}/{offers.ids[name]}/withdraw"
        return client.post(url, headers=limited).json()["code"]

    assert withdraw("old") == "direct_offer_not_found"
    # Found, and past its 14 days by now.
    assert withdraw("new") == "direct_offer_expired"
    assert db.get_one(DirectOffer, uuid.UUID(offers.ids["old"])).status == "sent"


def test_a_longer_list_costs_a_limited_session_no_more(db, client, offers):
    limited = offers.limited()

    def cost() -> int:
        db.commit()
        db.expire_all()
        return queries_for(client, OFFERS_URL, limited)

    short = cost()
    for number in range(6):
        offers.offer(timedelta(hours=2 + number))

    assert cost() == short
    assert len(offers.page(limited)["items"]) == 8
