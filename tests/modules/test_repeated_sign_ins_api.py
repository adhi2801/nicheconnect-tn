"""The sign-in requests that spend a code, each sent twice exactly (item 106).

They take no Idempotency-Key, since a kept answer would hold a person's tokens
or an authenticator's secret. So the repeat is refused, and changes no row:
nobody is signed in twice, nothing is made twice, and the person asks again.
"""

import base64
from datetime import timedelta

from app.core.config import settings
from tests.deal_flow import creator_user
from tests.factories import fake_phone
from tests.modules.admin import test_admin_login_api as admins
from tests.modules.deal_memo import test_direct_offer_accept_api as offers
from tests.modules.me import test_passkey_api as passkeys
from tests.modules.test_repeated_deletes_api import every_row
from tests.passkeys import ORIGIN, RP_ID
from tests.step_up import LOGOUT_ALL_URL, with_code

admin, on = admins.admin, offers.on
sender = admins.sender


def refused_again(client, db, clock, url, *, status, code, first=200, **request):
    """Send it, lose the reply, send exactly it again; the first answer."""
    before = every_row(db)
    done = client.post(url, **request)
    assert done.status_code == first, done.text
    after = every_row(db)
    assert after != before
    clock.advance(timedelta(seconds=5))

    again = client.post(url, **request)

    assert (again.status_code, again.json()["code"]) == (status, code), again.text
    now = every_row(db)
    changed = {name for name in now if now[name] != after[name]}
    assert changed == set(), f"a repeat of POST {url} changed {changed}"
    return done.json() if done.content else None


def test_a_login(client, db, sender, clock):
    phone = fake_phone()
    body = {"phone": phone, "code": admins.phone_code(client, sender, phone)}

    refused_again(
        client,
        db,
        clock,
        passkeys.OTP_VERIFY,
        json={**body, "role": "creator"},
        status=400,
        code="otp_invalid",
    )


def test_an_admins_authenticator_and_login(client, db, sender, clock, admin):
    phone = admin.phone
    made = refused_again(
        client,
        db,
        clock,
        admins.SET_UP,
        json={
            "phone": phone,
            "code": admins.phone_code(client, sender, phone),
            "ticket": admins.ticket_for(db, admin, clock),
        },
        first=201,
        status=400,
        code="otp_invalid",
    )
    secret = base64.b32decode(made["secret"] + "=" * (-len(made["secret"]) % 8))
    phone_code = admins.phone_code(client, sender, phone)

    refused_again(
        client,
        db,
        clock,
        admins.LOGIN,
        json={
            "phone": phone,
            "code": phone_code,
            "authenticator_code": admins.shown(secret, clock),
        },
        status=400,
        code="otp_invalid",
    )


def test_a_passkey_reset(client, db, sender, clock, monkeypatch):
    monkeypatch.setattr(settings, "passkey_rp_id", RP_ID)
    monkeypatch.setattr(settings, "passkey_origins", ORIGIN)
    creator = creator_user(db, clock)
    passkeys.with_a_passkey(client, creator)
    phone = passkeys.phone_of(db, creator)

    refused_again(
        client,
        db,
        clock,
        passkeys.RESET,
        json={"phone": phone, "code": admins.phone_code(client, sender, phone)},
        first=202,
        status=400,
        code="otp_invalid",
    )


def test_logging_out_everywhere(client, db, sender, clock):
    """The first ended the login that sent it, so the repeat is signed out."""
    phone = fake_phone()
    body = {"phone": phone, "code": admins.phone_code(client, sender, phone)}
    login = client.post(passkeys.OTP_VERIFY, json={**body, "role": "creator"}).json()
    clock.advance(timedelta(minutes=1))
    signed_in = {"Authorization": f"Bearer {login['access_token']}"}

    refused_again(
        client,
        db,
        clock,
        LOGOUT_ALL_URL,
        headers=with_code(client, signed_in, "log_out_everywhere"),
        status=401,
        code="invalid_token",
    )


def test_accepting_a_direct_offer(client, db, sender, clock, on):
    phone = fake_phone()
    offer = offers.sent(client, creator_user(db, clock), phone)
    code = offers.code_for(client, sender, offer["link_token"], phone)

    refused_again(
        client,
        db,
        clock,
        offers.ACCEPT_URL,
        json=offers.accept_body(code, offer["terms_sha256"]),
        headers=offers.link(offer["link_token"]),
        status=409,
        code="direct_offer_already_accepted",
    )
