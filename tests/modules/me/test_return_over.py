"""When a limited sign-in is over, so is what limited it (AU1, third review).

Left open, the next stranger inherited an old date on which things open by
themselves, and the owner was told nothing.
"""

import uuid
from contextlib import nullcontext
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.modules.auth import phone_changes, recovery_codes, return_service, service
from app.modules.auth.models.account_phone_change import AccountPhoneChange
from app.modules.auth.models.account_return import AccountReturn, AccountReturnAlert
from app.modules.auth.models.passkey import Passkey
from app.modules.me import phone_change_service, session_service
from app.modules.me.return_owner_alerts import tell_owners
from app.modules.notifications.models import Notification
from app.modules.notifications.preference_models import URGENT_TYPES
from tests.deal_flow import User
from tests.factories import create_account, unique_test_phone
from tests.modules.me import test_vouch_api as vouching
from tests.modules.me.test_vouch_api import Login, say, shown_on, sign_in
from tests.step_up import with_code

account, old_phone, back, new_phone = (
    vouching.account,
    vouching.old_phone,
    vouching.back,
    vouching.new_phone,
)
DAY = timedelta(days=1)
LOCK = "/api/v1/me/returns/lock"


@pytest.fixture(autouse=True)
def limiting(monkeypatch):
    monkeypatch.setattr(settings, "account_returns_enforce", True)


def end(client, owner: Login, target: uuid.UUID):
    headers = with_code(client, owner.headers, "end_session", session_id=str(target))
    response = client.delete(f"/api/v1/me/sessions/{target}", headers=headers)
    assert response.status_code == 204, response.text


def code_in(db, account, now):
    limited_by = return_service.on_code_sign_in(db, account, now, pass_shown=None)
    db.commit()
    return limited_by


def key_of(db, account, at, **more) -> Passkey:
    key = Passkey(
        account_id=account.id,
        credential_id=uuid.uuid4().bytes,
        public_key=b"k",
        sign_count=0,
        aaguid=uuid.uuid4(),
        backup_eligible=False,
        backup_state=False,
        name="mine",
        created_at=at,
        updated_at=at,
        **more,
    )
    db.add(key)
    db.commit()
    return key


# --- ended by the owner -----------------------------------------------------------------


def test_the_owner_ending_it_closes_it_and_the_next_one_is_a_new_question(
    client, db, clock, account, old_phone, new_phone, back
):
    end(client, old_phone, new_phone.id)
    db.refresh(back)
    assert (back.closed_at, back.closed_by) == (clock.now, "ended")

    clock.advance(55 * DAY)
    again = code_in(db, account, clock.now)

    assert again not in (None, back.id)
    found = db.get_one(AccountReturn, again)
    assert found.opened_at == clock.now
    # And its owner is warned of this one too.
    kinds = db.scalars(
        select(AccountReturnAlert.kind).where(
            AccountReturnAlert.return_id == again,
            AccountReturnAlert.channel == "account",
        )
    )
    assert "opened" in set(kinds)


def test_logging_out_everywhere_closes_it_too(
    client, db, clock, account, new_phone, back
):
    owner = User(account.id, "creator", clock)
    code = with_code(client, owner.headers, "log_out_everywhere")["Step-Up-Code"]

    session_service.log_out_everywhere(db, account, code, clock.now)

    db.refresh(back)
    assert back.closed_by == "ended"


def test_it_stays_while_it_still_limits_another(
    client, db, clock, account, old_phone, new_phone, back
):
    sign_in(db, account, clock.now, back.id)

    end(client, old_phone, new_phone.id)

    db.refresh(back)
    assert back.closed_at is None


def test_one_that_signed_itself_out_comes_back_to_what_it_began(
    client, db, clock, account, new_phone, back
):
    """An honest person limited for good must not lose sight of their own new
    deals each time a login runs out."""
    response = client.delete(
        f"/api/v1/me/sessions/{new_phone.id}", headers=new_phone.headers
    )
    assert response.status_code == 204, response.text
    clock.advance(10 * DAY)

    assert code_in(db, account, clock.now) == back.id


def test_the_owner_ending_their_own_sign_in_closes_nothing(
    client, db, clock, account, old_phone, new_phone, back
):
    service.end_sessions(db, account.id, clock.now, family_id=new_phone.id)
    db.commit()

    client.delete(f"/api/v1/me/sessions/{old_phone.id}", headers=old_phone.headers)

    db.refresh(back)
    assert back.closed_at is None


def test_ended_is_no_proof_of_whose_account_it_is_after_a_reset(
    client, db, clock, account, old_phone, new_phone, back
):
    key_of(db, account, clock.now - 9 * DAY, disabled_at=clock.now - DAY)
    # Recent enough that only the reset can limit the next one.
    account.last_code_login_at = clock.now - 2 * DAY
    db.commit()
    end(client, old_phone, new_phone.id)

    clock.advance(DAY)

    assert code_in(db, account, clock.now) is not None


@pytest.mark.parametrize(
    ("how", "limited"),
    [("ended", True), ("moved", True), ("superseded", True), ("passkey", False)],
)
def test_only_a_proof_settles_a_reset(db, clock, account, back, how, limited):
    key_of(db, account, clock.now - 9 * DAY, disabled_at=clock.now - DAY)
    # Recent enough that only the reset can limit the next one.
    account.last_code_login_at = clock.now - 2 * DAY
    back.closed_at, back.closed_by = clock.now, how
    db.commit()

    assert (code_in(db, account, clock.now) is not None) is limited


# --- what the owner makes meanwhile -------------------------------------------------------


@pytest.mark.parametrize("while_limited", [True, False])
def test_codes_made_when_nobody_was_limited_still_work(
    client, db, clock, account, new_phone, back, while_limited
):
    if not while_limited:
        service.end_sessions(db, account.id, clock.now, family_id=new_phone.id)
    clock.advance(10 * DAY)
    codes = recovery_codes.make_set(db, account.id, clock.now)
    db.commit()
    clock.advance(DAY)
    later = sign_in(db, account, clock.now, back.id)

    used = client.post(
        "/api/v1/me/returns/confirm/code", json={"code": codes[0]}, headers=later.headers
    )

    assert used.status_code == (400 if while_limited else 200), used.text


def test_what_counts_as_in_force(db, clock, account, new_phone, back):
    def at(days):
        return return_service.limits_someone(db, back, clock.now + timedelta(days=days))

    assert (at(-1), at(0), at(5), at(31)) == (False, True, True, False)
    back.locked_at = clock.now + 40 * DAY
    assert (at(39), at(41)) == (False, True)


# --- a number left behind --------------------------------------------------------------------


@pytest.mark.parametrize("key", ["kept", "removed since", "never"])
@pytest.mark.parametrize(("proved_by", "void"), [("passkey", False), ("login", True)])
def test_a_limited_sign_in_stops_only_a_change_no_passkey_proved(
    db, clock, account, back, key, proved_by, void
):
    """As written down when it was asked for, whatever has become of the key."""
    asked = clock.now
    if key != "never":
        gone = {"disabled_at": asked + DAY} if key == "removed since" else {}
        key_of(db, account, asked - 5 * DAY, **gone)
    change = AccountPhoneChange(
        role=account.role,
        proved_by=proved_by,
        account_id=account.id,
        new_phone=unique_test_phone(),
        requested_at=asked,
        takes_effect_at=asked + 7 * DAY,
        without_current_number=True,
    )
    db.add(change)
    db.commit()
    assert phone_changes.is_void(db, change) is False

    sign_in(db, account, asked + 2 * DAY, back.id)

    assert phone_changes.is_void(db, change) is void


def test_a_trusted_sign_in_still_stops_a_change_a_passkey_proved(db, clock, account):
    key_of(db, account, clock.now - DAY)
    change = AccountPhoneChange(
        role=account.role,
        proved_by="passkey",
        account_id=account.id,
        new_phone=unique_test_phone(),
        requested_at=clock.now,
        takes_effect_at=clock.now + 7 * DAY,
        without_current_number=True,
    )
    db.add(change)
    sign_in(db, account, clock.now + DAY)

    assert phone_changes.is_void(db, change) is True


@pytest.mark.parametrize(("key", "void"), [(True, False), (False, True)])
def test_the_other_side_stops_only_a_change_no_passkey_proved(
    db, clock, account, key, void
):
    """Whoever holds the number now can open that side for themselves."""
    if key:
        key_of(db, account, clock.now - 100 * DAY)
    other = create_account(
        db, "creator" if account.role == "brand" else "brand", phone=account.phone
    )
    other.created_at = clock.now - DAY  # by the test's clock: there before the move
    change = AccountPhoneChange(
        role=account.role,
        proved_by="passkey" if key else "login",
        account_id=account.id,
        new_phone=unique_test_phone(),
        requested_at=clock.now,
        takes_effect_at=clock.now + 7 * DAY,
        without_current_number=True,
    )
    db.add(change)
    db.commit()

    sign_in(db, other, clock.now + DAY)

    assert phone_changes.is_void(db, change) is void


@pytest.mark.parametrize("locked", [False, True])
def test_moving_one_side_proves_nothing_about_the_other(db, clock, account, back, locked):
    """A stranger opens their own side on a number passed to them, then moves
    it: the owner's side stays where it was, still in question (D-258)."""
    old = account.phone
    before = account.last_code_login_at
    back.locked_at = clock.now if locked else None
    stranger = create_account(
        db, "creator" if account.role == "brand" else "brand", phone=account.phone
    )
    change = AccountPhoneChange(
        role=stranger.role,
        proved_by="code",
        account_id=stranger.id,
        new_phone=unique_test_phone(),
        requested_at=clock.now + 8 * DAY,
        takes_effect_at=clock.now + 11 * DAY,
        without_current_number=False,
    )
    db.add(change)
    db.commit()
    clock.advance(11 * DAY)

    assert phone_change_service.make_change(db, change.id, clock.now) == "made"

    db.refresh(back)
    db.refresh(account)
    assert account.phone == old
    assert (back.closed_at, account.last_code_login_at) == (None, before)
    assert code_in(db, account, clock.now) == back.id


def test_a_move_never_takes_back_a_later_login(db, clock, account):
    """The number was proved when the move was asked for; a login since is later."""
    since = clock.now + DAY
    account.last_code_login_at = since

    return_service.number_moved(db, account, clock.now, clock.now + 3 * DAY)

    assert account.last_code_login_at == since


def test_moving_to_a_new_number_leaves_the_question_and_the_lock_behind(
    client, db, clock, account, old_phone, back
):
    assert client.post(LOCK, headers=old_phone.headers).status_code == 204
    asked = clock.now
    change = AccountPhoneChange(
        role=account.role,
        proved_by="code",
        account_id=account.id,
        new_phone=unique_test_phone(),
        requested_at=asked,
        takes_effect_at=asked + timedelta(hours=72),
        without_current_number=False,
    )
    db.add(change)
    db.commit()
    clock.advance(4 * DAY)

    assert phone_change_service.make_change(db, change.id, clock.now) == "made"

    db.refresh(back)
    db.refresh(account)
    assert (back.closed_by, account.last_code_login_at) == ("moved", asked)
    assert code_in(db, account, clock.now) is None


# --- the owner hears it was proved --------------------------------------------------------------


def heard(db, clock, account) -> list[dict]:
    tell_owners(lambda: nullcontext(db), clock.now)
    return list(
        db.scalars(
            select(Notification.details)
            .where(
                Notification.account_id == account.id,
                Notification.notification_type == "sign_in_proved",
            )
            .order_by(Notification.created_at)
        )
    )


@pytest.mark.parametrize("locked", [True, False])
@pytest.mark.parametrize("how", ["passkey", "pass", "domain"])
def test_the_owner_hears_how_it_was_proved_and_that_a_lock_was_lifted(
    db, clock, account, back, how, locked
):
    back.locked_at = clock.now if locked else None

    return_service.close_as_owners(db, account, back, clock.now, closed_by=how)
    db.commit()

    assert heard(db, clock, account) == [{"how": how, "was_locked": locked}]


def test_each_vouch_is_told_the_second_too(
    client, db, clock, account, old_phone, new_phone, back
):
    other = sign_in(db, account, clock.now, back.id)
    vouched = {"how": "vouch", "was_locked": False}

    say(client, old_phone, new_phone, shown_on(client, new_phone))
    assert heard(db, clock, account) == [vouched]
    say(client, old_phone, other, shown_on(client, other))
    clock.advance(timedelta(minutes=5))

    assert heard(db, clock, account) == [vouched, vouched]


def test_a_code_is_told_once_not_twice(db, clock, account, back):
    return_service.close_as_owners(db, account, back, clock.now, closed_by="code")
    db.commit()

    assert heard(db, clock, account) == []


def test_nobody_can_mute_what_says_an_account_may_be_taken():
    assert {
        "sign_in_limited",
        "sign_in_limits_ending",
        "sign_in_proved",
        "recovery_codes_made",
        "recovery_code_used",
    } <= set(URGENT_TYPES)
