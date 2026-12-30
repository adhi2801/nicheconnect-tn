"""Alerts in a browser over HTTP (E1, D-254). The rules live in `push_service`."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ResponseDocs, problem_doc
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth import push_service
from app.modules.auth.dependencies import CurrentAccount, CurrentSessionId, get_now
from app.modules.auth.models.push_subscription import PushSubscription
from app.modules.auth.push_schemas import BrowserAlertsRead, BrowserRead, BrowserTurnOn

READ_LIMIT = "60 per minute"
# The website refreshes on every visit; the daily ceiling stops a broken page.
WRITE_LIMIT = "20 per minute;200 per day"

router = APIRouter(prefix="/api/v1/me/alert-browsers", tags=["notifications"])

_ERRORS: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    422: problem_doc("A field is missing or invalid"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


def _read(row: PushSubscription) -> BrowserRead:
    return BrowserRead(
        id=row.id,
        browser=row.browser,
        last_seen_at=row.last_seen_at,
        created_at=row.created_at,
    )


@router.get(
    "",
    response_model=BrowserAlertsRead,
    summary="Where alerts are on, and the key to turn them on",
    description=(
        "The browsers of yours that receive alerts, and the public key a browser "
        "needs to subscribe. The key is null while browser alerts are switched "
        "off. Limit: 60 a minute."
    ),
    responses={401: _ERRORS[401], 429: _ERRORS[429]},
)
@rate_limit(READ_LIMIT)
def read_alert_browsers(
    request: Request, account: CurrentAccount, db: Annotated[Session, Depends(get_db)]
) -> BrowserAlertsRead:
    signer = settings.web_push_signer()
    return BrowserAlertsRead(
        public_key=signer.public_key if signer else None,
        browsers=[_read(row) for row in push_service.browsers_of(db, account.id)],
    )


@router.put(
    "",
    response_model=BrowserRead,
    summary="Turn alerts on in this browser",
    description=(
        "Records the subscription the browser made after the person said yes, or "
        "refreshes it; safe to repeat. A browser already on for another account "
        "moves to this one, so a shared computer stops showing the last person's "
        "alerts. Each account keeps its 10 most recently seen browsers. It "
        "belongs to the session turning it on and stops when that session ends. "
        "The address and keys are never returned. Limit: 20 a minute, 200 a day."
    ),
    responses={
        **_ERRORS,
        409: problem_doc(
            "Browser alerts are switched off (`browser_alerts_unavailable`), or the "
            "address is no known browser's push service (`browser_not_supported`)"
        ),
    },
)
@rate_limit(WRITE_LIMIT)
def turn_on_alerts(
    request: Request,
    body: BrowserTurnOn,
    account: CurrentAccount,
    session_id: CurrentSessionId,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> BrowserRead:
    return _read(
        push_service.turn_on(
            db,
            account.id,
            session_id,
            browser=body.browser,
            endpoint=body.endpoint,
            p256dh=body.keys.p256dh,
            auth=body.keys.auth,
            now=now,
        )
    )


@router.delete(
    "/{browser_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Turn alerts off in a browser",
    description=(
        "Stops alerting one of your browsers, by the `id` the list gives. Works "
        "even while browser alerts are switched off. Limit: 20 a minute, 200 a day."
    ),
    responses={**_ERRORS, 404: problem_doc("No such browser of yours")},
)
@rate_limit(WRITE_LIMIT)
def turn_off_alerts(
    request: Request,
    browser_id: Annotated[uuid.UUID, Path()],
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    push_service.turn_off(db, account.id, browser_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
