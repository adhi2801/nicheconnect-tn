"""HTTP endpoints for campaigns (D-016). HTTP only: rules live in service.py."""

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.errors import problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.pagination import DEFAULT_LIMIT, MAX_LIMIT, Page, Slice
from app.core.rate_limit import named_as, rate_limit
from app.core.taxonomy import Niche
from app.db.session import get_db
from app.modules.auth.dependencies import CurrentAccount, LimitedSince, get_now
from app.modules.campaigns import applicant_service, service
from app.modules.campaigns.dependencies import CurrentBrandProfile, OwnedCampaign
from app.modules.campaigns.models import Campaign
from app.modules.campaigns.schemas import (
    ApplicationCountsRead,
    CampaignCreate,
    CampaignRead,
    CampaignStatus,
    CampaignSummaryRead,
    CampaignType,
    CampaignUpdate,
    DealStageCountsRead,
    to_campaign_read,
)
from app.modules.campaigns.summary import summarise

WRITE_LIMIT = "30 per minute"
READ_LIMIT = "60 per minute"
# A ceiling per day as well as per minute (trust-and-safety.md rule 2, item 58):
# a per-minute limit stops a script, not a person spamming by hand all day.
CREATE_LIMIT = "30 per minute;20 per day"

router = APIRouter(
    prefix="/api/v1/campaigns", tags=["campaigns"], route_class=IdempotentRoute
)

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Rows per page")]
Cursor = Annotated[str | None, Query(description="From a previous page's next_cursor")]


def _reads(db: Session, campaigns: list[Campaign], now: datetime) -> list[CampaignRead]:
    """Each campaign with its brand's name, verified domain and any look-alike
    name warning.

    Two queries for the page, however long: the domains (item 74), then the
    brands' names beside every verified brand's (item 75), which gives the
    names shown too.
    """
    domains = service.verified_domains_for(db, campaigns)
    names, name_flags = service.brand_names_and_flags_for(db, campaigns)
    return [
        to_campaign_read(campaign, now).model_copy(
            update={
                "brand_name": names.get(campaign.brand_id, ""),
                "verified_domain": domains.get(campaign.brand_id),
                "brand_name_flag": name_flags.get(campaign.brand_id),
            }
        )
        for campaign in campaigns
    ]


def _read(db: Session, campaign: Campaign, now: datetime) -> CampaignRead:
    return _reads(db, [campaign], now)[0]


def _page(db: Session, result: Slice[Campaign], now: datetime) -> Page[CampaignRead]:
    return Page[CampaignRead](
        items=_reads(db, list(result.rows), now), next_cursor=result.next_cursor
    )


DATE_422 = (
    "a closing date already passed in Tamil Nadu, or more than a year ahead "
    "(`validation_failed` on `applications_close_on`, D-180)"
)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=CampaignRead,
    summary="Create a campaign (as a draft)",
    description=(
        "Creates a campaign owned by the signed-in brand. It starts as a draft "
        "and is not visible to creators until it is published."
    ),
    responses={
        401: problem_doc("No access token, or it is invalid or expired"),
        403: problem_doc("Only brand accounts can post campaigns"),
        409: problem_doc("The brand profile has not been created yet"),
        422: problem_doc(f"A field is missing or invalid, or {DATE_422}"),
        429: problem_doc("Too many requests; see the Retry-After header"),
    },
)
@rate_limit(CREATE_LIMIT)
def create_campaign(
    request: Request,
    response: Response,
    body: CampaignCreate,
    brand: CurrentBrandProfile,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> CampaignRead:
    campaign = service.create_campaign(db, brand, body.model_dump(), now)
    response.headers["Location"] = f"/api/v1/campaigns/{campaign.id}"
    return _read(db, campaign, now)


@router.get(
    "",
    response_model=Page[CampaignRead],
    summary="List my campaigns",
    description="Every campaign owned by the signed-in brand, newest first.",
    responses={
        401: problem_doc("No access token, or it is invalid or expired"),
        403: problem_doc("Only brand accounts have campaigns of their own"),
        409: problem_doc("The brand profile has not been created yet"),
        422: problem_doc("A query parameter or the cursor is invalid"),
        429: problem_doc("Too many requests; see the Retry-After header"),
    },
)
@rate_limit(READ_LIMIT)
def list_my_campaigns(
    request: Request,
    brand: CurrentBrandProfile,
    limited_since: LimitedSince,
    campaign_status: Annotated[CampaignStatus | None, Query(alias="status")] = None,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> Page[CampaignRead]:
    result = service.list_brand_campaigns(
        db,
        brand,
        limit=limit,
        cursor=cursor,
        status=campaign_status,
        limited_since=limited_since,
    )
    page = _page(db, result, now)
    counts = applicant_service.applicant_counts(db, [c.id for c in page.items])
    return Page[CampaignRead](
        items=[
            c.model_copy(update={"applicant_count": counts[c.id]}) for c in page.items
        ],
        next_cursor=page.next_cursor,
    )


@router.get(
    "/discover",
    response_model=Page[CampaignRead],
    summary="Browse open campaigns",
    description=(
        "Open campaigns, newest first, for any signed-in account. Filters are "
        "optional and combine: city, niche, type and a minimum budget in paise."
    ),
    responses={
        401: problem_doc("No access token, or it is invalid or expired"),
        422: problem_doc("A query parameter or the cursor is invalid"),
        429: problem_doc("Too many requests; see the Retry-After header"),
    },
)
@rate_limit(READ_LIMIT)
def discover_campaigns(
    request: Request,
    account: CurrentAccount,
    city: Annotated[str | None, Query(min_length=2, max_length=60)] = None,
    niche: Niche | None = None,
    campaign_type: CampaignType | None = None,
    min_budget_paise: Annotated[int | None, Query(ge=1)] = None,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> Page[CampaignRead]:
    return _page(
        db,
        service.discover_campaigns(
            db,
            limit=limit,
            cursor=cursor,
            city=city,
            niche=niche,
            campaign_type=campaign_type,
            min_budget_paise=min_budget_paise,
            viewer_account_id=account.id,
            # Only campaigns a creator can still apply to (audit C11).
            today=india_date(now),
        ),
        now,
    )


@router.get(
    "/{campaign_id}",
    response_model=CampaignRead,
    summary="Read one campaign",
    description=(
        "The owning brand sees its campaign in any status. Everyone else sees "
        "it only while it is open; otherwise the answer is 404, so drafts stay "
        "private. An open campaign withheld for legal reasons, or whose brand "
        "is, answers 451 to everyone but its brand (item 52)."
    ),
    responses={
        401: problem_doc("No access token, or it is invalid or expired"),
        404: problem_doc("No such campaign, or it is not visible to you"),
        429: problem_doc("Too many requests; see the Retry-After header"),
        451: problem_doc("Withheld for legal reasons (item 52)"),
    },
)
@rate_limit(READ_LIMIT)
def read_campaign(
    request: Request,
    campaign_id: uuid.UUID,
    account: CurrentAccount,
    limited_since: LimitedSince,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> CampaignRead:
    campaign = service.get_visible_campaign(db, campaign_id, account, limited_since)
    return _read(db, campaign, now)


@router.patch(
    "/{campaign_id}",
    response_model=CampaignRead,
    summary="Change a campaign",
    description=(
        "A draft can be changed completely. While a campaign is open, only the "
        "description, deliverables and closing date may change, so the offer "
        "creators applied to stays the same. Closed and cancelled campaigns cannot change."
    ),
    responses={
        401: problem_doc("No access token, or it is invalid or expired"),
        403: problem_doc("Only brand accounts can change campaigns"),
        404: problem_doc("No such campaign, or it is not yours"),
        409: problem_doc("The campaign, or that field, cannot be changed now"),
        422: problem_doc(
            "A field is missing or invalid, null for a field that always has a "
            "value, or the campaign after the change would break a budget rule, "
            "answered as the same rule in a new campaign's body; or a closing "
            f"date changed to {DATE_422}"
        ),
        429: problem_doc("Too many requests; see the Retry-After header"),
    },
)
@rate_limit(WRITE_LIMIT)
def update_campaign(
    request: Request,
    body: CampaignUpdate,
    campaign: OwnedCampaign,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> CampaignRead:
    changes = body.model_dump(exclude_unset=True)
    return _read(db, service.update_campaign(db, campaign, changes, now), now)


@router.get(
    "/{campaign_id}/summary",
    response_model=CampaignSummaryRead,
    summary="A campaign at a glance",
    description=(
        "For the owning brand: applications by status, deals by stage, how many "
        "deals are agreed and finished, how many wait on the brand, and whether "
        "the campaign is complete. Worked out as of now, never stored."
    ),
    responses={
        401: problem_doc("No access token, or it is invalid or expired"),
        403: problem_doc("Only brand accounts can do this"),
        404: problem_doc("No such campaign, or it is not yours"),
        409: problem_doc("The brand profile has not been created yet"),
        429: problem_doc("Too many requests; see the Retry-After header"),
    },
)
@rate_limit(READ_LIMIT)
def campaign_summary(
    request: Request,
    campaign: OwnedCampaign,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> CampaignSummaryRead:
    found = summarise(db, campaign, now)
    return CampaignSummaryRead(
        campaign_id=found.campaign_id,
        status=found.status,
        applications=ApplicationCountsRead(**found.applications),
        deals_by_stage=DealStageCountsRead(**found.deals_by_stage),
        deals_agreed=found.deals_agreed,
        deals_finished=found.deals_finished,
        deals_waiting_on_brand=found.deals_waiting_on_brand,
        complete=found.complete,
    )


def _status_endpoint(
    action: str,
    new_status: str,
    summary: str,
    description: str,
    refused_422: str | None = None,
) -> Callable[..., Any]:
    @router.post(
        f"/{{campaign_id}}/{action}",
        response_model=CampaignRead,
        summary=summary,
        description=description,
        name=f"campaign_{action}",
        responses={
            401: problem_doc("No access token, or it is invalid or expired"),
            403: problem_doc("Only brand accounts can do this"),
            404: problem_doc("No such campaign, or it is not yours"),
            409: problem_doc("The campaign is not in a state where that is allowed"),
            **({422: problem_doc(refused_422)} if refused_422 else {}),
            429: problem_doc("Too many requests; see the Retry-After header"),
        },
    )
    @rate_limit(WRITE_LIMIT)
    @named_as(f"campaign_{action}")
    def endpoint(
        request: Request,
        campaign: OwnedCampaign,
        db: Session = Depends(get_db),
        now: datetime = Depends(get_now),
    ) -> CampaignRead:
        return _read(db, service.change_status(db, campaign, new_status, now), now)

    return endpoint


publish_campaign = _status_endpoint(
    "publish",
    "open",
    "Publish a campaign",
    "Moves a draft to open, so creators can see and apply to it. A brand whose "
    "name looks like a well-known brand's is refused, 409 "
    "`brand_name_needs_domain`, until it verifies that brand's domain at `POST "
    "/api/v1/brands/me/domain` (item 75); the detail names the brand and the "
    "domain. A closing date already passed in Tamil Nadu, or more than a year "
    "ahead, is refused, 422 `validation_failed` on `applications_close_on` "
    "(D-180), so no creator is alerted to a campaign nobody can join.",
    f"A field is missing or invalid, or {DATE_422}",
)
close_campaign = _status_endpoint(
    "close",
    "closed",
    "Close a campaign",
    "Stops new applications. A closed campaign cannot reopen; post a new one instead.",
)
cancel_campaign = _status_endpoint(
    "cancel",
    "cancelled",
    "Cancel a campaign",
    "Cancels a draft or open campaign. This cannot be undone.",
)
