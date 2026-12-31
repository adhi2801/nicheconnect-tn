"""Which sign-ins to an existing account start limited (AU1).

The rule alone is in test_returning.py; here, the facts it is given, the row
it opens, and that a limited sign-in stays limited.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.modules.auth import account_pass, service
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn, AccountReturnAlert
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.device_token import DeviceToken
from app.modules.auth.models.otp_challenge import OtpChallenge
from app.modules.auth.models.passkey import Passkey, PasskeyReset
from app.modules.auth.tokens import hash_otp_code, hash_refresh_token
from tests.factories import FIXED_NOW, unique_test_phone

CODE = "482913"
LONG = timedelta(days=40)


@pytest.fixture
def on(monkeypatch) -> None:
    monkeypatch.setattr(settings, "account_returns_enforce", True)


@pytest.fixture
def phone() -> str:
    return unique_test_phone()


def sign_in(db, phone, now, role="creator", shown=None) -> service.LoginResult:
    db.add(
        OtpChallenge(
            phone=phone,
            code_hash=hash_otp_code(CODE),
            expires_at=now + timedelta(minutes=5),
            created_at=now,
        )
    )
    db.flush()
    result = service.verify_otp(db, phone, CODE, role, now, account_pass=shown)
    if result.is_new_account:
        # The database's own clock stamps a new account; here, the test's.
        db.get_one(Account, result.account_id).created_at = now
        db.flush()
    return result


def open_returns(db, account_id) -> list[AccountReturn]:
    return list(
        db.scalars(select(AccountReturn).where(AccountReturn.account_id == account_id))
    )


def session_of(db, result) -> AuthSession:
    return db.scalars(
        select(AuthSession).where(
            AuthSession.token_hash == hash_refresh_token(result.refresh_token)
        )
    ).one()


def last_login(db, account_id):
    db.expire_all()
    return db.get_one(Account, account_id).last_code_login_at


def test_a_new_account_is_trusted_and_its_code_login_recorded(db, phone, on):
    result = sign_in(db, phone, FIXED_NOW)

    assert result.is_new_account
    assert not result.limited
    assert last_login(db, result.account_id) == FIXED_NOW


def test_a_code_after_a_long_gap_is_limited_and_never_recorded(db, phone, on):
    owner = sign_in(db, phone, FIXED_NOW)

    result = sign_in(db, phone, FIXED_NOW + LONG)

    assert result.limited
    [found] = open_returns(db, owner.account_id)
    assert (found.trigger, found.band) == ("code_gap", "stranger_unlawful")
    assert found.opened_at == FIXED_NOW + LONG
    assert found.last_code_login_before == FIXED_NOW
    assert found.holds_lift_at == FIXED_NOW + LONG + timedelta(days=30)
    assert session_of(db, result).untrusted_return_id == found.id
    assert session_of(db, owner).untrusted_return_id is None
    assert last_login(db, owner.account_id) == FIXED_NOW


def test_where_the_number_may_lawfully_be_someone_elses_nothing_opens_by_waiting(
    db, phone, on
):
    owner = sign_in(db, phone, FIXED_NOW)

    sign_in(db, phone, FIXED_NOW + timedelta(days=90))

    [found] = open_returns(db, owner.account_id)
    assert (found.band, found.holds_lift_at) == ("stranger_possible", None)


def test_signing_in_again_joins_the_open_return_and_is_still_limited(db, phone, on):
    """A stranger who signs in every week never becomes the owner."""
    owner = sign_in(db, phone, FIXED_NOW)
    first = sign_in(db, phone, FIXED_NOW + LONG)

    later = [
        sign_in(db, phone, FIXED_NOW + LONG + timedelta(days=days)) for days in (1, 8, 60)
    ]

    assert all(result.limited for result in later)
    [found] = open_returns(db, owner.account_id)
    assert {session_of(db, r).untrusted_return_id for r in [first, *later]} == {found.id}


@pytest.mark.parametrize("locked", [False, True])
def test_a_number_that_may_have_passed_on_again_is_a_new_return(db, phone, on, locked):
    """The next holder never inherits the first one's date, band or holds."""
    owner = sign_in(db, phone, FIXED_NOW)
    first = sign_in(db, phone, FIXED_NOW + LONG)
    [old] = open_returns(db, owner.account_id)
    old.locked_at = FIXED_NOW + LONG if locked else None
    key = Passkey(
        account_id=owner.account_id,
        credential_id=uuid.uuid4().bytes,
        public_key=b"key",
        sign_count=0,
        aaguid=uuid.uuid4(),
        backup_eligible=False,
        backup_state=False,
        name="Phone",
        created_in_return_id=old.id,
    )
    db.add(key)
    db.flush()
    now = FIXED_NOW + LONG + timedelta(days=90)

    later = sign_in(db, phone, now)

    db.expire_all()
    new = db.get_one(AccountReturn, session_of(db, later).untrusted_return_id)
    assert later.limited and new.id != old.id
    assert (new.band, new.holds_lift_at, new.opened_at) == (
        "stranger_possible",
        None,
        now,
    )
    assert (new.locked_at is not None) is locked
    assert (old.closed_by, old.closed_at) == ("superseded", now)
    assert session_of(db, first).revoked_at is not None
    # Perhaps the owner's, so kept; perhaps not, so it settles nothing.
    assert key.created_in_return_id == new.id


def test_an_app_left_open_does_not_count_as_the_number_still_being_theirs(db, phone, on):
    """Refreshing proves someone has the app, not that they have the number."""
    owner = sign_in(db, phone, FIXED_NOW)
    first = sign_in(db, phone, FIXED_NOW + LONG)
    kept_open = first.refresh_token
    for days in (10, 20, 29):  # a login lasts 30 days at most, however often used
        kept_open = service.refresh_session(
            db, kept_open, FIXED_NOW + LONG + timedelta(days=days)
        ).refresh_token

    later = sign_in(db, phone, FIXED_NOW + LONG + timedelta(days=90))

    old_id = session_of(db, first).untrusted_return_id
    assert session_of(db, later).untrusted_return_id != old_id
    assert db.get_one(AccountReturn, old_id).closed_by == "superseded"
    assert len(open_returns(db, owner.account_id)) == 2


def test_one_used_within_the_reissue_time_is_the_same_return(db, phone, on):
    owner = sign_in(db, phone, FIXED_NOW)
    sign_in(db, phone, FIXED_NOW + LONG)

    sign_in(db, phone, FIXED_NOW + LONG + timedelta(days=89, hours=23))

    assert len(open_returns(db, owner.account_id)) == 1


def test_the_owner_s_own_login_since_counts_as_use(db, phone, on):
    """The clock runs from the last login of any kind, the owner's included."""
    owner = sign_in(db, phone, FIXED_NOW)
    sign_in(db, phone, FIXED_NOW + LONG)
    trusted_at = FIXED_NOW + LONG + timedelta(days=60)
    held = account_pass.pass_for(owner.account_id, trusted_at)
    assert not sign_in(db, phone, trusted_at, shown=held).limited

    sign_in(db, phone, trusted_at + timedelta(days=89))
    assert len(open_returns(db, owner.account_id)) == 1

    db.execute(
        update(AuthSession)
        .where(AuthSession.untrusted_return_id.is_not(None))
        .values(created_at=FIXED_NOW + LONG)
    )
    sign_in(db, phone, trusted_at + timedelta(days=90))
    assert len(open_returns(db, owner.account_id)) == 2


def test_a_code_within_the_limit_is_trusted_and_moves_the_date(db, phone, on):
    owner = sign_in(db, phone, FIXED_NOW)

    result = sign_in(db, phone, FIXED_NOW + timedelta(days=30))

    assert not result.limited
    assert last_login(db, owner.account_id) == FIXED_NOW + timedelta(days=30)


def test_this_accounts_pass_is_trusted_after_any_gap_and_no_other_pass_is(db, phone, on):
    owner = sign_in(db, phone, FIXED_NOW)
    now = FIXED_NOW + LONG
    someone_elses = account_pass.pass_for(uuid.uuid4(), now)

    assert sign_in(db, phone, now, shown=someone_elses).limited
    held = sign_in(
        db,
        phone,
        now + timedelta(minutes=1),
        shown=account_pass.pass_for(owner.account_id, now),
    )
    assert not held.limited


def test_a_refresh_carries_the_limit(db, phone, on):
    sign_in(db, phone, FIXED_NOW)
    limited = sign_in(db, phone, FIXED_NOW + LONG)

    result = service.refresh_session(
        db, limited.refresh_token, FIXED_NOW + LONG + timedelta(hours=1)
    )

    assert result.limited
    assert (
        session_of(db, result).untrusted_return_id
        == session_of(db, limited).untrusted_return_id
        is not None
    )


def test_a_waiting_passkey_reset_limits_a_code_however_recent_the_last_one(db, phone, on):
    owner = sign_in(db, phone, FIXED_NOW)
    db.add(
        PasskeyReset(
            account_id=owner.account_id,
            requested_at=FIXED_NOW,
            takes_effect_at=FIXED_NOW + timedelta(days=7),
        )
    )
    db.flush()

    result = sign_in(db, phone, FIXED_NOW + timedelta(days=1))

    assert result.limited
    assert open_returns(db, owner.account_id)[0].trigger == "passkey_reset"

    # The reset took effect and its row is gone; its return still stands.
    db.delete(db.scalars(select(PasskeyReset)).first())
    db.flush()
    assert sign_in(db, phone, FIXED_NOW + timedelta(days=9)).limited


@pytest.mark.parametrize("locked", [False, True])
def test_the_owners_code_and_pass_settle_it_and_lift_the_lock(db, phone, on, locked):
    owner = sign_in(db, phone, FIXED_NOW)
    held = account_pass.pass_for(owner.account_id, FIXED_NOW)
    theirs = sign_in(db, phone, FIXED_NOW + LONG)
    [found] = open_returns(db, owner.account_id)
    found.locked_at = FIXED_NOW + LONG if locked else None
    db.flush()
    now = FIXED_NOW + LONG + timedelta(days=1)

    result = sign_in(db, phone, now, shown=held)

    assert not result.limited
    db.expire_all()
    assert (found.closed_by, found.closed_at) == ("pass", now)
    assert session_of(db, theirs).revoked_at is not None
    assert last_login(db, owner.account_id) == now
    # And stays settled, for this phone and the next.
    assert not sign_in(db, phone, now + timedelta(days=1)).limited


@pytest.mark.parametrize(("seconds", "limited"), [(-1, False), (0, True), (60, True)])
def test_only_a_pass_from_before_it_opened_settles_it(db, phone, on, seconds, limited):
    owner = sign_in(db, phone, FIXED_NOW)
    opened_at = FIXED_NOW + LONG
    sign_in(db, phone, opened_at)
    open_returns(db, owner.account_id)[0].locked_at = opened_at
    db.flush()
    made = account_pass.pass_for(owner.account_id, opened_at + timedelta(seconds=seconds))

    result = sign_in(db, phone, opened_at + timedelta(days=1), shown=made)

    assert result.limited is limited


def test_a_pass_settles_nothing_while_a_reset_waits(db, phone, on):
    """Whoever took the owner's phone and number could have asked for it."""
    owner = sign_in(db, phone, FIXED_NOW)
    db.add(
        PasskeyReset(
            account_id=owner.account_id,
            requested_at=FIXED_NOW,
            takes_effect_at=FIXED_NOW + timedelta(days=7),
        )
    )
    db.flush()
    held = account_pass.pass_for(owner.account_id, FIXED_NOW - timedelta(days=1))

    result = sign_in(db, phone, FIXED_NOW + timedelta(days=1), shown=held)

    assert result.limited


def test_a_reset_is_settled_by_the_owners_pass_with_no_return_open(db, phone, on):
    """It took effect and nobody came in meanwhile. The owner proves themselves
    once; the next code login, without the pass, is theirs like any other."""
    owner = sign_in(db, phone, FIXED_NOW)
    db.add(
        Passkey(
            account_id=owner.account_id,
            credential_id=uuid.uuid4().bytes,
            public_key=b"key",
            sign_count=0,
            aaguid=uuid.uuid4(),
            backup_eligible=False,
            backup_state=False,
            name="Phone",
            disabled_at=FIXED_NOW + timedelta(days=8),
        )
    )
    db.flush()
    held = account_pass.pass_for(owner.account_id, FIXED_NOW)

    proven = sign_in(db, phone, FIXED_NOW + timedelta(days=9), shown=held)
    later = sign_in(db, phone, FIXED_NOW + timedelta(days=10))

    assert (proven.limited, later.limited) == (False, False)


def test_before_anyone_proves_it_a_reset_still_limits_a_code(db, phone, on):
    owner = sign_in(db, phone, FIXED_NOW)
    db.add(
        Passkey(
            account_id=owner.account_id,
            credential_id=uuid.uuid4().bytes,
            public_key=b"key",
            sign_count=0,
            aaguid=uuid.uuid4(),
            backup_eligible=False,
            backup_state=False,
            name="Phone",
            disabled_at=FIXED_NOW + timedelta(days=8),
        )
    )
    db.flush()

    assert sign_in(db, phone, FIXED_NOW + timedelta(days=9)).limited


def test_a_second_side_made_during_the_gap_limits_the_dormant_side(db, phone, on):
    """Unless its own pass is shown: someone else may have used the number since."""
    owner = sign_in(db, phone, FIXED_NOW)
    sign_in(db, phone, FIXED_NOW + LONG, role="brand")

    result = sign_in(
        db,
        phone,
        FIXED_NOW + LONG + timedelta(days=1),
    )

    assert result.limited
    held = account_pass.pass_for(owner.account_id, FIXED_NOW)
    later = FIXED_NOW + LONG + timedelta(days=2)
    assert not sign_in(db, phone, later, shown=held).limited


def test_a_second_side_made_while_the_first_is_active_limits_nobody(db, phone, on):
    sign_in(db, phone, FIXED_NOW)
    sign_in(db, phone, FIXED_NOW + timedelta(days=5), role="brand")

    assert not sign_in(db, phone, FIXED_NOW + timedelta(days=6)).limited


def test_phones_known_before_are_to_be_told_and_no_later_one(db, phone, on):
    owner = sign_in(db, phone, FIXED_NOW)
    now = FIXED_NOW + LONG
    before, after = (
        DeviceToken(
            account_id=owner.account_id,
            platform="android",
            token=uuid.uuid4().hex * 2,
            last_seen_at=made,
            created_at=made,
        )
        for made in (now - timedelta(days=1), now)
    )
    db.add_all([before, after])
    db.flush()

    sign_in(db, phone, now)

    [found] = open_returns(db, owner.account_id)
    [alert] = db.scalars(
        select(AccountReturnAlert).where(
            AccountReturnAlert.return_id == found.id, AccountReturnAlert.channel == "push"
        )
    ).all()
    assert (alert.device_token_id, alert.kind, alert.due_at) == (before.id, "opened", now)


def test_a_locked_return_limits_a_pass_no_older_than_it(db, phone, on):
    owner = sign_in(db, phone, FIXED_NOW)
    now = FIXED_NOW + LONG
    sign_in(db, phone, now)
    open_returns(db, owner.account_id)[0].locked_at = now
    db.flush()

    result = sign_in(
        db,
        phone,
        now + timedelta(minutes=1),
        shown=account_pass.pass_for(owner.account_id, now),
    )

    assert result.limited


def test_switched_off_nothing_opens_and_code_logins_are_still_recorded(db, phone):
    owner = sign_in(db, phone, FIXED_NOW)

    result = sign_in(db, phone, FIXED_NOW + LONG)

    assert not result.limited
    assert open_returns(db, owner.account_id) == []
    assert last_login(db, owner.account_id) == FIXED_NOW + LONG


def test_switching_off_never_lets_in_a_possible_stranger(db, phone, on, monkeypatch):
    sign_in(db, phone, FIXED_NOW)
    sign_in(db, phone, FIXED_NOW + LONG)

    monkeypatch.setattr(settings, "account_returns_enforce", False)

    assert sign_in(db, phone, FIXED_NOW + LONG + timedelta(days=1)).limited


def test_an_account_from_before_reads_as_last_proven_when_it_was_made(db, phone, on):
    owner = sign_in(db, phone, FIXED_NOW)
    account = db.get_one(Account, owner.account_id)
    account.last_code_login_at = None
    account.created_at = FIXED_NOW
    db.flush()

    assert sign_in(db, phone, FIXED_NOW + LONG).limited
