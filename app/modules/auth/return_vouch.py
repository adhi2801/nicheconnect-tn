"""An earlier sign-in vouching for one a return limits (AU1).

The owner's old phone, still signed in, says the new sign-in is theirs by
typing the two digits the new phone shows. Typed, not picked from a few: a
tap made without looking would be right one time in three, and one wrong yes
hands over the account. Microsoft made typing the number compulsory in its
Authenticator in May 2023 for that reason.

- **Only a sign-in from before the return opened, itself trusted**, so nobody
  who signed in during it can vouch, nor one just vouched for.
- **The number is never stored**: an HMAC-SHA256 of the sign-in's id, keyed by
  `OTP_HASH_KEY` under a label of its own. Only the new phone is shown it.
- **Three wrong numbers end the new sign-in.** Signing in again gives another
  number and three more tries, each needing the owner to type.
- **It trusts that one sign-in and ends no other.** The return closes once it
  limits nobody, but never while its owner has locked it from an alert.
"""

import hashlib
import hmac
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.modules.auth import return_service, return_trust, sessions
from app.modules.auth import service as login
from app.modules.auth.exceptions import (
    AcknowledgeNotAllowed,
    VouchNotNeeded,
    VouchNumberWrong,
    VouchRefused,
)
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.auth_session import MAX_VOUCH_FAILURES, AuthSession

_LABEL = b"return-vouch\x00"


def number_for(session_id: uuid.UUID) -> str:
    """The two digits a limited sign-in shows, the same for as long as it lives."""
    key = settings.otp_hash_key.get_secret_value().encode()
    mac = hmac.new(key, _LABEL + session_id.bytes, hashlib.sha256).digest()
    return f"{int.from_bytes(mac) % 100:02d}"


def vouch(
    db: Session,
    account_id: uuid.UUID,
    session_id: uuid.UUID,
    by_session_id: uuid.UUID | None,
    number: str,
    now: datetime,
) -> None:
    """Trust one limited sign-in, vouched for from `by_session_id`. Commits.

    The account's sessions are locked first, as every change to one is, so two
    tries count one after the other and a refresh carries the result on.
    Raises SessionNotFound, VouchNotNeeded, AcknowledgeNotAllowed,
    VouchNumberWrong and VouchRefused.
    """
    login.lock_sessions_of(db, account_id)
    target = sessions.ensure_live(db, account_id, session_id, now)
    if target.untrusted_return_id is None:
        db.rollback()
        raise VouchNotNeeded()
    found = return_service.get(db, target.untrusted_return_id)
    if not from_before(db, account_id, by_session_id, found, now):
        db.rollback()
        raise AcknowledgeNotAllowed()
    if not hmac.compare_digest(number.encode(), number_for(session_id).encode()):
        _count_wrong(db, target, now)
    _trust(db, target, found, now)
    db.commit()


def from_before(
    db: Session,
    account_id: uuid.UUID,
    by_session_id: uuid.UUID | None,
    found: AccountReturn,
    now: datetime,
) -> bool:
    """Whether that device is trusted and was signed in before the return."""
    # A token from before D-114 names no session to vouch from.
    if by_session_id is None:
        return False
    by = sessions.ensure_live(db, account_id, by_session_id, now)
    return (
        by.untrusted_return_id is None
        and login.logged_in_at(db, by_session_id) < found.opened_at
    )


def _count_wrong(db: Session, target: AuthSession, now: datetime) -> None:
    """Always raises. The try is kept, and the third ends the sign-in."""
    target.vouch_failures += 1
    target.updated_at = now
    left = MAX_VOUCH_FAILURES - target.vouch_failures
    if left > 0:
        db.commit()
        raise VouchNumberWrong(left)
    db.flush()
    login.end_sessions(db, target.account_id, now, family_id=target.family_id)
    db.commit()
    raise VouchRefused()


def _trust(db: Session, target: AuthSession, found: AccountReturn, now: datetime) -> None:
    account_id = target.account_id
    return_trust.trust(db, target, now)
    return_service.owner_is_told_it_was_proved(db, found.id, now)
    still_limits = db.scalar(
        select(sessions.has_live_limited_session(Account.id, now)).where(
            Account.id == account_id
        )
    )
    if found.closed_at is None and found.locked_at is None and not still_limits:
        found.closed_at = now
        found.closed_by = "vouch"
        found.updated_at = now
