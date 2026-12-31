"""Notification rules: record what happened, for one account (D-023).

Creating a notification never sends anything by itself. Delivery (WhatsApp
alerts, D-022) is a separate step that reads these rows, so a failure to
deliver can never lose the record or break the action that caused it.

A brand is a team (D-148 piece 2): a notice to a brand's owner about the
work is copied to each live member whose role holds that work's act
(`auth.brand_acts.NOTICE_ACTS`), never to whoever on the team did it; and a
creator told of a member's act is shown that member's first name. The
notice keeps the membership's id, never the name: the name is read when the
notice is (`readable_details`), so erasing a member erases it everywhere.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import (
    ColumnElement,
    CursorResult,
    and_,
    exists,
    func,
    insert,
    or_,
    select,
    true,
    update,
)
from sqlalchemy import delete as sa_delete
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.core.export import (
    MAX_ROWS_PER_SECTION,
    ExportedSection,
    allow,
    build_section,
)
from app.core.pagination import Slice, build_slice, older_than_cursor
from app.modules.auth import brand_access, brand_acts
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import BrandMember
from app.modules.auth.models.push_subscription import PushSubscription
from app.modules.notifications.delivery_models import NotificationDelivery
from app.modules.notifications.exceptions import NotificationNotFound
from app.modules.notifications.models import Notification
from app.modules.notifications.preference_models import NotificationPreference

# Tables this module answers for in a data export. The completeness test in
# tests/modules/me/test_export_api.py reads this, so a new table here
# cannot be left out of an export by accident.
EXPORTED_TABLES = frozenset({"notification", "notification_delivery"})

# Where a notice keeps the team member who acted (D-148): their membership.
ACTING_MEMBER = "acting_member_id"
# Where a hand-over notice keeps the brand's new owner (D-151): the
# membership they held until that moment.
NEW_OWNER_MEMBER = "new_owner_member_id"
# The member whose sign-in is in question (AU1).
UNUSUAL_MEMBER = "unusual_member_id"
# Each kept membership, and the key its first name is shown under.
_NAMED: dict[str, str] = {
    ACTING_MEMBER: "acting_first_name",
    NEW_OWNER_MEMBER: "new_owner_first_name",
    UNUSUAL_MEMBER: "unusual_first_name",
}

EXPORT_FIELDS = allow(
    "id",
    "notification_type",
    "campaign_id",
    "application_id",
    "details",
    "read_at",
    "created_at",
    "updated_at",
)


DELIVERY_EXPORT_FIELDS = allow(
    "notification_id", "channel", "state", "reason", "tries", "send_at", "sent_at"
)


def record(
    db: Session,
    *,
    account_id: uuid.UUID,
    notification_type: str,
    now: datetime,
    campaign_id: uuid.UUID | None = None,
    application_id: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
) -> Notification:
    """Add a notification, and its copies to the brand's team. The caller
    commits, as part of its own work.

    At most two queries more, and only when a member acts or the notice is
    one a team hears: who the recipient is, and the team.
    """
    shown = dict(details or {})
    acting = brand_access.acting(db)
    if _may_name_member(acting, notification_type, account_id):
        recipient = db.get(Account, account_id)
        if recipient is not None and recipient.role == "creator":
            shown[ACTING_MEMBER] = str(_member_id(acting))
    notification = _add(
        db, account_id, notification_type, now, campaign_id, application_id, shown
    )
    record_many(
        db,
        notification_type=notification_type,
        now=now,
        campaign_id=campaign_id,
        application_id=application_id,
        to=[
            (member_account, _team_copy(shown, brand_id, brand_name))
            for _, member_account, brand_id, brand_name in _team_hearing(
                db, notification_type, {account_id}, acting
            )
        ],
    )
    return notification


def _may_name_member(
    acting: brand_access.Acting | None, notification_type: str, account_id: uuid.UUID
) -> bool:
    """Whether a notice to `account_id` names the team member acting, should
    its recipient be a creator: only a member's own act, never to themselves."""
    return (
        acting is not None
        and acting.member_id is not None
        and notification_type in brand_acts.NAMED_TO_CREATORS
        and account_id != acting.account_id
    )


def _member_id(acting: brand_access.Acting | None) -> uuid.UUID:
    if acting is None or acting.member_id is None:
        raise RuntimeError("Only a member's act names a member (D-148)")
    return acting.member_id


def _team_hearing(
    db: Session,
    notification_type: str,
    owners: set[uuid.UUID],
    acting: brand_access.Acting | None,
) -> list[tuple[uuid.UUID, uuid.UUID, uuid.UUID, str]]:
    """(owner, member, brand id, brand name) for each member who hears a
    notice of this kind to one of `owners`, in one query for all of them;
    none, and no query, when no role hears this kind. Never whoever acted,
    unless the clock did (`brand_acts.BY_THE_CLOCK`)."""
    roles = brand_acts.roles_hearing(notification_type)
    if not roles or not owners:
        return []
    team = db.execute(
        select(Brand.account_id, BrandMember.account_id, Brand.id, Brand.name)
        .join(Brand, Brand.id == BrandMember.brand_id)
        .join(Account, Account.id == BrandMember.account_id)
        .where(
            Brand.account_id.in_(owners),
            BrandMember.removed_at.is_(None),
            BrandMember.role.in_(roles),
            # A suspended or departed member acts for nobody, so hears nothing.
            Account.suspended_at.is_(None),
            Account.deleted_at.is_(None),
        )
        .order_by(BrandMember.created_at, BrandMember.id)
    )
    return [
        (owner, member, brand_id, brand_name)
        for owner, member, brand_id, brand_name in team
        if acting is None
        or member != acting.account_id
        or notification_type in brand_acts.BY_THE_CLOCK
    ]


def _team_copy(
    shown: dict[str, Any], brand_id: uuid.UUID, brand_name: str
) -> dict[str, Any]:
    # Someone in several brands needs to know which one it is for.
    return {**shown, "for_brand_id": str(brand_id), "for_brand_name": brand_name}


@dataclass(frozen=True)
class Notice:
    """One notice for `record_each`: to whom, about which deal, saying what."""

    account_id: uuid.UUID
    campaign_id: uuid.UUID | None
    application_id: uuid.UUID | None
    details: dict[str, Any]


def record_each(
    db: Session, *, notification_type: str, now: datetime, notices: list[Notice]
) -> None:
    """`record` for many notices of one kind, each to its own account about
    its own deal, in one statement and at most two reads however many
    (audit C16, D-184): who the recipients are, and their teams, each read
    once for all of them. Names the acting member and copies to a team
    exactly as `record` does, for every notice, two to one account included.
    The caller commits.
    """
    if not notices:
        return
    acting = brand_access.acting(db)
    may_name = {
        n.account_id
        for n in notices
        if _may_name_member(acting, notification_type, n.account_id)
    }
    creators = (
        set(
            db.scalars(
                select(Account.id).where(
                    Account.id.in_(may_name), Account.role == "creator"
                )
            ).all()
        )
        if may_name
        else set()
    )
    team = _team_hearing(db, notification_type, {n.account_id for n in notices}, acting)
    rows: list[tuple[uuid.UUID, Notice, dict[str, Any]]] = []
    for notice in notices:
        shown = dict(notice.details)
        if notice.account_id in creators:
            shown[ACTING_MEMBER] = str(_member_id(acting))
        rows.append((notice.account_id, notice, shown))
        rows.extend(
            (member, notice, _team_copy(shown, brand_id, brand_name))
            for owner, member, brand_id, brand_name in team
            if owner == notice.account_id
        )
    db.execute(
        insert(Notification),
        [
            {
                "account_id": account_id,
                "notification_type": notification_type,
                "campaign_id": notice.campaign_id,
                "application_id": notice.application_id,
                "details": details,
                "created_at": now,
                "updated_at": now,
            }
            for account_id, notice, details in rows
        ],
    )


def record_many(
    db: Session,
    *,
    notification_type: str,
    now: datetime,
    to: list[tuple[uuid.UUID, dict[str, Any]]],
    campaign_id: uuid.UUID | None = None,
    application_id: uuid.UUID | None = None,
) -> None:
    """One notice of a kind to each of many accounts, in one statement.

    For a fan-out (a brand's team, every creator waiting on a brand): the
    ORM writes one INSERT per row when the database makes the ids, so this
    writes the rows itself. Copies nobody else, names nobody. The caller
    commits.
    """
    if not to:
        return
    db.execute(
        insert(Notification),
        [
            {
                "account_id": account_id,
                "notification_type": notification_type,
                "campaign_id": campaign_id,
                "application_id": application_id,
                "details": details,
                "created_at": now,
                "updated_at": now,
            }
            for account_id, details in to
        ],
    )


def readable_details(db: Session, rows: list[Notification]) -> list[dict[str, Any]]:
    """Each notification's details as its reader sees them, in one query at most.

    A member's act names them by their first name, read now from their
    membership, whether or not they are still on the team; a membership
    erased with its account names nobody.
    """
    members = {row.details[key] for row in rows for key in _NAMED if key in row.details}
    names: dict[str, str] = {}
    if members:
        names = {
            str(member_id): first_name
            for member_id, first_name in db.execute(
                select(BrandMember.id, BrandMember.first_name).where(
                    BrandMember.id.in_([uuid.UUID(m) for m in members])
                )
            ).all()
        }
    shown = []
    for row in rows:
        details = {k: v for k, v in row.details.items() if k not in _NAMED}
        for key, shown_as in _NAMED.items():
            name = names.get(row.details.get(key, ""))
            if name is not None:
                details[shown_as] = name
        shown.append(details)
    return shown


def _add(
    db: Session,
    account_id: uuid.UUID,
    notification_type: str,
    now: datetime,
    campaign_id: uuid.UUID | None,
    application_id: uuid.UUID | None,
    details: dict[str, Any],
) -> Notification:
    notification = Notification(
        account_id=account_id,
        notification_type=notification_type,
        campaign_id=campaign_id,
        application_id=application_id,
        details=details,
        created_at=now,
        updated_at=now,
    )
    db.add(notification)
    return notification


def _shown_since(limited_since: datetime | None) -> ColumnElement[bool]:
    """The notices a caller may see and mark: all, or, for a session limited
    since a moment, only those about work begun then or since (AU1).

    By when the campaign and the application began, never by the notice's own
    date: a new notice about an old deal is still about the owner's deal. One
    about neither is about the account itself (its passkeys, its number, its
    other sign-ins), so it is the owner's alone.
    """
    if limited_since is None:
        return true()
    links = (Notification.campaign_id, Notification.application_id)
    return and_(
        or_(*(link.is_not(None) for link in links)),
        # A copy to someone on a brand's team is the brand's business, and a
        # limited sign-in is on nobody's team.
        ~Notification.details.has_key("for_brand_id"),
        *(or_(link.is_(None), _began_at_or_after(link, limited_since)) for link in links),
    )


def _began_at_or_after(
    link: InstrumentedAttribute[uuid.UUID | None], moment: datetime
) -> ColumnElement[bool]:
    """Whether what a notice links to was made at or after `moment`, as
    `return_seal.began_since` says of every other row.

    The table is reached by the notice's own foreign key: campaigns sit in a
    layer above this one, which must not import them (D-099).
    """
    [key] = link.property.columns[0].foreign_keys
    linked = key.column.table
    return exists().where(key.column == link, linked.c.created_at >= moment)


def list_for_account(
    db: Session,
    account_id: uuid.UUID,
    *,
    limit: int,
    cursor: str | None = None,
    unread_only: bool = False,
    limited_since: datetime | None = None,
) -> Slice[Notification]:
    """One account's notifications, newest first."""
    query = select(Notification).where(
        Notification.account_id == account_id, _shown_since(limited_since)
    )
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    if cursor is not None:
        query = query.where(
            older_than_cursor(Notification.created_at, Notification.id, cursor)
        )
    rows = list(
        db.scalars(
            query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(
                limit + 1
            )
        ).all()
    )
    return build_slice(rows, limit, key=lambda row: (row.created_at, row.id))


def get_own(
    db: Session,
    notification_id: uuid.UUID,
    account_id: uuid.UUID,
    limited_since: datetime | None = None,
) -> Notification:
    """A notification belonging to this account.

    Raises NotificationNotFound for an unknown id, someone else's, or one a
    limited session may not see, never 403, so its existence is not confirmed.
    """
    notification = db.scalars(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.account_id == account_id,
            _shown_since(limited_since),
        )
    ).first()
    if notification is None:
        raise NotificationNotFound()
    return notification


def unread_count(
    db: Session, account_id: uuid.UUID, limited_since: datetime | None = None
) -> int:
    # COUNT always returns a row; `or 0` only settles the Optional type.
    count = db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.account_id == account_id,
            Notification.read_at.is_(None),
            _shown_since(limited_since),
        )
    )
    return count or 0


def mark_read(db: Session, notification: Notification, now: datetime) -> Notification:
    """Mark one as read. Reading it again keeps the first time."""
    if notification.read_at is None:
        notification.read_at = now
        notification.updated_at = now
        db.commit()
        db.refresh(notification)
    else:
        db.rollback()
    return notification


def mark_all_read(
    db: Session,
    account_id: uuid.UUID,
    now: datetime,
    limited_since: datetime | None = None,
) -> int:
    """Mark every unread notification read. Returns how many changed.

    A limited session's own only: the alert that it signed in must stay
    unread for the owner.
    """
    # SQLAlchemy types Session.execute() as Result[Any], which has no rowcount.
    # An UPDATE returns a CursorResult at runtime, and that is where rowcount
    # lives; the cast is type-checker-only and emits no runtime code.
    result = cast(
        "CursorResult[Any]",
        db.execute(
            update(Notification)
            .where(
                Notification.account_id == account_id,
                Notification.read_at.is_(None),
                _shown_since(limited_since),
            )
            .values(read_at=now, updated_at=now)
        ),
    )
    db.commit()
    return result.rowcount


def export_for_account(db: Session, account_id: uuid.UUID) -> list[ExportedSection]:
    """This account's notifications, for a data export.

    `details` holds rendering values: a campaign title, the other side's
    public handle, a brand's name, and, for a team member's act, their
    membership's id, never their name or number, so nothing private about
    anyone else travels with it.
    """
    rows = list(
        db.scalars(
            select(Notification)
            .where(Notification.account_id == account_id)
            .order_by(Notification.created_at, Notification.id)
            .limit(MAX_ROWS_PER_SECTION + 1)
        ).all()
    )
    deliveries = list(
        db.scalars(
            select(NotificationDelivery)
            .join(Notification, Notification.id == NotificationDelivery.notification_id)
            .where(Notification.account_id == account_id)
            .order_by(NotificationDelivery.created_at, NotificationDelivery.id)
            .limit(MAX_ROWS_PER_SECTION + 1)
        ).all()
    )
    return [
        build_section(
            "notifications",
            table="notification",
            purpose=(
                "Alerts we raised for you about campaigns, applications, deal "
                "memos and proof of work, so you can see what happened and when."
            ),
            objects=rows,
            fields=EXPORT_FIELDS,
        ),
        build_section(
            "alerts_sent",
            table="notification_delivery",
            purpose=(
                "What became of each alert we tried to send you outside the app: "
                "which notice, when, and whether it was sent, still waits, failed "
                "or was not needed."
            ),
            objects=deliveries,
            fields=DELIVERY_EXPORT_FIELDS,
        ),
    ]


def erase_for_account(db: Session, account_id: uuid.UUID) -> None:
    """On deleting the account (D-122): every notification, what became of each
    alert with it (CASCADE), and its preferences. Never commits.

    Its browsers are locked first, the order the sender and a logout take
    them in: a browser, then what was sent to it (D-254).
    """
    db.execute(
        select(PushSubscription.id)
        .where(PushSubscription.account_id == account_id)
        .order_by(PushSubscription.id)
        .with_for_update()
    )
    db.execute(sa_delete(Notification).where(Notification.account_id == account_id))
    db.execute(
        sa_delete(NotificationPreference).where(
            NotificationPreference.account_id == account_id
        )
    )
