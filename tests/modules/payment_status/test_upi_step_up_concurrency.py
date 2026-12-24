"""UPI ID writes at the same moment (item 82, D-107; D-246).

One code sent four times at once sets one UPI ID once.

A code works once. Four requests carrying the same code, started together
with every write held open a moment, must leave exactly one change and
three clean refusals: the phone's lock, taken before the code is read,
makes them go one at a time (testing.md section 4).

The rule on who may set an ID is checked again under the creator's lock: an
ID removed after the first check is no longer the one in effect. Real
committed connections.
"""

import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta

import pytest
from sqlalchemy import delete, select

from app.core.config import settings
from app.db.session import SessionLocal
from app.modules.auth import step_up_service
from app.modules.auth.exceptions import LoginTooRecent, StepUpCodeInvalid
from app.modules.auth.models.account import Account
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.creator import Creator
from app.modules.auth.models.step_up_challenge import StepUpChallenge
from app.modules.notifications.models import Notification
from app.modules.payment_status import upi_service
from app.modules.payment_status.upi_change_models import CreatorUpiChange
from app.modules.payment_status.upi_models import CreatorUpi
from tests.factories import (
    build_auth_session,
    build_creator,
    create_account,
    unique_test_phone,
)
from tests.modules.conftest import CONCURRENCY_NOW

THREADS = 4
NOTICE = "upi-2026-10"
UPI_ID = "race.meena@okaxis"


@dataclass(frozen=True)
class Asked:
    account_id: uuid.UUID
    creator_id: uuid.UUID
    code: str


@pytest.fixture
def asked(monkeypatch) -> Iterator[Asked]:
    """A committed creator who has asked for a code to set UPI_ID."""
    monkeypatch.setattr(settings, "upi_notice_version", NOTICE)
    with SessionLocal() as session:
        account = create_account(session, "creator", phone=unique_test_phone())
        creator = build_creator(
            session, handle=f"su{uuid.uuid4().hex[:12]}", account_id=account.id
        )
        session.add(creator)
        # An earlier login, so none in these tests is the account's first.
        long_ago = CONCURRENCY_NOW - timedelta(days=60)
        session.add(
            build_auth_session(
                session, account_id=account.id, created_at=long_ago, updated_at=long_ago
            )
        )
        session.commit()
        account_id, creator_id = account.id, creator.id
        code = step_up_service.request_code(
            session, account, "set_upi_id", UPI_ID, CONCURRENCY_NOW
        )
    assert code.pending is not None
    try:
        yield Asked(account_id, creator_id, code.pending.code)
    finally:
        with SessionLocal() as session:
            session.execute(
                delete(CreatorUpiChange).where(CreatorUpiChange.creator_id == creator_id)
            )
            session.execute(delete(CreatorUpi).where(CreatorUpi.creator_id == creator_id))
            session.execute(
                delete(AuthSession).where(AuthSession.account_id == account_id)
            )
            session.execute(
                delete(Notification).where(Notification.account_id == account_id)
            )
            session.execute(
                delete(StepUpChallenge).where(StepUpChallenge.account_id == account_id)
            )
            session.execute(delete(Creator).where(Creator.id == creator_id))
            session.execute(delete(Account).where(Account.id == account_id))
            session.commit()


def test_one_code_sent_four_times_at_once_sets_it_once(asked, slow_writes):
    barrier = threading.Barrier(THREADS)
    outcomes: list[str] = []
    errors: list[BaseException] = []

    def run() -> None:
        barrier.wait()
        try:
            with SessionLocal() as session:
                account = session.get_one(Account, asked.account_id)
                creator = session.get_one(Creator, asked.creator_id)
                upi_service.set_for_creator(
                    session,
                    account,
                    creator,
                    UPI_ID,
                    NOTICE,
                    asked.code,
                    CONCURRENCY_NOW - timedelta(days=8),
                    CONCURRENCY_NOW,
                )
            outcomes.append("set")
        except StepUpCodeInvalid:
            outcomes.append("refused")
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=run) for _ in range(THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert sorted(outcomes) == ["refused"] * (THREADS - 1) + ["set"]
    with SessionLocal() as session:
        pending = session.scalars(
            select(Notification).where(
                Notification.account_id == asked.account_id,
                Notification.notification_type == "upi_change_pending",
            )
        ).all()
        consumed = session.scalars(
            select(StepUpChallenge.consumed_at).where(
                StepUpChallenge.account_id == asked.account_id
            )
        ).all()
    assert len(pending) == 1
    assert consumed == [CONCURRENCY_NOW]


def id_in_effect(asked: Asked) -> None:
    with SessionLocal() as session:
        set_at = CONCURRENCY_NOW - timedelta(days=30)
        session.add(
            CreatorUpi(
                creator_id=asked.creator_id,
                upi_id=UPI_ID,
                consented_at=set_at,
                notice_version=NOTICE,
                created_at=set_at,
                updated_at=set_at,
            )
        )
        session.commit()


def remove(asked: Asked) -> None:
    with SessionLocal() as session:
        upi_service.remove_for_creator(
            session, session.get_one(Creator, asked.creator_id)
        )


def set_from_a_new_login(asked: Asked) -> None:
    with SessionLocal() as session:
        upi_service.set_for_creator(
            session,
            session.get_one(Account, asked.account_id),
            session.get_one(Creator, asked.creator_id),
            UPI_ID,
            NOTICE,
            asked.code,
            CONCURRENCY_NOW,
            CONCURRENCY_NOW,
        )


def left(asked: Asked) -> tuple[int, int, bool]:
    """How many IDs are in effect, how many wait, and whether the code was spent."""
    with SessionLocal() as session:
        return (
            len(
                session.scalars(
                    select(CreatorUpi).where(CreatorUpi.creator_id == asked.creator_id)
                ).all()
            ),
            len(
                session.scalars(
                    select(CreatorUpiChange).where(
                        CreatorUpiChange.creator_id == asked.creator_id
                    )
                ).all()
            ),
            session.scalars(
                select(StepUpChallenge.consumed_at).where(
                    StepUpChallenge.account_id == asked.account_id
                )
            ).one()
            is not None,
        )


def test_an_id_removed_after_the_first_check_is_refused_and_the_code_kept(
    asked, monkeypatch
):
    """The removal lands exactly between the check and the lock."""
    id_in_effect(asked)
    consume = step_up_service.consume

    def consume_then_removed(*args, **kwargs):
        consume(*args, **kwargs)
        remove(asked)

    monkeypatch.setattr(upi_service.step_ups, "consume", consume_then_removed)

    with pytest.raises(LoginTooRecent):
        set_from_a_new_login(asked)

    assert left(asked) == (0, 0, False)


def test_a_removal_waits_for_a_set_holding_the_creators_row(asked):
    """Without its lock, a removal could slip between a set's read and its write."""
    id_in_effect(asked)
    removed = threading.Event()

    def run() -> None:
        remove(asked)
        removed.set()

    with SessionLocal() as holder:
        holder.execute(
            select(Creator.id).where(Creator.id == asked.creator_id).with_for_update()
        )
        thread = threading.Thread(target=run)
        thread.start()
        waited = not removed.wait(timeout=0.5)
        holder.rollback()
    thread.join(timeout=10)

    assert waited
    assert removed.is_set()
    assert left(asked)[0] == 0


def test_a_removal_and_a_set_at_once_leave_the_owners_id_or_none(asked, slow_writes):
    id_in_effect(asked)
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def run(work) -> None:
        barrier.wait()
        try:
            work(asked)
        except LoginTooRecent:
            pass
        except BaseException as error:
            errors.append(error)

    threads = [
        threading.Thread(target=run, args=(work,))
        for work in (remove, set_from_a_new_login)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    # Whichever went first, the removal stands and nothing new is waiting.
    assert left(asked)[:2] == (0, 0)
