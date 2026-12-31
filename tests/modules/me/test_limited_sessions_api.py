"""A limited session sees and ends only its own kind (AU1), through the API.

Someone who was given the owner's old number may close what they opened, and
must not see where the owner is logged in, nor sign them out.
"""

import uuid
from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.main import app
from app.modules.auth import service
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.device_token import DeviceToken
from app.modules.auth.returning_routes import STEP_UP_CLASS, ReturnClass
from app.modules.auth.sender import FakeOtpSender, get_otp_sender
from app.modules.notifications.models import Notification
from tests.factories import create_account, unique_test_phone
from tests.step_up import STEP_UP_URL

SESSIONS = "/api/v1/me/sessions"
LOGOUT_ALL = "/api/v1/auth/logout-all"


@pytest.fixture
def sender(client) -> Iterator[FakeOtpSender]:
    fake = FakeOtpSender()
    app.dependency_overrides[get_otp_sender] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_otp_sender, None)


class Login:
    def __init__(self, db, account: Account, now, return_id=None) -> None:
        self.id = uuid.uuid4()
        made = service.issue_session(
            db, account, self.id, now, untrusted_return_id=return_id
        )
        db.add(
            DeviceToken(
                account_id=account.id,
                session_id=self.id,
                token=f"push-{self.id}",
                platform="android",
                last_seen_at=now,
            )
        )
        db.commit()
        self.headers = {"Authorization": f"Bearer {made.access_token}"}


@pytest.fixture
def account(db) -> Account:
    return create_account(db, "creator", phone=unique_test_phone())


@pytest.fixture
def owner(db, clock, account) -> Login:
    return Login(db, account, clock.now)


@pytest.fixture
def back(db, clock, account) -> AccountReturn:
    found = AccountReturn(
        account_id=account.id,
        trigger="code_gap",
        band="stranger_possible",
        opened_at=clock.now,
        last_code_login_before=clock.now - timedelta(days=120),
    )
    db.add(found)
    db.commit()
    return found


@pytest.fixture
def stranger(db, clock, account, owner, back) -> Login:
    return Login(db, account, clock.now, back.id)


@pytest.fixture
def second(db, clock, account, stranger, back) -> Login:
    """Another sign-in limited by the same return."""
    return Login(db, account, clock.now, back.id)


def live(db, account) -> set[uuid.UUID]:
    db.expire_all()
    return set(
        db.scalars(
            select(AuthSession.family_id).where(
                AuthSession.account_id == account.id, AuthSession.revoked_at.is_(None)
            )
        )
    )


def phones(db, account) -> set[uuid.UUID | None]:
    return set(
        db.scalars(
            select(DeviceToken.session_id).where(DeviceToken.account_id == account.id)
        )
    )


def listed(client, login: Login) -> set[str]:
    answer = client.get(SESSIONS, headers=login.headers)
    assert answer.status_code == 200, answer.text
    return {item["id"] for item in answer.json()["items"]}


def test_the_list_holds_only_its_own_kind_and_the_owners_holds_all(
    client, owner, stranger, second
):
    assert listed(client, stranger) == {str(stranger.id), str(second.id)}
    assert listed(client, owner) == {str(owner.id), str(stranger.id), str(second.id)}


def test_the_owners_session_reads_as_not_found_and_no_code_is_sent(
    client, db, sender, account, owner, stranger
):
    ended = client.delete(f"{SESSIONS}/{owner.id}", headers=stranger.headers)
    asked = client.post(
        STEP_UP_URL,
        json={"action": "end_session", "session_id": str(owner.id)},
        headers=stranger.headers,
    )

    for answer in (ended, asked):
        assert answer.status_code == 404
        assert answer.json()["code"] == "session_not_found"
    assert sender.sent == []
    assert owner.id in live(db, account)


def test_it_may_end_itself_and_its_own_kind(
    client, db, sender, account, owner, stranger, second
):
    client.post(
        STEP_UP_URL,
        json={"action": "end_session", "session_id": str(second.id)},
        headers=stranger.headers,
    )
    other = client.delete(
        f"{SESSIONS}/{second.id}",
        headers={**stranger.headers, "Step-Up-Code": sender.sent[-1].code},
    )
    itself = client.delete(f"{SESSIONS}/{stranger.id}", headers=stranger.headers)

    assert (other.status_code, itself.status_code) == (204, 204)
    assert live(db, account) == {owner.id}


def test_logging_out_everywhere_leaves_the_owner_signed_in_with_their_phone(
    client, db, sender, account, owner, stranger, second
):
    client.post(
        STEP_UP_URL, json={"action": "log_out_everywhere"}, headers=stranger.headers
    )
    answer = client.post(
        LOGOUT_ALL, headers={**stranger.headers, "Step-Up-Code": sender.sent[-1].code}
    )

    assert answer.status_code == 200, answer.text
    assert answer.json()["sessions_ended"] == 2
    assert live(db, account) == {owner.id}
    assert phones(db, account) == {owner.id}
    # The owner was not logged out, so is not told they were.
    assert not db.scalars(
        select(Notification).where(Notification.account_id == account.id)
    ).all()


def test_the_owner_logging_out_everywhere_ends_the_strangers_too(
    client, db, sender, account, owner, stranger
):
    client.post(STEP_UP_URL, json={"action": "log_out_everywhere"}, headers=owner.headers)
    client.post(
        LOGOUT_ALL, headers={**owner.headers, "Step-Up-Code": sender.sent[-1].code}
    )

    assert live(db, account) == set()


VALUES = {
    "set_upi_id": {"upi_id": "new.person@okaxis"},
    "download_export": {"export_id": str(uuid.uuid4())},
    "change_phone": {"new_phone": "+919000012345"},
    "remove_passkey": {"passkey_id": str(uuid.uuid4())},
    "passkey_only": {"enabled": True},
    "create_agent_token": {"scopes": ["campaigns:read"]},
    "change_team": {"change": f"remove:{uuid.uuid4()}"},
}


@pytest.mark.parametrize(
    "action", sorted(a for a, k in STEP_UP_CLASS.items() if k is ReturnClass.PROOF_ONLY)
)
def test_every_other_change_is_refused_before_a_code_is_sent(
    client, sender, stranger, action
):
    answer = client.post(
        STEP_UP_URL,
        json={"action": action, **VALUES.get(action, {})},
        headers=stranger.headers,
    )

    assert answer.status_code == 403, answer.text
    assert answer.json()["code"] == "continuity_required"
    assert sender.sent == []
