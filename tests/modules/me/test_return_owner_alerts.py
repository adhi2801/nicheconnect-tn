"""The owner hears that a sign-in to their account was limited (AU1)."""

import uuid
from contextlib import nullcontext
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.clock import india_date
from app.core.config import settings
from app.modules.auth import return_service, service
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import HOLDS_LIFT_AFTER, AccountReturn
from app.modules.me import return_team_alert_jobs
from app.modules.me.return_owner_alerts import ENDING, LIMITED, OwnerAlertRun, tell_owners
from app.modules.notifications.models import Notification
from app.modules.notifications.preference_models import URGENT_TYPES
from tests.modules.me import test_team_api as team

NOTICES = "/api/v1/notifications"
A_WEEK_BEFORE = HOLDS_LIFT_AFTER - timedelta(days=7)


@pytest.fixture(autouse=True)
def limiting(monkeypatch):
    monkeypatch.setattr(settings, "account_returns_enforce", True)


@pytest.fixture
def creator(db, clock):
    return team.make_creator(db, clock)


def run(db, clock) -> OwnerAlertRun:
    return tell_owners(lambda: nullcontext(db), clock.now)


def heard(db, user) -> list[tuple[str, dict]]:
    rows = db.scalars(
        select(Notification)
        .where(
            Notification.account_id == user.account_id,
            Notification.notification_type.in_((LIMITED, ENDING)),
        )
        .order_by(Notification.created_at)
    )
    return [(row.notification_type, row.details) for row in rows]


def away(db, clock, user, days: int = 40) -> AccountReturn:
    """They sign in by code after this long: under 90 days, some limits lift
    by themselves; from 90, none do."""
    account = db.get_one(Account, user.account_id)
    account.last_code_login_at = clock.now - timedelta(days=days)
    opened = return_service.on_code_sign_in(db, account, clock.now, pass_shown=None)
    db.commit()
    return db.get_one(AccountReturn, opened)


def test_the_owner_is_told_at_once_and_once(db, clock, creator):
    away(db, clock, creator)

    assert run(db, clock) == OwnerAlertRun(told=1)
    assert run(db, clock) == OwnerAlertRun()

    assert heard(db, creator) == [(LIMITED, {})]


def test_the_five_minute_job_tells_them(db, clock, creator, monkeypatch):
    monkeypatch.setattr(return_team_alert_jobs, "SessionLocal", lambda: nullcontext(db))
    away(db, clock, creator)

    return_team_alert_jobs.run_alerts(clock.now)

    assert heard(db, creator) == [(LIMITED, {})]


def test_the_sign_in_it_is_about_never_sees_it(client, db, clock, creator):
    found = away(db, clock, creator)
    run(db, clock)
    limited = service.issue_session(
        db,
        db.get_one(Account, creator.account_id),
        uuid.uuid4(),
        clock.now,
        untrusted_return_id=found.id,
    )
    db.commit()

    def kinds(headers) -> list[str]:
        body = client.get(NOTICES, headers=headers).json()
        return [item["notification_type"] for item in body["items"]]

    assert LIMITED in kinds(creator.headers)
    assert LIMITED not in kinds({"Authorization": f"Bearer {limited.access_token}"})


def test_they_are_warned_a_week_before_the_limits_lift(db, clock, creator):
    found = away(db, clock, creator)
    run(db, clock)
    clock.advance(A_WEEK_BEFORE - timedelta(minutes=1))
    assert run(db, clock) == OwnerAlertRun()

    clock.advance(timedelta(minutes=1))
    run(db, clock)

    day = india_date(found.holds_lift_at).isoformat()
    assert heard(db, creator)[1:] == [(ENDING, {"ends_on": day})]


@pytest.mark.parametrize("answer", ["closed", "locked", "too late"])
def test_a_day_that_no_longer_comes_is_not_warned_of(db, clock, creator, answer):
    found = away(db, clock, creator)
    run(db, clock)
    if answer == "closed":
        found.closed_at, found.closed_by = clock.now, "passkey"
    elif answer == "locked":
        found.locked_at = clock.now
    db.commit()
    clock.advance(HOLDS_LIFT_AFTER if answer == "too late" else A_WEEK_BEFORE)

    assert run(db, clock) == OwnerAlertRun(settled=1)
    assert [kind for kind, _ in heard(db, creator)] == [LIMITED]


def test_one_settled_before_the_job_ran_worries_nobody(db, clock, creator):
    found = away(db, clock, creator)
    found.closed_at, found.closed_by = clock.now, "passkey"
    db.commit()

    assert run(db, clock).told == 0
    assert heard(db, creator) == []


def test_where_nothing_lifts_by_waiting_there_is_no_day_to_warn_of(db, clock, creator):
    away(db, clock, creator, days=200)
    run(db, clock)
    clock.advance(HOLDS_LIFT_AFTER)

    assert run(db, clock) == OwnerAlertRun()
    assert heard(db, creator) == [(LIMITED, {})]


def test_nobody_can_mute_them():
    assert {LIMITED, ENDING} <= set(URGENT_TYPES)
