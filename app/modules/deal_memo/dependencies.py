"""Who may see or move a deal memo."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import Depends, Path, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.auth.brand_dependencies import acts_for_brand_of
from app.modules.auth.dependencies import LimitedSince, get_limited_since, get_now
from app.modules.auth.models.account import Account
from app.modules.auth.models.creator import Creator
from app.modules.campaigns.dependencies import CurrentBrandProfile, CurrentCreatorProfile
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo.deal_seal import deal_began_since, deal_is_sealed
from app.modules.deal_memo.exceptions import MemoNotFound
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.stage import CREATOR, PAYMENT, stages_for

MemoId = Annotated[uuid.UUID, Path(description="The memo's id")]


def get_brand_memo(
    memo_id: MemoId,
    brand: CurrentBrandProfile,
    limited_since: LimitedSince,
    db: Annotated[Session, Depends(get_db)],
) -> DealMemo:
    """A memo on one of the signed-in brand's campaigns, else 404.

    So is one a limited session may not see (AU1), read or write.
    """
    memo = db.scalars(
        select(DealMemo)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .where(
            DealMemo.id == memo_id,
            Campaign.brand_id == brand.id,
            deal_began_since(limited_since),
        )
    ).first()
    if memo is None:
        raise MemoNotFound()
    return memo


BrandMemo = Annotated[DealMemo, Depends(get_brand_memo)]


def get_creator_memo(
    memo_id: MemoId,
    creator: CurrentCreatorProfile,
    limited_since: LimitedSince,
    db: Annotated[Session, Depends(get_db)],
) -> DealMemo:
    """A memo sent to the signed-in creator, else 404.

    A draft is not theirs to see: to them it does not exist yet. Nor is one
    begun before a limited session's return (AU1), read or write.
    """
    memo = db.scalars(
        select(DealMemo)
        .join(Application, Application.id == DealMemo.application_id)
        .where(
            DealMemo.id == memo_id,
            Application.creator_id == creator.id,
            DealMemo.status != "draft",
            deal_began_since(limited_since),
        )
    ).first()
    if memo is None:
        raise MemoNotFound()
    return memo


CreatorMemo = Annotated[DealMemo, Depends(get_creator_memo)]


def get_delivery_memo(
    memo_id: MemoId,
    creator: CurrentCreatorProfile,
    limited_since: LimitedSince,
    db: Annotated[Session, Depends(get_db)],
    now: Annotated[datetime, Depends(get_now)],
) -> DealMemo:
    """`CreatorMemo` for handing in work alone: proof, a draft, their files.

    Here a limited session (AU1) also reaches a deal begun before its return,
    so the owner on a new phone still delivers in time, and the brand sees the
    sign-in is unconfirmed (`deal_badge`). Only while the work is the
    creator's to hand in: any other older deal stays a 404. A route using this
    answers with what was just sent, and nothing else of the deal.
    """
    memo = get_creator_memo(memo_id, creator, None, db)
    if deal_is_sealed(memo, limited_since) and not _work_is_due(db, memo, now):
        raise MemoNotFound()
    return memo


DeliveryMemo = Annotated[DealMemo, Depends(get_delivery_memo)]


def _work_is_due(db: Session, memo: DealMemo, now: datetime) -> bool:
    """Whether an agreed deal waits for the creator's work, not yet approved
    nor with the brand to answer."""
    if memo.status != "accepted":
        return False
    found = stages_for(db, [memo], now)[memo.id]
    return found.waiting_on == CREATOR and found.stage != PAYMENT


def _sent_memo_for_creator(
    db: Session,
    memo_id: uuid.UUID,
    account_id: uuid.UUID,
    limited_since: datetime | None,
) -> DealMemo:
    """A memo sent to the creator with this account, else 404.

    A draft is not theirs to see: to them it does not exist yet.
    """
    memo = db.scalars(
        select(DealMemo)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Creator, Creator.id == Application.creator_id)
        .where(
            DealMemo.id == memo_id,
            Creator.account_id == account_id,
            DealMemo.status != "draft",
            deal_began_since(limited_since),
        )
    ).first()
    if memo is None:
        raise MemoNotFound()
    return memo


def party_memo(
    db: Session, request: Request, memo_id: uuid.UUID, account: Account
) -> DealMemo:
    """A memo the signed-in account is a party to, for a route either side may call.

    The creator reaches it once it is sent; a draft is not theirs to see. On the brand side, the owner or any
    live member of the memo's brand reaches it (D-148), in a role that must
    allow this route's act (`auth.brand_acts`), and the deal record will name
    the member who acts. 404 for anyone else, so membership is never revealed;
    403 for a member whose role does not allow the act.

    A limited session (AU1) reaches only a deal begun since its return opened.
    Asked here, not by each route, so none can forget to.
    """
    limited_since = get_limited_since(request.state.limited_by, db)
    if account.role != "brand":
        return _sent_memo_for_creator(db, memo_id, account.id, limited_since)
    brand_id = db.scalar(
        select(Campaign.brand_id)
        .join(Application, Application.campaign_id == Campaign.id)
        .join(DealMemo, DealMemo.application_id == Application.id)
        .where(DealMemo.id == memo_id, deal_began_since(limited_since))
    )
    if not acts_for_brand_of(db, request, account, brand_id):
        raise MemoNotFound()
    memo = db.get(DealMemo, memo_id)
    if memo is None:  # pragma: no cover - found by the query above
        raise MemoNotFound()
    return memo
