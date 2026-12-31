"""Proving a limited sign-in with the brand's website domain (AU1).

The rules: `profiles.return_domain`.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.errors import ResponseDocs, problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth.dependencies import CurrentAccount, get_now
from app.modules.auth.exceptions import SessionNotFound
from app.modules.profiles import return_domain
from app.modules.profiles.return_domain import DomainProof

READ_LIMIT = "60 per minute"
# Each asks two resolvers about the brand's domain. Counted for each sign-in,
# not the account, so a stranger signed in too cannot use up the owner's.
CHECK_LIMIT = "5 per minute;10 per day"
PATH = "/api/v1/me/returns/confirm/domain"

router = APIRouter(prefix=PATH, tags=["auth"], route_class=IdempotentRoute)


def per_sign_in(request: Request) -> str:
    return f"sign-in:{request.state.session_id}"


class DomainProofRead(BaseModel):
    """The TXT record that proves this sign-in, and whether a check waits."""

    domain: str = Field(examples=["ammasweets.in"])
    record_name: str = Field(description="Where to add the TXT record")
    record_value: str = Field(
        description=(
            "What the record says. For this sign-in only: another one, on another "
            "phone, has a value of its own"
        )
    )
    check_waiting: bool = Field(
        description=(
            "A check was asked for and has not run yet; it does within a minute. "
            "False, and this sign-in still limited: the record was not seen, "
            "which can take a few hours after adding it. Ask again"
        )
    )


_ERRORS: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    404: problem_doc(
        "`domain_proof_unavailable`: the account had no verified website domain "
        "before this sign-in was limited"
    ),
    409: problem_doc("`domain_proof_not_needed`: this sign-in is not limited"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


def _session_id(request: Request) -> uuid.UUID:
    # A token from before D-114 names no session, so none to prove.
    session_id = request.state.session_id
    if not isinstance(session_id, uuid.UUID):
        raise SessionNotFound()
    return session_id


def _read(proof: DomainProof) -> DomainProofRead:
    return DomainProofRead(
        domain=proof.domain,
        record_name=proof.record_name,
        record_value=proof.record_value,
        check_waiting=proof.check_waiting,
    )


@router.get(
    "",
    response_model=DomainProofRead,
    summary="The website record that proves this sign-in is yours",
    description=(
        "For a brand whose sign-in is limited after a long time away, and whose "
        "website domain was verified before: add this TXT record at your DNS "
        "host, then ask for a check. The record you added when you first "
        "verified the domain does not count."
    ),
    responses=_ERRORS,
)
@rate_limit(READ_LIMIT)
def read_domain_proof(
    request: Request,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> DomainProofRead:
    return _read(return_domain.read(db, account.id, _session_id(request), now))


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DomainProofRead,
    summary="Check the website record now",
    description=(
        "Accepted at once, and checked within a minute: Cloudflare's and Google's "
        "resolvers must both see the record. Once they do, this sign-in is an "
        "ordinary one, and every other sign-in limited with it has ended. Read "
        "`GET /api/v1/auth/me` for the result. Limit: 10 a day for each sign-in."
    ),
    responses=_ERRORS,
)
@rate_limit(CHECK_LIMIT, key=per_sign_in)
def check_domain_proof(
    request: Request,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> DomainProofRead:
    return _read(return_domain.request_check(db, account.id, _session_id(request), now))
