"""How old a login must be before a change a SIM swapper would want (D-109).

A code sent to the phone does not stop a SIM swap: the code goes to whoever
holds the number. What a SIM swapper never has is an old login: theirs is
made the day they take the number. So, as Google blocks sensitive actions
from a device signed in for less than 7 days, changing the phone number and
setting any UPI ID but the one in effect need a login at least
ESTABLISHED_LOGIN old.

Two things stand in for the week. A passkey on the account, which then has to
prove the change itself. And, for a UPI ID, the account's own first login
(D-246): nobody who took the number later can hold it, so a creator can give
an ID while joining.
Until D-246 a first ID never waited, and removing the ID in effect made the
next one "first".

The login's age comes from the access token's `auth_time`, kept through
every refresh (`service.logged_in_at`), so a stolen access token cannot
claim to be older than the login it came from.
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.modules.auth import passkeys
from app.modules.auth.exceptions import LoginTooRecent
from app.modules.auth.models.auth_session import AuthSession

# Google's period for sensitive actions from a new device (read 18 October
# 2026), and TRAI's 7 days before a swapped SIM's number may be ported.
ESTABLISHED_LOGIN = timedelta(days=7)
# Moving the account without a code from its current number (D-110): the
# login itself is then the only proof, so it must be much older. Twice
# ESTABLISHED_LOGIN, and under the 30 days a login now lasts (D-174), so
# such a login exists for the second half of every one; it was 30 days,
# which no login could reach once logins ended at 30.
LOST_NUMBER_LOGIN = timedelta(days=14)


def allowed_from(
    authenticated_at: datetime | None,
    now: datetime,
    age: timedelta = ESTABLISHED_LOGIN,
) -> datetime:
    """When a login proven at `authenticated_at` may make such a change.

    A token with no login time counts as a login made at `now`.
    """
    return (now if authenticated_at is None else authenticated_at) + age


def ensure_established_unless_passkey(
    db: Session,
    account_id: uuid.UUID,
    authenticated_at: datetime | None,
    now: datetime,
    age: timedelta = ESTABLISHED_LOGIN,
) -> None:
    """`ensure_established`, unless the account has a passkey (D-113).

    With a passkey, every such change is proven by the passkey itself, which
    a SIM swapper cannot have, so a new login need not wait a week.
    """
    if passkeys.has_any(db, account_id):
        return
    ensure_established(authenticated_at, now, age)


def is_first_login(
    db: Session, account_id: uuid.UUID, authenticated_at: datetime | None
) -> bool:
    """Whether this login is the account's first: no session began before it.

    A session's row goes only when the account is erased, so a later login
    never becomes the first. `auth_time` is rounded up to the second, so a
    session from a second before it still counts as this login's own.

    **It rests on those rows being kept.** If ended sessions are ever pruned,
    an account's earliest must stay, or a stranger's login would read as the
    first (legal.md section 3, Sessions).
    """
    if authenticated_at is None:
        return False
    return not db.scalar(
        select(
            exists().where(
                AuthSession.account_id == account_id,
                AuthSession.created_at < authenticated_at - timedelta(seconds=1),
            )
        )
    )


def ensure_may_redirect_money(
    db: Session,
    account_id: uuid.UUID,
    authenticated_at: datetime | None,
    now: datetime,
) -> None:
    """Raise LoginTooRecent unless this login may send the account's money
    somewhere new (D-246): it is a week old, or the account's first, or the
    account has a passkey, which then has to prove the change itself."""
    # The age first: it needs no query, and nearly every login has it.
    if now >= allowed_from(authenticated_at, now):
        return
    if not is_first_login(db, account_id, authenticated_at):
        ensure_established_unless_passkey(db, account_id, authenticated_at, now)


def ensure_established(
    authenticated_at: datetime | None,
    now: datetime,
    age: timedelta = ESTABLISHED_LOGIN,
) -> None:
    """Raise LoginTooRecent unless the login is at least `age` old."""
    allowed = allowed_from(authenticated_at, now, age)
    if now < allowed:
        raise LoginTooRecent(allowed, now, age)
