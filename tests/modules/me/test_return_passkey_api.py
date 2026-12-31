"""A passkey from before settles a return as its owner's (AU1).

Over HTTP, with a real key: the owner signs in with it, whoever came in on
the number's code is signed out, and what they left behind goes.
"""

import uuid
from datetime import timedelta

import pytest
from fido2.utils import websafe_encode
from sqlalchemy import select

from app.modules.auth import passkeys, return_service, service
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import HOLDS_LIFT_AFTER, AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.device_token import DeviceToken
from app.modules.auth.models.passkey import Passkey, PasskeyReset
from tests.deal_flow import User, creator_user
from tests.modules.me.test_passkey_api import (  # noqa: F401 - passkeys_on is a fixture
    GRANT,
    STEP_UP_URL,
    log_in_with,
    passkeys_on,
    with_a_passkey,
)

ME = "/api/v1/auth/me"
SEALED = "/api/v1/creators/me"


@pytest.fixture
def creator(db, clock) -> User:
    user = creator_user(db, clock)
    db.commit()
    return user


def opened(db, account_id, clock) -> AccountReturn:
    found = AccountReturn(
        account_id=account_id,
        trigger="code_gap",
        band="stranger_unlawful",
        opened_at=clock.now,
        last_code_login_before=clock.now - timedelta(days=40),
        holds_lift_at=clock.now + HOLDS_LIFT_AFTER,
    )
    db.add(found)
    db.commit()
    return found


def stranger(db, account_id, clock, found) -> service.LoginResult:
    result = service.issue_session(
        db,
        db.get_one(Account, account_id),
        uuid.uuid4(),
        clock.now,
        untrusted_return_id=found.id,
    )
    db.commit()
    return result


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def phone_of_session(db, account_id, clock, session_id) -> uuid.UUID:
    phone = DeviceToken(
        account_id=account_id,
        platform="android",
        token=uuid.uuid4().hex * 2,
        session_id=session_id,
        last_seen_at=clock.now,
    )
    db.add(phone)
    db.commit()
    return phone.id


def test_the_owners_passkey_signs_the_stranger_out_and_settles_it(
    client, db, clock, creator
):
    key = with_a_passkey(client, creator)
    found = opened(db, creator.account_id, clock)
    theirs = stranger(db, creator.account_id, clock, found)
    family = db.scalars(
        select(AuthSession.family_id).where(AuthSession.untrusted_return_id == found.id)
    ).one()
    their_phone = phone_of_session(db, creator.account_id, clock, family)
    owners_phone = phone_of_session(db, creator.account_id, clock, None)
    assert client.get(SEALED, headers=bearer(theirs.access_token)).status_code == 403

    signed_in = log_in_with(client, key)

    assert signed_in.status_code == 200, signed_in.text
    own = bearer(signed_in.json()["access_token"])
    assert client.get(SEALED, headers=own).json().get("code") != "continuity_required"
    assert client.get(SEALED, headers=bearer(theirs.access_token)).status_code == 401
    refreshed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": theirs.refresh_token}
    )
    assert refreshed.status_code == 401
    # The owner's session from before is untouched.
    assert client.get(ME, headers=creator.headers).status_code == 200
    db.expire_all()
    settled = db.get_one(AccountReturn, found.id)
    assert (settled.closed_by, settled.closed_at) == ("passkey", clock.now)
    assert db.get(DeviceToken, their_phone) is None
    assert db.get(DeviceToken, owners_phone) is not None


def test_a_key_added_once_nobody_is_limited_any_more_is_an_ordinary_one(
    client, db, clock, creator
):
    found = opened(db, creator.account_id, clock)
    theirs = stranger(db, creator.account_id, clock, found)
    assert client.post(
        "/api/v1/auth/logout", json={"refresh_token": theirs.refresh_token}
    ).is_success

    with_a_passkey(client, creator)

    row = db.scalars(
        select(Passkey).where(Passkey.account_id == creator.account_id)
    ).one()
    assert row.created_in_return_id is None


def test_a_key_added_during_the_return_proves_nothing_about_it(
    client, db, clock, creator
):
    found = opened(db, creator.account_id, clock)
    stranger(db, creator.account_id, clock, found)
    key = with_a_passkey(client, creator)
    row = db.scalars(
        select(Passkey).where(Passkey.account_id == creator.account_id)
    ).one()
    assert row.created_in_return_id == found.id

    signed_in = log_in_with(client, key)

    limited = bearer(signed_in.json()["access_token"])
    assert client.get(SEALED, headers=limited).json()["code"] == "continuity_required"
    db.expire_all()
    assert db.get_one(AccountReturn, found.id).closed_at is None


def test_settling_removes_the_keys_added_during_it(client, db, clock, creator):
    owners = with_a_passkey(client, creator)
    found = opened(db, creator.account_id, clock)
    strangers = Passkey(
        account_id=creator.account_id,
        credential_id=uuid.uuid4().bytes,
        public_key=b"\x01",
        sign_count=0,
        aaguid=uuid.uuid4(),
        backup_eligible=False,
        backup_state=False,
        name="Someone's phone",
        created_in_return_id=found.id,
        created_at=clock.now,
        updated_at=clock.now,
    )
    db.add(strangers)
    db.commit()

    log_in_with(client, owners)

    left = db.scalars(
        select(Passkey.created_in_return_id).where(
            Passkey.account_id == creator.account_id
        )
    ).all()
    assert left == [None]


def test_a_key_added_during_an_earlier_return_settles_a_later_one(
    client, db, clock, creator
):
    earlier = opened(db, creator.account_id, clock)
    key = with_a_passkey(client, creator)
    earlier.closed_at, earlier.closed_by = clock.now, "vouch"
    db.commit()
    later = opened(db, creator.account_id, clock)

    log_in_with(client, key)

    db.expire_all()
    assert db.get_one(AccountReturn, later.id).closed_by == "passkey"


@pytest.mark.parametrize("used_after", [False, True])
def test_a_reset_counts_until_the_owners_key_is_used(db, clock, creator, used_after):
    """The job that removes a cancelled reset's row runs only daily."""
    db.add_all(
        [
            PasskeyReset(
                account_id=creator.account_id,
                requested_at=clock.now,
                takes_effect_at=clock.now + timedelta(days=7),
            ),
            Passkey(
                account_id=creator.account_id,
                credential_id=uuid.uuid4().bytes,
                public_key=b"\x01",
                sign_count=0,
                aaguid=uuid.uuid4(),
                backup_eligible=False,
                backup_state=False,
                name="My phone",
                last_used_at=clock.now + timedelta(hours=1) if used_after else None,
                created_at=clock.now - timedelta(days=1),
                updated_at=clock.now,
            ),
        ]
    )
    db.commit()

    assert return_service._reset_waits(db, creator.account_id) is not used_after


def off(db, creator, clock, **more) -> Passkey:
    """What a reset leaves of the key: switched off a minute ago."""
    key = db.scalars(
        select(Passkey).where(Passkey.account_id == creator.account_id)
    ).one()
    key.disabled_at = clock.now - timedelta(minutes=1)
    for name, value in more.items():
        setattr(key, name, value)
    db.commit()
    return key


@pytest.mark.parametrize("only_before", [False, True])
def test_a_key_a_strangers_reset_switched_off_still_proves_the_owner(
    client, db, clock, creator, only_before
):
    key = with_a_passkey(client, creator)
    found = opened(db, creator.account_id, clock)
    row = off(db, creator, clock, was_passkey_only=only_before)
    theirs = stranger(db, creator.account_id, clock, found)

    answer = log_in_with(client, key)

    assert answer.status_code == 200, answer.text
    db.expire_all()
    assert db.get_one(AccountReturn, found.id).closed_by == "passkey"
    assert client.get(ME, headers=bearer(theirs.access_token)).status_code == 401
    back = db.get_one(Passkey, row.id)
    assert (back.disabled_at, back.was_passkey_only) == (None, False)
    assert db.get_one(Account, creator.account_id).passkey_only is only_before


def test_a_newer_key_settles_it_and_a_stolen_phones_key_stays_off(
    client, db, clock, creator
):
    """The owner's phone was stolen, so they reset their keys and made a new
    one. Proving themselves with it must not hand the thief's key back."""
    with_a_passkey(client, creator)
    stolen = off(db, creator, clock, was_passkey_only=True)
    key = with_a_passkey(client, creator)
    found = opened(db, creator.account_id, clock)

    assert log_in_with(client, key).status_code == 200

    db.expire_all()
    assert db.get_one(AccountReturn, found.id).closed_by == "passkey"
    assert db.get_one(Passkey, stolen.id).disabled_at is not None
    assert db.get_one(Account, creator.account_id).passkey_only is False


def test_undoing_a_strangers_reset_leaves_an_earlier_resets_keys_off(
    client, db, clock, creator
):
    """The owner lost a phone and reset; later a stranger reset the new key.
    Proving themselves with the new key must not bring the lost phone's back."""
    with_a_passkey(client, creator)
    lost = off(db, creator, clock)
    lost.disabled_at = clock.now - timedelta(days=60)
    db.commit()
    key = with_a_passkey(client, creator)
    mine = db.scalars(select(Passkey).where(Passkey.disabled_at.is_(None))).one()
    mine.disabled_at = clock.now - timedelta(minutes=1)
    db.commit()
    opened(db, creator.account_id, clock)

    assert log_in_with(client, key).status_code == 200

    db.expire_all()
    assert db.get_one(Passkey, mine.id).disabled_at is None
    assert db.get_one(Passkey, lost.id).disabled_at is not None


def test_a_switched_off_key_opens_nothing_when_nobody_is_in_question(
    client, db, clock, creator
):
    """An owner who reset because the phone was stolen keeps the thief out."""
    key = with_a_passkey(client, creator)
    row = off(db, creator, clock)

    refused = log_in_with(client, key)

    assert (refused.status_code, refused.json()["code"]) == (400, "passkey_invalid")
    db.expire_all()
    assert db.get_one(Passkey, row.id).last_used_at != clock.now


def test_a_switched_off_key_from_the_return_itself_is_refused(client, db, clock, creator):
    key = with_a_passkey(client, creator)
    found = opened(db, creator.account_id, clock)
    off(db, creator, clock, created_in_return_id=found.id)

    assert log_in_with(client, key).status_code == 400
    db.expire_all()
    assert db.get_one(AccountReturn, found.id).closed_at is None


def test_a_switched_off_key_approves_no_change(db, clock, creator, client):
    with_a_passkey(client, creator)
    assert passkeys.has_any(db, creator.account_id)

    row = off(db, creator, clock)

    assert not passkeys.has_any(db, creator.account_id)
    assert passkeys.for_account(db, creator.account_id) == []
    # Still named when a phone makes a new one, so it is never written over.
    account = db.get_one(Account, creator.account_id)
    options = passkeys.registration_options(db, account, clock.now)
    assert [key["id"] for key in options["publicKey"]["excludeCredentials"]] == [
        websafe_encode(row.credential_id)
    ]


def test_a_key_switched_off_half_way_through_approves_nothing(client, db, clock, creator):
    """The challenge was given while it worked; the answer comes after."""
    key = with_a_passkey(client, creator)
    change = {"action": "delete_account"}
    asked = client.post(STEP_UP_URL, json=change, headers=creator.headers)
    assert asked.json()["method"] == "passkey", asked.text
    answer = key.get(asked.json()["passkey_options"])
    off(db, creator, clock)

    refused = client.post(
        GRANT, json={"change": change, "credential": answer}, headers=creator.headers
    )

    assert (refused.status_code, refused.json()["code"]) == (400, "passkey_invalid")


def test_another_proof_leaves_the_lost_keys_off(client, db, clock, creator):
    """They may be on the phone the owner lost."""
    with_a_passkey(client, creator)
    found = opened(db, creator.account_id, clock)
    row = off(db, creator, clock)
    account = db.get_one(Account, creator.account_id)

    return_service.close_as_owners(db, account, found, clock.now, closed_by="domain")
    db.commit()

    db.expire_all()
    assert db.get_one(Passkey, row.id).disabled_at is not None


@pytest.mark.parametrize(
    ("closed_by", "minutes", "unsettled"),
    [(None, 0, True), ("vouch", 0, False), ("vouch", -5, True), ("superseded", 0, True)],
)
def test_a_reset_that_took_effect_counts_until_someone_settles_it(
    client, db, clock, creator, closed_by, minutes, unsettled
):
    with_a_passkey(client, creator)
    off(db, creator, clock)
    if closed_by:
        found = opened(db, creator.account_id, clock)
        found.opened_at = clock.now - timedelta(hours=1)
        found.closed_at = clock.now + timedelta(minutes=minutes)
        found.closed_by = closed_by
        db.commit()

    assert return_service._reset_unsettled(db, creator.account_id) is unsettled
