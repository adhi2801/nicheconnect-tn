"""The older open deals of a limited sign-in, as cards (AU1). HTTP only."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.errors import ResponseDocs, problem_doc
from app.core.pagination import DEFAULT_LIMIT, MAX_LIMIT, Page
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth.dependencies import CurrentAccount, LimitedSince, get_now
from app.modules.campaigns.dependencies import ActingBrand
from app.modules.campaigns.service import get_creator_for_account
from app.modules.deal_memo import deal_card_service as service
from app.modules.deal_memo.deal_card_schemas import DealCardRead, to_card_read

READ_LIMIT = "60 per minute"

router = APIRouter(prefix="/api/v1/me/older-deals", tags=["deal memos"])

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Rows per page")]
Cursor = Annotated[str | None, Query(description="From a previous page's next_cursor")]

_ERRORS: ResponseDocs = {
    401: problem_doc("No access token, or it is invalid or expired"),
    409: problem_doc("The profile has not been created yet"),
    422: problem_doc("A query parameter or the cursor is invalid"),
    429: problem_doc("Too many requests; see the Retry-After header"),
}


@router.get(
    "",
    response_model=Page[DealCardRead],
    summary="My open deals from before this sign-in was limited",
    description=(
        "For a sign-in that has not yet shown it is the account's owner: the "
        "deals begun before it was limited that are still open, newest first, "
        "one short card each. Everything else about them is answered as not "
        "found until the sign-in is confirmed. Any other sign-in gets an empty "
        "list, because `GET /api/v1/deal-memos/mine` already shows it every "
        "deal. A brand's own deals only, never those of a team the account "
        "belongs to. A page may hold fewer than `limit`, even none, while more "
        "follow: go on until `next_cursor` is null."
    ),
    responses=_ERRORS,
)
@rate_limit(READ_LIMIT)
def list_my_older_deals(
    request: Request,
    account: CurrentAccount,
    brand: ActingBrand,
    limited_since: LimitedSince,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> Page[DealCardRead]:
    party = brand if brand is not None else get_creator_for_account(db, account.id)
    found = service.older_open_deals(
        db, party, limited_since, now, limit=limit, cursor=cursor
    )
    return Page[DealCardRead](
        items=[to_card_read(card) for card in found.rows],
        next_cursor=found.next_cursor,
    )
