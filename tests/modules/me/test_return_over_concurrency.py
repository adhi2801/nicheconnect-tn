"""Two things at once about a limited sign-in (AU1). Real committed connections."""

import threading
import time
import uuid
from datetime import timedelta

from sqlalchemy import delete, select, text

from app.db.session import SessionLocal
from app.modules.auth import recovery_codes, return_lock, return_service
from app.modules.auth.exceptions import NothingToLock, SessionNotFound
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn, AccountReturnAlert
from app.modules.auth.models.recovery_code import RecoveryCode
from app.modules.me import (
    account_deletion_service,
    return_owner_alerts,
    return_team_alerts,
)
from app.modules.notifications.models import Notification
from tests.modules.conftest import CONCURRENCY_NOW as NOW
from tests.modules.me.test_vouch_concurrency import NEW, OLD, account_id  # noqa: F401


def at_once(*works) -> list[object]:
    """What each returned or raised, started together."""
    barrier = threading.Barrier(len(works))
    out: list[object] = [None] * len(works)

    def run(place, work) -> None:
        barrier.wait()
        try:
            out[place] = work()
        except Exception as raised:
            out[place] = type(raised)

    threads = [threading.Thread(target=run, args=w) for w in enumerate(works)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return out


def forget(account_id: uuid.UUID) -> None:  # noqa: F811
    with SessionLocal() as db:
        for model in (RecoveryCode, Notification):
            db.execute(delete(model).where(model.account_id == account_id))
        db.commit()


def test_telling_the_owner_and_deleting_the_account_never_deadlock(
    account_id,  # noqa: F811
    monkeypatch,
):
    with SessionLocal() as db:
        found = return_service.open_return(db, account_id)
        assert found is not None
        return_service._owner_is_told(db, found.id, "opened", NOW, NOW)
        account = db.get_one(Account, account_id)
        account.deletion_requested_at = NOW - timedelta(days=31)
        account.deletion_takes_effect_at = NOW - timedelta(days=1)
        db.commit()
    say = return_owner_alerts._what_to_say

    def slowly(*args):
        time.sleep(0.8)
        return say(*args)

    monkeypatch.setattr(return_owner_alerts, "_what_to_say", slowly)

    def erase():
        time.sleep(0.3)
        with SessionLocal() as db:
            return account_deletion_service.erase(db, account_id, NOW)

    try:
        told, erased = at_once(
            lambda: return_owner_alerts.tell_owners(SessionLocal, NOW).told, erase
        )
        assert (told, erased) == (1, "erased")
    finally:
        forget(account_id)


def test_one_whose_account_is_busy_is_passed_over_and_not_held(account_id):  # noqa: F811
    with SessionLocal() as db:
        found = return_service.open_return(db, account_id)
        assert found is not None
        return_service._owner_is_told(db, found.id, "opened", NOW, NOW)
        db.commit()
    waiting = (
        select(AccountReturnAlert.id)
        .join(AccountReturn, AccountReturn.id == AccountReturnAlert.return_id)
        .where(AccountReturn.account_id == account_id)
        .where(AccountReturnAlert.channel == "account")
    )
    try:
        with SessionLocal() as busy, SessionLocal() as job, SessionLocal() as other:
            busy.scalars(
                select(Account).where(Account.id == account_id).with_for_update()
            ).one()
            job.execute(text("SET LOCAL statement_timeout = '3s'"))
            assert return_team_alerts.take_one(job, "account", NOW) is None
            # Whoever holds the account can still take its alert.
            free = waiting.with_for_update(of=AccountReturnAlert, skip_locked=True)
            assert len(other.scalars(free).all()) == 1
        with SessionLocal() as job, SessionLocal() as second:
            taken = return_team_alerts.take_one(job, "account", NOW)
            assert taken is not None
            assert taken[1].account_id == account_id
            second.execute(text("SET LOCAL statement_timeout = '3s'"))
            assert return_team_alerts.take_one(second, "account", NOW) is None
    finally:
        forget(account_id)


def test_an_alert_another_run_holds_is_passed_over(account_id):  # noqa: F811
    """Even one whose account is free: waiting for it would stall every run."""
    with SessionLocal() as db:
        found = return_service.open_return(db, account_id)
        assert found is not None
        return_service._owner_is_told(db, found.id, "opened", NOW, NOW)
        db.commit()
        return_id = found.id
    try:
        with SessionLocal() as holder, SessionLocal() as job:
            holder.scalars(
                select(AccountReturnAlert)
                .where(AccountReturnAlert.return_id == return_id)
                .with_for_update()
            ).all()
            job.execute(text("SET LOCAL statement_timeout = '3s'"))
            assert return_team_alerts.take_one(job, "account", NOW) is None
    finally:
        forget(account_id)


def test_a_code_and_a_lock_at_once_never_both_win(account_id, monkeypatch):  # noqa: F811
    with SessionLocal() as db:
        codes = recovery_codes.make_set(db, account_id, NOW - timedelta(days=1))
        db.commit()
    look = return_service.open_return

    def slowly(*args):
        found = look(*args)
        time.sleep(0.3)
        return found

    monkeypatch.setattr(return_service, "open_return", slowly)

    def use():
        with SessionLocal() as db:
            recovery_codes.confirm(db, account_id, NEW, codes[0], NOW)
            time.sleep(0.3)
            db.commit()
            return "in"

    def lock():
        with SessionLocal() as db:
            return_lock.lock_from_session(db, account_id, OLD, NOW)
            return "locked"

    try:
        assert at_once(use, lock) in (["in", NothingToLock], [SessionNotFound, "locked"])
        with SessionLocal() as db:
            found = db.scalars(
                select(AccountReturn).where(AccountReturn.account_id == account_id)
            ).one()
            assert (found.closed_at is None) != (found.locked_at is None)
    finally:
        forget(account_id)
