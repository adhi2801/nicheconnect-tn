"""The owner locking their account from an alert about a sign-in (AU1).

"That wasn't me" has to work from the alert itself, on a phone that may be
signed out, and from any device signed in before. It ends every sign-in the
return limits, and until it is lifted every code login is a limited one.

- **It never touches the owner:** a trusted sign-in stays, nothing is
  transferred or erased, and no money moves.
- **The link is never stored.** It is an HMAC-SHA256 of the return's id, keyed
  by `OTP_HASH_KEY` under a label of its own, made again when an alert is
  sent; the row keeps only its hash. It names one return, so it does nothing
  once that return has closed or its lock was lifted, and tapped twice it is
  a lock once.
- **The link alone is not enough:** the app must also show the account pass it
  was given at a trusted sign-in, so an alert read off a lock screen, or
  forwarded, locks nobody out. Every refusal is the same one.
- **It is lifted** by the proof that settles the return, or by the earlier
  device that could have vouched, which already has more power than that.
"""

import hmac
import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.modules.auth import account_pass, return_service, return_vouch
from app.modules.auth import service as login
from app.modules.auth.exceptions import (
    AcknowledgeNotAllowed,
    LockLinkInvalid,
    NothingToLock,
)
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.return_link import hash_of


def lock_from_alert(
    db: Session, link: str, pass_shown: str | None, now: datetime
) -> None:
    """Lock the account an alert is about. Commits. Raises LockLinkInvalid."""
    found = db.get(AccountReturn, uuid.UUID(link.partition(".")[0]))
    if (
        found is None
        or found.lock_token_hash is None
        or not hmac.compare_digest(found.lock_token_hash, hash_of(link))
        or not account_pass.holds(found.account_id, pass_shown, now)
    ):
        raise LockLinkInvalid()
    return_id = found.id
    login.lock_sessions_of(db, found.account_id)
    # Read again under the lock: it may have been settled while this waited.
    waiting = return_service.open_return(db, found.account_id)
    if waiting is None or waiting.id != return_id:
        db.rollback()
        raise LockLinkInvalid()
    db.refresh(waiting)
    if waiting.lock_token_hash is None:
        # Lifted while this waited.
        db.rollback()
        raise LockLinkInvalid()
    _lock(db, waiting, now)


def lock_from_session(
    db: Session, account_id: uuid.UUID, by_session_id: uuid.UUID | None, now: datetime
) -> None:
    """Lock it from a device signed in before. Commits. Raises NothingToLock
    and AcknowledgeNotAllowed."""
    _lock(db, _settled_by(db, account_id, by_session_id, now), now)


def unlock(
    db: Session, account_id: uuid.UUID, by_session_id: uuid.UUID | None, now: datetime
) -> None:
    """Lift the lock, from the same devices. The lock ended every sign-in it was
    about, so the return is over: the next one is judged afresh, and its owner
    told again. Commits. Raises as `lock_from_session`."""
    found = _settled_by(db, account_id, by_session_id, now)
    found.locked_at = None
    # The alert has been answered, so its link is spent.
    found.lock_token_hash = None
    found.updated_at = now
    db.flush()
    return_service.over_if_unused(db, account_id, now)
    db.commit()


def _settled_by(
    db: Session, account_id: uuid.UUID, by_session_id: uuid.UUID | None, now: datetime
) -> AccountReturn:
    """The open return, its account locked, that this device may answer for."""
    login.lock_sessions_of(db, account_id)
    found = return_service.open_return(db, account_id)
    if found is None:
        db.rollback()
        raise NothingToLock()
    if not return_vouch.from_before(db, account_id, by_session_id, found, now):
        db.rollback()
        raise AcknowledgeNotAllowed()
    return found


def _lock(db: Session, found: AccountReturn, now: datetime) -> None:
    return_service.end_limited_sign_ins(db, found, now)
    if found.locked_at is None:
        found.locked_at = now
        found.updated_at = now
    db.commit()
