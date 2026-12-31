"""Application endpoints: creators apply, brands decide (D-016).

Kept apart from the campaign routes so each file has one job. Both live in
the campaigns module.
"""

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.errors import ResponseDocs, problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.pagination import DEFAULT_LIMIT, MAX_LIMIT, Page
from app.core.rate_limit import named_as, rate_limit
from app.db.session import get_db
from app.modules.auth.dependencies import LimitedBy, LimitedSince, get_now
from app.modules.campaigns import applicant_service, feedback, service
from app.modules.campaigns import offer_service as offers
from app.modules.campaigns.applicant_schemas import BrandApplicationRead
from app.modules.campaigns.dependencies import (
    BrandApplication,
    CreatorApplication,
    CurrentCreatorProfile,
    OwnedCampaign,
    VisibleApplication,
)
from app.modules.campaigns.schemas import (
    ApplicationCreate,
    ApplicationFeedbackRead,
    ApplicationRead,
    ApplicationReject,
    ApplicationStatus,
)

WRITE_LIMIT = "30 per minute"
READ_LIMIT = "60 per minute"
# A ceiling per day as well as per minute (trust-and-safety.md rule 2, item 58):
# a per-minute limit stops a script, not a person spamming by hand all day.
APPLY_LIMIT = "30 per minute;30 per day"
# Shortlisting and accepting tell the creator; a brand with many applicants
# decides many a day, so the ceiling is higher than for reaching someone new.
DECIDE_LIMIT = "30 per minute;200 per day"

# route_class: every POST here accepts an Idempotency-Key header, so a
# creator whose connection dropped can retry safely (backend.md section 2).
router = APIRouter(prefix="/api/v1", tags=["applications"], route_class=IdempotentRoute)

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Rows per page")]
Cursor = Annotated[str | None, Query(description="From a previous page's next_cursor")]
StatusFilter = Annotated[ApplicationStatus | None, Query(alias="status")]

_COMMON_ERRORS: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    403: problem_doc("This account type cannot use this endpoint"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


@router.post(
    "/campaigns/{campaign_id}/applications",
    status_code=status.HTTP_201_CREATED,
    response_model=ApplicationRead,
    summary="Apply to a campaign",
    description=(
        "Sends the signed-in creator's pitch to an open campaign. One "
        "application per creator per campaign."
    ),
    responses={
        **_COMMON_ERRORS,
        404: problem_doc("No such campaign"),
        409: problem_doc(
            "The creator profile is missing, the campaign is not open, the "
            "closing date has passed, you already applied, or your profile is "
            "withheld for legal reasons (`own_content_withheld`)"
        ),
        422: problem_doc("A field is missing or invalid"),
        451: problem_doc(
            "The campaign or its brand is withheld for legal reasons (item 52)"
        ),
    },
)
@rate_limit(APPLY_LIMIT)
def apply_to_campaign(
    request: Request,
    response: Response,
    campaign_id: uuid.UUID,
    body: ApplicationCreate,
    creator: CurrentCreatorProfile,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> ApplicationRead:
    application = service.apply_to_campaign(
        db, campaign_id, creator, body.model_dump(), now
    )
    response.headers["Location"] = f"/api/v1/applications/{application.id}"
    return offers.read_application(db, application)


@router.get(
    "/campaigns/{campaign_id}/applications",
    response_model=Page[BrandApplicationRead],
    summary="List applications to my campaign",
    description=(
        "Applications to one of the signed-in brand's campaigns, newest first, "
        "each with its `creator`: name, handle, city, niches and how they "
        "deliver, so the board needs no call per applicant. Never a phone "
        "number or contact detail."
    ),
    responses={
        **_COMMON_ERRORS,
        404: problem_doc("No such campaign, or it is not yours"),
        409: problem_doc("The brand profile has not been created yet"),
        422: problem_doc("A query parameter or the cursor is invalid"),
    },
)
@rate_limit(READ_LIMIT)
def list_campaign_applications(
    request: Request,
    campaign: OwnedCampaign,
    limited_by: LimitedBy,
    application_status: StatusFilter = None,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> Page[BrandApplicationRead]:
    result = service.list_campaign_applications(
        db, campaign, limit=limit, cursor=cursor, status=application_status
    )
    return Page[BrandApplicationRead](
        items=applicant_service.read_for_brand(
            db, list(result.rows), now, limited=limited_by is not None
        ),
        next_cursor=result.next_cursor,
    )


@router.get(
    "/applications/me",
    response_model=Page[ApplicationRead],
    summary="List my applications",
    description="Everything the signed-in creator has applied to, newest first.",
    responses={
        **_COMMON_ERRORS,
        409: problem_doc("The creator profile has not been created yet"),
        422: problem_doc("A query parameter or the cursor is invalid"),
    },
)
@rate_limit(READ_LIMIT)
def list_my_applications(
    request: Request,
    creator: CurrentCreatorProfile,
    limited_since: LimitedSince,
    application_status: StatusFilter = None,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
    db: Session = Depends(get_db),
) -> Page[ApplicationRead]:
    result = service.list_creator_applications(
        db,
        creator,
        limit=limit,
        cursor=cursor,
        status=application_status,
        limited_since=limited_since,
    )
    # Every row's offers in one query, never one per row.
    return Page[ApplicationRead](
        items=offers.read_applications(
            db, result.rows, limited=limited_since is not None
        ),
        next_cursor=result.next_cursor,
    )


@router.get(
    "/applications/me/feedback",
    response_model=ApplicationFeedbackRead,
    summary="Why my applications are not turning into deals",
    description=(
        "The pattern behind a creator's applications, as facts with their sample "
        "sizes: rejections by the reason the brand gave, how many quotes were "
        "above the campaign's own maximum budget, and how many open campaigns in "
        "their niches they have not applied to yet. `most_common_reason` is null "
        "below three rejections or on a tie, meaning no pattern yet. Creators only."
    ),
    responses={
        **_COMMON_ERRORS,
        409: problem_doc("The creator profile has not been created yet"),
    },
)
@rate_limit(READ_LIMIT)
def read_my_application_feedback(
    request: Request,
    creator: CurrentCreatorProfile,
    now: Annotated[datetime, Depends(get_now)],
    db: Session = Depends(get_db),
) -> ApplicationFeedbackRead:
    record = feedback.for_creator(db, creator, india_date(now))
    return ApplicationFeedbackRead.model_validate(record, from_attributes=True)


@router.get(
    "/applications/{application_id}",
    response_model=ApplicationRead,
    summary="Read one application",
    description=(
        "Visible to the creator who sent it and to the brand whose campaign it "
        "is for. Anyone else gets 404."
    ),
    responses={**_COMMON_ERRORS, 404: problem_doc("No such application, or not yours")},
)
@rate_limit(READ_LIMIT)
def read_application(
    request: Request,
    application: VisibleApplication,
    limited_by: LimitedBy,
    db: Session = Depends(get_db),
) -> ApplicationRead:
    return offers.read_application(db, application, limited=limited_by is not None)


def _brand_decision(
    action: str, new_status: str, summary: str, description: str
) -> Callable[..., Any]:
    """Shortlist and accept: the brand moves one of its applications on."""

    @router.post(
        f"/applications/{{application_id}}/{action}",
        response_model=ApplicationRead,
        summary=summary,
        description=description,
        name=f"application_{action}",
        responses={
            **_COMMON_ERRORS,
            404: problem_doc("No such application, or it is not for your campaign"),
            409: problem_doc(
                "The application is not in a state where that is allowed, or "
                "your campaign or brand is withheld for legal reasons "
                "(`own_content_withheld`)"
            ),
            451: problem_doc("The creator is withheld for legal reasons (item 52)"),
        },
    )
    @rate_limit(DECIDE_LIMIT)
    @named_as(f"application_{action}")
    def endpoint(
        request: Request,
        application: BrandApplication,
        db: Session = Depends(get_db),
        now: datetime = Depends(get_now),
    ) -> ApplicationRead:
        return offers.read_application(
            db,
            service.change_application_status(
                db, application, new_status, now, actor="brand"
            ),
        )

    return endpoint


shortlist_application = _brand_decision(
    "shortlist",
    "shortlisted",
    "Shortlist an application",
    "Marks an application as one you are considering. The creator sees this.",
)
accept_application = _brand_decision(
    "accept",
    "accepted",
    "Accept an application",
    "Accepts a shortlisted application. This is final and leads to the deal memo.",
)


@router.post(
    "/applications/{application_id}/reject",
    response_model=ApplicationRead,
    summary="Reject an application",
    description=(
        "Says no, with a reason the creator can see. A reason is required: "
        '"no campaigns and no idea why" is the complaint this avoids.'
    ),
    responses={
        **_COMMON_ERRORS,
        404: problem_doc("No such application, or it is not for your campaign"),
        409: problem_doc("The application is not in a state where that is allowed"),
        422: problem_doc("The reason is missing or not one of the allowed values"),
    },
)
@rate_limit(WRITE_LIMIT)
def reject_application(
    request: Request,
    body: ApplicationReject,
    application: BrandApplication,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> ApplicationRead:
    return offers.read_application(
        db,
        service.change_application_status(
            db,
            application,
            "rejected",
            now,
            actor="brand",
            rejection_reason=body.reason,
            rejection_note=body.note,
        ),
    )


@router.post(
    "/applications/{application_id}/withdraw",
    response_model=ApplicationRead,
    summary="Withdraw my application",
    description="Takes back an application the signed-in creator sent. This is final.",
    responses={
        **_COMMON_ERRORS,
        404: problem_doc("No such application, or it is not yours"),
        409: problem_doc("The application is not in a state where that is allowed"),
    },
)
@rate_limit(WRITE_LIMIT)
def withdraw_application(
    request: Request,
    application: CreatorApplication,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> ApplicationRead:
    return offers.read_application(
        db,
        service.change_application_status(
            db, application, "withdrawn", now, actor="creator"
        ),
    )
