"""HTTP endpoints for OTP login (D-013). HTTP only: rules live in service.py."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request, Response, status
from sqlalchemy.orm import Session

from app.core.client_ip import client_ip
from app.core.errors import problem_doc
from app.core.openapi import retry_later_doc
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth import (
    account_pass,
    known_device,
    return_service,
    return_vouch,
    service,
    sides,
)
from app.modules.auth.attribution_service import Arrival
from app.modules.auth.dependencies import CurrentAccount, get_now
from app.modules.auth.schemas import (
    AccountRead,
    AccountSummary,
    LimitedRead,
    LoginTokens,
    LogoutIn,
    OtpRequestAccepted,
    OtpRequestIn,
    OtpVerifyIn,
    RefreshIn,
)
from app.modules.auth.sender import OtpSender, get_otp_sender

# Per-IP limits (security.md section 5). Per-phone send limits live in the service.
OTP_REQUEST_LIMIT = "3 per 10 minutes"
OTP_VERIFY_LIMIT = "10 per 10 minutes"
SESSION_LIMIT = "30 per minute"

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _seconds_between(start: datetime, end: datetime) -> int:
    return int((end - start).total_seconds())


# A pass from an earlier sign-in on this phone (D-227): the budget on codes
# across everyone does not stop a code to its own number. Error reports drop
# the header (app/core/error_tracking.py).
KnownDevicePass = Annotated[
    str | None,
    Header(
        alias="Known-Device",
        description=(
            "The `device_pass` from this phone's last sign-in, if any. A code "
            "to its own number is then not held back by the budget across "
            "every number (503 `codes_resting`); the number's own caps apply"
        ),
    ),
]


# This app's proof that it signed in to the same account before (AU1). Error
# reports drop it too. CORS lists it, so a client that holds its own can send it;
# the website's own server holds it in a cookie scripts cannot read.
AccountDevicePass = Annotated[
    str | None,
    Header(
        alias="Account-Device",
        description=(
            "The `account_pass` from an earlier sign-in to this account on this "
            "device, if any. A sign-in after a long gap is then not limited"
        ),
    ),
]


@router.post(
    "/otp/request",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=OtpRequestAccepted,
    summary="Send a one-time login code to a phone",
    description=(
        "Sends a 6-digit code by SMS or WhatsApp. The response is the same whether "
        "or not the number is registered. Limits: 3 codes per 10 minutes and 10 per "
        "day per phone, and 3 requests per 10 minutes per IP address; and a budget "
        "across every number (D-227), which answers 503 `codes_resting` when spent."
    ),
    responses={
        422: problem_doc("The phone number is missing or not a valid Indian mobile"),
        429: problem_doc("Too many codes requested; see the Retry-After header"),
        503: retry_later_doc(
            "`codes_resting`, only while the budget refuses (off for now): codes "
            "are paused for a while for every phone that has not signed in "
            "before (the budget across all numbers, D-227); a phone that has "
            "sends its pass in Known-Device and is not paused; or "
            "`service_busy`: busy right now. Nothing was done; wait the seconds in "
            "Retry-After"
        ),
    },
)
@rate_limit(OTP_REQUEST_LIMIT)
def request_code(
    request: Request,
    body: OtpRequestIn,
    background_tasks: BackgroundTasks,
    known_device_pass: KnownDevicePass = None,
    db: Session = Depends(get_db),
    sender: OtpSender = Depends(get_otp_sender),
    now: datetime = Depends(get_now),
) -> OtpRequestAccepted:
    pending = service.request_otp(
        db,
        body.phone,
        now,
        address=client_ip(request),
        device_pass=known_device_pass,
    )
    background_tasks.add_task(service.deliver_otp, sender, pending)
    return OtpRequestAccepted(
        expires_in_seconds=_seconds_between(now, pending.expires_at)
    )


@router.post(
    "/otp/verify",
    response_model=LoginTokens,
    summary="Log in with a one-time code",
    description=(
        "Checks the latest code sent to the phone, and signs in to the number's "
        "account for the given role. A number may hold a brand and a creator "
        "account of one person (D-126): signing in as a role the number has no "
        "account for yet makes that account, and `arrival` (optional) records how it found us; a "
        "returning login ignores `arrival`. Returns a 15-minute access token and a 30-day refresh token. "
        "Limit: 10 requests per 10 minutes per IP address; each code allows 5 attempts."
    ),
    responses={
        400: problem_doc("The code is wrong, expired, already used, or was never sent"),
        403: problem_doc(
            "`account_suspended`: the account, or the number's other account "
            "when starting a second, is suspended"
        ),
        409: problem_doc(
            "`role_mismatch`: the number is an admin's, which holds no other "
            "account; `phone_change_waiting`: it has no account of this role, "
            "but an account is waiting to move onto it (log in with that "
            "account's current number until the change is made). The code stays "
            "usable"
        ),
        422: problem_doc("A field is missing or invalid"),
        429: problem_doc("Too many attempts; see the Retry-After header"),
    },
)
@rate_limit(OTP_VERIFY_LIMIT)
def verify_code(
    request: Request,
    response: Response,
    body: OtpVerifyIn,
    account_device_pass: AccountDevicePass = None,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> LoginTokens:
    arrival = Arrival(**body.arrival.model_dump()) if body.arrival is not None else None
    device = (
        service.ClientDevice(**body.device.model_dump())
        if body.device is not None
        else None
    )
    result = service.verify_otp(
        db,
        body.phone,
        body.code,
        body.role,
        now,
        arrival=arrival,
        device=device,
        account_pass=account_device_pass,
    )
    # Tokens must never be cached by browsers or proxies.
    response.headers["Cache-Control"] = "no-store"
    return LoginTokens(
        access_token=result.access_token,
        expires_in=_seconds_between(now, result.access_token_expires_at),
        refresh_token=result.refresh_token,
        refresh_expires_in=_seconds_between(now, result.refresh_token_expires_at),
        account=AccountSummary(
            id=result.account_id, role=result.role, is_new=result.is_new_account
        ),
        device_pass=known_device.pass_for(body.phone, now),
        # Never to a limited one: it would carry a stranger past the next check.
        account_pass=(
            None if result.limited else account_pass.pass_for(result.account_id, now)
        ),
        limited=result.limited,
    )


@router.post(
    "/refresh",
    response_model=LoginTokens,
    summary="Get a new access token with a refresh token",
    description=(
        "Swaps a refresh token for a new access token and a new refresh token. "
        "The old refresh token stops working. If the reply is lost, send the same "
        "request once more within 30 seconds: it answers with another new pair, "
        "and the refresh token that was lost stops working. An admin has no such "
        "retry. Any other use of an "
        "already-used token means it was copied, so every session from that login "
        "is ended and the user must log in again. Limit: 30 requests per minute per IP address."
    ),
    responses={
        401: problem_doc(
            "The refresh token is unknown, expired, revoked or already used"
        ),
        422: problem_doc("The refresh token field is missing or malformed"),
        429: problem_doc("Too many requests; see the Retry-After header"),
    },
)
@rate_limit(SESSION_LIMIT)
def refresh(
    request: Request,
    response: Response,
    body: RefreshIn,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> LoginTokens:
    result = service.refresh_session(db, body.refresh_token, now)
    # Tokens must never be cached by browsers or proxies.
    response.headers["Cache-Control"] = "no-store"
    return LoginTokens(
        access_token=result.access_token,
        expires_in=_seconds_between(now, result.access_token_expires_at),
        refresh_token=result.refresh_token,
        refresh_expires_in=_seconds_between(now, result.refresh_token_expires_at),
        account=AccountSummary(
            id=result.account_id, role=result.role, is_new=result.is_new_account
        ),
        account_pass=(
            account_pass.pass_for(result.account_id, now)
            if result.newly_trusted
            else None
        ),
        limited=result.limited,
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Log out of this device",
    description=(
        "Ends the login the refresh token belongs to, including tokens it was "
        "rotated from, and, given this phone's `device_token`, its push "
        "notifications. Always returns 204, even for an unknown token, so nobody "
        "can test whether a token exists. Limit: 30 requests per minute per IP address."
    ),
    responses={
        422: problem_doc("The refresh token field is missing or malformed"),
        429: problem_doc("Too many requests; see the Retry-After header"),
    },
)
@rate_limit(SESSION_LIMIT)
def logout(
    request: Request,
    body: LogoutIn,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> None:
    service.logout(db, body.refresh_token, now, device_token=body.device_token)


@router.get(
    "/me",
    response_model=AccountRead,
    summary="Who am I",
    description=(
        "The signed-in account, from the access token in the Authorization header "
        "(`Bearer <token>`). Limit: 30 requests per minute per IP address."
    ),
    responses={
        401: problem_doc("No access token, or it is invalid or expired"),
        429: problem_doc("Too many requests; see the Retry-After header"),
    },
)
@rate_limit(SESSION_LIMIT)
def me(
    request: Request, account: CurrentAccount, db: Session = Depends(get_db)
) -> AccountRead:
    limited_by = request.state.limited_by
    if limited_by is not None:
        # Perhaps not the owner (AU1): nothing about the account's past.
        found = return_service.get(db, limited_by)
        return AccountRead(
            id=account.id,
            role=account.role,
            phone=service.phone_of(account),
            created_at=None,
            other_side=None,
            limited=LimitedRead(
                since=found.opened_at,
                some_opens_at=found.holds_lift_at,
                vouch_number=return_vouch.number_for(request.state.session_id),
            ),
        )
    return AccountRead(
        id=account.id,
        role=account.role,
        phone=service.phone_of(account),
        created_at=account.created_at,
        other_side=sides.other_side(db, account),
    )
