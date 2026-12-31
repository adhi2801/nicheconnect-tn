"""A brand's payment record, for a creator deciding whether to work with them.

Signed in, but any account: a creator needs this *before* applying, which is
the only moment it can change a decision. Showing it only after a deal is
agreed would make it decoration.

It is not public. Publishing a business's payment failures to the open
internet is a different question from showing them to the people being asked
to take the risk, and it cannot be undone once done. That decision is a
founder's, and until it is made this stays behind a login.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.core.errors import problem_doc
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.modules.auth.dependencies import CurrentAccount, get_now
from app.modules.auth.exceptions import ProfileNotFound
from app.modules.payment_status import reliability
from app.modules.payment_status.schemas import BrandReliabilityRead, to_reliability_read

READ_LIMIT = "60 per minute"

router = APIRouter(prefix="/api/v1/brands", tags=["reliability"])

BrandId = Annotated[uuid.UUID, Path(description="The brand's id")]


@router.get(
    "/{brand_id}/reliability",
    response_model=BrandReliabilityRead,
    summary="How this brand pays",
    description=(
        "A brand's payment record, built from what happened rather than from "
        "reviews. The figures are withheld until three deals have completed, "
        "because two out of two is not evidence of anything; `null` there "
        "means **not enough to say**, and must not be shown as zero. "
        "`currently_overdue`, `deals_not_received`, `deals_received_less`, "
        "`deals_rest_sent_late` and "
        "`deals_paid_unconfirmed` are always reported, including for a brand "
        "with no completed deals, so a new account can never hide a creator "
        "who is still waiting to be paid. Debts follow the person: if the "
        "brand's owner handed another brand over, the deals they agreed for it "
        "count here too until the creator confirms each was paid, so a record "
        "can hold deals this brand did not make."
    ),
    responses={
        401: problem_doc("No access token, or it is invalid or expired"),
        404: problem_doc("No such brand, or a block stands between you"),
        429: problem_doc("Too many requests; see the Retry-After header"),
    },
)
@rate_limit(READ_LIMIT)
def read_brand_reliability(
    request: Request,
    brand_id: BrandId,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> BrandReliabilityRead:
    """Any signed-in account may read any brand's record."""
    if not reliability.brand_exists(db, brand_id, account.id):
        raise ProfileNotFound()
    record = reliability.for_brand(db, brand_id, india_date(now))
    return to_reliability_read(
        record,
        reliability.verified_domain_of(db, brand_id),
        reliability.name_flag_of(db, brand_id),
    )
