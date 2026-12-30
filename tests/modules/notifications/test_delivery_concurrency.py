"""An alert in flight while its owner logs out, and a job with nothing to do
(E1, D-254).

Real committed connections: the push service answers only after the other
connection has done its work, so the ordering is the bad one on every run.
"""

import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import timedelta

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import delete, select, update

from app.core import web_push
from app.core.config import settings
from app.db.session import SessionLocal
from app.modules.auth import push_service
from app.modules.auth import service as login
from app.modules.auth.models.account import Account
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.push_subscription import PushSubscription
from app.modules.notifications import delivery_jobs, delivery_service
from app.modules.notifications.delivery_models import NotificationDelivery
from app.modules.notifications.models import Notification
from tests.factories import create_account, unique_test_phone
from tests.modules.conftest import CONCURRENCY_NOW
from tests.query_counts import count_queries
from tests.web_push_browser import CONTACT, PUSH_KEY, a_subscription

SIGNER = web_push.signer(PUSH_KEY, CONTACT)


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setattr(settings, "web_push_private_key", SecretStr(PUSH_KEY))
    monkeypatch.setattr(settings, "web_push_contact", CONTACT)


class Person:
    def __init__(self) -> None:
        self.session = uuid.uuid4()
        with SessionLocal() as db:
            account = create_account(db, "creator", phone=unique_test_phone())
            login.issue_session(db, account, self.session, CONCURRENCY_NOW)
            self.id = account.id
            db.commit()

    def turn_on(self, body: dict) -> None:
        with SessionLocal() as db:
            push_service.turn_on(
                db,
                self.id,
                self.session,
                browser=body["browser"],
                endpoint=body["endpoint"],
                **body["keys"],
                now=CONCURRENCY_NOW,
            )

    def log_out(self) -> None:
        with SessionLocal() as db:
            login.end_sessions(db, self.id, CONCURRENCY_NOW, family_id=self.session)
            db.commit()

    def told(self) -> uuid.UUID:
        with SessionLocal() as db:
            notice = Notification(
                account_id=self.id,
                notification_type="session_ended",
                created_at=CONCURRENCY_NOW,
            )
            db.add(notice)
            db.commit()
            return notice.id


@pytest.fixture
def person() -> Iterator[Person]:
    someone = Person()
    try:
        yield someone
    finally:
        with SessionLocal() as db:
            for table in (Notification, PushSubscription, AuthSession):
                db.execute(delete(table).where(table.account_id == someone.id))
            db.execute(delete(Account).where(Account.id == someone.id))
            db.commit()


def run(answer: int, meanwhile: Callable[[], None], ours: str) -> None:
    """One run; `meanwhile` happens while our browser's push service is answering."""

    def service(request: httpx2.Request) -> httpx2.Response:
        if str(request.url) != ours:
            return httpx2.Response(201)
        meanwhile()
        return httpx2.Response(answer)

    client = httpx2.Client(transport=httpx2.MockTransport(service))
    with SessionLocal() as db:
        delivery_service.run(
            db, client, SIGNER, lambda: CONCURRENCY_NOW + timedelta(seconds=1)
        )


def row_of(notice_id: uuid.UUID) -> NotificationDelivery | None:
    with SessionLocal() as db:
        return db.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.notification_id == notice_id
            )
        ).first()


@pytest.mark.parametrize(("answer", "state"), [(201, "sent"), (503, "waiting")])
def test_logging_out_while_an_alert_is_sent(person, answer, state):
    """Nothing is locked while the service answers, so the logout never waits;
    what was sent is recorded, and nothing more goes to that browser."""
    body = a_subscription()
    person.turn_on(body)
    notice_id = person.told()

    run(answer, person.log_out, body["endpoint"])

    row = row_of(notice_id)
    assert row is not None
    assert (row.state, row.subscription_id) == (state, None)
    with SessionLocal() as db:
        assert push_service.browsers_of(db, person.id) == []

    calls = []
    run(201, lambda: calls.append(1), body["endpoint"])
    assert calls == []
    after = row_of(notice_id)
    assert after is not None
    assert after.state == ("dropped" if state == "waiting" else "sent")


def test_a_browser_renewed_while_its_old_address_died_is_kept(person):
    """Turned on again under the same row's address change: only what the
    service said is gone is forgotten."""
    old, new = a_subscription(), a_subscription()
    person.turn_on(old)
    person.told()

    def renew() -> None:
        with SessionLocal() as db:
            row = db.scalars(
                select(PushSubscription).where(
                    PushSubscription.endpoint == old["endpoint"]
                )
            ).one()
            row.endpoint = new["endpoint"]
            db.commit()

    run(410, renew, old["endpoint"])

    with SessionLocal() as db:
        kept = push_service.browsers_of(db, person.id)
    assert [row.endpoint for row in kept] == [new["endpoint"]]


def test_logging_out_as_a_gone_browser_is_forgotten_never_deadlocks(person, monkeypatch):
    """Both take the browser, then what was sent to it. The other way round,
    the logout could fail and leave the person signed in."""
    body = a_subscription()
    person.turn_on(body)
    notice_id = person.told()
    settling = threading.Event()
    settle = delivery_service._settle

    def slowly(row, *rest) -> None:
        settle(row, *rest)
        settling.set()
        time.sleep(0.5)

    monkeypatch.setattr(delivery_service, "_settle", slowly)
    failed: list[BaseException] = []

    def log_out() -> None:
        settling.wait(10)
        try:
            person.log_out()
        except BaseException as error:
            failed.append(error)

    other = threading.Thread(target=log_out)
    other.start()
    run(410, lambda: None, body["endpoint"])
    other.join(20)

    assert failed == []
    row = row_of(notice_id)
    assert row is not None
    assert (row.state, row.reason) == ("failed", "browser_gone")
    with SessionLocal() as db:
        live = select(AuthSession.id).where(
            AuthSession.account_id == person.id, AuthSession.revoked_at.is_(None)
        )
        assert db.scalars(live).all() == []


def test_a_logout_while_alerts_are_planned_fails_neither(person, monkeypatch, caplog):
    body = a_subscription()
    person.turn_on(body)
    person.told()
    get_many = delivery_service.preference_service.get_many
    failed: list[BaseException] = []
    others: list[threading.Thread] = []

    def log_out() -> None:
        try:
            person.log_out()
        except BaseException as error:
            failed.append(error)

    def meanwhile(*given):
        others.append(threading.Thread(target=log_out))
        others[0].start()
        others[0].join(0.5)  # it waits for the plan, or would be done by now
        return get_many(*given)

    monkeypatch.setattr(delivery_service.preference_service, "get_many", meanwhile)

    run(201, lambda: None, body["endpoint"])
    others[0].join(20)

    assert failed == []
    assert "alerts.plan_failed" not in caplog.text
    assert "alerts.one_failed" not in caplog.text


def test_a_browser_a_new_login_just_turned_on_is_not_forgotten(person):
    """The old login ran out; the person signs in again as we tidy."""
    body = a_subscription()
    person.turn_on(body)
    with SessionLocal() as db:
        db.execute(
            update(AuthSession)
            .where(AuthSession.account_id == person.id)
            .values(expires_at=CONCURRENCY_NOW - timedelta(seconds=1))
        )
        db.commit()
    renewed = uuid.uuid4()
    turned_on = threading.Event()

    def sign_in_again() -> None:
        with SessionLocal() as db:
            login.issue_session(
                db, db.get_one(Account, person.id), renewed, CONCURRENCY_NOW
            )
            db.execute(
                update(PushSubscription)
                .where(PushSubscription.endpoint == body["endpoint"])
                .values(session_id=renewed)
            )
            turned_on.set()  # held, not committed yet
            time.sleep(0.4)
            db.commit()

    other = threading.Thread(target=sign_in_again)
    other.start()
    turned_on.wait(10)
    with SessionLocal() as db:
        push_service.forget_expired(db, CONCURRENCY_NOW)
    other.join(20)

    with SessionLocal() as db:
        [kept] = push_service.browsers_of(db, person.id)
        assert kept.session_id == renewed
        assert push_service.forget_expired(db, CONCURRENCY_NOW) == 0
        assert len(push_service.browsers_of(db, person.id)) == 1


def test_the_browser_is_locked_before_what_was_sent_to_it(person):
    """The order a logout takes them in, in every step that locks both."""
    body = a_subscription()
    person.turn_on(body)
    person.told()
    with SessionLocal() as db, count_queries() as asked:
        subscription = push_service.browsers_of(db, person.id)[0].id
        delivery_service._put_off(db, subscription, {}, CONCURRENCY_NOW, lambda: 0.0)
    locks = [q for q in asked if "FOR UPDATE" in q]
    assert ["push_subscription" in q for q in locks] == [True, False]


def test_the_job_does_nothing_while_alerts_are_off(monkeypatch):
    monkeypatch.setattr(settings, "web_push_private_key", None)
    monkeypatch.setattr(delivery_jobs, "SessionLocal", None)  # would fail if used

    assert delivery_jobs.run_sending() is None
