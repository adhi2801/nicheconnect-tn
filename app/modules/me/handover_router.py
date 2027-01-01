"""Handing a brand over, accepted first (HTTP; D-148, D-251). The rules:
handover_service."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response, status
from sqlalchemy.orm import Session

from app.core.errors import problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth.dependencies import (
    CurrentAccount,
    CurrentBrand,
    LoginTime,
    StepUpCode,
    get_now,
)
from app.modules.campaigns.dependencies import CurrentBrandAccess
from app.modules.me import handover_service as service
from app.modules.me.team_router import (
    BRAND,
    CHANGE_LIMIT,
    COMMON,
    READ_LIMIT,
    team_read,
)
from app.modules.me.team_schemas import (
    BrandOfferAccept,
    BrandOfferRead,
    MyBrandOfferRead,
    TeamOwnershipHandOver,
    TeamOwnershipRead,
    TeamRead,
)

# Offering a brand is rare and tells its member: a daily ceiling too.
OWNERSHIP_LIMIT = "5 per minute;10 per day"

router = APIRouter(tags=["team"], route_class=IdempotentRoute)

BrandOfferId = Annotated[uuid.UUID, Path(description="The offer's id")]
_NO_OFFER = problem_doc(
    "`handover_offer_not_found`: not yours, answered, withdrawn or lapsed"
)


@router.get(
    "/api/v1/brands/me/team/ownership",
    response_model=TeamOwnershipRead,
    summary="What stays with me if I hand the brand over",
    description=(
        "To read before offering the brand to someone: how many deals, agreed "
        "since the brand became yours, are not finished. Debts follow the "
        "person: their payments also count on the record of any other brand you "
        "have, until the creator confirms the money arrived. Also the offer "
        "waiting for an answer, if any. Anyone on the team may read it. Limit: "
        "60 a minute."
    ),
    responses={**BRAND, 403: problem_doc("`role_not_allowed`: not a brand account")},
)
@rate_limit(READ_LIMIT)
def read_ownership(
    request: Request,
    access: CurrentBrandAccess,
    account: CurrentBrand,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> TeamOwnershipRead:
    waiting = service.open_offer(db, access, now)
    return TeamOwnershipRead(
        unsettled_deals=service.unsettled_deals(db, access, now),
        offer=BrandOfferRead.model_validate(waiting) if waiting else None,
    )


@router.post(
    "/api/v1/brands/me/team/ownership",
    status_code=status.HTTP_201_CREATED,
    response_model=BrandOfferRead,
    summary="Offer the brand to a team member",
    description=(
        "Asks a live member to become the brand's owner. **Nothing changes until "
        "they accept**, within 7 days; you may withdraw it before then. When they "
        "do, the brand's campaigns, deals, records and blocks all go with it; "
        "the deals agreed while it was yours also count on the record of any "
        "other brand you have, until the creator confirms each was paid (read "
        "this path first); and the new owner chooses whether you stay as an "
        "admin. The owner's alone, and needs **a code** for `change_team` with "
        "the value `ownership:<member_id>`, from a login at least a week old "
        "unless you have a passkey. The member must own no brand of their own, "
        "and is told in the app. One open offer a brand. Limits: 5 a minute, 10 "
        "a day."
    ),
    responses={
        **BRAND,
        403: problem_doc(
            "`brand_role_not_allowed`: only the owner hands the brand over; or "
            "`login_too_recent`: your login is under a week old (see Retry-After)"
        ),
        400: problem_doc("The code is wrong, expired, used, or for another change"),
        401: problem_doc(
            "No access token, or it is invalid or expired; or `step_up_required`"
        ),
        404: problem_doc("`team_member_not_found`, or `brand_not_found`"),
        409: problem_doc(
            "`handover_offer_exists`: withdraw the open one first; "
            "`cannot_offer_brand`: your own account is closing; "
            "`owns_a_brand`: they already own one; `cannot_take_brand`: their "
            "account cannot take it over now; or `brand_profile_required`"
        ),
    },
)
@rate_limit(OWNERSHIP_LIMIT)
def offer_brand(
    request: Request,
    body: TeamOwnershipHandOver,
    access: CurrentBrandAccess,
    account: CurrentBrand,
    logged_in_at: LoginTime,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    step_up_code: StepUpCode = None,
) -> BrandOfferRead:
    made = service.offer(
        db,
        access,
        account,
        body.member_id,
        body.your_first_name,
        step_up_code,
        logged_in_at,
        now,
    )
    return BrandOfferRead.model_validate(made)


@router.delete(
    "/api/v1/brands/me/team/ownership",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Take the offer back",
    description=(
        "Withdraws the open offer, with no code: it only stops a change. The "
        "owner's alone. Limit: 30 a minute."
    ),
    responses={
        **BRAND,
        403: problem_doc("`brand_role_not_allowed`: the owner's alone"),
        404: _NO_OFFER,
    },
)
@rate_limit(CHANGE_LIMIT)
def withdraw_offer(
    request: Request,
    access: CurrentBrandAccess,
    account: CurrentBrand,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> Response:
    service.withdraw(db, access, account, now)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/api/v1/me/brand-offers",
    response_model=list[MyBrandOfferRead],
    summary="Brands offered to me",
    description=(
        "Open offers to become a brand's owner, oldest first, each with how many "
        "deals the brand has agreed and not finished, and how many "
        "were sent and are not agreed yet. Read how it pays at "
        "`GET /api/v1/brands/{brand_id}/reliability` before you answer. A short "
        "list: one a brand you belong to, each lapsing in 7 days. Limit: 60 a "
        "minute."
    ),
    responses=COMMON,
)
@rate_limit(READ_LIMIT)
def my_brand_offers(
    request: Request,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> list[MyBrandOfferRead]:
    return [
        MyBrandOfferRead(
            id=o.offer.id,
            brand_id=o.brand.id,
            brand_name=o.brand.name,
            offered_by_first_name=o.offer.first_name,
            unfinished_deals=o.deals.agreed,
            not_agreed_yet=o.deals.not_agreed_yet,
            seen=o.deals.seen,
            created_at=o.offer.created_at,
            expires_at=o.offer.expires_at,
        )
        for o in service.offers_to(db, account, now)
    ]


@router.post(
    "/api/v1/me/brand-offers/{brand_offer_id}/accept",
    response_model=TeamRead,
    summary="Become the brand's owner",
    description=(
        "Accepts an offer made to you: the brand is yours at once, with its "
        "deals, records and blocks. Send back the `seen` you were shown, and "
        "choose whether the former owner stays as an admin. They "
        "are told, and so is every creator with a deal unfinished with the brand. "
        "Answers the team as you now see it. Limit: 30 a minute."
    ),
    responses={
        **COMMON,
        404: _NO_OFFER,
        409: problem_doc(
            "`handover_deals_changed`: the brand's unfinished deals changed; look "
            "again; `owns_a_brand`: you own one already; or "
            "`cannot_take_brand`: your account cannot take it over now"
        ),
    },
)
@rate_limit(CHANGE_LIMIT)
def accept_brand(
    request: Request,
    brand_offer_id: BrandOfferId,
    body: BrandOfferAccept,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> TeamRead:
    access = service.accept(
        db,
        account,
        brand_offer_id,
        body.seen,
        body.keep_former_owner_as_admin,
        now,
    )
    return team_read(access, db, now)


@router.post(
    "/api/v1/me/brand-offers/{brand_offer_id}/decline",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Say no to a brand",
    description=(
        "Ends an offer made to you; you stay on the team as you were, and the "
        "owner is told. Limit: 30 a minute."
    ),
    responses={**COMMON, 404: _NO_OFFER},
)
@rate_limit(CHANGE_LIMIT)
def decline_brand(
    request: Request,
    brand_offer_id: BrandOfferId,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> Response:
    service.decline(db, account, brand_offer_id, now)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
