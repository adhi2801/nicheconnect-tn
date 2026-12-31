"""The older open deals of a limited session's account, as cards (AU1).

A phone number that changed hands can sign a stranger in, so everything on a
deal begun before the return is sealed (`deal_seal`). The owner on a new
phone still has to know that a deal waits: so each one still open shows one
card, its title, stage, the other side's name, its fee and what is due next.
"""

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import ColumnElement, and_, exists, not_, or_, select
from sqlalchemy.orm import Session, lazyload

from app.core.pagination import Slice, build_slice, older_than_cursor
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.creator import Creator
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo import stage
from app.modules.deal_memo.deal_seal import deal_began_since
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from app.modules.deal_memo.stage import DealStage
from app.modules.payment_status.models import PaymentStatus

WORK = "work"
PAYMENT = "payment"
DUE_KINDS: tuple[str, ...] = (WORK, PAYMENT)


@dataclass(frozen=True)
class DealCard:
    memo: DealMemo
    campaign_title: str
    counterparty_name: str
    found: DealStage

    @property
    def due_next(self) -> tuple[str, date] | None:
        """The next dated thing, by its kind: the work until it is approved,
        then the payment until it is confirmed. None when it has no date."""
        if self.found.stage in {stage.PAYMENT, stage.CANCELLED}:
            kind, due_on = PAYMENT, self.found.payment_due_on
        else:
            kind, due_on = WORK, self.found.work_due_on
        return None if due_on is None else (kind, due_on)


def older_open_deals(
    db: Session,
    party: Brand | Creator,
    limited_since: datetime | None,
    now: datetime,
    *,
    limit: int,
    cursor: str | None = None,
) -> Slice[DealCard]:
    """A page of the open deals begun before a limited session's return.

    None for a trusted session: nothing is kept from it, so nothing needs a
    card. A creator's never holds a draft, which is not theirs to see.

    The database leaves out every deal whose rows say it ended. A deal ended
    only by the clock (barter work nobody answered, D-025) is dropped after,
    so a page may hold fewer than `limit`; `next_cursor` alone says whether
    more follow. A fixed number of queries whatever the length.
    """
    if limited_since is None:
        return Slice(rows=[], next_cursor=None)
    is_brand = isinstance(party, Brand)
    query = (
        select(DealMemo, Campaign.title, Creator.display_name if is_brand else Brand.name)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Campaign, Campaign.id == Application.campaign_id)
        .join(Brand, Brand.id == Campaign.brand_id)
        .join(Creator, Creator.id == Application.creator_id)
        # The card does not list the deliverables: no query for them.
        .options(lazyload(DealMemo.deliverable_items))
        .where(not_(deal_began_since(limited_since)), _may_be_open())
    )
    if is_brand:
        query = query.where(Campaign.brand_id == party.id)
    else:
        query = query.where(
            Application.creator_id == party.id, DealMemo.status != "draft"
        )
    if cursor is not None:
        query = query.where(older_than_cursor(DealMemo.created_at, DealMemo.id, cursor))
    rows = (
        db.execute(
            query.order_by(DealMemo.created_at.desc(), DealMemo.id.desc()).limit(
                limit + 1
            )
        )
        .tuples()
        .all()
    )
    page = build_slice(list(rows), limit, key=lambda row: (row[0].created_at, row[0].id))
    stages = stage.stages_for(db, [memo for memo, *_ in page.rows], now)
    return Slice(
        rows=[
            DealCard(memo, title, name, stages[memo.id])
            for memo, title, name in page.rows
            if is_open(stages[memo.id])
        ],
        next_cursor=page.next_cursor,
    )


def is_open(found: DealStage) -> bool:
    """Not ended, or cancelled with its approved work still unpaid (D-147)."""
    return found.stage not in stage.ENDED or found.money_owed


def _may_be_open() -> ColumnElement[bool]:
    """Every deal `is_open` can say yes to, as far as its rows alone tell."""
    has_fee = DealMemo.fee_amount_paise.is_not(None)
    confirmed = exists().where(
        PaymentStatus.deal_memo_id == DealMemo.id,
        PaymentStatus.confirmed_at.is_not(None),
    )
    proof = exists().where(DeliverableProof.deal_memo_id == DealMemo.id)
    return or_(
        DealMemo.status.in_(("draft", "sent", "change_requested")),
        and_(
            DealMemo.status == "accepted",
            or_(
                and_(has_fee, not_(confirmed)),
                and_(
                    not_(has_fee),
                    not_(proof.where(DeliverableProof.status == "approved")),
                ),
            ),
        ),
        and_(
            DealMemo.status == "cancelled",
            has_fee,
            not_(confirmed),
            # Submitted too: the clock may have approved it before the end.
            proof.where(DeliverableProof.status.in_(("submitted", "approved"))),
        ),
    )
