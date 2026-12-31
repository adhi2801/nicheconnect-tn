"""Notification endpoints: what happened, for the signed-in account (D-023)."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy.orm import Session

from app.core.errors import ResponseDocs, problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.pagination import DEFAULT_LIMIT, MAX_LIMIT, Page
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth.dependencies import CurrentAccount, LimitedSince, get_now
from app.modules.notifications import service
from app.modules.notifications.models import Notification
from app.modules.notifications.schemas import MarkedRead, NotificationRead, UnreadCount

WRITE_LIMIT = "30 per minute"
READ_LIMIT = "60 per minute"

router = APIRouter(
    prefix="/api/v1/notifications",
    tags=["notifications"],
    route_class=IdempotentRoute,
)

_COMMON_ERRORS: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


def _own_notification(
    notification_id: Annotated[uuid.UUID, Path(description="The notification's id")],
    account: CurrentAccount,
    limited_since: LimitedSince,
    db: Annotated[Session, Depends(get_db)],
) -> Notification:
    """A notification belonging to the signed-in account, else 404."""
    return service.get_own(db, notification_id, account.id, limited_since)


OwnNotification = Annotated[Notification, Depends(_own_notification)]


@router.get(
    "",
    response_model=Page[NotificationRead],
    summary="List my notifications",
    description=(
        "The signed-in account's notifications, newest first. `unread_only=true` "
        "returns just the ones not yet read."
    ),
    responses={
        **_COMMON_ERRORS,
        422: problem_doc("A query parameter or cursor is invalid"),
    },
)
@rate_limit(READ_LIMIT)
def list_notifications(
    request: Request,
    account: CurrentAccount,
    limited_since: LimitedSince,
    unread_only: Annotated[bool, Query(description="Only unread ones")] = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query(description="From a previous page")] = None,
    db: Session = Depends(get_db),
) -> Page[NotificationRead]:
    result = service.list_for_account(
        db,
        account.id,
        limit=limit,
        cursor=cursor,
        unread_only=unread_only,
        limited_since=limited_since,
    )
    return Page[NotificationRead](
        items=[
            NotificationRead.model_validate(row).model_copy(update={"details": shown})
            for row, shown in zip(
                result.rows, service.readable_details(db, result.rows), strict=True
            )
        ],
        next_cursor=result.next_cursor,
    )


@router.get(
    "/unread-count",
    response_model=UnreadCount,
    summary="How many are unread",
    description="The number for the badge. Cheap: it reads an index of unread rows only.",
    responses=_COMMON_ERRORS,
)
@rate_limit(READ_LIMIT)
def count_unread(
    request: Request,
    account: CurrentAccount,
    limited_since: LimitedSince,
    db: Session = Depends(get_db),
) -> UnreadCount:
    return UnreadCount(unread=service.unread_count(db, account.id, limited_since))


@router.post(
    "/{notification_id}/read",
    response_model=NotificationRead,
    summary="Mark one as read",
    description="Marking an already-read notification again keeps the first time.",
    responses={**_COMMON_ERRORS, 404: problem_doc("No such notification, or not yours")},
)
@rate_limit(WRITE_LIMIT)
def mark_read(
    request: Request,
    notification: OwnNotification,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> NotificationRead:
    marked = service.mark_read(db, notification, now)
    [shown] = service.readable_details(db, [marked])
    return NotificationRead.model_validate(marked).model_copy(update={"details": shown})


@router.post(
    "/read-all",
    response_model=MarkedRead,
    summary="Mark everything as read",
    description="Clears the badge. Returns how many changed from unread.",
    responses=_COMMON_ERRORS,
)
@rate_limit(WRITE_LIMIT)
def mark_all_read(
    request: Request,
    account: CurrentAccount,
    limited_since: LimitedSince,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> MarkedRead:
    return MarkedRead(
        marked_read=service.mark_all_read(db, account.id, now, limited_since)
    )
