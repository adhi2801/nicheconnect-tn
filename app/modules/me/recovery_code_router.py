"""Recovery codes over HTTP (AU1). The rules: recovery_code_service, auth.recovery_codes.

Not an IdempotentRoute: the answer to making a set carries the codes, which
must never be kept, and a replay store keeps answers.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.errors import ResponseDocs, problem_doc
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth import recovery_codes
from app.modules.auth.dependencies import (
    CurrentAccount,
    LoginTime,
    StepUpCode,
    get_now,
)
from app.modules.auth.exceptions import SessionNotFound
from app.modules.auth.recovery_codes import RecoveryCodesState
from app.modules.me import recovery_code_service as service

READ_LIMIT = "60 per minute"
MAKE_LIMIT = "5 per minute;10 per day"
# Counted for each sign-in, so a stranger's wrong tries never use up the owner's.
USE_LIMIT = "5 per hour"
PATH = "/api/v1/me/recovery-codes"
CONFIRM_PATH = "/api/v1/me/returns/confirm/code"

router = APIRouter(tags=["auth"])

_COMMON: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


def per_sign_in(request: Request) -> str:
    return f"sign-in:{request.state.session_id}"


class RecoveryCodesRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    left: int = Field(description="How many still work")
    made_at: datetime | None = Field(description="Null: you have never made a set")


class RecoveryCodesMade(BaseModel):
    codes: list[str] = Field(
        description=(
            "Eight codes, each good once. In this answer only: we keep no copy we "
            "could show again. Show them with a way to print and download, and say "
            "to keep them somewhere that is not this phone"
        ),
        examples=[["7K3M-9QXA-0VTR-H2BD"]],
    )


class RecoveryCodeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(
        min_length=recovery_codes.CODE_LENGTH,
        max_length=40,
        description="One code, with or without its dashes, in capitals or not",
        examples=["7K3M-9QXA-0VTR-H2BD"],
    )


@router.get(
    PATH,
    response_model=RecoveryCodesRead,
    summary="My recovery codes",
    description="How many still work and when they were made. Never the codes.",
    responses=_COMMON,
)
@rate_limit(READ_LIMIT)
def read_recovery_codes(
    request: Request,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
) -> RecoveryCodesState:
    return recovery_codes.state_of(db, account.id)


@router.post(
    PATH,
    status_code=status.HTTP_201_CREATED,
    response_model=RecoveryCodesMade,
    summary="Make recovery codes",
    description=(
        "Eight codes that prove the account is yours if you lose your phone. Any "
        "older set stops working, so if this answer never reaches you, make a set "
        "again: we cannot show it twice. **Needs a code** for `make_recovery_codes` from "
        "`POST /api/v1/me/step-up`, and a login at least 7 days old, your account's "
        "first login, or a passkey. You are told on every device. Brands and "
        "creators only. We never ask anyone for one of these codes, except on the "
        "screen where you sign in. Limits: 5 a minute, 10 a day."
    ),
    responses={
        **_COMMON,
        400: problem_doc("The second check's code is wrong, expired or used"),
        401: problem_doc(
            "No access token, or it is invalid or expired; or `step_up_required`: "
            "no code was sent"
        ),
        403: problem_doc(
            "`login_too_recent`; `role_not_allowed`: an admin has none; or "
            "`continuity_required`: this sign-in is limited itself"
        ),
        409: problem_doc("`recovery_codes_not_open`: switched off for now"),
    },
)
@rate_limit(MAKE_LIMIT)
def make_recovery_codes(
    request: Request,
    response: Response,
    account: CurrentAccount,
    authenticated_at: LoginTime,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    step_up_code: StepUpCode = None,
) -> RecoveryCodesMade:
    # A browser or a proxy must keep no copy either.
    response.headers["Cache-Control"] = "no-store"
    return RecoveryCodesMade(
        codes=service.make(db, account, step_up_code, authenticated_at, now)
    )


@router.post(
    CONFIRM_PATH,
    response_model=RecoveryCodesRead,
    summary="Prove a limited sign-in with a recovery code",
    description=(
        "For a sign-in limited after a long time away. One code, made before that, "
        "makes it an ordinary sign-in at once and ends every other sign-in limited "
        "with it. The code is then used up; the answer says how many are left. You "
        "are told on every device. Limit: 5 an hour for each sign-in."
    ),
    responses={
        **_COMMON,
        400: problem_doc(
            "`recovery_code_invalid`: wrong, used, replaced by a newer set, or made "
            "after this sign-in was limited"
        ),
        409: problem_doc(
            "`recovery_code_not_needed`: this sign-in is not limited; or "
            "`recovery_codes_not_open`"
        ),
        422: problem_doc("Not the shape of a code"),
    },
)
@rate_limit(USE_LIMIT, key=per_sign_in)
def use_recovery_code(
    request: Request,
    body: RecoveryCodeIn,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> RecoveryCodesState:
    session_id = request.state.session_id
    # A token from before D-114 names no session, so none to prove.
    if not isinstance(session_id, uuid.UUID):
        raise SessionNotFound()
    return service.use(db, account, session_id, body.code, now)
