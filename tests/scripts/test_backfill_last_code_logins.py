"""Filling in when older accounts last signed in with a code (AU1)."""

import uuid
from contextlib import nullcontext
from datetime import timedelta

import pytest
from sqlalchemy import update

from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn
from scripts.backfill_last_code_logins import _fill_batch, fill_in
from tests.factories import FIXED_NOW, build_auth_session, create_account


@pytest.fixture(autouse=True)
def nobody_else_waiting(db):
    """Whatever this database already holds is not this test's to fill in."""
    db.execute(update(Account).values(last_code_login_at=FIXED_NOW))


def older(db, **fields) -> Account:
    """An account from before AU1: nothing recorded."""
    account = create_account(db, "creator", **fields)
    account.last_code_login_at = None
    db.flush()
    return account


def signed_in(db, account: Account, days_ago: float, *, family=None, **fields) -> None:
    at = FIXED_NOW - timedelta(days=days_ago)
    db.add(
        build_auth_session(
            db,
            account_id=account.id,
            family_id=family or uuid.uuid4(),
            created_at=at,
            updated_at=at,
            **fields,
        )
    )
    db.flush()


def run(db, **how) -> int:
    filled = fill_in(lambda: nullcontext(db), **how)
    db.expire_all()
    return filled


def recorded(db, account: Account):
    return db.get_one(Account, account.id).last_code_login_at


def days_ago(days: float):
    return FIXED_NOW - timedelta(days=days)


def test_it_is_the_newest_sign_in_and_when_that_began_not_when_it_was_renewed(db):
    account = older(db)
    newest = uuid.uuid4()
    signed_in(db, account, 60)
    signed_in(db, account, 20, family=newest)
    signed_in(db, account, 1, family=newest)

    assert run(db) == 1
    assert recorded(db, account) == days_ago(20)


def test_a_passkeys_sign_in_is_not_a_code_one(db):
    account = older(db)
    signed_in(db, account, 40)
    signed_in(db, account, 2, passkey_at=days_ago(2))

    run(db)

    assert recorded(db, account) == days_ago(40)


def test_a_limited_sign_in_never_counts(db):
    """Or the possible stranger's own login would vouch for the next."""
    account = older(db)
    signed_in(db, account, 100)
    found = AccountReturn(
        account_id=account.id,
        trigger="code_gap",
        band="stranger_possible",
        opened_at=days_ago(1),
        last_code_login_before=days_ago(100),
    )
    db.add(found)
    db.flush()
    signed_in(db, account, 1, untrusted_return_id=found.id)

    run(db)

    assert recorded(db, account) == days_ago(100)


def test_with_no_code_sign_in_on_record_it_is_left_alone(db):
    never, by_passkey = older(db), older(db)
    signed_in(db, by_passkey, 3, passkey_at=days_ago(3))

    assert run(db) == 0
    assert (recorded(db, never), recorded(db, by_passkey)) == (None, None)


def test_what_is_already_recorded_is_never_changed(db):
    account = create_account(db, "brand")
    account.last_code_login_at = days_ago(1)
    signed_in(db, account, 30)

    assert run(db) == 0
    assert recorded(db, account) == days_ago(1)


def test_a_login_that_lands_while_it_runs_is_kept(db):
    """The batch was read before the owner signed in, and written after."""
    account = older(db)
    signed_in(db, account, 30)
    read_as_waiting = [account.id]
    account.last_code_login_at = FIXED_NOW
    db.flush()

    assert _fill_batch(db, read_as_waiting) == 0
    db.expire_all()
    assert recorded(db, account) == FIXED_NOW


def test_it_goes_through_every_batch_past_those_it_cannot_fill_in(db):
    """An account left alone must not be read again for ever, nor stop the rest."""
    accounts = [older(db) for _ in range(5)]
    for account in accounts[1::2]:
        signed_in(db, account, 10)

    assert run(db, batch_size=1) == 2
    assert run(db, batch_size=1) == 0
    assert [recorded(db, a) is not None for a in accounts] == [
        False,
        True,
        False,
        True,
        False,
    ]
