"""Where an account is logged in, and ending one session (item 81, D-114).

A session, to its owner, is one login: the family of refresh tokens that
login rotated through (D-008). Its id is the family's, which every access
token of it carries as `sid`. Only the family's latest row is live; its
creation is the last refresh, so "last active" is at most one access
token's 15 minutes behind the truth.

Ending one session lives in `me` (`me.session_service`), which spends the
code and tells the owner; the rules about which sessions are live, and
ending them, live here beside the other access checks.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import (
    ColumnElement,
    Select,
    Subquery,
    exists,
    func,
    literal,
    select,
    true,
    tuple_,
    update,
)
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased

from app.core.pagination import Slice, build_slice, decode_cursor
from app.modules.auth import return_service
from app.modules.auth import service as login
from app.modules.auth.exceptions import AcknowledgeNotAllowed, SessionNotFound
from app.modules.auth.models.account import Account
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.schemas import SignInMethod

# How long a new sign-in stays on its owner's attention list (D-114): long
# enough to be seen by someone who opens the app weekly.
RECENT_SIGN_IN = timedelta(days=7)


@dataclass(frozen=True)
class LiveSession:
    """One login still able to refresh, as its owner sees it."""

    id: uuid.UUID
    platform: str | None
    label: str | None
    signed_in_at: datetime
    last_active_at: datetime
    expires_at: datetime
    signed_in_with: SignInMethod
    acknowledged_at: datetime | None = None
    # A return limits it (AU1).
    limited: bool = False


def is_live(now: datetime) -> ColumnElement[bool]:
    """A family's latest row, still able to refresh: unused, not ended, not expired."""
    return (
        AuthSession.used_at.is_(None)
        & AuthSession.revoked_at.is_(None)
        & (AuthSession.expires_at > now)
    )


def has_live_limited_session(
    account_id: InstrumentedAttribute[uuid.UUID], now: datetime
) -> ColumnElement[bool]:
    """Whether an account has a live session that a return limits (AU1).

    A condition, for the query that reads the rows asking. For the other side
    of a deal, told that a sign-in is not confirmed: gone as soon as that
    session ends, runs out, or is confirmed.
    """
    return exists().where(
        AuthSession.account_id == account_id,
        AuthSession.untrusted_return_id.is_not(None),
        is_live(now),
    )


def account_for_token(
    db: Session, account_id: uuid.UUID, session_id: uuid.UUID | None
) -> tuple[Account | None, bool, uuid.UUID | None]:
    """The token's account, whether its session is still live, and the return
    that limits it (AU1; None: trusted). One query.

    A session is ended when every row of its family is revoked, which is
    what every logout does (`service.end_sessions`). A token without a
    session id (signed before D-114) counts as live, as every token did
    before; it expires within 15 minutes of the release.
    """
    if session_id is None:
        return db.get(Account, account_id), True, None
    live = (
        exists()
        .where(
            AuthSession.family_id == session_id,
            AuthSession.account_id == Account.id,
            AuthSession.revoked_at.is_(None),
        )
        .label("live")
    )
    limited_by = (
        select(AuthSession.untrusted_return_id)
        .where(
            AuthSession.family_id == session_id,
            AuthSession.account_id == Account.id,
            AuthSession.revoked_at.is_(None),
            AuthSession.untrusted_return_id.is_not(None),
        )
        .limit(1)
        .scalar_subquery()
    )
    found = db.execute(
        select(Account, live, limited_by).where(Account.id == account_id)
    ).first()
    if found is None:
        return None, False, None
    return found[0], bool(found[1]), found[2]


def _signed_in_with(row: AuthSession) -> SignInMethod:
    if row.second_factor_at is not None:
        return "two_factors"
    if row.passkey_at is not None:
        return "passkey"
    return "phone_code"


def _reached_by(limited_by: uuid.UUID | None) -> ColumnElement[bool]:
    """The sessions a caller may see and end: all of the account's, or, for a
    limited one, only those its own return limits. The owner's read to it as
    if they were not there (AU1)."""
    if limited_by is None:
        return true()
    return AuthSession.untrusted_return_id == limited_by


def _live_sessions(
    account_id: uuid.UUID, now: datetime, limited_by: uuid.UUID | None = None
) -> tuple[Select[AuthSession, datetime], Subquery]:
    """The account's live rows, each with its sign-in time, newest sign-in first.

    The sign-in time is the family's first row (`service.logged_in_at`),
    read by a subquery on `ix_auth_session_family_id`, so the whole list is
    one statement whatever its length.
    """
    first = aliased(AuthSession)
    signed_in_at = (
        select(func.min(first.created_at))
        .where(first.family_id == AuthSession.family_id)
        .scalar_subquery()
        .label("signed_in_at")
    )
    live = (
        select(AuthSession, signed_in_at)
        .where(
            AuthSession.account_id == account_id, is_live(now), _reached_by(limited_by)
        )
        .subquery()
    )
    row = aliased(AuthSession, live)
    statement = select(row, live.c.signed_in_at).order_by(
        live.c.signed_in_at.desc(), live.c.family_id.desc()
    )
    return statement, live


def _to_live(session: AuthSession, signed_in_at: datetime) -> LiveSession:
    return LiveSession(
        id=session.family_id,
        platform=session.client_platform,
        label=session.client_label,
        signed_in_at=signed_in_at,
        last_active_at=session.created_at,
        expires_at=session.expires_at,
        signed_in_with=_signed_in_with(session),
        acknowledged_at=session.sign_in_acknowledged_at,
        limited=session.untrusted_return_id is not None,
    )


def list_live(
    db: Session,
    account_id: uuid.UUID,
    now: datetime,
    *,
    limit: int,
    cursor: str | None = None,
    limited_by: uuid.UUID | None = None,
) -> Slice[LiveSession]:
    """The account's live sessions, latest sign-in first, a keyset page. One query.

    Raises InvalidCursor for a cursor that was not ours.
    """
    statement, live = _live_sessions(account_id, now, limited_by)
    if cursor is not None:
        after_at, after_id = decode_cursor(cursor)
        statement = statement.where(
            # Row values against literals, as `older_than_cursor` explains.
            tuple_(live.c.signed_in_at, live.c.family_id)
            < tuple_(literal(after_at), literal(after_id))
        )
    found = [
        _to_live(session, started)
        for session, started in db.execute(statement.limit(limit + 1)).all()
    ]
    return build_slice(found, limit, key=lambda item: (item.signed_in_at, item.id))


def recent_sign_ins(
    db: Session,
    account_id: uuid.UUID,
    now: datetime,
    *,
    excluding: uuid.UUID | None,
    limit: int,
) -> list[LiveSession]:
    """Live sessions signed in within `RECENT_SIGN_IN`, but not `excluding`. One query.

    For the attention list: a sign-in its owner did not make is the first
    sign of a SIM swap, and a list of sessions nobody opens tells nobody.
    """
    statement, live = _live_sessions(account_id, now)
    statement = statement.where(
        live.c.signed_in_at > now - RECENT_SIGN_IN,
        live.c.sign_in_acknowledged_at.is_(None),
    )
    if excluding is not None:
        statement = statement.where(live.c.family_id != excluding)
    return [
        _to_live(session, started)
        for session, started in db.execute(statement.limit(limit)).all()
    ]


def ensure_live(
    db: Session,
    account_id: uuid.UUID,
    session_id: uuid.UUID,
    now: datetime,
    *,
    limited_by: uuid.UUID | None = None,
) -> AuthSession:
    """The session's live row; refused, as not found, if not this account's, not
    live, or the owner's while a limited session asks (`limited_by`).

    Another account's session reads exactly as one that never existed, so
    nobody learns another person's session ids (security.md section 2).
    """
    found = db.scalars(
        select(AuthSession)
        .where(
            AuthSession.account_id == account_id,
            AuthSession.family_id == session_id,
            is_live(now),
            _reached_by(limited_by),
        )
        .execution_options(populate_existing=True)
    ).first()
    if found is None:
        db.rollback()
        raise SessionNotFound()
    return found


def end_one(
    db: Session,
    account_id: uuid.UUID,
    session_id: uuid.UUID,
    now: datetime,
    *,
    limited_by: uuid.UUID | None = None,
) -> AuthSession:
    """End one of the account's live sessions, returning its last row. The caller commits.

    Locked first, as every way of ending a session is (`service.end_sessions`),
    so a refresh at the same moment cannot outlive it; then checked, under
    the lock, since another request may have ended it while this one waited.
    Raises SessionNotFound.
    """
    login.lock_sessions_of(db, account_id)
    found = ensure_live(db, account_id, session_id, now, limited_by=limited_by)
    login.end_sessions(db, account_id, now, family_id=session_id)
    if limited_by is None and found.untrusted_return_id is not None:
        return_service.over_if_unused(db, account_id, now)
    return found


def end_limited(
    db: Session, account_id: uuid.UUID, return_id: uuid.UUID, now: datetime
) -> int:
    """End the sessions one return limits, and forget their phones. The caller
    commits. Returns how many were still active.

    What "log out everywhere" does for a limited session: the owner's
    sessions, their phones and their assistants' tokens are not its to end.
    """
    login.lock_sessions_of(db, account_id)
    families = set(
        db.scalars(
            select(AuthSession.family_id).where(
                AuthSession.account_id == account_id,
                AuthSession.untrusted_return_id == return_id,
                AuthSession.revoked_at.is_(None),
            )
        )
    )
    return sum(
        login.end_sessions(db, account_id, now, family_id=family) for family in families
    )


def acknowledge(
    db: Session,
    account_id: uuid.UUID,
    session_id: uuid.UUID,
    by_session_id: uuid.UUID | None,
    now: datetime,
) -> None:
    """The owner says this sign-in was theirs, so it leaves the attention list (D-120).

    Only from a session that signed in **before** it: the owner's existing
    phone may vouch for their new laptop, but whoever signed in last, which
    is where an intruder always is, can never vouch for their own earliest
    sign-in, so the owner always sees it. Locked first, as ending a session
    is, so a refresh at the same moment carries the acknowledgement on. The
    caller commits. Raises SessionNotFound and AcknowledgeNotAllowed.
    """
    login.lock_sessions_of(db, account_id)
    ensure_live(db, account_id, session_id, now)
    # A token from before D-114 names no session to vouch from. A session
    # vouching for itself fails the comparison below: no login is earlier
    # than itself.
    if by_session_id is None:
        db.rollback()
        raise AcknowledgeNotAllowed()
    ensure_live(db, account_id, by_session_id, now)
    if not login.logged_in_at(db, by_session_id) < login.logged_in_at(db, session_id):
        db.rollback()
        raise AcknowledgeNotAllowed()
    db.execute(
        update(AuthSession)
        .where(
            AuthSession.family_id == session_id,
            AuthSession.sign_in_acknowledged_at.is_(None),
        )
        .values(sign_in_acknowledged_at=now, updated_at=now)
    )
