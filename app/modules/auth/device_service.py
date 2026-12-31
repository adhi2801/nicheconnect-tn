"""Registering the phones that receive push notifications (item 9, D-095).

The apps call `register` on every start and whenever Firebase or Apple hands
them a new token; it is safe to repeat. Three rules, each with a reason:

1. **One owner per token.** A token registered by a second account moves to
   it. A phone handed on keeps its token, and the last person's deals and
   payments must stop appearing on it.
2. **At most `MAX_DEVICES_PER_ACCOUNT` per account**, keeping the most
   recently seen. Every reinstall makes a new token, and the old ones lead
   nowhere. The account's row is locked first, so two registrations at once
   cannot both see room for one more.
3. **Gone when the person leaves.** Each token remembers the session that
   registered it, and ending that session removes it, however it ends: a
   logout, ending it from another device, logging out everywhere, a moved
   phone number, a suspension (D-116). A token registered before sessions
   were named goes when its phone logs out with it, or everywhere.

A limited session (AU1), perhaps a new holder of the number, reaches only the
phones that sessions of its own return registered. The owner's are still the
ones to be alerted, so it can neither take one over, remove one, nor push one
out by registering many.

A token is personal data: never logged, never in a URL, never in a response.
"""

import uuid
from datetime import datetime

from sqlalchemy import ColumnElement, delete, exists, select, true
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.export import ExportedSection, allow, build_section
from app.modules.auth.exceptions import (
    ContinuityRequired,
    DeviceNotFound,
    InvalidToken,
)
from app.modules.auth.models.account import Account
from app.modules.auth.models.account_return import AccountReturn
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.device_token import MAX_DEVICES_PER_ACCOUNT, DeviceToken

EXPORTED_TABLES = frozenset({"device_token"})
# The token itself is never exported (app/core/export.py refuses the name): it
# is an address only our push sender can use, and the platform and dates say
# all a person needs to recognise their own phones.
EXPORT_FIELDS = allow(
    "id", "platform", "app_version", "session_id", "last_seen_at", "created_at"
)


def register(
    db: Session,
    account_id: uuid.UUID,
    *,
    token: str,
    platform: str,
    app_version: str | None,
    now: datetime,
    session_id: uuid.UUID | None = None,
    limited_by: uuid.UUID | None = None,
) -> DeviceToken:
    """Record this phone for this account and session, or refresh it. Commits.

    One `INSERT ... ON CONFLICT`, so a token registered by two accounts at
    once ends with exactly one of them, never an error. The account's row
    is locked first, as everything that ends a session locks it, so a
    session ended while this waited is seen, and its phone is refused
    rather than registered to a session that no longer exists (D-116).
    Raises InvalidToken for that.

    A limited session (`limited_by`) showing a token one of the owner's
    sessions registered is refused, and the phone stays the owner's, so their
    alerts still reach it. Raises ContinuityRequired for that.
    """
    db.execute(select(Account.id).where(Account.id == account_id).with_for_update())
    if session_id is not None and not session_live(db, account_id, session_id):
        db.rollback()
        raise InvalidToken()
    device = db.scalars(
        insert(DeviceToken)
        .values(
            account_id=account_id,
            platform=platform,
            token=token,
            app_version=app_version,
            session_id=session_id,
            last_seen_at=now,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=[DeviceToken.token],
            set_={
                "account_id": account_id,
                "platform": platform,
                "app_version": app_version,
                "session_id": session_id,
                "last_seen_at": now,
                "updated_at": now,
            },
            # Another account's token still moves (rule 1), limited or not.
            where=(DeviceToken.account_id != account_id) | _reached_by(limited_by),
        )
        .returning(DeviceToken),
        execution_options={"populate_existing": True},
    ).one_or_none()
    if device is None:
        db.rollback()
        raise ContinuityRequired()
    _keep_most_recent(db, account_id, limited_by)
    db.commit()
    return device


def _reached_by(limited_by: uuid.UUID | None) -> ColumnElement[bool]:
    """The phones a caller may refresh and remove: any of the account's, or,
    for a limited session, only those its own return's sessions registered. A
    phone from before sessions were named (D-116) is the owner's."""
    if limited_by is None:
        return true()
    return DeviceToken.session_id.in_(
        select(AuthSession.family_id).where(AuthSession.untrusted_return_id == limited_by)
    )


def session_live(db: Session, account_id: uuid.UUID, session_id: uuid.UUID) -> bool:
    """Whether the session has a row not yet revoked, as every request checks."""
    found = db.scalar(
        select(AuthSession.id)
        .where(
            AuthSession.account_id == account_id,
            AuthSession.family_id == session_id,
            AuthSession.revoked_at.is_(None),
        )
        .limit(1)
    )
    return found is not None


def forget_session(
    db: Session, account_id: uuid.UUID, session_id: uuid.UUID | None = None
) -> None:
    """When sessions end: the phones they registered. Never commits.

    One session's (`session_id`), or, with none given, every phone of the
    account, since every session of it ended.
    """
    statement = delete(DeviceToken).where(DeviceToken.account_id == account_id)
    if session_id is not None:
        statement = statement.where(DeviceToken.session_id == session_id)
    db.execute(statement)


def _keep_most_recent(
    db: Session, account_id: uuid.UUID, limited_by: uuid.UUID | None = None
) -> None:
    """Forget all but the account's most recently seen phones.

    The owner's phones and a limited session's are counted apart, so neither
    pushes the other's out. While a return is open, a phone from before it is
    kept whatever the count: it is one of those being alerted.
    """
    if limited_by is None:
        counted = ~exists().where(
            AuthSession.family_id == DeviceToken.session_id,
            AuthSession.untrusted_return_id.is_not(None),
        )
    else:
        counted = _reached_by(limited_by)
    kept = (
        select(DeviceToken.id)
        .where(DeviceToken.account_id == account_id, counted)
        .order_by(DeviceToken.last_seen_at.desc(), DeviceToken.id.desc())
        .limit(MAX_DEVICES_PER_ACCOUNT)
    )
    being_alerted = exists().where(
        AccountReturn.account_id == account_id,
        AccountReturn.closed_at.is_(None),
        AccountReturn.opened_at > DeviceToken.created_at,
    )
    forgotten = delete(DeviceToken).where(
        DeviceToken.account_id == account_id, counted, DeviceToken.id.not_in(kept)
    )
    if limited_by is None:
        forgotten = forgotten.where(~being_alerted)
    db.execute(forgotten)


def remove(
    db: Session,
    account_id: uuid.UUID,
    device_id: uuid.UUID,
    *,
    limited_by: uuid.UUID | None = None,
) -> None:
    """Stop pushing to one of this account's phones. Commits.

    Raises DeviceNotFound for an unknown id, another account's device, or
    the owner's while a limited session asks (`limited_by`).
    """
    removed = db.execute(
        delete(DeviceToken)
        .where(
            DeviceToken.id == device_id,
            DeviceToken.account_id == account_id,
            _reached_by(limited_by),
        )
        .returning(DeviceToken.id)
    ).first()
    if removed is None:
        db.rollback()
        raise DeviceNotFound()
    db.commit()


def forget_token(
    db: Session,
    account_id: uuid.UUID,
    token: str,
    *,
    limited_by: uuid.UUID | None = None,
) -> None:
    """On logging out of a phone: its token, if it is this account's, and not
    the owner's when a limited session is what logs out (`limited_by`).

    Never commits and never says whether it existed: logout looks the same
    whatever it is given.
    """
    db.execute(
        delete(DeviceToken).where(
            DeviceToken.token == token,
            DeviceToken.account_id == account_id,
            _reached_by(limited_by),
        )
    )


def forget_all(db: Session, account_id: uuid.UUID) -> None:
    """On logging out everywhere: every phone of this account. Never commits."""
    db.execute(delete(DeviceToken).where(DeviceToken.account_id == account_id))


def export_for_account(db: Session, account_id: uuid.UUID) -> list[ExportedSection]:
    rows = list(
        db.scalars(
            select(DeviceToken)
            .where(DeviceToken.account_id == account_id)
            .order_by(DeviceToken.last_seen_at.desc())
        ).all()
    )
    return [
        build_section(
            "devices",
            table="device_token",
            purpose=(
                "The phones registered to receive push notifications for you: "
                "which kind of phone, which app version, and when each last "
                "checked in. The address the phone gave us is not included; "
                "only our notification sender can use it."
            ),
            objects=rows,
            fields=EXPORT_FIELDS,
        )
    ]
