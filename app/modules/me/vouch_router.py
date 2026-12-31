"""Vouching for a new sign-in from an earlier one (AU1). The rules: `auth.return_vouch`."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.errors import problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth import return_vouch
from app.modules.auth.dependencies import CurrentAccount, CurrentSessionId, get_now

# Three wrong numbers end the sign-in, so nobody honest needs more.
VOUCH_LIMIT = "10 per minute"

# route_class: a yes sent again after a lost answer is a yes again (D-040).
router = APIRouter(prefix="/api/v1/me", tags=["auth"], route_class=IdempotentRoute)


class VouchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: str = Field(
        pattern=r"^[0-9]{2}$",
        description="The two digits the new phone shows, typed by the person",
        examples=["47"],
    )


@router.post(
    "/returns/vouch/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Say a limited sign-in is yours",
    description=(
        "A sign-in after a long time away is limited, because a phone number can "
        "pass to someone new. A device that was signed in **before** that can say "
        "it is yours: type the two digits the new phone shows (`limited.vouch_number` "
        "at `GET /api/v1/auth/me` there). It is then an ordinary sign-in at once. "
        "Show the sign-in's name and time beside the box, and never the number "
        "itself. Three wrong numbers end that sign-in. If it was not you, end it "
        "instead. Limit: 10 requests per minute."
    ),
    responses={
        204: {"description": "The sign-in is no longer limited"},
        400: problem_doc("`vouch_number_wrong`: not the number on the new phone"),
        401: problem_doc("No access token, or it is invalid or expired"),
        403: problem_doc("`continuity_required`: this sign-in is limited itself"),
        404: problem_doc("`session_not_found`: no live session of yours has this id"),
        409: problem_doc(
            "`acknowledge_from_an_earlier_session`: this device was not signed in "
            "before; `vouch_not_needed`: that sign-in is not limited; or "
            "`vouch_refused`: the third wrong number, so that sign-in has ended"
        ),
        422: problem_doc("The id is malformed, or the number is not two digits"),
        429: problem_doc("Too many requests; see the Retry-After header"),
    },
)
@rate_limit(VOUCH_LIMIT)
def vouch_for_sign_in(
    request: Request,
    session_id: uuid.UUID,
    body: VouchIn,
    account: CurrentAccount,
    current_session_id: CurrentSessionId,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> Response:
    return_vouch.vouch(db, account.id, session_id, current_session_id, body.number, now)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
