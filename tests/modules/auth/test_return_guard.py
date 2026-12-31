"""What a limited session is refused, on every route the app serves (AU1).

The table is test_returning_routes.py's; here, that the one access check
reads it, refuses by default, and opens held routes only when it may.
"""

import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.modules.auth import return_service, service
from app.modules.auth.exceptions import ContinuityRequired
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import HOLDS_LIFT_AFTER, AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.returning_routes import READ_ROUTES, WRITE_ROUTES, ReturnClass
from tests.factories import FIXED_NOW, create_account

HELD = next(r for r, kind in WRITE_ROUTES.items() if kind is ReturnClass.HELD)
OPEN_READ = "/api/v1/campaigns/discover"
SEALED_READ = "/api/v1/creators/me"


def returned(db, account: Account, band: str = "stranger_unlawful") -> AccountReturn:
    found = AccountReturn(
        account_id=account.id,
        trigger="code_gap",
        band=band,
        opened_at=FIXED_NOW,
        last_code_login_before=FIXED_NOW - timedelta(days=40),
        holds_lift_at=(
            FIXED_NOW + HOLDS_LIFT_AFTER if band == "stranger_unlawful" else None
        ),
    )
    db.add(found)
    db.flush()
    return found


def signed_in(db, account, now: datetime, return_id=None) -> service.LoginResult:
    result = service.issue_session(
        db, account, uuid.uuid4(), now, untrusted_return_id=return_id
    )
    db.flush()
    return result


def bearer(result: service.LoginResult) -> dict[str, str]:
    return {"Authorization": f"Bearer {result.access_token}"}


def refused(db, found, route, now) -> bool:
    try:
        return_service.ensure_route_open(db, found.id, *route, now)
    except ContinuityRequired:
        return True
    return False


@pytest.fixture
def creator(db) -> Account:
    return create_account(db, "creator")


def test_a_limited_session_is_refused_the_owners_things_and_a_trusted_one_is_not(
    client: TestClient, db, clock, creator
):
    found = returned(db, creator)
    limited = bearer(signed_in(db, creator, clock.now, found.id))
    trusted = bearer(signed_in(db, creator, clock.now))

    answer = client.get(SEALED_READ, headers=limited)

    assert answer.status_code == 403
    assert answer.json()["code"] == "continuity_required"
    assert client.get(SEALED_READ, headers=trusted).json().get("code") != (
        "continuity_required"
    )


def test_a_limited_session_may_look_at_what_anyone_may(
    client: TestClient, db, clock, creator
):
    found = returned(db, creator)
    limited = bearer(signed_in(db, creator, clock.now, found.id))

    assert client.get(OPEN_READ, headers=limited).json().get("code") != (
        "continuity_required"
    )


def test_every_route_but_the_open_ones_is_refused_on_the_first_day(db, creator):
    found = returned(db, creator)

    let_through = {
        route
        for route in {**WRITE_ROUTES, **READ_ROUTES}
        if not refused(db, found, route, FIXED_NOW)
    }

    allowed = {
        ReturnClass.ALLOWED,
        ReturnClass.OPEN,
        ReturnClass.CARRY,
        ReturnClass.PUBLIC,
    }
    expected = {r for r, k in {**WRITE_ROUTES, **READ_ROUTES}.items() if k in allowed}
    # These keep it to its own things themselves: /auth/me leaves the owner's
    # past out (test_account_pass_api.py), and sessions are the ones its own
    # return limits (tests/modules/me/test_limited_sessions_api.py).
    kept_to_its_own = {
        ("GET", "/api/v1/auth/me"),
        ("GET", "/api/v1/me/returns/confirm/domain"),
        ("GET", "/api/v1/me/sessions"),
        ("DELETE", "/api/v1/me/sessions/{session_id}"),
        ("POST", "/api/v1/auth/logout-all"),
        ("POST", "/api/v1/me/step-up"),
        # tests/modules/auth/test_limited_devices_api.py
        ("PUT", "/api/v1/me/devices"),
        ("DELETE", "/api/v1/me/devices/{device_id}"),
        # tests/modules/notifications/test_limited_notifications_api.py
        ("GET", "/api/v1/notifications"),
        ("GET", "/api/v1/notifications/unread-count"),
        ("POST", "/api/v1/notifications/read-all"),
        ("POST", "/api/v1/notifications/{notification_id}/read"),
        # tests/modules/campaigns/test_limited_campaigns_api.py
        ("GET", "/api/v1/campaigns"),
        ("GET", "/api/v1/campaigns/{campaign_id}"),
        ("GET", "/api/v1/campaigns/{campaign_id}/applications"),
        ("GET", "/api/v1/campaigns/{campaign_id}/summary"),
        ("GET", "/api/v1/campaigns/{campaign_id}/report"),
        ("GET", "/api/v1/campaigns/{campaign_id}/report.csv"),
        ("GET", "/api/v1/applications/me"),
        ("GET", "/api/v1/applications/{application_id}"),
        ("GET", "/api/v1/applications/{application_id}/offers"),
        ("GET", "/api/v1/brief-drafts/{brief_draft_id}"),
        ("GET", "/api/v1/me/campaign-alerts"),
        # tests/modules/deal_memo/test_limited_deals_api.py
        ("GET", "/api/v1/deal-memos/mine"),
        ("GET", "/api/v1/deal-memos/{memo_id}"),
        ("GET", "/api/v1/deal-memos/{memo_id}/calendar.ics"),
        ("GET", "/api/v1/deal-memos/{memo_id}/drafts"),
        ("GET", "/api/v1/deal-memos/{memo_id}/drafts/{draft_id}/files"),
        ("GET", "/api/v1/deal-memos/{memo_id}/feedback"),
        ("GET", "/api/v1/deal-memos/{memo_id}/notes"),
        ("GET", "/api/v1/deal-memos/{memo_id}/payment"),
        ("GET", "/api/v1/deal-memos/{memo_id}/payment/dispute"),
        ("GET", "/api/v1/deal-memos/{memo_id}/proof"),
        ("GET", "/api/v1/deal-memos/{memo_id}/proof/{proof_id}/files"),
        ("GET", "/api/v1/deal-memos/{memo_id}/record"),
        ("GET", "/api/v1/deal-memos/{memo_id}/record/proof"),
        ("GET", "/api/v1/deal-memos/{memo_id}/shipment"),
        ("GET", "/api/v1/payments/mine"),
        ("GET", "/api/v1/payments/mine/totals"),
        ("GET", "/api/v1/direct-offers"),
        ("GET", "/api/v1/direct-offers/{direct_offer_id}"),
        # tests/modules/deal_memo/test_limited_delivery_api.py
        ("POST", "/api/v1/deal-memos/{memo_id}/drafts"),
        ("POST", "/api/v1/deal-memos/{memo_id}/drafts/uploads"),
        ("POST", "/api/v1/deal-memos/{memo_id}/proof"),
        ("POST", "/api/v1/deal-memos/{memo_id}/proof/uploads"),
        # tests/modules/deal_memo/test_older_deals_api.py
        ("GET", "/api/v1/me/older-deals"),
    }
    assert let_through == (expected | kept_to_its_own) - {
        ("GET", "/api/v1/campaigns/discover/for-me"),
        ("POST", "/api/v1/me/campaign-alerts"),
        ("DELETE", "/api/v1/me/campaign-alerts/{alert_id}"),
    }


def test_a_route_the_table_does_not_know_is_refused(db, creator):
    assert refused(db, returned(db, creator), ("POST", "/api/v1/new"), FIXED_NOW)


def test_held_routes_open_at_day_30_and_nothing_else_does(db, creator):
    found = returned(db, creator)
    day_30 = FIXED_NOW + HOLDS_LIFT_AFTER

    assert refused(db, found, HELD, day_30 - timedelta(seconds=1))
    assert not refused(db, found, HELD, day_30)
    for route, kind in {**WRITE_ROUTES, **READ_ROUTES}.items():
        if route in return_service._FILTERED:
            continue  # Never refused whole; what each keeps back is its own test.
        if kind in {ReturnClass.PROOF_ONLY, ReturnClass.SEALED, ReturnClass.SCOPED}:
            assert refused(db, found, route, day_30 + timedelta(days=365)), route


def test_waiting_opens_nothing_where_the_number_may_lawfully_be_anothers(db, creator):
    found = returned(db, creator, band="stranger_possible")

    assert refused(db, found, HELD, FIXED_NOW + timedelta(days=400))


@pytest.mark.parametrize("change", ["locked", "closed", "owner_live"])
def test_day_30_opens_nothing_when(db, creator, change):
    found = returned(db, creator)
    day_30 = FIXED_NOW + HOLDS_LIFT_AFTER
    if change == "locked":
        found.locked_at = FIXED_NOW
    elif change == "closed":
        found.closed_at, found.closed_by = day_30, "passkey"
    else:
        signed_in(db, creator, day_30 - timedelta(days=1))
    db.flush()

    assert refused(db, found, HELD, day_30)


@pytest.mark.parametrize("change", ["revoked", "expired", "limited_too"])
def test_only_a_live_trusted_session_keeps_the_routes_held(db, creator, change):
    found = returned(db, creator)
    day_30 = FIXED_NOW + HOLDS_LIFT_AFTER
    signed_in(
        db,
        creator,
        day_30 - timedelta(days=1),
        found.id if change == "limited_too" else None,
    )
    row = db.scalars(
        select(AuthSession).where(AuthSession.account_id == creator.id)
    ).one()
    if change == "revoked":
        row.revoked_at = day_30
    elif change == "expired":
        row.expires_at = day_30
    db.flush()

    assert not refused(db, found, HELD, day_30)
