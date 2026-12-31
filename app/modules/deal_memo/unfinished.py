"""A person's deals still in progress, which hold their account's deletion (item 6, D-122).

Deleting an account mid-deal would leave the other side without the person
they were working with, and would let a brand delete itself to avoid paying
(D-122, choice 1A, as Upwork requires closing contracts first). A deal is
finished when its stage (`stage.stage_of`) is finished, declined or
cancelled, no dispute about its payment is open, and no money is owed on
it: a deal cancelled after its proof was approved still owes its payment
until the creator confirms it arrived (D-147). A draft or a memo
waiting for an answer counts as unfinished: someone is waiting on it, and
either side can cancel or decline it in one step.

A creator who says the money never came is not held by that deal (D-249):
only confirming money they never got would free them. It still holds the
brand, and an open dispute about it still holds both.

Once the deletion is asked for, a dispute holds nothing by itself (D-263): only
the side that raised one may end it, so a brand could keep a creator who is
owed nothing from leaving, thirty days a deal. One raised before is over by the
time the thirty days of waiting are, and asking is refused while one is open.
"""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models.account import Account
from app.modules.auth.models.creator import Creator
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo import stage
from app.modules.deal_memo.models import DealMemo

DONE = frozenset({stage.FINISHED, stage.DECLINED, stage.CANCELLED})


def unfinished_deals(
    db: Session,
    now: datetime,
    *,
    brand_id: uuid.UUID | None = None,
    creator_id: uuid.UUID | None = None,
    leaving: bool = False,
) -> list[uuid.UUID]:
    """The ids of the brand's or the creator's unfinished deals. Four queries at most.

    `leaving` says they have already asked to delete their account.
    """
    statement = select(DealMemo).join(
        Application, Application.id == DealMemo.application_id
    )
    if brand_id is not None:
        statement = statement.join(
            Campaign, Campaign.id == Application.campaign_id
        ).where(Campaign.brand_id == brand_id)
    elif creator_id is not None:
        statement = statement.where(Application.creator_id == creator_id)
    else:
        return []
    memos = list(db.scalars(statement).all())
    stages = stage.stages_for(db, memos, now)
    return sorted(
        (
            memo.id
            for memo in memos
            if _holds(stages[memo.id], creator=creator_id is not None, leaving=leaving)
        ),
        key=str,
    )


def unfinished_by_brand(
    db: Session, now: datetime, brand_ids: set[uuid.UUID]
) -> dict[uuid.UUID, list[DealMemo]]:
    """Each brand's unfinished deals, as `unfinished_deals` reads one brand's.
    The same few queries, whatever the number of brands."""
    found: dict[uuid.UUID, list[DealMemo]] = {brand_id: [] for brand_id in brand_ids}
    if not brand_ids:
        return found
    rows = db.execute(
        select(Campaign.brand_id, DealMemo)
        .join(Application, Application.campaign_id == Campaign.id)
        .join(DealMemo, DealMemo.application_id == Application.id)
        .where(Campaign.brand_id.in_(brand_ids))
        .order_by(DealMemo.id)
    ).all()
    stages = stage.stages_for(db, [memo for _, memo in rows], now)
    for brand_id, memo in rows:
        if _holds(stages[memo.id], creator=False):
            found[brand_id].append(memo)
    return found


def hold_deals(db: Session, brand_id: uuid.UUID) -> None:
    """Keep the brand's memos as they are until this transaction ends: an
    edit, a sending or an answer waits, and one already under way is waited
    for. By id, so two holders never wait on each other."""
    db.execute(
        select(DealMemo.id)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .where(Campaign.brand_id == brand_id)
        .order_by(DealMemo.id)
        .with_for_update(read=True, of=DealMemo)
    ).all()


def _holds(at: stage.DealStage, *, creator: bool, leaving: bool = False) -> bool:
    if at.has_open_dispute and not leaving:
        return True
    if creator and at.not_received:
        return False
    return at.stage not in DONE or at.money_owed


def creators_waiting_on(
    db: Session, now: datetime, brand_id: uuid.UUID
) -> dict[uuid.UUID, int]:
    """Each creator account with a deal unfinished with this brand, and how many.
    None for a creator who has deleted theirs.

    For telling them when the brand changes hands (D-151). Five queries at
    most, however many deals.
    """
    memos = unfinished_deals(db, now, brand_id=brand_id)
    if not memos:
        return {}
    waiting: dict[uuid.UUID, int] = {}
    for account_id in db.scalars(
        select(Creator.account_id)
        .select_from(DealMemo)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Creator, Creator.id == Application.creator_id)
        .join(Account, Account.id == Creator.account_id)
        .where(DealMemo.id.in_(memos), Account.deleted_at.is_(None))
    ):
        waiting[account_id] = waiting.get(account_id, 0) + 1
    return waiting
