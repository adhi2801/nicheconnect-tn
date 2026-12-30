"""Turning alerts on in a browser, and off again (E1, D-254).

The phones' rules (`device_service`, D-095 and D-116), for the same reasons:
one owner per browser, the most recently seen kept, and gone when the session
that turned it on ends: at once when it is ended, and before the next alerts
go out when its 30 days run out (`forget_expired`). A shared computer at a
shop must not go on showing the last person's deals.

Nothing here sends anything. The address is a secret: never logged, never
answered, never exported.
"""

import uuid
from datetime import datetime

from sqlalchemy import ColumnElement, case, delete, exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import web_push
from app.core.config import settings
from app.core.export import ExportedSection, allow, build_section
from app.modules.auth import service as login
from app.modules.auth.device_service import session_live
from app.modules.auth.exceptions import (
    BrowserAlertsUnavailable,
    BrowserNotFound,
    BrowserNotSupported,
    InvalidToken,
)
from app.modules.auth.models.account import Account
from app.modules.auth.models.auth_session import AuthSession
from app.modules.auth.models.push_subscription import (
    MAX_SUBSCRIPTIONS_PER_ACCOUNT,
    PushSubscription,
)

EXPORTED_TABLES = frozenset({"push_subscription"})
EXPORT_FIELDS = allow("id", "browser", "session_id", "last_seen_at", "created_at")


def our_signer() -> web_push.Signer:
    """Our key, or BrowserAlertsUnavailable while the feature is off."""
    signer = settings.web_push_signer()
    if signer is None:
        raise BrowserAlertsUnavailable()
    return signer


def turn_on(
    db: Session,
    account_id: uuid.UUID,
    session_id: uuid.UUID | None,
    *,
    browser: str,
    endpoint: str,
    p256dh: str,
    auth: str,
    now: datetime,
) -> PushSubscription:
    """Alert this browser from now on, or refresh it. Commits.

    One `INSERT ... ON CONFLICT`, so a browser two people sign in on at once
    ends with exactly one of them. The account's row is locked first, as
    everything that ends a session locks it, so a session ended while this
    waited is seen. Raises BrowserAlertsUnavailable, BrowserNotSupported for
    an address that is no known push service's, and InvalidToken.
    """
    our_signer()
    try:
        found = web_push.subscription(endpoint, p256dh, auth)
    except web_push.BadSubscription as error:
        raise BrowserNotSupported() from error
    db.execute(select(Account.id).where(Account.id == account_id).with_for_update())
    if session_id is None or not session_live(db, account_id, session_id):
        db.rollback()
        raise InvalidToken()
    fields = {
        "account_id": account_id,
        "browser": browser,
        "public_key": found.public_key,
        "auth_secret": found.auth_secret,
        "session_id": session_id,
        "last_seen_at": now,
        "updated_at": now,
    }
    row = db.scalars(
        insert(PushSubscription)
        .values(endpoint=found.endpoint, created_at=now, **fields)
        .on_conflict_do_update(
            index_elements=[PushSubscription.endpoint],
            set_={
                **fields,
                # Alerts begin when this person turned it on: a new owner is
                # never sent what happened while it was someone else's.
                "created_at": case(
                    (PushSubscription.account_id != account_id, now),
                    else_=PushSubscription.created_at,
                ),
            },
        )
        .returning(PushSubscription),
        execution_options={"populate_existing": True},
    ).one()
    _keep_most_recent(db, account_id)
    db.commit()
    return row


def _keep_most_recent(db: Session, account_id: uuid.UUID) -> None:
    kept = (
        select(PushSubscription.id)
        .where(PushSubscription.account_id == account_id)
        .order_by(PushSubscription.last_seen_at.desc(), PushSubscription.id.desc())
        .limit(MAX_SUBSCRIPTIONS_PER_ACCOUNT)
    )
    db.execute(
        delete(PushSubscription).where(
            PushSubscription.account_id == account_id, PushSubscription.id.not_in(kept)
        )
    )


def browsers_of(db: Session, account_id: uuid.UUID) -> list[PushSubscription]:
    """At most MAX_SUBSCRIPTIONS_PER_ACCOUNT, most recently seen first."""
    return list(
        db.scalars(
            select(PushSubscription)
            .where(PushSubscription.account_id == account_id)
            .order_by(PushSubscription.last_seen_at.desc(), PushSubscription.id.desc())
        )
    )


def turn_off(db: Session, account_id: uuid.UUID, subscription_id: uuid.UUID) -> None:
    """Stop alerting one of this account's browsers. Commits.

    Works while the feature is off: a person can always stop being alerted.
    Raises BrowserNotFound for an unknown id or another account's browser.
    """
    removed = db.execute(
        delete(PushSubscription)
        .where(
            PushSubscription.id == subscription_id,
            PushSubscription.account_id == account_id,
        )
        .returning(PushSubscription.id)
    ).first()
    if removed is None:
        db.rollback()
        raise BrowserNotFound()
    db.commit()


def forget_session(
    db: Session, account_id: uuid.UUID, session_id: uuid.UUID | None = None
) -> None:
    """When sessions end: the browsers they turned on; with none given, every
    one of the account's. Never commits."""
    statement = delete(PushSubscription).where(PushSubscription.account_id == account_id)
    if session_id is not None:
        statement = statement.where(PushSubscription.session_id == session_id)
    db.execute(statement)


def _live_login(now: datetime) -> ColumnElement[bool]:
    """Whether the login that turned a browser on is live: not ended, not run out."""
    return exists().where(
        AuthSession.family_id == PushSubscription.session_id,
        AuthSession.account_id == PushSubscription.account_id,
        AuthSession.revoked_at.is_(None),
        AuthSession.expires_at > now,
    )


def _goes_on(db: Session, browser: PushSubscription, now: datetime) -> bool:
    """Whether that login could still be renewed: live, or run out but kept
    while a change its owner may cancel waits, by the rule a renewal itself
    asks (`service.cancel_window_end`, D-176)."""
    latest = db.scalars(
        select(AuthSession)
        .where(
            AuthSession.family_id == browser.session_id,
            AuthSession.account_id == browser.account_id,
            AuthSession.revoked_at.is_(None),
        )
        .order_by(AuthSession.expires_at.desc())
        .limit(1)
    ).first()
    if latest is None:
        return False
    if latest.expires_at > now:
        return True
    kept_until = login.cancel_window_end(
        db,
        db.get_one(Account, browser.account_id),
        latest.family_id,
        login.logged_in_at(db, latest.family_id),
        latest.expires_at,
        now,
    )
    return kept_until is not None and kept_until > now


def to_alert(
    db: Session, subscription_id: uuid.UUID, now: datetime
) -> PushSubscription | None:
    """The browser, locked and as it is now, or None once its login is over."""
    found = db.execute(
        select(PushSubscription, _live_login(now))
        .where(PushSubscription.id == subscription_id)
        .with_for_update(of=PushSubscription)
        .execution_options(populate_existing=True)
    ).first()
    if found is None:
        return None
    browser, live = found
    return browser if live or _goes_on(db, browser, now) else None


def forget_expired(db: Session, now: datetime) -> int:
    """The browsers whose login has run out, or is gone. Commits.

    Nothing ends a login at the moment it expires, so the sender asks first.
    Locked, then asked again one by one, which only those run out ever are:
    one turned on by a new login meanwhile stays.
    """
    run_out = db.scalars(
        select(PushSubscription)
        .where(~_live_login(now))
        .order_by(PushSubscription.id)
        .with_for_update(of=PushSubscription, skip_locked=True)
        .execution_options(populate_existing=True)
    ).all()
    over = [browser.id for browser in run_out if not _goes_on(db, browser, now)]
    if over:
        db.execute(delete(PushSubscription).where(PushSubscription.id.in_(over)))
    db.commit()
    return len(over)


def export_for_account(db: Session, account_id: uuid.UUID) -> list[ExportedSection]:
    return [
        build_section(
            "alert_browsers",
            table="push_subscription",
            purpose=(
                "The browsers you turned alerts on in: which kind, and when each "
                "was last seen. The address and keys your browser gave us are not "
                "included; only our alert sender can use them."
            ),
            objects=browsers_of(db, account_id),
            fields=EXPORT_FIELDS,
        )
    ]
