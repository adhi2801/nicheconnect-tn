"""Whether we can reach someone, and a test to be sure (E1, D-254)."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.errors import ResponseDocs, problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth.dependencies import CurrentAccount, get_now
from app.modules.auth.push_schemas import BrowserRead
from app.modules.notifications import reach_service

READ_LIMIT = "60 per minute"
# Each test alerts every browser of the account, so a handful is plenty.
TEST_LIMIT = "3 per minute;20 per day"

router = APIRouter(
    prefix="/api/v1/me/alerts",
    tags=["notifications"],
    route_class=IdempotentRoute,
)

_ERRORS: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


class BrowserReachRead(BrowserRead):
    last_result: Literal["sent", "waiting", "failed"] | None = Field(
        description=(
            "The last alert to this browser: `sent`, its push service took it; "
            "`waiting`, being tried again; `failed`, given up on. Null before the first"
        )
    )
    last_result_at: datetime | None


class ReachRead(BaseModel):
    reachable: bool = Field(
        description=(
            "Whether an urgent alert would be sent outside the app now: alerts "
            "are switched on, and a browser is on whose last alert did not fail. "
            "Not a promise that a screen shows it: offer the test"
        )
    )
    browsers: list[BrowserReachRead] = Field(
        description="At most 10, the most recently seen first"
    )


class AlertTestRead(BaseModel):
    browsers: int = Field(description="How many browsers it goes to", examples=[1])


@router.get(
    "/reach",
    response_model=ReachRead,
    summary="Can you reach me?",
    description=(
        "Whether alerts would reach you outside the app, and what became of the "
        "last one to each browser. Limit: 60 a minute."
    ),
    responses=_ERRORS,
)
@rate_limit(READ_LIMIT)
def read_reach(
    request: Request, account: CurrentAccount, db: Annotated[Session, Depends(get_db)]
) -> ReachRead:
    reach = reach_service.reach_of(db, account.id)
    return ReachRead(
        reachable=reach.reachable,
        browsers=[
            BrowserReachRead(
                id=b.browser.id,
                browser=b.browser.browser,
                last_seen_at=b.browser.last_seen_at,
                created_at=b.browser.created_at,
                last_result=b.last_state,
                last_result_at=b.last_at,
            )
            for b in reach.browsers
        ],
    )


@router.post(
    "/test",
    response_model=AlertTestRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Send me a test alert",
    description=(
        "Sends a real alert to every browser alerts are on in, within about a "
        "minute, quiet hours or not. It also appears in the list of "
        "notifications. Limit: 3 a minute, 20 a day."
    ),
    responses={
        **_ERRORS,
        409: problem_doc(
            "Browser alerts are switched off (`browser_alerts_unavailable`), or on "
            "in no browser of yours (`no_alerts_to_test`)"
        ),
    },
)
@rate_limit(TEST_LIMIT)
def send_test_alert(
    request: Request,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> AlertTestRead:
    return AlertTestRead(browsers=reach_service.send_test(db, account.id, now))
