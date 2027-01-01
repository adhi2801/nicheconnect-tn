"""Every DELETE is safe to send again at once (item 106).

A DELETE takes no Idempotency-Key: it should land on the same state however
many times it arrives (RFC 9110, section 9.2.2). This proves it for each one,
by its effects: it is sent, the reply is lost, and a minute later it is sent
again. The second changes no row of any table, so nobody is told twice, nothing
is sealed twice and nothing else is removed; and its answer says it is done or
gone, never a server fault.

What it cannot see: an effect outside the database (only disconnecting a
platform has one, counted there), a time written by the database's own clock,
which stands still inside a test, and a repeat that arrives much later, after
something new was made in its place.

A new DELETE with no test here fails `test_every_delete_is_sent_twice_here`.
"""

from collections.abc import Callable, Mapping
from datetime import timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import Text, cast, func, literal_column, select
from sqlalchemy.dialects.postgresql import aggregate_order_by

from app.core.config import settings
from app.db.base import Base
from app.main import app
from app.modules.auth.models.brand import Brand
from tests.deal_flow import MEMOS_URL, User, brand_user, creator_user
from tests.modules.auth import test_device_api as devices
from tests.modules.campaigns import test_offer_api as offers
from tests.modules.matching import test_creator_lists_api as lists
from tests.modules.me import test_agent_token_api as tokens
from tests.modules.me import test_passkey_api as passkeys
from tests.modules.me import test_phone_change_api as phones
from tests.modules.me import test_return_lock_api as locks
from tests.modules.me import test_team_api as team
from tests.modules.me.test_team_piece2_api import OWNERSHIP, offer
from tests.modules.payment_status import test_upi_hold_api as upi
from tests.modules.profiles import test_rate_card_api as rates
from tests.modules.profiles.connections_world import platforms
from tests.modules.profiles.test_connections_api import connected
from tests.modules.safety import test_block_api as blocks
from tests.passkeys import ORIGIN, RP_ID
from tests.step_up import with_code
from tests.web_push_browser import CONTACT, PUSH_KEY, a_subscription

__all__ = ["platforms"]

account, old_phone, back = locks.account, locks.old_phone, locks.back
sender = phones.sender

V1 = "/api/v1"
# What a second DELETE may answer: done, or no longer there.
DONE, GONE = {200, 204}, 404
SENT_TWICE: set[str] = set()


def proves(route: str) -> Callable[[Callable], Callable]:
    """Name the DELETE a test sends twice."""

    def keep(test: Callable) -> Callable:
        assert route not in SENT_TWICE, f"{route} is tested twice"
        SENT_TWICE.add(route)
        return test

    return keep


def every_row(db) -> dict[str, tuple[int, str]]:
    """Each table's size and a fingerprint of all its rows, as this test sees them."""
    db.flush()
    found = {}
    for name, table in sorted(Base.metadata.tables.items()):
        row = func.md5(cast(literal_column(table.name), Text))
        size, rows = db.execute(
            select(
                func.count(), func.md5(func.string_agg(row, aggregate_order_by("", row)))
            ).select_from(table)
        ).one()
        found[name] = (size, rows or "")
    return found


def sent_twice(
    client,
    db,
    url: str,
    headers: Mapping[str, str],
    clock,
    *,
    again: set[int] | None = None,
    code: str | None = None,
) -> None:
    """Send it, lose the reply, send exactly it again."""
    before = every_row(db)
    first = client.delete(url, headers=dict(headers))
    assert first.status_code in DONE, first.text
    after = every_row(db)
    assert after != before, "the first changed nothing, so the second proves nothing"

    clock.advance(timedelta(minutes=1))
    second = client.delete(url, headers=dict(headers))

    assert second.status_code in (again or DONE | {GONE}), second.text
    if code is not None:
        assert second.json()["code"] == code
    now = every_row(db)
    changed = [name for name in now if now[name] != after[name]]
    assert changed == [], f"a repeat of DELETE {url} changed {changed}"


@pytest.fixture
def brand(db, clock) -> User:
    return brand_user(db, clock)


@pytest.fixture
def creator(db, clock) -> User:
    return creator_user(db, clock)


def ok(response):
    assert response.status_code in (200, 201, 202, 204), response.text
    return response.json() if response.content else None


# --- nothing can be left out ----------------------------------------------------------


def test_every_delete_is_sent_twice_here():
    routes = {
        path
        for path, operations in app.openapi()["paths"].items()
        if "delete" in operations
    }

    assert routes - SENT_TWICE == set(), "a DELETE nobody has sent twice"
    assert SENT_TWICE - routes == set(), "a test of a DELETE that no longer exists"


def test_the_fingerprint_sees_one_changed_value(db, brand):
    before = every_row(db)
    row = db.scalars(select(Brand).where(Brand.account_id == brand.account_id)).one()
    row.name = "Another name"

    after = every_row(db)

    assert [name for name in after if after[name] != before[name]] == ["brand"]


# --- campaigns, lists and profiles ------------------------------------------------------


@proves(f"{V1}/applications/{{application_id}}/offers/{{offer_id}}")
def test_an_offer_withdrawn(client, db, brand, creator, clock):
    application_id = offers.apply(client, brand, creator)
    offer_id = offers.made(client, brand, application_id, 400_000)

    # "Answered or taken back": which of the two, the application shows.
    sent_twice(
        client,
        db,
        f"{offers.offers_url(application_id)}/{offer_id}",
        brand.headers,
        clock=clock,
        again={409},
        code="offer_already_answered",
    )


@proves(f"{V1}/me/campaign-alerts/{{alert_id}}")
def test_a_campaign_alert(client, db, creator, clock):
    url = f"{V1}/me/campaign-alerts"
    made = ok(client.post(url, json={"niche": "food"}, headers=creator.headers))

    sent_twice(client, db, f"{url}/{made['id']}", creator.headers, clock=clock)


@proves(f"{V1}/creator-lists/{{list_id}}")
def test_a_creator_list(client, db, brand, clock):
    made = lists.start(client, brand)

    sent_twice(client, db, f"{lists.URL}/{made['id']}", brand.headers, clock=clock)


@proves(f"{V1}/creator-lists/{{list_id}}/creators/{{creator_id}}")
def test_a_creator_on_a_list(client, db, clock, brand):
    made, (_, creator_id) = lists.start(client, brand), lists.findable(db, clock)
    lists.save(client, brand, made["id"], creator_id)

    sent_twice(
        client,
        db,
        f"{lists.URL}/{made['id']}/creators/{creator_id}",
        brand.headers,
        clock=clock,
    )


@proves(f"{V1}/brands/me/domain")
def test_a_domain_claim(client, db, brand, clock):
    url = f"{V1}/brands/me/domain"
    ok(client.post(url, json={"domain": "annapoorna-sweets.in"}, headers=brand.headers))

    sent_twice(client, db, url, brand.headers, clock=clock)


@proves(f"{V1}/creators/me/channels/{{platform}}")
def test_a_channel(client, db, creator, clock):
    url = f"{V1}/creators/me/channels/instagram"
    body = rates.channel_body()
    ok(client.put(url, json=body, headers=creator.headers))

    sent_twice(client, db, url, creator.headers, clock=clock)


@proves(f"{V1}/creators/me/packages/{{package_id}}")
def test_a_package(client, db, creator, clock):
    url = f"{V1}/creators/me/packages"
    body = rates.package_body()
    made = ok(client.post(url, json=body, headers=creator.headers))

    sent_twice(client, db, f"{url}/{made['id']}", creator.headers, clock=clock)


@proves(f"{V1}/creators/me/connections/{{platform}}")
def test_a_connected_account(client, db, clock, creator, platforms, monkeypatch):
    connected(client, creator, platforms)
    revoked: list[object] = []
    monkeypatch.setattr(
        platforms["instagram"], "revoke", lambda *a, **k: revoked.append(a)
    )

    sent_twice(
        client,
        db,
        f"{V1}/creators/me/connections/instagram",
        creator.headers,
        clock=clock,
    )
    assert len(revoked) == 1


@proves(f"{V1}/me/blocks/{{block_id}}")
def test_a_block(client, db, brand, creator, clock):
    _, creator_id = blocks.ids(db, brand, creator)
    body = {"creator_id": creator_id}
    made = ok(client.post(blocks.URL, json=body, headers=brand.headers))

    sent_twice(client, db, f"{blocks.URL}/{made['id']}", brand.headers, clock=clock)


# --- money ----------------------------------------------------------------------------------


@pytest.fixture
def paid(client, brand, creator) -> str:
    """The payment of a deal the brand says it paid."""
    url = f"{MEMOS_URL}/{upi.approved_deal(client, brand, creator)}/payment"
    body = {"method": "cash", "reference": "cash"}
    ok(client.post(f"{url}/mark-paid", json=body, headers=brand.headers))
    return url


@proves(f"{V1}/deal-memos/{{memo_id}}/payment/not-received")
def test_not_received_taken_back(client, db, creator, paid, clock):
    ok(client.post(f"{paid}/not-received", headers=creator.headers))

    sent_twice(client, db, f"{paid}/not-received", creator.headers, clock=clock)


@proves(f"{V1}/deal-memos/{{memo_id}}/payment/received-less")
def test_less_arrived_taken_back(client, db, creator, paid, clock):
    body = {"amount_paise": 300_000}
    ok(client.post(f"{paid}/received-less", json=body, headers=creator.headers))

    sent_twice(client, db, f"{paid}/received-less", creator.headers, clock=clock)


@proves(f"{V1}/deal-memos/{{memo_id}}/payment/received-twice")
def test_both_came_taken_back(client, db, brand, creator, paid, clock):
    ok(client.post(f"{paid}/not-received", headers=creator.headers))
    body = {"method": "cash", "reference": "cash", "earlier_payment": "came_back"}
    ok(client.post(f"{paid}/sent-again", json=body, headers=brand.headers))
    ok(client.post(f"{paid}/confirm", headers=creator.headers))
    ok(client.post(f"{paid}/received-twice", headers=creator.headers))

    sent_twice(client, db, f"{paid}/received-twice", creator.headers, clock=clock)


@proves(f"{V1}/deal-memos/{{memo_id}}/payment/confirm")
def test_a_confirmation_taken_back(client, db, creator, paid, clock):
    ok(client.post(f"{paid}/confirm", headers=creator.headers))

    # It is no longer confirmed, which is what the caller asked for.
    sent_twice(
        client,
        db,
        f"{paid}/confirm",
        creator.headers,
        clock=clock,
        again={409},
        code="payment_not_confirmed",
    )


@proves(f"{V1}/creators/me/upi")
def test_a_upi_id(client, db, creator, monkeypatch, clock):
    monkeypatch.setattr(settings, "upi_notice_version", upi.NOTICE)
    ok(upi.give(client, creator, upi.FIRST))
    clock.advance(upi.UPI_CHANGE_HOLD)
    ok(upi.give(client, creator, upi.SECOND))
    both = upi.mine(client, creator)
    assert both["upi_id"] and both["waiting"]

    sent_twice(client, db, upi.URL, creator.headers, clock=clock)
    gone = upi.mine(client, creator)
    assert (gone["upi_id"], gone["waiting"]) == (None, None)


@proves(f"{V1}/creators/me/upi/waiting")
def test_a_waiting_upi_id(client, db, creator, monkeypatch, clock):
    monkeypatch.setattr(settings, "upi_notice_version", upi.NOTICE)
    ok(upi.give(client, creator, upi.FIRST))

    sent_twice(client, db, upi.WAITING_URL, creator.headers, clock=clock)


# --- a brand's team ----------------------------------------------------------------------------


@proves(f"{V1}/brands/me/team/invites/{{invite_id}}")
def test_an_invite_taken_back(client, db, clock, brand):
    _, phone = team.person(db, clock)
    body = {"phone": phone, "role": "finance", "first_name": "Ravi"}
    made = ok(client.post(team.INVITES, json=body, headers=brand.headers))

    sent_twice(client, db, f"{team.INVITES}/{made['id']}", brand.headers, clock=clock)


@proves(f"{V1}/brands/me/team/members/{{member_id}}")
def test_a_member_removed(client, db, clock, brand):
    member_id = team.join(client, db, clock, brand, "campaigns").member_id
    coded = with_code(client, brand.headers, "change_team", change=f"remove:{member_id}")

    sent_twice(client, db, f"{team.TEAM}/members/{member_id}", coded, clock=clock)


@proves(f"{V1}/me/teams/{{brand_id}}")
def test_leaving_a_team(client, db, clock, brand):
    member = team.join(client, db, clock, brand, "finance")
    brand_id = db.scalar(select(Brand.id).where(Brand.account_id == brand.account_id))

    sent_twice(client, db, f"{V1}/me/teams/{brand_id}", member.headers, clock=clock)


@proves(f"{V1}/brands/me/team/ownership")
def test_an_offer_of_the_brand_taken_back(client, db, clock, brand):
    taker = team.join(client, db, clock, brand, "campaigns", "Kavi")
    ok(offer(client, brand, taker.member_id))

    sent_twice(client, db, OWNERSHIP, brand.headers, clock=clock)


# --- the account and how it signs in -------------------------------------------------------------


@proves(f"{V1}/me/deletion")
def test_a_deletion_cancelled(client, db, creator, clock):
    url = f"{V1}/me/deletion"
    ok(client.post(url, headers=with_code(client, creator.headers, "delete_account")))

    sent_twice(client, db, url, creator.headers, clock=clock)


@proves(f"{V1}/me/phone-change")
def test_a_new_number_cancelled(client, db, sender, creator, clock):
    ok(phones.change(client, db, sender, creator, phones.unique_test_phone()))

    sent_twice(client, db, phones.URL, creator.headers, clock=clock)


@proves(f"{V1}/me/agent-tokens/{{token_id}}")
def test_an_assistants_token(client, db, sender, creator, clock):
    made = tokens.make(client, db, sender, creator, ["campaigns:read"])

    sent_twice(
        client, db, f"{tokens.TOKENS_URL}/{made['id']}", creator.headers, clock=clock
    )


@proves(f"{V1}/me/passkeys/{{passkey_id}}")
def test_a_passkey(client, db, creator, monkeypatch, clock):
    monkeypatch.setattr(settings, "passkey_rp_id", RP_ID)
    monkeypatch.setattr(settings, "passkey_origins", ORIGIN)
    key = passkeys.with_a_passkey(client, creator)
    [made] = ok(client.get(passkeys.PASSKEYS, headers=creator.headers))["items"]
    change = {"action": "remove_passkey", "passkey_id": made["id"]}
    code = passkeys.approve(client, creator, key, change)

    sent_twice(
        client,
        db,
        f"{passkeys.PASSKEYS}/{made['id']}",
        {**creator.headers, "Step-Up-Code": code},
        clock=clock,
    )


@proves(f"{V1}/me/returns/lock")
def test_the_lock_lifted(client, db, old_phone, back, clock):
    ok(client.post(locks.FROM_DEVICE, headers=old_phone.headers))

    sent_twice(client, db, locks.FROM_DEVICE, old_phone.headers, clock=clock)


@proves(f"{V1}/me/sessions/{{session_id}}")
def test_another_session_ended(client, db, clock, account, old_phone):
    other = locks.sign_in(db, account, clock.now - timedelta(minutes=2))
    coded = with_code(client, old_phone.headers, "end_session", session_id=str(other.id))

    sent_twice(client, db, f"{V1}/me/sessions/{other.id}", coded, clock=clock)


@proves(f"{V1}/me/devices/{{device_id}}")
def test_a_phone_for_alerts(client, db, old_phone, clock):
    made = ok(devices.register_as(client, old_phone.headers, devices.a_token()))

    sent_twice(client, db, f"{devices.URL}/{made['id']}", old_phone.headers, clock=clock)


@proves(f"{V1}/me/alert-browsers/{{browser_id}}")
def test_a_browser_for_alerts(client, db, old_phone, monkeypatch, clock):
    monkeypatch.setattr(settings, "web_push_private_key", SecretStr(PUSH_KEY))
    monkeypatch.setattr(settings, "web_push_contact", CONTACT)
    url = f"{V1}/me/alert-browsers"
    made = ok(client.put(url, json=a_subscription(), headers=old_phone.headers))

    sent_twice(client, db, f"{url}/{made['id']}", old_phone.headers, clock=clock)
