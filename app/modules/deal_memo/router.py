"""Deal memo endpoints (D-024 to D-027). HTTP only: rules live in service.py."""

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core.errors import ResponseDocs, problem_doc
from app.core.idempotent_route import IdempotentRoute
from app.core.pagination import DEFAULT_LIMIT, MAX_LIMIT, Page, Slice
from app.core.rate_limit import named_as, rate_limit
from app.db.session import get_db
from app.modules.auth.dependencies import CurrentAccount, LimitedSince, get_now
from app.modules.campaigns.dependencies import (
    ActingBrand,
    BrandApplication,
    CurrentCreatorProfile,
)
from app.modules.campaigns.service import get_creator_for_account
from app.modules.deal_memo import service
from app.modules.deal_memo.deal_badge import unconfirmed_other_side
from app.modules.deal_memo.dependencies import (
    BrandMemo,
    CreatorMemo,
    party_memo,
)
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.schemas import (
    ChangeRequest,
    MemoCreate,
    MemoRead,
    MemoStatus,
    MemoUpdate,
    MemoWithStageRead,
    to_memo_read,
    with_stage,
)
from app.modules.deal_memo.stage import stages_for

WRITE_LIMIT = "30 per minute"
# Each move reaches the other side (a notice, terms to answer), so each has
# a daily ceiling per account as well (trust-and-safety.md rule 2).
MOVE_LIMIT = "30 per minute;200 per day"
READ_LIMIT = "60 per minute"

router = APIRouter(
    prefix="/api/v1/deal-memos", tags=["deal memos"], route_class=IdempotentRoute
)

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Rows per page")]
Cursor = Annotated[str | None, Query(description="From a previous page's next_cursor")]
StatusFilter = Annotated[MemoStatus | None, Query(alias="status")]
CampaignFilter = Annotated[
    uuid.UUID | None,
    Query(description="Only the deals on this campaign, as for a campaign's board"),
]

_COMMON_ERRORS: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    403: problem_doc("This account type cannot use this endpoint"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


def _read(db: Session, memo: DealMemo) -> MemoRead:
    return to_memo_read(memo, service.agreed_amount(db, memo))


def _page(
    db: Session, result: Slice[DealMemo], now: datetime, reader: str
) -> Page[MemoWithStageRead]:
    # Every row's stage, figure and names in a fixed number of queries, never one per row.
    stages = stages_for(db, result.rows, now)
    agreed = service.agreed_amounts(db, result.rows)
    names = service.names_for(db, result.rows, reader)
    unconfirmed = unconfirmed_other_side(db, stages, reader, now)
    return Page[MemoWithStageRead](
        items=[
            with_stage(
                row,
                stages[row.id],
                agreed[row.id],
                names[row.id],
                other_side_unconfirmed=row.id in unconfirmed,
            )
            for row in result.rows
        ],
        next_cursor=result.next_cursor,
    )


@router.post(
    "/for-application/{application_id}",
    status_code=status.HTTP_201_CREATED,
    response_model=MemoRead,
    summary="Draft a deal memo for an accepted application",
    description=(
        "Creates the memo as a draft, visible only to the brand until it is sent. "
        "Paid and local-business campaigns need a fee; barter campaigns must not "
        "have one. One memo per application. A `content_due_on` more than a "
        "year ahead in Tamil Nadu is refused (422): almost certainly a "
        "mistyped year."
    ),
    responses={
        **_COMMON_ERRORS,
        404: problem_doc("No such application, or it is not for your campaign"),
        409: problem_doc(
            "The application is not accepted, already has a memo, or the fee does "
            "not match the campaign type"
        ),
        422: problem_doc("A field is missing or invalid"),
    },
)
@rate_limit(WRITE_LIMIT)
def create_memo(
    request: Request,
    response: Response,
    body: MemoCreate,
    application: BrandApplication,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> MemoRead:
    memo = service.create_memo(db, application, body.model_dump(), now)
    response.headers["Location"] = f"/api/v1/deal-memos/{memo.id}"
    return _read(db, memo)


@router.get(
    "/mine",
    response_model=Page[MemoWithStageRead],
    summary="List my deal memos",
    description=(
        "For a brand, memos on its own campaigns, drafts included. For a creator, "
        "memos sent to them; drafts are not theirs to see. Each carries the "
        "deal's `stage` and the side it is `waiting_on`, worked out as of now."
    ),
    responses={
        401: problem_doc("No access token, or it is invalid or expired"),
        409: problem_doc("The profile has not been created yet"),
        422: problem_doc("A query parameter or the cursor is invalid"),
        429: problem_doc("Too many requests; see the Retry-After header"),
    },
)
@rate_limit(READ_LIMIT)
def list_my_memos(
    request: Request,
    account: CurrentAccount,
    brand: ActingBrand,
    limited_since: LimitedSince,
    memo_status: StatusFilter = None,
    campaign_id: CampaignFilter = None,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> Page[MemoWithStageRead]:
    if brand is not None:
        result = service.list_for_brand(
            db,
            brand,
            limit=limit,
            cursor=cursor,
            status=memo_status,
            campaign_id=campaign_id,
            limited_since=limited_since,
        )
    else:
        creator = get_creator_for_account(db, account.id)
        result = service.list_for_creator(
            db,
            creator,
            limit=limit,
            cursor=cursor,
            status=memo_status,
            campaign_id=campaign_id,
            limited_since=limited_since,
        )
    return _page(db, result, now, "brand" if brand is not None else "creator")


@router.get(
    "/{memo_id}",
    response_model=MemoWithStageRead,
    summary="Read one deal memo",
    description=(
        "The owning brand sees it in any status; the creator sees it once it has "
        "been sent. Anyone else gets 404. Carries the deal's `stage` and the "
        "side it is `waiting_on`, worked out as of now."
    ),
    responses={**_COMMON_ERRORS, 404: problem_doc("No such memo, or not yours")},
)
@rate_limit(READ_LIMIT)
def read_memo(
    request: Request,
    memo_id: uuid.UUID,
    account: CurrentAccount,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> MemoWithStageRead:
    memo = party_memo(db, request, memo_id, account)
    reader = "brand" if account.role == "brand" else "creator"
    stages = stages_for(db, [memo], now)
    return with_stage(
        memo,
        stages[memo.id],
        service.agreed_amount(db, memo),
        service.names_for(db, [memo], reader)[memo.id],
        other_side_unconfirmed=memo.id in unconfirmed_other_side(db, stages, reader, now),
    )


@router.patch(
    "/{memo_id}",
    response_model=MemoRead,
    summary="Change a deal memo",
    description=(
        "Only while the brand holds it: a draft, or after the creator asked for a "
        "change. Once accepted the terms stop moving, so a creator can rely on "
        "what they agreed to. A `content_due_on` more than a year ahead is "
        "refused (422)."
    ),
    responses={
        **_COMMON_ERRORS,
        404: problem_doc("No such memo, or it is not yours"),
        409: problem_doc(
            "The memo cannot be changed now, or the fee does not match the campaign"
        ),
        422: problem_doc("A field is missing or invalid"),
    },
)
@rate_limit(WRITE_LIMIT)
def update_memo(
    request: Request,
    body: MemoUpdate,
    memo: BrandMemo,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> MemoRead:
    changes = body.model_dump(exclude_unset=True)
    return _read(db, service.update_memo(db, memo, changes, now))


def _brand_move(
    action: str, new_status: str, summary: str, description: str
) -> Callable[..., Any]:
    def endpoint(
        request: Request,
        memo: BrandMemo,
        db: Session = Depends(get_db),
        now: datetime = Depends(get_now),
    ) -> MemoRead:
        return _read(db, service.change_status(db, memo, new_status, now, actor="brand"))

    return router.post(
        f"/{{memo_id}}/{action}",
        response_model=MemoRead,
        summary=summary,
        description=description,
        name=f"memo_{action}",
        responses={
            **_COMMON_ERRORS,
            404: problem_doc("No such memo, or it is not yours"),
            409: problem_doc("The memo is not in a state where that is allowed"),
        },
    )(rate_limit(MOVE_LIMIT)(named_as(f"memo_{action}")(endpoint)))


send_memo = _brand_move(
    "send",
    "sent",
    "Send the memo to the creator",
    (
        "Moves a draft to sent, so the creator can read, accept or question it. "
        "A paid, commission or local-business memo needs `content_due_on`, and "
        "it cannot be in the past (409 `memo_needs_due_date` or "
        "`due_date_has_passed`): with no agreed date nothing can ever be late "
        "(D-038). Barter memos may leave it empty."
    ),
)


@router.post(
    "/{memo_id}/cancel",
    response_model=MemoRead,
    summary="Cancel the memo (brand)",
    description=(
        "Ends the deal. Before any work is submitted this is recorded as "
        "`withdrawn_early`; afterwards as `cancelled_by_brand`, unless the brand "
        "approved nothing and could never open anything it was sent (D-255). "
        "While proof waits inside its review window the brand answers it first, "
        "approving it or asking for a fix (409 `proof_awaiting_answer`, D-147). "
        "After asking, or after we sent back a proof nobody could open, it leaves "
        "the creator 7 whole days to send the work again (409 `fix_awaited`, D-252). "
        "One that will be counted on the brand's record is asked about first (409 "
        "`cancellation_counts`, D-272): say so to the person in plain words, then "
        "send it again with `count_understood=true`."
    ),
    name="memo_cancel",
    responses={
        **_COMMON_ERRORS,
        404: problem_doc("No such memo, or it is not yours"),
        409: problem_doc(
            "The memo is not in a state where that is allowed, or the brand has not "
            "said it knows the cancellation counts"
        ),
    },
)
@rate_limit(MOVE_LIMIT)
def memo_cancel(
    request: Request,
    memo: BrandMemo,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
    count_understood: Annotated[
        bool,
        Query(description="The person was told this cancellation will be counted"),
    ] = False,
) -> MemoRead:
    """End the deal, as the brand."""
    return _read(
        db,
        service.change_status(
            db,
            memo,
            "cancelled",
            now,
            actor="brand",
            count_understood=count_understood,
        ),
    )


def _creator_move(
    action: str, new_status: str, summary: str, description: str
) -> Callable[..., Any]:
    def endpoint(
        request: Request,
        memo: CreatorMemo,
        db: Session = Depends(get_db),
        now: datetime = Depends(get_now),
    ) -> MemoRead:
        return _read(
            db, service.change_status(db, memo, new_status, now, actor="creator")
        )

    return router.post(
        f"/{{memo_id}}/{action}",
        response_model=MemoRead,
        summary=summary,
        description=description,
        name=f"memo_{action}",
        responses={
            **_COMMON_ERRORS,
            404: problem_doc("No such memo, or it was not sent to you"),
            409: problem_doc("The memo is not in a state where that is allowed"),
        },
    )(rate_limit(MOVE_LIMIT)(named_as(f"memo_{action}")(endpoint)))


accept_memo = _creator_move(
    "accept",
    "accepted",
    "Accept the memo",
    (
        "Agrees to these terms. From here the work begins and the terms stop "
        "changing. Refused with 409 `due_date_has_passed` if the agreed date went "
        "by while the memo waited: ask for a new date instead, rather than "
        "starting a deal already overdue."
    ),
)
decline_memo = _creator_move(
    "decline",
    "declined",
    "Decline the memo",
    "Says no to these terms. This is final; the brand can start a new memo.",
)
withdraw_memo_as_creator = _creator_move(
    "withdraw",
    "cancelled",
    "Withdraw from an accepted deal (creator)",
    (
        "Ends a deal the creator had accepted. Before any work is submitted this "
        "is withdrawn_early; afterwards it counts against the creator."
    ),
)


@router.post(
    "/{memo_id}/request-change",
    response_model=MemoRead,
    summary="Ask the brand to change the memo",
    description=(
        "Sends it back with a message. Only the first request restarts the "
        "approval clock (D-025), and the count says how many have been made."
    ),
    responses={
        **_COMMON_ERRORS,
        404: problem_doc("No such memo, or it was not sent to you"),
        409: problem_doc("The memo is not in a state where that is allowed"),
        422: problem_doc("The message is missing or too short"),
    },
)
@rate_limit(MOVE_LIMIT)
def request_change(
    request: Request,
    body: ChangeRequest,
    memo: CreatorMemo,
    creator: CurrentCreatorProfile,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> MemoRead:
    return _read(
        db,
        service.change_status(
            db, memo, "change_requested", now, actor="creator", message=body.message
        ),
    )
