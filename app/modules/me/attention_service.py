"""Everything waiting on one account, gathered from every module.

Each module reports its own items (its `attention.py`); this only asks the
right ones for the account's role and puts the answers in order, the way
`export_service` gathers export sections. See app/core/attention.py.
"""

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.attention import (
    BRAND_KINDS,
    CREATOR_KINDS,
    MAX_ITEMS,
    AttentionList,
    by_urgency,
)
from app.core.clock import india_date
from app.modules.auth import attention as logins
from app.modules.auth.models.account import Account
from app.modules.auth.models.brand import Brand
from app.modules.campaigns import attention as campaigns
from app.modules.campaigns.service import get_creator_for_account
from app.modules.deal_memo import attention as deal_memos
from app.modules.disputes import attention as disputes
from app.modules.payment_status import attention as payments
from app.modules.profiles import attention as domains


def for_account(
    db: Session,
    account: Account,
    brand: Brand | None,
    now: datetime,
    current_session_id: uuid.UUID | None = None,
) -> AttentionList:
    """What is waiting on this account now, most urgent first.

    `brand` is the brand a brand account acts for (its own, or one it is on
    the team of: D-148), resolved by the caller; `current_session_id` is the
    asking session's, left out of new sign-ins.

    Raises CreatorProfileRequired when a creator has not made a profile yet,
    as every other signed-in endpoint does.
    """
    today = india_date(now)
    if brand is not None:
        kinds = BRAND_KINDS
        found = [
            *campaigns.for_brand(db, brand.id),
            *deal_memos.for_brand(db, brand.id, now),
            *payments.for_brand(db, brand.id, now),
            *disputes.for_brand(db, brand.id, today),
            *domains.for_brand(db, brand.id, now),
            *logins.phone_change_for_account(db, account.id, now),
            *logins.deletion_for_account(account),
            *logins.new_sign_ins_for_account(db, account.id, current_session_id, now),
        ]
    else:
        creator = get_creator_for_account(db, account.id)
        kinds = CREATOR_KINDS
        found = [
            *campaigns.for_creator(db, creator.id, today),
            *deal_memos.for_creator(db, creator.id, now),
            *payments.for_creator(db, creator.id, today),
            *disputes.for_creator(db, creator.id, today),
            *payments.upi_change_for_creator(db, creator.id, now),
            *logins.phone_change_for_account(db, account.id, now),
            *logins.deletion_for_account(account),
            *logins.new_sign_ins_for_account(db, account.id, current_session_id, now),
        ]

    ordered = by_urgency(found)
    counts = dict.fromkeys(kinds, 0)
    for item in ordered:
        counts[item.kind] += 1
    return AttentionList(
        role=account.role,
        as_of=today,
        counts=counts,
        items=ordered[:MAX_ITEMS],
        total=len(ordered),
        truncated=len(ordered) > MAX_ITEMS,
    )
