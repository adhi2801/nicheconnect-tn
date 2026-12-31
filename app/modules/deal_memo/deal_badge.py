"""Whether the other side of a deal has an unconfirmed sign-in (AU1).

A phone number that changed hands can sign a stranger in. Until that sign-in
is confirmed, whoever deals with the account is told so on every open deal,
as a plain fact: the words are the screen's. Worked out on each read from the
sessions that are live, never stored, so it goes when they do.

A brand's side is its owner's sign-ins. A team member's limited session has
no access to the brand at all (`auth.brand_access`), so it never sets this.
"""

import uuid
from collections.abc import Collection, Mapping
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models.brand import Brand
from app.modules.auth.models.creator import Creator
from app.modules.auth.sessions import has_live_limited_session
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo.deal_card_service import is_open
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.stage import BRAND, DealStage


def unconfirmed_other_side(
    db: Session, stages: Mapping[uuid.UUID, DealStage], reader: str, now: datetime
) -> set[uuid.UUID]:
    """The open deals, of those given, whose other side has an unconfirmed
    sign-in, for a `reader` on the brand's side ("brand") or the creator's.

    An ended deal is never among them. One query whatever their number.
    """
    return unconfirmed_among(
        db, [memo_id for memo_id, found in stages.items() if is_open(found)], reader, now
    )


def unconfirmed_among(
    db: Session, open_ids: Collection[uuid.UUID], reader: str, now: datetime
) -> set[uuid.UUID]:
    """`unconfirmed_other_side`, for deals the caller already knows are open."""
    if not open_ids:
        return set()
    other_side = Creator.account_id if reader == BRAND else Brand.account_id
    return set(
        db.scalars(
            select(DealMemo.id)
            .join(Application, Application.id == DealMemo.application_id)
            .join(Campaign, Campaign.id == Application.campaign_id)
            .join(Brand, Brand.id == Campaign.brand_id)
            .join(Creator, Creator.id == Application.creator_id)
            .where(DealMemo.id.in_(open_ids), has_live_limited_session(other_side, now))
        )
    )
