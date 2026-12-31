"""What a limited session sees of deals and their payments (AU1), through the API.

Only a deal begun at or after the moment its return opened, and what hangs
from it. Everything on an older one is answered as on a deal that does not
exist, however new it is; a trusted session of the same account sees it all.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.clock import india_date
from app.modules.auth import agent_tokens
from app.modules.auth.models.account_return import HOLDS_LIFT_AFTER
from app.modules.auth.models.agent_token import AgentToken
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import BrandMember
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo import anchor_service
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.shipment_models import BarterShipment
from tests.deal_flow import (
    MEMOS_URL,
    accepted_memo,
    brand_user,
    creator_user,
    link_for,
)
from tests.factories import create_account, fake_rrn
from tests.limited_sessions import limited_headers
from tests.query_counts import count_queries, queries_for

V1 = "/api/v1"
MINE, PAYMENTS = f"{MEMOS_URL}/mine", f"{V1}/payments/mine"
TOTALS = f"{PAYMENTS}/totals"
FEE = 800_000
JUST_BEFORE, LATER = -timedelta(microseconds=1), timedelta(hours=1)
# When each deal's memo was made, and when its terms were sent, from the
# moment the return opened. Before it by the least the database can tell:
# "drafted" was made before and sent since, "offered" is a direct offer's
# deal, made on acceptance from terms sent before.
BEGAN = {
    "drafted": (JUST_BEFORE, LATER),
    "offered": (LATER, JUST_BEFORE),
    "edge": (timedelta(0), timedelta(0)),
    "new": (LATER, LATER),
}
OLD, SHOWN = ["drafted", "offered"], ["edge", "new"]
# Every read of one deal that a limited session is let through to.
PARTS = [
    "calendar.ics",
    "drafts",
    "drafts/{draft}/files",
    "feedback",
    "notes",
    "payment",
    "payment/dispute",
    "proof",
    "proof/{proof}/files",
    "record",
    "shipment",
]


class Deals:
    """One brand, one creator, and a deal of each age with everything on it.

    Every draft, note, proof, payment, dispute and shipment is newer than the
    return, and every campaign older than it, so only the deal's own age can
    tell an old one from a new one.
    """

    def __init__(self, client, db, clock):
        self.client, self.db, self.clock = client, db, clock
        self.opened = clock.now
        clock.advance(timedelta(hours=2))
        self.brand, self.creator = brand_user(db, clock), creator_user(db, clock)
        self.memos = {name: self.deal(*began) for name, began in BEGAN.items()}

    def _post(self, who, url, body=None) -> dict:
        answer = self.client.post(url, json=body, headers=who.headers)
        assert answer.status_code in {200, 201}, answer.text
        return answer.json()

    def deal(self, made: timedelta, sent: timedelta) -> dict[str, str]:
        """A deal's ids: its own, its draft's and its proof's."""
        brand, creator = self.brand, self.creator
        memo_id = accepted_memo(self.client, brand, creator, draft_review=True)
        url = f"{MEMOS_URL}/{memo_id}"
        draft = self._post(creator, f"{url}/drafts", {"body": "The reel, as planned."})
        self._post(brand, f"{url}/drafts/{draft['id']}/approve")
        proof = self._post(
            creator,
            f"{url}/proof",
            {
                "content_url": link_for(memo_id),
                "format": "reel",
                "disclosure_confirmed": True,
            },
        )
        self._post(brand, f"{url}/proof/{proof['id']}/approve")
        self._post(brand, f"{url}/notes", {"body": "Thank you for the reel."})
        paid = {"method": "upi", "reference": fake_rrn()}
        self._post(brand, f"{url}/payment/mark-paid", paid)
        reason = "Nothing has reached my account since the eighth of September."
        self._post(creator, f"{url}/payment/dispute", {"reason": reason})
        self.db.add(
            BarterShipment(
                deal_memo_id=uuid.UUID(memo_id),
                carrier="delhivery",
                tracking_number="1234567890",
                shipped_at=self.clock.now,
            )
        )
        memo = self.db.get_one(DealMemo, uuid.UUID(memo_id))
        memo.created_at, memo.sent_at = self.opened + made, self.opened + sent
        campaign = self.campaign_of(memo_id)
        campaign.created_at = self.opened - timedelta(days=9)
        self.db.commit()
        return {"memo": memo_id, "draft": draft["id"], "proof": proof["id"]}

    def campaign_of(self, memo_id: str) -> Campaign:
        return self.db.scalars(
            select(Campaign)
            .join(Application, Application.campaign_id == Campaign.id)
            .join(DealMemo, DealMemo.application_id == Application.id)
            .where(DealMemo.id == uuid.UUID(memo_id))
        ).one()

    def url(self, name: str, part: str) -> str:
        ids = self.memos.get(name) or dict.fromkeys(["memo", "draft", "proof"], name)
        return f"{MEMOS_URL}/{ids['memo']}/{part.format(**ids)}"

    def limited(self, account_id) -> dict[str, str]:
        """A session limited by a return opened at `self.opened`."""
        return limited_headers(
            self.db, account_id, opened=self.opened, now=self.clock.now
        )


@pytest.fixture
def deals(client, db, clock, unlimited) -> Deals:
    return Deals(client, db, clock)


def told(answer) -> tuple:
    """Everything an answer says, but the request's own id."""
    said = answer.json()
    said.pop("request_id")
    return answer.status_code, said


@pytest.mark.parametrize("side", ["brand", "creator"])
def test_only_what_is_on_a_deal_begun_since_is_read(client, deals, side):
    who = getattr(deals, side)
    limited = deals.limited(who.account_id)
    nowhere = str(uuid.uuid4())

    for part in PARTS:
        never_was = client.get(deals.url(nowhere, part), headers=limited)
        assert never_was.status_code == 404, part
        for name in OLD:
            url = deals.url(name, part)
            assert told(client.get(url, headers=limited)) == told(never_was), url
            assert client.get(url, headers=who.headers).status_code == 200, url
        for name in SHOWN:
            url = deals.url(name, part)
            seen = client.get(url, headers=limited)
            assert seen.status_code == 200, (url, seen.text)
            whole = client.get(url, headers=who.headers).content
            if part == "proof":
                # The one difference: an older deal might have the post, so this
                # sign-in reads that we cannot say (D-267).
                said = b'"used_on_another_deal":%s'
                assert whole.count(said % b"false") == 1, url
                whole = whole.replace(said % b"false", said % b"null")
            assert seen.content == whole, url


@pytest.mark.parametrize("side", ["brand", "creator"])
def test_an_older_deals_checkpoint_proof_is_missing_too(client, db, deals, side):
    who = getattr(deals, side)
    limited = deals.limited(who.account_id)
    day = india_date(deals.clock.now) + timedelta(days=1)
    anchor_service.create_checkpoint(db, day)
    db.commit()

    def ask(name, headers):
        return client.get(deals.url(name, "record/proof"), headers=headers)

    for name in OLD:
        assert ask(name, limited).json()["code"] == "memo_not_found", name
        assert ask(name, who.headers).status_code == 200, name
    for name in SHOWN:
        assert ask(name, limited).json() == ask(name, who.headers).json(), name
        assert ask(name, limited).status_code == 200, name


@pytest.mark.parametrize("side", ["brand", "creator"])
def test_totals_count_only_payments_of_deals_begun_since(client, deals, side):
    who = getattr(deals, side)
    limited = deals.limited(who.account_id)

    def sent(headers) -> tuple[int, int]:
        answer = client.get(TOTALS, headers=headers)
        assert answer.status_code == 200, answer.text
        found = answer.json()["awaiting_confirmation"]
        return found["count"], found["amount_paise"]

    assert sent(limited) == (2, 2 * FEE)
    assert sent(who.headers) == (4, 4 * FEE)


def ids(answer, key: str = "id") -> list[str]:
    assert answer.status_code == 200, answer.text
    return [item[key] for item in answer.json()["items"]]


@pytest.mark.parametrize("side", ["brand", "creator"])
@pytest.mark.parametrize(("url", "key"), [(MINE, "id"), (PAYMENTS, "deal_memo_id")])
def test_the_lists_hold_only_deals_begun_since(client, deals, side, url, key):
    who = getattr(deals, side)
    limited = deals.limited(who.account_id)

    def listed(headers, **params) -> list[str]:
        return ids(client.get(url, headers=headers, params=params), key)

    def of(names) -> set[str]:
        return {deals.memos[name]["memo"] for name in names}

    assert set(listed(limited)) == of(SHOWN)
    assert set(listed(who.headers)) == of(BEGAN)
    # Two rows, two asked for: nothing says that older ones exist.
    page = client.get(url, headers=limited, params={"limit": 2}).json()
    assert len(page["items"]) == 2 and page["next_cursor"] is None
    if url == MINE:
        campaign_id = str(deals.campaign_of(deals.memos["drafted"]["memo"]).id)
        assert listed(limited, campaign_id=campaign_id) == []
        assert len(listed(who.headers, campaign_id=campaign_id)) == 1


@pytest.mark.parametrize("side", ["brand", "creator"])
def test_an_older_deal_itself_reads_as_one_that_never_was(client, deals, side):
    who = getattr(deals, side)
    limited = deals.limited(who.account_id)

    def ask(memo_id, headers):
        return client.get(f"{MEMOS_URL}/{memo_id}", headers=headers)

    never_was = ask(uuid.uuid4(), limited)
    assert never_was.status_code == 404
    for name in OLD:
        memo_id = deals.memos[name]["memo"]
        assert told(ask(memo_id, limited)) == told(never_was), name
        assert ask(memo_id, who.headers).status_code == 200, name
    for name in SHOWN:
        memo_id = deals.memos[name]["memo"]
        assert ask(memo_id, limited).status_code == 200, name
        assert ask(memo_id, limited).json() == ask(memo_id, who.headers).json(), name


def test_pay_details_and_the_check_on_the_other_side_stay_closed(client, deals):
    """The creator's UPI ID is never a limited session's to see; the check
    counts the pair's earlier deals, which are the owner's past."""
    new = f"{MEMOS_URL}/{deals.memos['new']['memo']}"
    for who in (deals.brand, deals.creator):
        limited = deals.limited(who.account_id)
        for url in (f"{new}/payment/pay-details", f"{new}/check"):
            refused = client.get(url, headers=limited)
            assert refused.status_code == 403, url
            assert refused.json()["code"] == "continuity_required", url
            trusted = client.get(url, headers=who.headers)
            assert trusted.json().get("code") != "continuity_required", url


# --- a brand's team, and an assistant ---------------------------------------------------


def test_a_limited_member_is_answered_as_someone_in_no_team(client, db, deals):
    member = create_account(db, "brand")
    brand_id = db.scalars(
        select(Brand.id).where(Brand.account_id == deals.brand.account_id)
    ).one()
    db.add(
        BrandMember(
            brand_id=brand_id,
            account_id=member.id,
            role="admin",
            first_name="Ravi",
            created_at=deals.clock.now,
            updated_at=deals.clock.now,
        )
    )
    db.flush()
    limited = deals.limited(member.id)
    trusted = type(deals.brand)(member.id, "brand", deals.clock).headers
    nowhere = str(uuid.uuid4())

    for part in PARTS:
        url = deals.url("new", part)
        refused = client.get(url, headers=limited)
        never_was = client.get(deals.url(nowhere, part), headers=limited)
        assert told(refused) == told(never_was), part
        assert refused.status_code == 404, part
        for name in ("drafted", "new"):
            seen = client.get(deals.url(name, part), headers=trusted)
            assert seen.status_code == 200, (name, part)
    named = {"Brand-Id": str(brand_id)}
    assert client.get(TOTALS, headers=limited).status_code == 409
    assert client.get(TOTALS, headers=limited | named).status_code == 404
    assert client.get(TOTALS, headers=trusted | named).status_code == 200


def test_the_owners_assistant_still_reaches_an_older_deal(client, db, deals):
    deals.limited(deals.brand.account_id)
    token = agent_tokens.new_agent_token()
    db.add(
        AgentToken(
            account_id=deals.brand.account_id,
            token_hash=agent_tokens.hash_agent_token(token),
            name="Assistant",
            scopes=["deals:read"],
            expires_at=deals.clock.now + timedelta(days=30),
            created_at=deals.clock.now,
            updated_at=deals.clock.now,
        )
    )
    db.commit()

    seen = client.get(
        f"{MEMOS_URL}/{deals.memos['drafted']['memo']}",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert seen.status_code == 200, seen.text


# --- writes, once waiting has opened them ------------------------------------------------


@pytest.mark.parametrize(
    ("side", "act", "body"),
    [
        ("brand", "cancel", None),
        ("creator", "withdraw", None),
        ("creator", "notes", {"body": "Is this still going ahead?"}),
    ],
)
def test_day_30_does_not_unseal_an_older_deal(
    client, db, clock, unlimited, side, act, body
):
    """A held write answers with the deal, so it must not reach one the same
    session may not read."""
    opened = clock.now
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memos = {name: accepted_memo(client, brand, creator) for name in BEGAN}
    for name, (made, sent) in BEGAN.items():
        memo = db.get_one(DealMemo, uuid.UUID(memos[name]))
        memo.created_at, memo.sent_at = opened + made, opened + sent
    db.commit()
    clock.advance(HOLDS_LIFT_AFTER)
    account_id = {"brand": brand, "creator": creator}[side].account_id
    limited = limited_headers(
        db, account_id, opened=opened, now=clock.now, band="stranger_unlawful"
    )

    def answer(name):
        url = f"{MEMOS_URL}/{memos[name]}/{act}"
        return client.post(url, json=body, headers=limited)

    for name in OLD:
        assert answer(name).json()["code"] == "memo_not_found", name
    for name in SHOWN:
        assert answer(name).status_code in {200, 201}, name


# --- the cost ---------------------------------------------------------------------------


def test_a_trusted_read_never_asks_about_returns(client, db, deals):
    """Sealing costs the owner no query of its own."""
    for who in (deals.brand, deals.creator):
        urls = [TOTALS, MINE, PAYMENTS, deals.url("new", "").rstrip("/")]
        for url in urls + [deals.url("new", part) for part in PARTS]:
            with count_queries() as statements:
                assert client.get(url, headers=who.headers).status_code == 200, url
            assert not [s for s in statements if "account_return" in s], url


def test_a_longer_list_of_notes_costs_a_limited_session_no_more(client, db, deals):
    limited = deals.limited(deals.creator.account_id)
    url = deals.url("new", "notes")

    def cost(headers) -> int:
        db.commit()
        db.expire_all()
        return queries_for(client, url, headers)

    short = cost(limited)
    for number in range(6):
        note = {"body": f"Note {number} on the reel."}
        client.post(url, json=note, headers=deals.brand.headers)

    assert cost(limited) == short
    assert len(client.get(url, headers=limited).json()["items"]) == 7
