"""Deals a brand cancelled after work had started (item 163, D-272).

D-026 meant a cancellation after work to count against whoever did it. A
creator's did, as not delivered; a brand's counted nowhere. This is a number of
its own beside how the brand pays: it never changes the share paid on time,
which is about paying and nothing else. No reason is given, only the count.

Not counted, because none of them is the brand walking away from work:

- withdrawn before any work, or after only files it could never open (D-255);
- work already approved: the payment record shows that debt;
- a deal the creator had left undelivered, by the creator's own 14 days. That one
  is theirs (`delivery_record`), or a brand would pay for a no-show;
- one where the brand asked for a change, or we sent back a file nobody could
  open, and a whole week passed with nothing sent.
  Until the creator's 14 days are up, that is nobody's;
- one whose creator was suspended, and so locked out, when it ended.

So a deal counts while work is at the draft stage: once proof has been sent, a brand
must answer it, and may leave only after that same week (D-147, D-252).

It follows an owner who hands the brand over, as debts do (D-250). Off until a
lawyer has read the words it is shown in (`brand_cancellations_counted`).
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import ColumnElement, Select, and_, func, or_, select
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased, lazyload

from app.core.clock import india_date
from app.modules.auth.models.brand import Brand
from app.modules.auth.models.brand_team import BrandHandover
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo.delivery_record import (
    is_approved,
    left_undelivered,
)
from app.modules.deal_memo.draft_models import ContentDraft
from app.modules.deal_memo.models import DealMemo
from app.modules.deal_memo.proof_models import DeliverableProof
from app.modules.deal_memo.proof_rules import FIX_DAYS, fix_asked_on

CANCELLED_BY_BRAND = "cancelled_by_brand"


@dataclass(frozen=True)
class BrandCancellations:
    """Barter is shown apart and never mixed in (D-026)."""

    deals_cancelled: int
    # Every deal whose creator had started, however it ended. The denominator.
    deals_started: int
    distinct_creators: int
    barter_deals_cancelled: int


def change_asked_on(
    proofs: Sequence[DeliverableProof], drafts: Sequence[ContentDraft]
) -> date | None:
    """The day a change was last asked for, if nothing has come since. Once proof
    has been sent the drafts are behind it."""
    if proofs:
        return fix_asked_on(proofs)
    last = max(drafts, key=lambda draft: draft.round, default=None)
    if last is None or last.status != "changes_requested" or last.answered_at is None:
        return None
    return india_date(last.answered_at)


def is_the_brands(
    memo: DealMemo,
    proofs: Sequence[DeliverableProof],
    drafts: Sequence[ContentDraft],
    at: datetime,
) -> bool:
    """Whether ending this deal at `at` is the brand walking away from work, once
    it is known that there was some (`cancellation_kind`) and that the creator was
    not suspended."""
    history = list(proofs)
    # Ours counts here too: the brand had to wait the same week for it (D-252).
    asked_on = change_asked_on(history, drafts)
    if asked_on is not None and india_date(at) > asked_on + timedelta(days=FIX_DAYS):
        return False
    if any(is_approved(memo, proof, history, at) for proof in history):
        return False
    return not left_undelivered(memo, history, drafts, at)


def of_memo(db: Session, memo: DealMemo, now: datetime) -> bool:
    """The same, asked of one deal before the brand cancels it."""
    proofs, drafts = _work_of(db, [memo.id])
    return is_the_brands(memo, proofs[memo.id], drafts[memo.id], now)


def for_brands(
    db: Session, brand_ids: set[uuid.UUID]
) -> dict[uuid.UUID, BrandCancellations]:
    """Each brand's count. Four queries, and three more once anything was cancelled,
    however many brands or deals."""
    if not brand_ids:
        return {}
    started = _started(db, brand_ids)
    rows = _cancelled(db, brand_ids)
    proofs, drafts = _work_of(db, [memo.id for _, memo, *_ in rows])

    cancelled: dict[uuid.UUID, int] = defaultdict(int)
    barter: dict[uuid.UUID, int] = defaultdict(int)
    creators: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for brand_id, memo, creator_id, campaign_type in rows:
        if memo.cancelled_at is None:  # pragma: no cover - set with the kind
            raise RuntimeError(f"deal {memo.id} was cancelled on no day")
        if memo.cancelled_while_suspended:
            continue
        if not is_the_brands(memo, proofs[memo.id], drafts[memo.id], memo.cancelled_at):
            continue
        if campaign_type == "barter":
            barter[brand_id] += 1
            continue
        cancelled[brand_id] += 1
        creators[brand_id].add(creator_id)
    return {
        brand_id: BrandCancellations(
            deals_cancelled=cancelled[brand_id],
            deals_started=started[brand_id],
            distinct_creators=len(creators[brand_id]),
            barter_deals_cancelled=barter[brand_id],
        )
        for brand_id in brand_ids
    }


def _while_theirs(
    moment: InstrumentedAttribute[datetime | None],
) -> ColumnElement[bool]:
    """Whether it happened while the person who handed the brand over owned it."""
    return and_(
        or_(BrandHandover.owned_from.is_(None), moment > BrandHandover.owned_from),
        moment <= BrandHandover.created_at,
    )


def _with_their_deals[*Ts](query: Select[*Ts], owned: type[Brand]) -> Select[*Ts]:
    """The deals of the brands each brand's present owner has handed over. Not the
    brand's own, if it was handed back: those are counted already."""
    return (
        query.join(
            BrandHandover, BrandHandover.former_owner_account_id == owned.account_id
        )
        .join(Campaign, Campaign.brand_id == BrandHandover.brand_id)
        .join(Application, Application.campaign_id == Campaign.id)
        .join(DealMemo, DealMemo.application_id == Application.id)
        .where(BrandHandover.brand_id != owned.id)
    )


def _started(db: Session, brand_ids: set[uuid.UUID]) -> dict[uuid.UUID, int]:
    """How many deals whose creator had started. An owner's earlier brands count
    with the good deals too, or what follows them would read as all cancelled."""
    found: dict[uuid.UUID, int] = defaultdict(int)
    own = (
        select(Campaign.brand_id, func.count())
        .join(Application, Application.campaign_id == Campaign.id)
        .join(DealMemo, DealMemo.application_id == Application.id)
        .where(
            Campaign.brand_id.in_(brand_ids),
            Campaign.campaign_type != "barter",
            DealMemo.work_started_at.is_not(None),
        )
        .group_by(Campaign.brand_id)
    )
    owned = aliased(Brand)
    # One started under an earlier owner and cancelled by this one is in both
    # numbers, or the count could pass what it is out of.
    carried = (
        _with_their_deals(select(owned.id, func.count(DealMemo.id.distinct())), owned)
        .where(
            owned.id.in_(brand_ids),
            Campaign.campaign_type != "barter",
            DealMemo.work_started_at.is_not(None),
            or_(
                _while_theirs(DealMemo.work_started_at),
                and_(
                    DealMemo.cancellation_kind == CANCELLED_BY_BRAND,
                    _while_theirs(DealMemo.cancelled_at),
                ),
            ),
        )
        .group_by(owned.id)
    )
    for query in (own, carried):
        for brand_id, count in db.execute(query).tuples():
            found[brand_id] += count
    return found


def _cancelled(
    db: Session, brand_ids: set[uuid.UUID]
) -> list[tuple[uuid.UUID, DealMemo, uuid.UUID, str]]:
    """(brand, deal, creator, campaign type) of every deal cancelled by each brand,
    or by its present owner at a brand they have since handed over."""
    own = (
        select(
            Campaign.brand_id, DealMemo, Application.creator_id, Campaign.campaign_type
        )
        .join(Application, Application.campaign_id == Campaign.id)
        .join(DealMemo, DealMemo.application_id == Application.id)
        .where(
            Campaign.brand_id.in_(brand_ids),
            DealMemo.cancellation_kind == CANCELLED_BY_BRAND,
        )
    )
    owned = aliased(Brand)
    carried = _with_their_deals(
        select(owned.id, DealMemo, Application.creator_id, Campaign.campaign_type), owned
    ).where(
        owned.id.in_(brand_ids),
        DealMemo.cancellation_kind == CANCELLED_BY_BRAND,
        _while_theirs(DealMemo.cancelled_at),
    )
    # Its list of deliverables says nothing of who ended the deal.
    bare = lazyload(DealMemo.deliverable_items)
    return [
        row
        for query in (own, carried)
        for row in db.execute(query.options(bare)).tuples()
    ]


def _work_of(
    db: Session, memo_ids: list[uuid.UUID]
) -> tuple[dict[uuid.UUID, list[DeliverableProof]], dict[uuid.UUID, list[ContentDraft]]]:
    """What was sent on each of these deals, oldest first."""
    proofs: dict[uuid.UUID, list[DeliverableProof]] = defaultdict(list)
    drafts: dict[uuid.UUID, list[ContentDraft]] = defaultdict(list)
    if not memo_ids:
        return proofs, drafts
    for proof in db.scalars(
        select(DeliverableProof)
        .where(DeliverableProof.deal_memo_id.in_(memo_ids))
        .order_by(DeliverableProof.created_at, DeliverableProof.id)
    ):
        proofs[proof.deal_memo_id].append(proof)
    for draft in db.scalars(
        select(ContentDraft).where(ContentDraft.deal_memo_id.in_(memo_ids))
    ):
        drafts[draft.deal_memo_id].append(draft)
    return proofs, drafts
