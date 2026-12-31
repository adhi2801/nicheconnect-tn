"""Every write outside login is safe to retry (D-040).

The scenario: someone on patchy mobile data taps a button, the reply never
arrives, and the app sends it again. Without an Idempotency-Key the retry
either does the work twice (a second campaign) or comes back as a confusing
"already done" error, although the first attempt worked. With one, the retry
gets back the answer that was lost.

How the key is stored, scoped and refused on reuse is tested once, in
tests/core/test_idempotency.py and test_application_idempotency_api.py. This
file proves every router is wired, and that no future write can be added
without it.
"""

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import settings
from app.core.idempotency import HEADER, RedisIdempotencyStore, set_store
from app.core.idempotent_route import REPLAYED_HEADER
from app.main import app
from app.modules.auth.models.auth_session import AuthSession
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from tests.deal_flow import (
    CAMPAIGNS_URL,
    LINK,
    MEMOS_URL,
    PITCH,
    User,
    accepted_memo,
    brand_user,
    creator_user,
)
from tests.modules.me import test_passkey_api as passkeys
from tests.passkeys import ORIGIN, RP_ID

REDIS_URL = "redis://localhost:6379/2"

# Login has its own rules and is not covered by D-040: a kept answer would hold
# a person's tokens. So each POST there is named, with what a repeat of it does
# and the test that shows it; one not named here fails (item 106).
SIGN_IN = "/api/v1/auth"
SIGN_IN_POSTS = {
    # A new code, within the number's own limits; only the newest works.
    "/otp/request": "auth/test_otp_service.py::test_only_the_latest_code_counts",
    "/direct-offer-link/code": (
        "deal_memo/test_direct_offer_code_limits_api.py"
        "::test_only_the_offer_s_latest_code_accepts_it"
    ),
    # A fresh question each time, signing nobody in.
    "/passkey/options": (
        "test_retry_safety_api.py::test_a_repeated_passkey_login_signs_in_once"
    ),
    # Refused, its code or answer being spent: the person asks again.
    "/otp/verify": "test_repeated_sign_ins_api.py::test_a_login",
    "/passkey/login": (
        "test_retry_safety_api.py::test_a_repeated_passkey_login_signs_in_once"
    ),
    "/passkey-reset": "test_repeated_sign_ins_api.py::test_a_passkey_reset",
    "/admin/login": "test_repeated_sign_ins_api.py::test_an_admins_authenticator_and_login",
    "/admin/second-factor": (
        "test_repeated_sign_ins_api.py::test_an_admins_authenticator_and_login"
    ),
    # Refused, since the first did it: signed out, or already accepted.
    "/logout-all": "test_repeated_sign_ins_api.py::test_logging_out_everywhere",
    "/direct-offer-link/accept": (
        "test_repeated_sign_ins_api.py::test_accepting_a_direct_offer"
    ),
    # Nothing more happens.
    "/logout": "auth/test_refresh_service.py::test_logout_twice_keeps_the_first_time",
    "/returns/lock": "me/test_return_lock_api.py::test_tapping_twice_is_one_lock",
    # Safe once, within 30 seconds, for a lost reply (item 168); after that a
    # used token reads as a stolen one, and the login ends (D-008).
    "/refresh": (
        "auth/test_refresh_service.py"
        "::test_a_lost_reply_is_asked_for_again_and_the_login_carries_on"
    ),
}
# Writes deliberately never replayed, each with its reason:
# - the export download: a replay keeps the first answer in the idempotency
#   store, and this answer is a person's whole data file, the copy D-111
#   refuses to keep; a lost answer means asking for a new export instead;
# - Meta's two callbacks (D-134): Meta calls them and sends no key, and a
#   repeat is harmless, since a second deletion finds nothing left to remove;
# - making an assistant's token (D-138): the answer carries the token, which
#   must never be kept; a retry is refused, its code being spent;
# - making recovery codes (AU1): the answer carries them; a retry is refused,
#   its code being spent; and using one: a replay store would keep the code
#   that was typed, and a retry finds the sign-in already proven;
# - sending a direct offer (D-189): the answer carries the link's token, which
#   must never be kept either; a retry sends a second offer, which the creator
#   sees in their list and can withdraw, within the same daily ceilings;
# - "stop these" at a direct offer's link (D-189): idempotent by nature, a
#   second stop changing nothing; and the store's key holds the address and
#   the body, never the `Offer-Token` header, so a key reused for a second
#   link would replay the first 204 and stop nothing (re-review, 19 November).
NEVER_REPLAYED = {
    "POST /api/v1/direct-offers",
    "POST /api/v1/direct-offer-link/stop",
    "POST /api/v1/me/agent-tokens",
    "POST /api/v1/me/recovery-codes",
    "POST /api/v1/me/returns/confirm/code",
    "POST /api/v1/me/exports/{export_id}/download",
    "POST /api/v1/platforms/meta/data-deletion",
    "POST /api/v1/platforms/meta/deauthorize",
}

CAMPAIGN = {
    "title": "Pongal sweets launch",
    "description": "Three reels featuring our new sweet box.",
    "campaign_type": "paid",
    "budget_min_paise": 500_000,
    "budget_max_paise": 1_500_000,
    "cities": ["Madurai"],
    "niches": ["food"],
    "deliverables": "3 Instagram reels",
}


@pytest.fixture(autouse=True)
def store() -> Iterator[None]:
    """A real Redis, on a database of its own, emptied around each test."""
    connection = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    connection.flushdb()
    set_store(RedisIdempotencyStore(connection))
    try:
        yield
    finally:
        set_store(None)
        connection.flushdb()
        connection.close()


def twice(client: TestClient, method: str, url: str, user: User, **kwargs):
    """Send the same request twice under one key, as a retrying app would.

    The key is a random UUID, which is what a real client sends.
    """
    headers = {**user.headers, HEADER: str(uuid.uuid4())}
    first = client.request(method, url, headers=headers, **kwargs)
    second = client.request(method, url, headers=headers, **kwargs)
    return first, second


def my_campaigns(client: TestClient, brand: User) -> list[dict]:
    """The brand's own campaigns. The local database may hold seed data, so
    nothing here counts the whole table."""
    return client.get(CAMPAIGNS_URL, headers=brand.headers).json()["items"]


def assert_replayed(first, second, status: int) -> None:
    assert first.status_code == status, first.text
    assert second.status_code == status, second.text
    assert second.headers[REPLAYED_HEADER] == "true"
    assert second.json() == first.json()


# --- nothing can be left out --------------------------------------------------


def test_every_write_outside_login_accepts_an_idempotency_key():
    missing = [
        f"{method.upper()} {path}"
        for path, operations in app.openapi()["paths"].items()
        for method, operation in operations.items()
        if not (method == "post" and path.removeprefix(SIGN_IN) in SIGN_IN_POSTS)
        if method in ("post", "patch")
        and f"{method.upper()} {path}" not in NEVER_REPLAYED
        and not any(p.get("name") == HEADER for p in operation.get("parameters", []))
    ]

    assert missing == [], "Writes a retry could repeat: " + ", ".join(missing)


def test_each_sign_in_post_names_a_test_that_exists():
    paths = app.openapi()["paths"]
    here = Path(__file__).parent

    for path, proof in SIGN_IN_POSTS.items():
        assert "post" in paths[SIGN_IN + path], path
        file, _, name = proof.partition("::")
        assert f"def {name}(" in (here / file).read_text(encoding="utf-8"), proof


def test_what_is_never_replayed_exists_and_takes_no_key():
    """The exemption names a real route, and that route really refuses to store."""
    operations = {
        f"{method.upper()} {path}": operation
        for path, ops in app.openapi()["paths"].items()
        for method, operation in ops.items()
    }

    for route in NEVER_REPLAYED:
        assert route in operations, route
        params = operations[route].get("parameters", [])
        assert not any(p.get("name") == HEADER for p in params), route


# --- what a retry used to do, and does no longer -------------------------------


def test_a_retried_campaign_is_created_once(client, db, clock):
    brand = brand_user(db, clock)

    first, second = twice(client, "POST", CAMPAIGNS_URL, brand, json=CAMPAIGN)

    assert_replayed(first, second, 201)
    assert second.headers["location"] == first.headers["location"]
    assert len(my_campaigns(client, brand)) == 1


def test_a_retried_publish_is_not_a_conflict(client, db, clock):
    brand = brand_user(db, clock)
    campaign_id = client.post(CAMPAIGNS_URL, json=CAMPAIGN, headers=brand.headers).json()[
        "id"
    ]

    first, second = twice(client, "POST", f"{CAMPAIGNS_URL}/{campaign_id}/publish", brand)

    assert_replayed(first, second, 200)


def test_a_retried_campaign_edit_replays(client, db, clock):
    brand = brand_user(db, clock)
    campaign_id = client.post(CAMPAIGNS_URL, json=CAMPAIGN, headers=brand.headers).json()[
        "id"
    ]

    first, second = twice(
        client,
        "PATCH",
        f"{CAMPAIGNS_URL}/{campaign_id}",
        brand,
        json={"title": "Pongal sweets, second batch"},
    )

    assert_replayed(first, second, 200)


def accepted_application(client: TestClient, brand: User, creator: User) -> str:
    """A published campaign and an application the brand has accepted."""
    campaign_id = client.post(CAMPAIGNS_URL, json=CAMPAIGN, headers=brand.headers).json()[
        "id"
    ]
    client.post(f"{CAMPAIGNS_URL}/{campaign_id}/publish", headers=brand.headers)
    application_id = client.post(
        f"{CAMPAIGNS_URL}/{campaign_id}/applications",
        json={"pitch": PITCH},
        headers=creator.headers,
    ).json()["id"]
    client.post(f"/api/v1/applications/{application_id}/shortlist", headers=brand.headers)
    client.post(f"/api/v1/applications/{application_id}/accept", headers=brand.headers)
    return str(application_id)


MEMO = {
    "deliverables": "3 Instagram reels",
    "fee_amount_paise": 800_000,
    "content_due_on": "2026-12-31",
}


def test_a_retried_memo_is_drafted_once(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    application_id = accepted_application(client, brand, creator)

    first, second = twice(
        client,
        "POST",
        f"{MEMOS_URL}/for-application/{application_id}",
        brand,
        json=MEMO,
    )

    assert_replayed(first, second, 201)
    memos = select(func.count()).select_from(DealMemo)
    assert db.scalar(memos.where(DealMemo.application_id == application_id)) == 1


def test_a_retried_acceptance_is_not_a_conflict(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    application_id = accepted_application(client, brand, creator)
    memo_id = client.post(
        f"{MEMOS_URL}/for-application/{application_id}", json=MEMO, headers=brand.headers
    ).json()["id"]
    client.post(f"{MEMOS_URL}/{memo_id}/send", headers=brand.headers)

    first, second = twice(client, "POST", f"{MEMOS_URL}/{memo_id}/accept", creator)

    assert_replayed(first, second, 200)


def test_a_retried_proof_is_submitted_once(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memo_id = accepted_memo(client, brand, creator)

    first, second = twice(
        client,
        "POST",
        f"{MEMOS_URL}/{memo_id}/proof",
        creator,
        json={"content_url": LINK, "format": "reel", "disclosure_confirmed": True},
    )

    assert_replayed(first, second, 201)
    proofs = select(func.count()).select_from(DeliverableProof)
    assert db.scalar(proofs.where(DeliverableProof.deal_memo_id == memo_id)) == 1


def test_a_retried_approval_is_not_a_conflict(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    memo_id = accepted_memo(client, brand, creator)
    proof_id = client.post(
        f"{MEMOS_URL}/{memo_id}/proof",
        json={"content_url": LINK, "format": "reel", "disclosure_confirmed": True},
        headers=creator.headers,
    ).json()["id"]

    first, second = twice(
        client,
        "POST",
        f"{MEMOS_URL}/{memo_id}/proof/{proof_id}/approve",
        brand,
    )

    assert_replayed(first, second, 200)


def test_a_retried_profile_is_created_once(client, db, clock):
    from tests.factories import create_account

    account = create_account(db, "creator")
    creator = User(account.id, "creator", clock)

    first, second = twice(
        client,
        "POST",
        "/api/v1/creators/me",
        creator,
        json={
            "display_name": "Priya Eats",
            "handle": "priya.retry",
            "city": "Coimbatore",
            "niches": ["food"],
            "languages": ["en"],
            "date_of_birth": "1999-04-14",
        },
    )

    assert_replayed(first, second, 201)


def test_a_retried_mark_as_read_replays(client, db, clock):
    brand, creator = brand_user(db, clock), creator_user(db, clock)
    accepted_memo(client, brand, creator)

    first, second = twice(client, "POST", "/api/v1/notifications/read-all", creator)

    assert_replayed(first, second, 200)


def test_a_repeated_passkey_login_signs_in_once(client, db, clock, monkeypatch):
    monkeypatch.setattr(settings, "passkey_rp_id", RP_ID)
    monkeypatch.setattr(settings, "passkey_origins", ORIGIN)
    creator = creator_user(db, clock)
    key = passkeys.with_a_passkey(client, creator)
    asked, again = (client.post(passkeys.LOGIN_OPTIONS).json() for _ in range(2))
    assert asked != again
    body = {"credential": key.get(asked)}

    first, second = (client.post(passkeys.LOGIN, json=body) for _ in range(2))

    assert first.status_code == 200, first.text
    assert second.status_code == 400, second.text
    sessions = select(func.count()).where(AuthSession.account_id == creator.account_id)
    assert db.scalar(sessions) == 1


def test_without_a_key_nothing_changes(client, db, clock):
    """The header is optional: a request without one runs, every time."""
    brand = brand_user(db, clock)

    for _ in range(2):
        response = client.post(CAMPAIGNS_URL, json=CAMPAIGN, headers=brand.headers)
        assert response.status_code == 201
        assert REPLAYED_HEADER not in response.headers

    assert len(my_campaigns(client, brand)) == 2
