"""The database's own rules for returns and their alerts (AU1), broken with raw SQL."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.factories import FIXED_NOW, build_auth_session, create_account

LATER = FIXED_NOW + timedelta(days=1)


def open_return(db, account_id, **overrides: object) -> uuid.UUID:
    values: dict[str, object] = {
        "account_id": account_id,
        "trigger": "code_gap",
        "band": "stranger_unlawful",
        "opened_at": FIXED_NOW,
        "last_code_login_before": FIXED_NOW - timedelta(days=40),
        "holds_lift_at": FIXED_NOW + timedelta(days=30),
        "locked_at": None,
        "lock_token_hash": None,
        "closed_at": None,
        "closed_by": None,
        **overrides,
    }
    return db.execute(
        text(
            "INSERT INTO account_return (account_id, trigger, band, opened_at, "
            "last_code_login_before, holds_lift_at, locked_at, "
            "lock_token_hash, closed_at, closed_by) VALUES (:account_id, :trigger, "
            ":band, :opened_at, :last_code_login_before, :holds_lift_at, "
            ":locked_at, :lock_token_hash, :closed_at, :closed_by) RETURNING id"
        ),
        values,
    ).scalar_one()


def add_alert(db, return_id, **overrides: object) -> None:
    db.execute(
        text(
            "INSERT INTO account_return_alert (return_id, channel, device_token_id, "
            "kind, due_at, sent_at, failed_at) VALUES (:return_id, :channel, "
            ":device_token_id, :kind, :due_at, :sent_at, :failed_at)"
        ),
        {
            "return_id": return_id,
            "channel": "push",
            "device_token_id": None,
            "kind": "opened",
            "due_at": FIXED_NOW,
            "sent_at": None,
            "failed_at": None,
            **overrides,
        },
    )


def add_phone(db, account_id) -> uuid.UUID:
    return db.execute(
        text(
            "INSERT INTO device_token (account_id, platform, token, last_seen_at) "
            "VALUES (:account_id, 'android', :token, :now) RETURNING id"
        ),
        {"account_id": account_id, "token": uuid.uuid4().hex * 2, "now": FIXED_NOW},
    ).scalar_one()


def test_good_rows_are_kept(db):
    account = create_account(db, "creator")
    first = open_return(db, account.id, closed_at=LATER, closed_by="passkey")
    second = open_return(
        db,
        account.id,
        trigger="passkey_reset",
        band="stranger_possible",
        opened_at=LATER,
        holds_lift_at=None,
        locked_at=LATER,
        lock_token_hash="a" * 64,
    )
    add_alert(db, first, sent_at=LATER)
    add_alert(db, second, device_token_id=add_phone(db, account.id))
    add_alert(db, second, channel="email", kind="day23")


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"trigger": "a_guess"}, "trigger_allowed"),
        ({"band": "probably_fine"}, "band_allowed"),
        ({"closed_at": LATER, "closed_by": "waiting"}, "closed_by_allowed"),
        ({"closed_at": LATER}, "closed_says_how"),
        ({"closed_by": "vouch"}, "closed_says_how"),
        (
            {"closed_at": FIXED_NOW - timedelta(seconds=1), "closed_by": "vouch"},
            "closed_after_opened",
        ),
        ({"band": "stranger_possible"}, "holds_lift_only_where_unlawful"),
        ({"holds_lift_at": None}, "holds_lift_only_where_unlawful"),
        ({"holds_lift_at": FIXED_NOW}, "holds_lift_after_opened"),
        ({"last_code_login_before": LATER}, "last_login_before_opened"),
        ({"locked_at": FIXED_NOW - timedelta(seconds=1)}, "locked_after_opened"),
        ({"lock_token_hash": "not a hash"}, "lock_token_hash_format"),
    ],
)
def test_a_wrong_return_is_refused(db, overrides, constraint):
    account = create_account(db, "creator")

    with pytest.raises(IntegrityError, match=f"ck_account_return_{constraint}"):
        open_return(db, account.id, **overrides)


def test_only_one_return_is_open_per_account(db):
    account = create_account(db, "creator")
    open_return(db, account.id)

    with pytest.raises(IntegrityError, match="uq_account_return_open"):
        open_return(db, account.id)


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"channel": "sms"}, "ck_account_return_alert_channel_allowed"),
        ({"kind": "advert"}, "ck_account_return_alert_kind_allowed"),
        (
            {"sent_at": LATER, "failed_at": LATER},
            "ck_account_return_alert_sent_or_failed_not_both",
        ),
    ],
)
def test_a_wrong_alert_is_refused(db, overrides, constraint):
    return_id = open_return(db, create_account(db, "creator").id)

    with pytest.raises(IntegrityError, match=constraint):
        add_alert(db, return_id, **overrides)


def test_an_email_alert_names_no_phone(db):
    account = create_account(db, "creator")
    phone = add_phone(db, account.id)
    return_id = open_return(db, account.id)

    with pytest.raises(IntegrityError, match="device_only_for_push"):
        add_alert(db, return_id, channel="email", device_token_id=phone)


def test_nobody_is_alerted_twice_about_the_same_thing(db):
    return_id = open_return(db, create_account(db, "brand").id)
    add_alert(db, return_id, channel="email")

    with pytest.raises(IntegrityError, match="uq_account_return_alert_once"):
        add_alert(db, return_id, channel="email")


def test_a_limited_session_ends_with_its_return_and_never_becomes_trusted(db):
    """NULL means trusted, so deleting a return must not clear the column."""
    account = create_account(db, "creator")
    return_id = open_return(db, account.id)
    limited = build_auth_session(db, account_id=account.id, untrusted_return_id=return_id)
    trusted = build_auth_session(db, account_id=account.id)
    db.add_all([limited, trusted])
    db.flush()

    db.execute(text("DELETE FROM account_return WHERE id = :id"), {"id": return_id})

    left = db.scalars(
        text("SELECT id FROM auth_session WHERE account_id = :id"), {"id": account.id}
    ).all()
    assert left == [trusted.id]


def test_a_return_and_its_alerts_go_with_the_account(db):
    account = create_account(db, "creator")
    return_id = open_return(db, account.id)
    add_alert(db, return_id)

    db.execute(text("DELETE FROM account WHERE id = :id"), {"id": account.id})

    assert (
        db.scalar(
            text("SELECT count(*) FROM account_return_alert WHERE return_id = :id"),
            {"id": return_id},
        )
        == 0
    )


@pytest.mark.parametrize("failures", [-1, 4])
def test_the_wrong_numbers_kept_are_none_to_three(db, failures):
    session = build_auth_session(db, account_id=create_account(db, "creator").id)
    db.add(session)
    db.flush()

    with pytest.raises(IntegrityError, match="ck_auth_session_vouch_failures_range"):
        db.execute(
            text("UPDATE auth_session SET vouch_failures = :n WHERE id = :id"),
            {"n": failures, "id": session.id},
        )
