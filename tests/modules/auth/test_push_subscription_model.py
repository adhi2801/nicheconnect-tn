"""The push_subscription table holds its own rules (E1, D-254).

Each forbidden row is written past the code, and the database refuses it.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError

from tests.factories import FIXED_NOW, create_account

INSERT = (
    "INSERT INTO push_subscription"
    " (account_id, browser, endpoint, public_key, auth_secret, session_id, last_seen_at)"
    " VALUES (:account_id, :browser, :endpoint, :public_key, :auth, :session, :seen)"
)


def row(account_id, **overrides) -> dict:
    values = {
        "account_id": account_id,
        "browser": "chrome",
        "endpoint": f"https://fcm.googleapis.com/fcm/send/{uuid.uuid4().hex}",
        "public_key": b"\x04" * 65,
        "auth": b"a" * 16,
        "session": uuid.uuid4(),
        "seen": FIXED_NOW,
    }
    values.update(overrides)
    return values


def refused(db, values: dict, constraint: str) -> None:
    with pytest.raises(IntegrityError) as exc_info, db.begin_nested():
        db.execute(text(INSERT), values)
    assert constraint in str(exc_info.value)


@pytest.fixture
def account_id(db):
    return create_account(db, "creator").id


def test_a_well_formed_row_is_kept(db, account_id):
    db.execute(text(INSERT), row(account_id))


@pytest.mark.parametrize("browser", ["opera", "", "Chrome"])
def test_an_unknown_browser_is_refused(db, account_id, browser):
    refused(db, row(account_id, browser=browser), "browser_allowed")


@pytest.mark.parametrize("endpoint", ["http://fcm.googleapis.com/a", "", "file:///a"])
def test_an_address_not_over_https_is_refused(db, account_id, endpoint):
    refused(db, row(account_id, endpoint=endpoint), "endpoint_https")


def test_an_address_past_the_column_is_refused(db, account_id):
    with pytest.raises(DataError), db.begin_nested():
        db.execute(text(INSERT), row(account_id, endpoint="https://" + "x" * 2041))


@pytest.mark.parametrize("length", [0, 64, 66])
def test_a_key_of_the_wrong_length_is_refused(db, account_id, length):
    refused(db, row(account_id, public_key=b"k" * length), "public_key_length")


@pytest.mark.parametrize("length", [0, 15, 17])
def test_a_secret_of_the_wrong_length_is_refused(db, account_id, length):
    refused(db, row(account_id, auth=b"s" * length), "auth_secret_length")


def test_one_browser_has_one_owner(db, account_id):
    first = row(account_id)
    db.execute(text(INSERT), first)
    other = create_account(db, "brand").id

    refused(db, row(other, endpoint=first["endpoint"]), "uq_push_subscription_endpoint")


def test_a_browser_needs_a_real_account(db):
    refused(db, row(uuid.uuid4()), "fk_push_subscription_account_id_account")


def test_a_deleted_account_takes_its_browsers_with_it(db, account_id):
    db.execute(text(INSERT), row(account_id))

    db.execute(text("DELETE FROM account WHERE id = :id"), {"id": account_id})

    left = db.execute(
        text("SELECT count(*) FROM push_subscription WHERE account_id = :id"),
        {"id": account_id},
    ).scalar_one()
    assert left == 0
