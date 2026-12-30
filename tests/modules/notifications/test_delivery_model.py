"""The notification_delivery table holds its own rules (E1, D-254)."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.auth.models.push_subscription import PushSubscription
from app.modules.notifications.models import Notification
from tests.factories import FIXED_NOW, create_account

INSERT = (
    "INSERT INTO notification_delivery (notification_id, channel, subscription_id,"
    " state, urgent, collapse_key, send_at, tries, reason, sent_at)"
    " VALUES (:notice, :channel, :browser, :state, false, :key, :at, :tries,"
    " :reason, :sent_at)"
)


@pytest.fixture
def ids(db) -> dict:
    account_id = create_account(db, "creator").id
    notice = Notification(account_id=account_id, notification_type="note_added")
    browser = PushSubscription(
        account_id=account_id,
        browser="chrome",
        endpoint=f"https://fcm.googleapis.com/{uuid.uuid4().hex}",
        public_key=b"k" * 65,
        auth_secret=b"a" * 16,
        session_id=uuid.uuid4(),
        last_seen_at=FIXED_NOW,
    )
    db.add_all([notice, browser])
    db.flush()
    return {"notice": notice.id, "browser": browser.id}


def row(ids: dict, **overrides) -> dict:
    return {
        **ids,
        "channel": "push",
        "state": "waiting",
        "key": "digest",
        "at": FIXED_NOW,
        "tries": 0,
        "reason": None,
        "sent_at": None,
        **overrides,
    }


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"state": "sent", "sent_at": FIXED_NOW, "tries": 1},
        {"state": "failed", "reason": "tries_spent", "tries": 3},
        {"state": "dropped", "reason": "muted"},
    ],
)
def test_each_way_a_row_can_be_is_kept(db, ids, fields):
    db.execute(text(INSERT), row(ids, **fields))


@pytest.mark.parametrize(
    ("fields", "constraint"),
    [
        ({"channel": "sms"}, "channel_allowed"),
        ({"state": "lost"}, "state_allowed"),
        ({"tries": 4}, "tries_range"),
        ({"tries": -1}, "tries_range"),
        ({"state": "sent"}, "sent_has_time"),
        ({"sent_at": FIXED_NOW}, "sent_has_time"),
        ({"state": "failed"}, "unsent_has_reason"),
        ({"reason": "muted"}, "unsent_has_reason"),
        ({"state": "failed", "reason": "whatever"}, "reason_allowed"),
        ({"key": ""}, "collapse_key_not_empty"),
        ({"notice": uuid.uuid4()}, "fk_notification_delivery_notification_id"),
        ({"browser": uuid.uuid4()}, "fk_notification_delivery_subscription_id"),
    ],
)
def test_a_row_that_makes_no_sense_is_refused(db, ids, fields, constraint):
    with pytest.raises(IntegrityError) as error, db.begin_nested():
        db.execute(text(INSERT), row(ids, **fields))
    assert constraint in str(error.value)


def test_a_notice_is_planned_once_for_a_browser(db, ids):
    db.execute(text(INSERT), row(ids))
    with pytest.raises(IntegrityError) as error, db.begin_nested():
        db.execute(text(INSERT), row(ids))
    assert "uq_notification_delivery_notification_id" in str(error.value)


def test_a_browser_turned_off_leaves_the_record_and_a_notice_takes_it(db, ids):
    db.execute(text(INSERT), row(ids))
    count = text(
        "SELECT count(*) FROM notification_delivery"
        " WHERE notification_id = :notice AND subscription_id IS NULL"
    )

    db.execute(text("DELETE FROM push_subscription WHERE id = :browser"), ids)
    assert db.execute(count, ids).scalar_one() == 1

    db.execute(text("DELETE FROM notification WHERE id = :notice"), ids)
    assert db.execute(count, ids).scalar_one() == 0
