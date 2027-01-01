"""The memos a creator leaves behind that only the brand could move (D-270).

A draft the creator cannot open, and a change they asked for that the brand never
answered, used to hold their deletion for good. Neither does now, and both are
cancelled as the account is erased: nothing was agreed, so it counts against
nobody, and nobody is told, as with an application withdrawn the same way
(`campaigns.departure_service`).

Every memo not yet ended is locked, after the applications and before the
account's own row, not only those waiting on a brand: one the creator asks a
change to at that moment would otherwise start waiting after they were picked,
and outlive the account. So each move lands first, and a memo then sent holds the
erasure as any other does, or finds itself cancelled. Nothing here commits.
"""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.campaigns.models import Application
from app.modules.deal_memo import record_service as record
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.unfinished import WAITS_ON_BRAND

# Every status a memo can still move on from.
OPEN = ("sent", "accepted", *WAITS_ON_BRAND)


def lock_for_creator(db: Session, creator_id: uuid.UUID) -> list[DealMemo]:
    """Lock the creator's memos not yet ended, by id, and read them again."""
    return list(
        db.scalars(
            select(DealMemo)
            .join(Application, Application.id == DealMemo.application_id)
            .where(
                Application.creator_id == creator_id,
                DealMemo.status.in_(OPEN),
            )
            .order_by(DealMemo.id)
            .with_for_update(of=DealMemo)
            .execution_options(populate_existing=True)
        ).all()
    )


def end_for_creator(db: Session, memos: list[DealMemo], now: datetime) -> None:
    """Cancel each that waits on a brand, on the deal's record if it was ever sent."""
    for memo in memos:
        if memo.status not in WAITS_ON_BRAND:
            continue
        memo.status = "cancelled"
        memo.cancelled_at = memo.updated_at = now
        memo.cancellation_kind = "withdrawn_early"
        if memo.sent_at is not None:
            record.append(
                db,
                memo,
                kind="memo_cancelled",
                actor_role="creator",
                now=now,
                facts={"cancellation_kind": memo.cancellation_kind},
            )
