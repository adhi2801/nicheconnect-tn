"""Turning alerts on at the same moment as something else (E1, D-254).

Real committed connections, with the moment between the insert and the trim
held open, so the bad ordering happens on every run (testing.md section 4).
"""

import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import delete, select

from app.core.config import settings
from app.db.session import SessionLocal
from app.modules.auth import push_service
from app.modules.auth import service as login
from app.modules.auth.models.account import Account
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.push_subscription import (
    MAX_SUBSCRIPTIONS_PER_ACCOUNT,
    PushSubscription,
)
from tests.factories import create_account, unique_test_phone
from tests.modules.conftest import CONCURRENCY_NOW
from tests.web_push_browser import CONTACT, PUSH_KEY, a_subscription

THREADS = 4
SignedIn = tuple[uuid.UUID, uuid.UUID]


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setattr(settings, "web_push_private_key", SecretStr(PUSH_KEY))
    monkeypatch.setattr(settings, "web_push_contact", CONTACT)


@pytest.fixture
def people() -> Iterator[list[SignedIn]]:
    """Two committed accounts, each signed in: (account, session)."""
    made = []
    with SessionLocal() as session:
        for _ in range(2):
            account = create_account(session, "creator", phone=unique_test_phone())
            family = uuid.uuid4()
            login.issue_session(session, account, family, CONCURRENCY_NOW)
            made.append((account.id, family))
        session.commit()
    ids = [account_id for account_id, _ in made]
    try:
        yield made
    finally:
        with SessionLocal() as session:
            for table in (PushSubscription, AuthSession):
                session.execute(delete(table).where(table.account_id.in_(ids)))
            session.execute(delete(Account).where(Account.id.in_(ids)))
            session.commit()


@pytest.fixture
def inserted(monkeypatch) -> threading.Event:
    """Hold the moment between the insert and the trim; set once it is reached."""
    reached = threading.Event()
    trim = push_service._keep_most_recent

    def held(db, account_id):
        reached.set()
        time.sleep(0.3)
        trim(db, account_id)

    monkeypatch.setattr(push_service, "_keep_most_recent", held)
    return reached


def turn_on(who: SignedIn, body: dict, n: int = 0) -> None:
    with SessionLocal() as session:
        push_service.turn_on(
            session,
            *who,
            browser=body["browser"],
            endpoint=body["endpoint"],
            **body["keys"],
            now=CONCURRENCY_NOW + timedelta(seconds=n),
        )


def together(*jobs: Callable[[], None]) -> list[BaseException]:
    errors: list[BaseException] = []
    barrier = threading.Barrier(len(jobs))

    def run(job: Callable[[], None]) -> None:
        barrier.wait()
        try:
            job()
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(job,)) for job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    assert not any(thread.is_alive() for thread in threads)
    return errors


def rows_of(account_id: uuid.UUID) -> list[PushSubscription]:
    with SessionLocal() as session:
        return push_service.browsers_of(session, account_id)


def test_browsers_turned_on_at_once_leave_exactly_the_cap(people, inserted):
    who = people[0]
    with SessionLocal() as session:
        for n in range(MAX_SUBSCRIPTIONS_PER_ACCOUNT - 1):
            session.add(
                PushSubscription(
                    account_id=who[0],
                    browser="edge",
                    endpoint=f"https://push.example/{uuid.uuid4().hex}",
                    public_key=b"k" * 65,
                    auth_secret=b"a" * 16,
                    session_id=who[1],
                    last_seen_at=CONCURRENCY_NOW - timedelta(days=1, minutes=n),
                )
            )
        session.commit()

    errors = together(
        *[
            lambda n=n: turn_on(who, a_subscription(browser="safari"), n)
            for n in range(THREADS)
        ]
    )

    assert errors == []
    rows = rows_of(who[0])
    assert len(rows) == MAX_SUBSCRIPTIONS_PER_ACCOUNT
    assert [row.browser for row in rows].count("safari") == THREADS


def test_one_browser_two_people_turn_on_at_once_has_one_owner(people, inserted):
    body = a_subscription()

    errors = together(lambda: turn_on(people[0], body), lambda: turn_on(people[1], body))

    assert errors == []
    with SessionLocal() as session:
        owners = session.scalars(
            select(PushSubscription.account_id).where(
                PushSubscription.endpoint == body["endpoint"]
            )
        ).all()
    assert len(owners) == 1
    assert owners[0] in {people[0][0], people[1][0]}


def test_a_session_ended_while_turning_on_leaves_no_browser(people, inserted):
    who = people[0]

    def end_the_session() -> None:
        assert inserted.wait(timeout=10)
        with SessionLocal() as session:
            login.end_sessions(session, who[0], CONCURRENCY_NOW, family_id=who[1])
            session.commit()

    errors = together(lambda: turn_on(who, a_subscription()), end_the_session)

    assert errors == []
    assert rows_of(who[0]) == []


def test_turning_on_waits_for_a_session_being_ended_and_is_refused(people):
    """The other order: the logout holds the account first."""
    who = people[0]
    locked = threading.Event()

    def end_the_session() -> None:
        with SessionLocal() as session:
            login.end_sessions(session, who[0], CONCURRENCY_NOW, family_id=who[1])
            locked.set()
            time.sleep(0.3)
            session.commit()

    def turn_on_after() -> None:
        assert locked.wait(timeout=10)
        turn_on(who, a_subscription())

    errors = together(end_the_session, turn_on_after)

    assert [type(error).__name__ for error in errors] == ["InvalidToken"]
    assert rows_of(who[0]) == []
