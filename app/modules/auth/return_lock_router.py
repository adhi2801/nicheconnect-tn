"""Locking an account after a sign-in that wasn't its owner's (AU1).

The rules: `auth.return_lock`.
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.errors import problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth import return_link, return_lock
from app.modules.auth.dependencies import (
    CurrentAccount,
    CurrentSessionId,
    get_now,
)
from app.modules.auth.router import AccountDevicePass

# One tap, perhaps a second. The link is 256 bits, so this is about load.
LOCK_LIMIT = "10 per minute"

router = APIRouter(tags=["auth"])
# A retried tap is answered as the first was (backend.md). Not the lock from an
# alert: its body carries a secret link, and it is safe to send twice as it is.
signed_in = APIRouter(route_class=IdempotentRoute)

COMMON: dict[int | str, dict[str, Any]] = {
    422: problem_doc("The request is malformed"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}
SIGNED_IN: dict[int | str, dict[str, Any]] = {
    **COMMON,
    401: problem_doc("No access token, or it is invalid or expired"),
    403: problem_doc("`continuity_required`: this sign-in is limited itself"),
    404: problem_doc("`nothing_to_lock`: no sign-in to your account is in question"),
    409: problem_doc(
        "`acknowledge_from_an_earlier_session`: this device was not signed in before"
    ),
}


class LockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    link: str = Field(
        pattern=return_link.LINK_PATTERN,
        max_length=return_link.LINK_LENGTH,
        description="What the alert carried, unchanged",
    )


@router.post(
    "/api/v1/auth/returns/lock",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Lock my account from an alert",
    description=(
        'For the "That wasn\'t me" button in an alert, with no sign-in needed. '
        "Send the `account_pass` this app holds too: without it the link does "
        "nothing. It ends the sign-in in question, and until it is lifted every "
        "sign-in by code is limited. The owner's own sign-ins stay. Safe to send "
        "twice. Limit: 10 requests per minute."
    ),
    responses={
        **COMMON,
        204: {"description": "Locked"},
        404: problem_doc(
            "`lock_link_invalid`: not a link we sent, already settled, or this "
            "app does not hold the account's pass"
        ),
    },
)
@rate_limit(LOCK_LIMIT)
def lock_from_alert(
    request: Request,
    body: LockIn,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    account_device_pass: AccountDevicePass = None,
) -> Response:
    return_lock.lock_from_alert(db, body.link, account_device_pass, now)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@signed_in.post(
    "/api/v1/me/returns/lock",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Lock my account from a device I already use",
    description=(
        "The same lock, from a device that was signed in before the sign-in in "
        "question. Safe to send twice. Limit: 10 requests per minute."
    ),
    responses={**SIGNED_IN, 204: {"description": "Locked"}},
)
@rate_limit(LOCK_LIMIT)
def lock_my_account(
    request: Request,
    account: CurrentAccount,
    current_session_id: CurrentSessionId,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> Response:
    return_lock.lock_from_session(db, account.id, current_session_id, now)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/api/v1/me/returns/lock",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Lift the lock",
    description=(
        "From a device that was signed in before. A sign-in that comes next is "
        "judged as any other. Limit: 10 requests per minute."
    ),
    responses={**SIGNED_IN, 204: {"description": "Not locked"}},
)
@rate_limit(LOCK_LIMIT)
def unlock_my_account(
    request: Request,
    account: CurrentAccount,
    current_session_id: CurrentSessionId,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> Response:
    return_lock.unlock(db, account.id, current_session_id, now)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


router.include_router(signed_in)
