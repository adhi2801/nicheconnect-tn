"""A login at least a week old before a change a SIM swapper would want, through the API.

Changing the phone number (D-109), and setting any UPI ID but the one in
effect (D-246), are refused from a login under 7 days old, before any code
is sent or spent. Confirming the ID in effect never is, and the account's own
first login may set an ID. The login's age is the token's `auth_time`, kept
through every refresh of that login.
"""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.main import app
from app.modules.auth.login_age import ESTABLISHED_LOGIN
from app.modules.auth.models.account import Account
from app.modules.auth.sender import FakeOtpSender, get_otp_sender
from app.modules.auth.tokens import create_access_token
from app.modules.payment_status.upi_change_models import UPI_CHANGE_HOLD
from tests.deal_flow import User, creator_user
from tests.factories import build_auth_session, build_creator, unique_test_phone
from tests.step_up import STEP_UP_URL

PHONE_CHANGE_URL = "/api/v1/me/phone-change"
UPI_URL = "/api/v1/creators/me/upi"
OTP_REQUEST_URL = "/api/v1/auth/otp/request"
OTP_VERIFY_URL = "/api/v1/auth/otp/verify"
REFRESH_URL = "/api/v1/auth/refresh"
NOTICE = "upi-2026-10"
FIRST_ID = "meena.cooks@okhdfcbank"
OTHER_ID = "meena.new@okaxis"


@pytest.fixture(autouse=True)
def notice_ready(monkeypatch):
    monkeypatch.setattr(settings, "upi_notice_version", NOTICE)


@pytest.fixture
def sender(client) -> Iterator[FakeOtpSender]:
    fake = FakeOtpSender()
    app.dependency_overrides[get_otp_sender] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_otp_sender, None)


@pytest.fixture
def creator(db, clock) -> User:
    """A creator who first signed in long ago, so no login here is their first."""
    user = creator_user(db, clock)
    long_ago = clock.now - timedelta(days=60)
    db.add(
        build_auth_session(
            db, account_id=user.account_id, created_at=long_ago, updated_at=long_ago
        )
    )
    db.commit()
    return user


def assert_problem(response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["code"] == code


def ask(client, headers, action: str, **fields: str):
    return client.post(STEP_UP_URL, json={"action": action, **fields}, headers=headers)


def set_upi(client, sender, user: User, upi_id: str):
    """Ask for the code and set the ID, both with the user's login as it stands."""
    asked = ask(client, user.headers, "set_upi_id", upi_id=upi_id)
    if asked.status_code != 202:
        return asked
    return client.put(
        UPI_URL,
        json={"upi_id": upi_id, "consent": True, "notice_version": NOTICE},
        headers={**user.headers, "Step-Up-Code": sender.sent[-1].code},
    )


def in_effect(client, clock, sender, user: User, upi_id: str) -> None:
    assert set_upi(client, sender, user, upi_id).status_code == 200
    clock.advance(UPI_CHANGE_HOLD)


# --- the phone number --------------------------------------------------------------


def test_a_new_login_is_refused_a_phone_change_and_sent_no_code(
    client, sender, clock, creator
):
    creator.logged_in_at = clock.now

    asked = ask(client, creator.headers, "change_phone", new_phone=unique_test_phone())
    posted = client.post(
        PHONE_CHANGE_URL,
        json={"new_phone": unique_test_phone(), "new_phone_code": "123456"},
        headers={**creator.headers, "Step-Up-Code": "123456"},
    )

    assert_problem(asked, 403, "login_too_recent")
    assert asked.headers["Retry-After"] == str(int(ESTABLISHED_LOGIN.total_seconds()))
    assert_problem(posted, 403, "login_too_recent")
    assert sender.sent == []
    assert client.get(PHONE_CHANGE_URL, headers=creator.headers).json()["waiting"] is None


def test_a_login_one_second_short_of_a_week_waits_one_second(client, clock, creator):
    creator.logged_in_at = clock.now - ESTABLISHED_LOGIN + timedelta(seconds=1)

    asked = ask(client, creator.headers, "change_phone", new_phone=unique_test_phone())

    assert_problem(asked, 403, "login_too_recent")
    assert asked.headers["Retry-After"] == "1"


def test_a_login_exactly_a_week_old_may_ask(client, sender, clock, creator):
    creator.logged_in_at = clock.now - ESTABLISHED_LOGIN

    asked = ask(client, creator.headers, "change_phone", new_phone=unique_test_phone())

    assert asked.status_code == 202, asked.text


def test_a_token_that_does_not_say_when_its_login_was_counts_as_new(
    client, sender, clock, creator
):
    token, _ = create_access_token(creator.account_id, "creator", clock.now)

    asked = ask(
        client,
        {"Authorization": f"Bearer {token}"},
        "change_phone",
        new_phone=unique_test_phone(),
    )

    assert_problem(asked, 403, "login_too_recent")


def test_a_real_login_keeps_its_age_through_every_refresh(client, db, sender, clock):
    phone = unique_test_phone()
    client.post(OTP_REQUEST_URL, json={"phone": phone})
    tokens = client.post(
        OTP_VERIFY_URL,
        json={"phone": phone, "code": sender.last_code_for(phone), "role": "creator"},
    ).json()

    def ask_with(access_token: str):
        return ask(
            client,
            {"Authorization": f"Bearer {access_token}"},
            "change_phone",
            new_phone=unique_test_phone(),
        )

    refused = ask_with(tokens["access_token"])
    for _ in range(7):
        clock.advance(timedelta(days=1))
        tokens = client.post(
            REFRESH_URL, json={"refresh_token": tokens["refresh_token"]}
        ).json()
    allowed = ask_with(tokens["access_token"])

    assert_problem(refused, 403, "login_too_recent")
    assert allowed.status_code == 202, allowed.text


def test_refreshing_does_not_make_a_new_login_look_old(client, db, sender, clock):
    phone = unique_test_phone()
    client.post(OTP_REQUEST_URL, json={"phone": phone})
    tokens = client.post(
        OTP_VERIFY_URL,
        json={"phone": phone, "code": sender.last_code_for(phone), "role": "creator"},
    ).json()
    clock.advance(timedelta(days=6, hours=23))
    tokens = client.post(
        REFRESH_URL, json={"refresh_token": tokens["refresh_token"]}
    ).json()

    asked = ask(
        client,
        {"Authorization": f"Bearer {tokens['access_token']}"},
        "change_phone",
        new_phone=unique_test_phone(),
    )

    assert_problem(asked, 403, "login_too_recent")
    assert asked.headers["Retry-After"] == str(60 * 60)


# --- the UPI ID --------------------------------------------------------------------


def assert_refused_with_no_code(client, sender, user: User, upi_id: str) -> None:
    """Refused when asking, with nothing sent, and when setting it anyway."""
    sent_before = len(sender.sent)
    asked = ask(client, user.headers, "set_upi_id", upi_id=upi_id)
    put = client.put(
        UPI_URL,
        json={"upi_id": upi_id, "consent": True, "notice_version": NOTICE},
        headers={**user.headers, "Step-Up-Code": "123456"},
    )

    assert_problem(asked, 403, "login_too_recent")
    assert_problem(put, 403, "login_too_recent")
    assert int(asked.headers["Retry-After"]) > 0
    assert len(sender.sent) == sent_before


def test_a_new_login_is_refused_a_first_upi_id(client, sender, clock, creator):
    creator.logged_in_at = clock.now

    assert_refused_with_no_code(client, sender, creator, FIRST_ID)


def test_removing_the_id_first_opens_nothing_to_a_new_login(
    client, sender, clock, creator
):
    """D-246: two calls, a removal and then a "first" ID, were all it took."""
    in_effect(client, clock, sender, creator, FIRST_ID)
    creator.logged_in_at = clock.now
    assert client.delete(UPI_URL, headers=creator.headers).status_code == 204

    assert_refused_with_no_code(client, sender, creator, OTHER_ID)
    # Nor is the ID just removed "in effect" any more.
    assert_refused_with_no_code(client, sender, creator, FIRST_ID)


def test_a_new_login_cannot_replace_a_first_id_still_waiting(
    client, sender, clock, creator
):
    assert set_upi(client, sender, creator, FIRST_ID).status_code == 200
    clock.advance(timedelta(minutes=5))
    creator.logged_in_at = clock.now

    assert_refused_with_no_code(client, sender, creator, OTHER_ID)
    waiting = client.get(UPI_URL, headers=creator.headers).json()["waiting"]
    assert waiting["upi_id"] == FIRST_ID


def test_a_login_a_week_old_may_give_a_first_id_and_not_a_moment_sooner(
    client, sender, clock, creator
):
    creator.logged_in_at = clock.now - ESTABLISHED_LOGIN + timedelta(seconds=1)
    assert_refused_with_no_code(client, sender, creator, FIRST_ID)
    clock.advance(timedelta(seconds=1))

    response = set_upi(client, sender, creator, FIRST_ID)

    assert response.status_code == 200
    # Still held 24 hours before any brand sees it (D-107).
    assert response.json()["upi_id"] is None
    assert response.json()["waiting"]["upi_id"] == FIRST_ID


class RealLogin:
    """Signed in with a phone code, as an app does, so its session is real."""

    def __init__(self, client, sender, phone: str) -> None:
        client.post(OTP_REQUEST_URL, json={"phone": phone})
        self.tokens = client.post(
            OTP_VERIFY_URL,
            json={
                "phone": phone,
                "code": sender.last_code_for(phone),
                "role": "creator",
            },
        ).json()

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens['access_token']}"}

    def refresh(self, client) -> None:
        self.tokens = client.post(
            REFRESH_URL, json={"refresh_token": self.tokens["refresh_token"]}
        ).json()


def joined(client, db, sender) -> tuple[RealLogin, str]:
    """A creator on the very login that made their account."""
    phone = unique_test_phone()
    login = RealLogin(client, sender, phone)
    account_id = db.scalars(select(Account.id).where(Account.phone == phone)).one()
    db.add(build_creator(db, handle=f"j{phone[-10:]}", account_id=account_id))
    db.commit()
    return login, phone


def test_the_login_an_account_began_with_may_give_and_replace_a_first_id(
    client, db, sender, clock
):
    login, _ = joined(client, db, sender)
    assert set_upi(client, sender, login, FIRST_ID).status_code == 200
    clock.advance(timedelta(minutes=5))
    # The same login after its token is refreshed: still the first.
    login.refresh(client)

    assert set_upi(client, sender, login, OTHER_ID).status_code == 200


def test_the_login_an_account_began_with_may_replace_an_id_in_effect(
    client, db, sender, clock
):
    """D-246 allows what D-109 refused: it could remove and set one anyway."""
    login, _ = joined(client, db, sender)
    assert set_upi(client, sender, login, FIRST_ID).status_code == 200
    clock.advance(UPI_CHANGE_HOLD)
    login.refresh(client)
    assert client.get(UPI_URL, headers=login.headers).json()["upi_id"] == FIRST_ID

    assert set_upi(client, sender, login, OTHER_ID).status_code == 200


def test_a_second_login_is_not_the_first_however_soon(client, db, sender, clock):
    """Even once the first has signed out: its session's row stays."""
    first, phone = joined(client, db, sender)
    clock.advance(timedelta(days=2))
    first.refresh(client)
    out = client.post(
        "/api/v1/auth/logout", json={"refresh_token": first.tokens["refresh_token"]}
    )
    assert out.status_code == 204, out.text
    second = RealLogin(client, sender, phone)

    assert_refused_with_no_code(client, sender, second, FIRST_ID)


def test_a_new_login_is_refused_replacing_an_id_in_effect_and_sent_no_code(
    client, sender, clock, creator
):
    in_effect(client, clock, sender, creator, FIRST_ID)
    sent_before = len(sender.sent)
    creator.logged_in_at = clock.now

    asked = ask(client, creator.headers, "set_upi_id", upi_id=OTHER_ID)

    assert_problem(asked, 403, "login_too_recent")
    assert len(sender.sent) == sent_before


def test_a_new_login_cannot_spend_a_code_on_replacing_an_id_in_effect(
    client, sender, clock, creator
):
    in_effect(client, clock, sender, creator, FIRST_ID)
    asked = ask(client, creator.headers, "set_upi_id", upi_id=OTHER_ID)
    assert asked.status_code == 202
    code = sender.sent[-1].code
    body = {"upi_id": OTHER_ID, "consent": True, "notice_version": NOTICE}
    creator.logged_in_at = clock.now

    refused = client.put(
        UPI_URL, json=body, headers={**creator.headers, "Step-Up-Code": code}
    )
    creator.logged_in_at = None
    accepted = client.put(
        UPI_URL, json=body, headers={**creator.headers, "Step-Up-Code": code}
    )

    assert_problem(refused, 403, "login_too_recent")
    # The code was not spent by the refusal.
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["waiting"]["upi_id"] == OTHER_ID


def test_a_new_login_may_confirm_the_id_already_in_effect(client, sender, clock, creator):
    in_effect(client, clock, sender, creator, FIRST_ID)
    creator.logged_in_at = clock.now

    assert set_upi(client, sender, creator, FIRST_ID).status_code == 200
