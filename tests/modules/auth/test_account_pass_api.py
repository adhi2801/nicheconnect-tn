"""The pass that says this device signed in to the account before, over HTTP (AU1)."""

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.error_tracking import EXTRA_DENYLIST
from app.modules.auth import account_pass
from app.modules.auth.models.account import Account
from app.modules.auth.models.otp_challenge import OtpChallenge
from app.modules.auth.tokens import hash_otp_code
from tests.factories import unique_test_phone

VERIFY = "/api/v1/auth/otp/verify"
LONG = timedelta(days=40)


@pytest.fixture(autouse=True)
def on(monkeypatch) -> None:
    monkeypatch.setattr(settings, "account_returns_enforce", True)


def sign_in(client, db, clock, phone: str, shown: str | None = None) -> dict:
    db.add(
        OtpChallenge(
            phone=phone,
            code_hash=hash_otp_code("482913"),
            expires_at=clock.now + timedelta(minutes=5),
            created_at=clock.now,
        )
    )
    db.commit()
    response = client.post(
        VERIFY,
        json={"phone": phone, "code": "482913", "role": "creator"},
        headers={} if shown is None else {"Account-Device": shown},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    if body["account"]["is_new"]:
        # The database's own clock stamps a new account; here, the test's.
        row = db.scalars(select(Account).where(Account.phone == phone)).one()
        row.created_at = clock.now
        db.commit()
    return body


def test_the_same_device_is_let_back_in_after_a_long_gap(client, db, clock):
    phone = unique_test_phone()
    first = sign_in(client, db, clock, phone)
    assert (first["limited"], bool(first["account_pass"])) == (False, True)
    clock.advance(LONG)

    again = sign_in(client, db, clock, phone, shown=first["account_pass"])

    assert again["limited"] is False


def test_another_device_is_limited_and_given_no_pass(client, db, clock):
    phone = unique_test_phone()
    sign_in(client, db, clock, phone)
    clock.advance(LONG)

    other = sign_in(client, db, clock, phone)

    assert (other["limited"], other["account_pass"]) == (True, None)
    refreshed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": other["refresh_token"]}
    ).json()
    assert (refreshed["limited"], refreshed["account_pass"]) == (True, None)


def test_a_limited_person_sees_why_and_nothing_of_the_owners_past(client, db, clock):
    phone = unique_test_phone()
    owner = sign_in(client, db, clock, phone)
    clock.advance(LONG)
    limited = sign_in(client, db, clock, phone)

    def me(tokens: dict) -> dict:
        found = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        assert found.status_code == 200, found.text
        return found.json()

    seen = me(limited)
    assert (seen["created_at"], seen["other_side"]) == (None, None)
    assert seen["phone"] == phone
    since, opens = (
        datetime.fromisoformat(seen["limited"][k]) for k in ("since", "some_opens_at")
    )
    assert (since, opens) == (clock.now, clock.now + timedelta(days=30))
    clock.advance(timedelta(minutes=1))
    trusted = me(sign_in(client, db, clock, phone, shown=_pass(owner, clock)))
    assert trusted["limited"] is None
    assert trusted["created_at"] is not None


def _pass(owner: dict, clock) -> str:
    return account_pass.pass_for(uuid.UUID(owner["account"]["id"]), clock.now)


def test_the_pass_never_reaches_an_error_report():
    assert {"account-device", "account_device", "account_pass"} <= set(EXTRA_DENYLIST)
