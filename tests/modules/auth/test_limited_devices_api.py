"""A limited session's phones are its own, and never the owner's (AU1).

The owner's phones are how they are told someone else signed in, so whoever
that is can neither take one over, unregister it, nor push it out.
"""

import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta

import pytest
from sqlalchemy import delete, select

from app.db.session import SessionLocal
from app.modules.auth import device_service, service
from app.modules.auth.exceptions import ContinuityRequired, DeviceNotFound
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.device_token import MAX_DEVICES_PER_ACCOUNT, DeviceToken
from tests.factories import create_account, unique_test_phone
from tests.modules.conftest import CONCURRENCY_NOW

URL = "/api/v1/me/devices"
LOGOUT_URL = "/api/v1/auth/logout"


def a_token() -> str:
    return f"fMEP{uuid.uuid4().hex}:APA91bH-{uuid.uuid4().hex}"


class Login:
    def __init__(self, db, account: Account, now: datetime, return_id=None) -> None:
        self.id = uuid.uuid4()
        made = service.issue_session(
            db, account, self.id, now, untrusted_return_id=return_id
        )
        db.commit()
        self.refresh = made.refresh_token
        self.headers = {"Authorization": f"Bearer {made.access_token}"}


def open_return(db, account: Account, now: datetime) -> AccountReturn:
    found = AccountReturn(
        account_id=account.id,
        trigger="code_gap",
        band="stranger_possible",
        opened_at=now,
        last_code_login_before=now - timedelta(days=120),
    )
    db.add(found)
    db.commit()
    return found


@pytest.fixture
def account(db) -> Account:
    return create_account(db, "creator", phone=unique_test_phone())


@pytest.fixture
def owner(db, clock, account) -> Login:
    return Login(db, account, clock.now)


@pytest.fixture
def back(db, clock, account) -> AccountReturn:
    return open_return(db, account, clock.now)


@pytest.fixture
def stranger(db, clock, account, owner, back) -> Login:
    return Login(db, account, clock.now, back.id)


@pytest.fixture
def second(db, clock, account, stranger, back) -> Login:
    """Another sign-in limited by the same return."""
    return Login(db, account, clock.now, back.id)


def phone_of(db, account, now, *, session_id, created_at=None, seen_at=None) -> str:
    token = a_token()
    db.add(
        DeviceToken(
            account_id=account.id,
            session_id=session_id,
            token=token,
            platform="android",
            app_version="1.0.0",
            last_seen_at=seen_at or now,
            created_at=created_at or now,
        )
    )
    db.commit()
    return token


def put(client, who: Login, token: str):
    return client.put(URL, json={"token": token, "platform": "ios"}, headers=who.headers)


def remove(client, who: Login, device_id):
    return client.delete(f"{URL}/{device_id}", headers=who.headers)


def row(db, token: str) -> DeviceToken | None:
    db.expire_all()
    return db.scalars(select(DeviceToken).where(DeviceToken.token == token)).first()


def tokens(db, account) -> set[str]:
    return set(
        db.scalars(select(DeviceToken.token).where(DeviceToken.account_id == account.id))
    )


# --- registering -------------------------------------------------------------------------


def test_it_registers_and_refreshes_a_phone_of_its_own(client, db, stranger):
    token = a_token()

    first, again = put(client, stranger, token), put(client, stranger, token)

    assert (first.status_code, again.status_code) == (200, 200), first.text
    assert again.json()["id"] == first.json()["id"]
    assert row(db, token).session_id == stranger.id


@pytest.mark.parametrize("registered", ["by_a_session", "before_sessions_were_named"])
def test_the_owners_phone_is_refused_and_left_exactly_as_it_was(
    client, db, clock, account, owner, stranger, registered
):
    by = owner.id if registered == "by_a_session" else None
    token = phone_of(db, account, clock.now, session_id=by)
    clock.now += timedelta(minutes=5)

    answer = put(client, stranger, token)

    assert answer.status_code == 403
    assert answer.json()["code"] == "continuity_required"
    kept = row(db, token)
    assert (kept.account_id, kept.session_id) == (account.id, by)
    assert (kept.platform, kept.app_version) == ("android", "1.0.0")
    assert kept.last_seen_at == clock.now - timedelta(minutes=5)
    assert str(kept.id) not in answer.text


def test_the_owners_phone_stays_theirs_after_its_session_expired(
    client, db, clock, account, owner, stranger
):
    """The owner back on their own phone: it must still get the alert."""
    token = phone_of(db, account, clock.now, session_id=owner.id)
    for session in db.scalars(
        select(AuthSession).where(AuthSession.family_id == owner.id)
    ):
        session.expires_at = clock.now
    db.commit()

    assert put(client, stranger, token).status_code == 403
    assert row(db, token).session_id == owner.id


def test_a_phone_moves_between_sign_ins_of_the_same_return(client, db, stranger, second):
    token = a_token()
    put(client, stranger, token)

    assert put(client, second, token).status_code == 200
    assert row(db, token).session_id == second.id


def test_a_phone_another_account_used_still_moves(client, db, clock, account, stranger):
    other = create_account(db, "creator", phone=unique_test_phone())
    token = phone_of(db, other, clock.now, session_id=uuid.uuid4())

    assert put(client, stranger, token).status_code == 200
    moved = row(db, token)
    assert (moved.account_id, moved.session_id) == (account.id, stranger.id)


def test_the_owner_takes_back_a_phone_the_limited_session_registered(
    client, db, owner, stranger
):
    token = a_token()
    put(client, stranger, token)

    assert put(client, owner, token).status_code == 200
    assert row(db, token).session_id == owner.id


# --- the cap -----------------------------------------------------------------------------


def test_registering_many_pushes_out_only_its_own(
    client, db, clock, account, owner, stranger
):
    long_ago = clock.now - timedelta(days=200)
    owners = {
        phone_of(db, account, long_ago, session_id=owner.id if n else None)
        for n in range(MAX_DEVICES_PER_ACCOUNT)
    }
    its_own = []
    for _ in range(MAX_DEVICES_PER_ACCOUNT + 1):
        clock.now += timedelta(seconds=1)
        its_own.append(a_token())
        assert put(client, stranger, its_own[-1]).status_code == 200

    assert tokens(db, account) == owners | set(its_own[1:])


def test_its_phones_take_no_room_from_the_owners(
    client, db, clock, account, owner, stranger
):
    # Registered since the return opened, so only the count protects it.
    early = phone_of(db, account, clock.now + timedelta(seconds=1), session_id=owner.id)
    clock.now += timedelta(seconds=2)
    its_own = {a_token() for _ in range(MAX_DEVICES_PER_ACCOUNT)}
    for token in its_own:
        put(client, stranger, token)
    new = a_token()

    assert put(client, owner, new).status_code == 200
    assert tokens(db, account) == {early, new} | its_own


@pytest.mark.parametrize("state", ["open", "closed"])
def test_a_phone_being_alerted_outlasts_the_owners_own_cap_while_the_return_is_open(
    client, db, clock, account, owner, back, state
):
    before = clock.now - timedelta(days=200)
    oldest = phone_of(db, account, before, session_id=owner.id)
    others = {
        phone_of(db, account, before + timedelta(days=1), session_id=owner.id)
        for _ in range(MAX_DEVICES_PER_ACCOUNT - 1)
    }
    if state == "closed":
        back.closed_at, back.closed_by = clock.now, "passkey"
        db.commit()
    new = a_token()

    assert put(client, owner, new).status_code == 200
    kept = {oldest} if state == "open" else set()
    assert tokens(db, account) == {new} | others | kept


# --- unregistering -----------------------------------------------------------------------


def test_it_unregisters_its_own_kind_only(
    client, db, clock, account, owner, stranger, second
):
    owners = phone_of(db, account, clock.now, session_id=owner.id)
    unnamed = phone_of(db, account, clock.now, session_id=None)
    own, seconds = a_token(), a_token()
    put(client, stranger, own)
    put(client, second, seconds)
    unknown = remove(client, stranger, uuid.uuid4())

    for token in (owners, unnamed):
        refused = remove(client, stranger, row(db, token).id)
        # Word for word what an id nobody has reads as, but for the request's own.
        assert refused.status_code == unknown.status_code == 404
        varying = {"instance", "request_id"}
        assert {k: v for k, v in refused.json().items() if k not in varying} == {
            k: v for k, v in unknown.json().items() if k not in varying
        }
    for token in (own, seconds):
        assert remove(client, stranger, row(db, token).id).status_code == 204

    assert tokens(db, account) == {owners, unnamed}


def test_the_owner_unregisters_any_of_them(client, db, clock, account, owner, stranger):
    lost = phone_of(db, account, clock.now, session_id=uuid.uuid4())
    token = a_token()
    put(client, stranger, token)

    for each in (lost, token):
        assert remove(client, owner, row(db, each).id).status_code == 204
    assert tokens(db, account) == set()


def test_logging_out_with_the_owners_token_leaves_their_phone(
    client, db, clock, account, owner, stranger
):
    owners = phone_of(db, account, clock.now, session_id=owner.id)
    own = a_token()
    put(client, stranger, own)

    answer = client.post(
        LOGOUT_URL, json={"refresh_token": stranger.refresh, "device_token": owners}
    )

    assert answer.status_code == 204
    assert tokens(db, account) == {owners}


# --- at the same moment ------------------------------------------------------------------


class Committed:
    def __init__(self) -> None:
        with SessionLocal() as db:
            account = create_account(db, "creator", phone=unique_test_phone())
            self.account_id = account.id
            self.owner = Login(db, account, CONCURRENCY_NOW).id
            self.return_id = open_return(db, account, CONCURRENCY_NOW).id
            self.stranger = Login(db, account, CONCURRENCY_NOW, self.return_id).id

    def register(self, token: str, *, limited: bool) -> uuid.UUID:
        with SessionLocal() as db:
            return device_service.register(
                db,
                self.account_id,
                token=token,
                platform="ios",
                app_version=None,
                now=CONCURRENCY_NOW,
                session_id=self.stranger if limited else self.owner,
                limited_by=self.return_id if limited else None,
            ).id

    def holder(self, token: str) -> uuid.UUID | None:
        with SessionLocal() as db:
            return db.scalar(
                select(DeviceToken.session_id).where(DeviceToken.token == token)
            )


@pytest.fixture
def committed() -> Iterator[Committed]:
    made = Committed()
    try:
        yield made
    finally:
        with SessionLocal() as db:
            for table in (DeviceToken, AuthSession, AccountReturn):
                db.execute(delete(table).where(table.account_id == made.account_id))
            db.execute(delete(Account).where(Account.id == made.account_id))
            db.commit()


@pytest.fixture
def held(monkeypatch) -> threading.Event:
    """Hold a registration open after its insert, and say when it is there."""
    written = threading.Event()
    trim = device_service._keep_most_recent

    def slow(db, account_id, limited_by=None):
        written.set()
        time.sleep(0.4)
        trim(db, account_id, limited_by)

    monkeypatch.setattr(device_service, "_keep_most_recent", slow)
    return written


def _while_held(
    held: threading.Event, first: Callable[[], object], then: Callable[[], object]
) -> list[BaseException]:
    """Run `then` while `first`'s row is written and not committed."""
    errors: list[BaseException] = []

    def run(what: Callable[[], object]) -> None:
        try:
            what()
        except BaseException as exc:
            errors.append(exc)

    one = threading.Thread(target=run, args=(first,))
    one.start()
    assert held.wait(timeout=10)
    two = threading.Thread(target=run, args=(then,))
    two.start()
    one.join()
    two.join()
    return errors


@pytest.mark.parametrize("owner_first", [True, False])
def test_both_registering_one_phone_at_once_always_leaves_it_the_owners(
    committed, held, owner_first
):
    token = a_token()

    errors = _while_held(
        held,
        lambda: committed.register(token, limited=not owner_first),
        lambda: committed.register(token, limited=owner_first),
    )

    assert [type(e) for e in errors] == ([ContinuityRequired] if owner_first else [])
    assert committed.holder(token) == committed.owner


def test_unregistering_as_the_owner_takes_the_phone_back_leaves_it(committed, held):
    token = a_token()
    device_id = committed.register(token, limited=True)
    held.clear()  # set by that registration; the next is the one to wait for

    def unregister() -> None:
        with SessionLocal() as db:
            device_service.remove(
                db, committed.account_id, device_id, limited_by=committed.return_id
            )

    errors = _while_held(
        held, lambda: committed.register(token, limited=False), unregister
    )

    assert [type(e) for e in errors] == [DeviceNotFound]
    assert committed.holder(token) == committed.owner
