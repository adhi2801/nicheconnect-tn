"""The owner locking their account after a sign-in that wasn't theirs (AU1)."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.modules.auth import account_pass, return_link, return_service
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.device_token import DeviceToken
from tests.modules.me import test_vouch_api as vouching
from tests.modules.me.test_vouch_api import ME, Login, sign_in

account, old_phone, back, new_phone = (
    vouching.account,
    vouching.old_phone,
    vouching.back,
    vouching.new_phone,
)
FROM_ALERT = "/api/v1/auth/returns/lock"
FROM_DEVICE = "/api/v1/me/returns/lock"


@pytest.fixture
def link(db, back) -> str:
    made = return_link.link_for(back.id)
    back.lock_token_hash = return_link.hash_of(made)
    db.commit()
    return made


def tap(client, link: str, holds: str | None):
    headers = {"Account-Device": holds} if holds else {}
    return client.post(FROM_ALERT, json={"link": link}, headers=headers)


def pass_of(account, clock) -> str:
    return account_pass.pass_for(account.id, clock.now)


def works(client, login: Login) -> bool:
    return client.get(ME, headers=login.headers).status_code == 200


def test_a_tap_ends_the_new_sign_in_and_leaves_the_owner_s(
    client, db, clock, account, old_phone, new_phone, back, link
):
    assert works(client, new_phone)

    assert tap(client, link, pass_of(account, clock)).status_code == 204

    assert not works(client, new_phone)
    assert works(client, old_phone)
    db.refresh(back)
    assert (back.locked_at, back.closed_at) == (clock.now, None)


def test_tapping_twice_is_one_lock(client, db, clock, account, new_phone, back, link):
    first = clock.now
    assert tap(client, link, pass_of(account, clock)).status_code == 204
    clock.advance(timedelta(minutes=5))
    assert tap(client, link, pass_of(account, clock)).status_code == 204

    db.refresh(back)
    assert back.locked_at == first


def test_every_code_login_after_it_is_limited(client, db, clock, account, back, link):
    """Even one with a pass, when the pass is no older than the return."""
    tap(client, link, pass_of(account, clock))

    limited_by = return_service.on_code_sign_in(
        db, account, clock.now, pass_shown=pass_of(account, clock)
    )

    assert limited_by == back.id


@pytest.mark.parametrize("shown", ["nothing", "another account's", "ended"])
def test_the_link_without_this_account_s_pass_does_nothing(
    client, db, clock, account, new_phone, back, link, shown
):
    holds = {
        "nothing": None,
        "another account's": account_pass.pass_for(uuid.uuid4(), clock.now),
        "ended": account_pass.pass_for(account.id, clock.now - timedelta(days=91)),
    }[shown]

    refused = tap(client, link, holds)

    assert (refused.status_code, refused.json()["code"]) == (404, "lock_link_invalid")
    db.refresh(back)
    assert back.locked_at is None
    assert works(client, new_phone)


def test_a_made_up_or_settled_link_is_the_same_refusal(
    client, db, clock, account, back, link
):
    holds = pass_of(account, clock)
    guessed = f"{back.id.hex}.{'0' * 64}"
    unknown = return_link.link_for(uuid.uuid4())
    back.closed_at, back.closed_by = clock.now, "passkey"
    db.commit()

    answers = [tap(client, each, holds) for each in (guessed, unknown, link)]

    assert {(a.status_code, a.json()["code"]) for a in answers} == {
        (404, "lock_link_invalid")
    }


def test_a_forged_link_locks_nothing_while_the_return_is_open(
    client, db, clock, account, new_phone, back, link
):
    """Right return, right app, wrong key: only the link we made will do."""
    forged = f"{back.id.hex}.{'0' * 64}"

    assert tap(client, forged, pass_of(account, clock)).status_code == 404

    db.refresh(back)
    assert back.locked_at is None
    assert works(client, new_phone)


def test_a_link_that_was_never_sent_does_nothing(client, db, clock, account, back):
    """No hash on the row: made from the key, but never put in an alert."""
    made = return_link.link_for(back.id)
    assert tap(client, made, pass_of(account, clock)).status_code == 404


@pytest.mark.parametrize("bad", ["", "x", "0" * 97, f"{'0' * 32}.{'Z' * 64}"])
def test_a_malformed_link_is_refused_before_any_work(client, bad):
    assert tap(client, bad, None).status_code == 422


def test_the_earlier_device_locks_and_lifts_it(
    client, db, clock, old_phone, new_phone, back
):
    assert client.post(FROM_DEVICE, headers=old_phone.headers).status_code == 204
    db.refresh(back)
    assert back.locked_at == clock.now
    assert not works(client, new_phone)

    assert client.delete(FROM_DEVICE, headers=old_phone.headers).status_code == 204
    db.refresh(back)
    assert (back.locked_at, back.closed_by) == (None, "ended")
    # What it ended stays ended.
    assert not works(client, new_phone)


def test_a_link_is_spent_once_its_lock_is_lifted(
    client, db, clock, account, old_phone, back, link
):
    """Whoever finds the old alert later cannot lock the owner out again."""
    tap(client, link, pass_of(account, clock))
    assert client.delete(FROM_DEVICE, headers=old_phone.headers).status_code == 204

    again = tap(client, link, pass_of(account, clock))

    assert (again.status_code, again.json()["code"]) == (404, "lock_link_invalid")
    db.refresh(back)
    assert back.locked_at is None


def test_the_new_sign_in_can_neither_lock_nor_lift(client, db, new_phone, back):
    for method in ("POST", "DELETE"):
        refused = client.request(method, FROM_DEVICE, headers=new_phone.headers)
        assert (refused.status_code, refused.json()["code"]) == (
            403,
            "continuity_required",
        )
    db.refresh(back)
    assert back.locked_at is None


def test_a_trusted_device_from_after_it_can_neither_lock_nor_lift(
    client, db, clock, account, back
):
    later = sign_in(db, account, clock.now + timedelta(minutes=1))
    for method in ("POST", "DELETE"):
        refused = client.request(method, FROM_DEVICE, headers=later.headers)
        assert (refused.status_code, refused.json()["code"]) == (
            409,
            "acknowledge_from_an_earlier_session",
        )


def test_with_nothing_in_question_there_is_nothing_to_lock(client, old_phone):
    refused = client.post(FROM_DEVICE, headers=old_phone.headers)
    assert (refused.status_code, refused.json()["code"]) == (404, "nothing_to_lock")


def test_a_signed_out_caller_uses_the_alert(client):
    assert client.post(FROM_DEVICE).status_code == 401


def test_the_phones_it_added_are_forgotten_and_the_owner_s_kept(
    client, db, account, old_phone, new_phone, back
):
    for login, token in ((old_phone, "old"), (new_phone, "new")):
        db.add(
            DeviceToken(
                account_id=account.id,
                session_id=login.id,
                token=f"{token}-{uuid.uuid4().hex}",
                platform="android",
                last_seen_at=back.opened_at,
            )
        )
    db.commit()

    client.post(FROM_DEVICE, headers=old_phone.headers)

    left = db.scalars(
        select(DeviceToken.session_id).where(DeviceToken.account_id == account.id)
    ).all()
    assert left == [old_phone.id]


def test_opening_one_writes_the_hash_and_never_the_link(db, clock, account, monkeypatch):
    monkeypatch.setattr(settings, "account_returns_enforce", True)
    account.last_code_login_at = clock.now - timedelta(days=200)
    db.commit()

    opened = return_service.on_code_sign_in(db, account, clock.now, pass_shown=None)
    db.commit()

    assert opened is not None
    row = db.get_one(AccountReturn, opened, populate_existing=True)
    assert row.lock_token_hash == return_link.hash_of(return_link.link_for(opened))
    exported = return_service.export_for_account(db, account.id)
    assert row.lock_token_hash not in str([s.records for s in exported])


def test_no_two_returns_share_a_link():
    links = {return_link.link_for(uuid.uuid4()) for _ in range(200)}
    assert len(links) == 200
