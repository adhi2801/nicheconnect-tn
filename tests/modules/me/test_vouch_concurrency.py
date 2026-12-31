"""Wrong numbers typed at once are each counted (AU1).

Real committed connections, started together, with the moment between
reading the count and keeping it held open (testing.md section 4).
"""

import threading
import time
import uuid
from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import delete, select

from app.db.session import SessionLocal
from app.modules.auth import (
    account_pass,
    return_link,
    return_lock,
    return_service,
    return_vouch,
    service,
)
from app.modules.auth.exceptions import (
    LockLinkInvalid,
    SessionNotFound,
    VouchNumberWrong,
    VouchRefused,
)
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from tests.factories import create_account, unique_test_phone
from tests.modules.conftest import CONCURRENCY_NOW

THREADS = 4
OLD, NEW = uuid.uuid4(), uuid.uuid4()


@pytest.fixture
def account_id() -> Iterator[uuid.UUID]:
    with SessionLocal() as db:
        account = create_account(db, "creator", phone=unique_test_phone())
        found = AccountReturn(
            account_id=account.id,
            trigger="code_gap",
            band="stranger_possible",
            opened_at=CONCURRENCY_NOW,
            last_code_login_before=CONCURRENCY_NOW - timedelta(days=100),
        )
        db.add(found)
        db.flush()
        service.issue_session(db, account, OLD, CONCURRENCY_NOW - timedelta(minutes=5))
        service.issue_session(
            db, account, NEW, CONCURRENCY_NOW, untrusted_return_id=found.id
        )
        db.commit()
        made = account.id
    try:
        yield made
    finally:
        with SessionLocal() as db:
            for model in (AuthSession, AccountReturn):
                db.execute(delete(model).where(model.account_id == made))
            db.execute(delete(Account).where(Account.id == made))
            db.commit()


def test_four_wrong_numbers_at_once_are_three_tries_and_an_ended_sign_in(
    account_id, monkeypatch
):
    count = return_vouch._count_wrong

    def held(db, target, now):
        time.sleep(0.3)
        count(db, target, now)

    monkeypatch.setattr(return_vouch, "_count_wrong", held)
    wrong = f"{(int(return_vouch.number_for(NEW)) + 1) % 100:02d}"
    barrier = threading.Barrier(THREADS)
    raised: list[type[BaseException]] = []

    def try_it() -> None:
        barrier.wait()
        try:
            with SessionLocal() as db:
                return_vouch.vouch(db, account_id, NEW, OLD, wrong, CONCURRENCY_NOW)
        except BaseException as exc:
            raised.append(type(exc))

    threads = [threading.Thread(target=try_it) for _ in range(THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(raised, key=str) == sorted(
        [VouchNumberWrong, VouchNumberWrong, VouchRefused, SessionNotFound], key=str
    )
    with SessionLocal() as db:
        ended = db.scalars(select(AuthSession).where(AuthSession.family_id == NEW)).one()
        assert (ended.vouch_failures, ended.revoked_at) == (3, CONCURRENCY_NOW)


def test_a_lock_that_arrives_as_the_owner_proves_themselves_locks_nothing(account_id):
    """The proof settles the return; a lock after it would limit the owner."""
    with SessionLocal() as db:
        found = return_service.open_return(db, account_id)
        assert found is not None
        link = return_link.link_for(found.id)
        found.lock_token_hash = return_link.hash_of(link)
        db.commit()
    raised: list[BaseException] = []

    def lock() -> None:
        try:
            with SessionLocal() as db:
                shown = account_pass.pass_for(account_id, CONCURRENCY_NOW)
                return_lock.lock_from_alert(db, link, shown, CONCURRENCY_NOW)
        except BaseException as exc:
            raised.append(exc)

    with SessionLocal() as db:
        service.lock_sessions_of(db, account_id)
        waiting = return_service.open_return(db, account_id)
        assert waiting is not None
        account = db.get_one(Account, account_id)
        return_service.close_as_owners(
            db, account, waiting, CONCURRENCY_NOW, closed_by="passkey"
        )
        thread = threading.Thread(target=lock)
        thread.start()
        thread.join(timeout=1)
        assert thread.is_alive(), raised  # waits for the proof
        db.commit()
    thread.join(timeout=30)

    assert [type(exc) for exc in raised] == [LockLinkInvalid]
    with SessionLocal() as db:
        settled = db.scalars(
            select(AccountReturn).where(AccountReturn.account_id == account_id)
        ).one()
        assert (settled.locked_at, settled.closed_by) == (None, "passkey")


def test_a_tap_that_arrives_as_the_owner_lifts_the_lock_locks_nothing(account_id):
    """The lift answers the alert; a tap that waited for it is too late."""
    with SessionLocal() as db:
        found = return_service.open_return(db, account_id)
        assert found is not None
        link = return_link.link_for(found.id)
        found.lock_token_hash = return_link.hash_of(link)
        found.locked_at = CONCURRENCY_NOW
        db.commit()
    raised: list[BaseException] = []

    def tap() -> None:
        try:
            with SessionLocal() as db:
                shown = account_pass.pass_for(account_id, CONCURRENCY_NOW)
                return_lock.lock_from_alert(db, link, shown, CONCURRENCY_NOW)
        except BaseException as exc:
            raised.append(exc)

    with SessionLocal() as db:
        service.lock_sessions_of(db, account_id)
        thread = threading.Thread(target=tap)
        thread.start()
        thread.join(timeout=1)
        assert thread.is_alive(), raised  # waits for the lift
        return_lock.unlock(db, account_id, OLD, CONCURRENCY_NOW)
    thread.join(timeout=30)

    assert [type(exc) for exc in raised] == [LockLinkInvalid]
    with SessionLocal() as db:
        found = return_service.open_return(db, account_id)
        assert found is not None
        assert found.locked_at is None
