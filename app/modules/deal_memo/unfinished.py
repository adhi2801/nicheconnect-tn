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

No hold needs the other side to end (D-270): each ends on a day of its own, or by
something its holder can do alone. Otherwise a silent or departed creator kept an
honest brand for good, and a brand that never pays kept the creator it owes:

- a brand is let go 90 days after it said it paid, or after the creator's
  account was erased, whichever is first, and, while the creator is here,
  never under a week after it says it sent the rest, whatever they answer. One that never says so stays;
- a creator is let go of a payment not marked sent 14 days after it was due,
  by that date, so that a later "sent" cannot hold them again; and at once of
  a memo that waits on the brand, which ends with their account
  (`departure_service`).

Handing a brand over is not leaving: its new owner is shown every unfinished
deal, whatever its age (`unfinished_by_brand`).
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import india_date
from app.modules.auth.models.account import Account
from app.modules.auth.models.creator import Creator
from app.modules.campaigns.models import Application, Campaign
from app.modules.deal_memo import stage
from app.modules.deal_memo.models import DealMemo, ever_sent
from app.modules.deal_memo.record_models import DealRecordEntry
from app.modules.payment_status.models import SENT_REST, PaymentStatus
from app.modules.payment_status.service import unpaid_date_for

DONE = frozenset({stage.FINISHED, stage.DECLINED, stage.CANCELLED})
# A memo only the brand can move: the creator can neither answer nor end it.
WAITS_ON_BRAND = ("draft", "change_requested")
# Our own figure (D-270): a failed UPI transfer comes back within days and a
# bank complaint reaches the ombudsman after a month, so three are enough to
# say the money never came. The lawyer confirms it.
BRAND_LET_GO_AFTER = timedelta(days=90)
# Never sooner than this after the brand says it sent the rest (D-257).
REST_SETTLES_IN = timedelta(days=7)


@dataclass(frozen=True)
class DeletionHold:
    """One deal holding an account's deletion."""

    memo_id: uuid.UUID
    # The day it lets go though nobody does anything more, or None.
    ends_on: date | None


def deletion_holds(
    db: Session,
    now: datetime,
    *,
    brand_id: uuid.UUID | None = None,
    creator_id: uuid.UUID | None = None,
    leaving: bool = False,
    gone_by: date | None = None,
) -> list[DeletionHold]:
    """The brand's or the creator's deals that hold their deletion, by id.
    A fixed number of queries, however many deals.

    `leaving` says they have already asked. `gone_by` is the day a brand's
    account would go: a hold over by then does not stop it asking today. Nothing
    else is looked at ahead of time.
    """
    statement = (
        select(DealMemo, Account.deleted_at)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Creator, Creator.id == Application.creator_id)
        .join(Account, Account.id == Creator.account_id)
    )
    if brand_id is not None:
        statement = statement.join(
            Campaign, Campaign.id == Application.campaign_id
        ).where(Campaign.brand_id == brand_id)
    elif creator_id is not None:
        statement = statement.where(Application.creator_id == creator_id)
    else:
        return []
    rows = db.execute(statement).tuples().all()
    stages = stage.stages_for(db, [memo for memo, _ in rows], now)
    rests = _rests_sent_on(db, list(stages)) if brand_id is not None else {}
    today = india_date(now)
    found = []
    for memo, creator_left_at in rows:
        at = stages[memo.id]
        if not _holds(at, creator=brand_id is None, leaving=leaving):
            continue
        if brand_id is not None:
            ends_on = _brand_let_go_on(at.payment, rests.get(memo.id), creator_left_at)
            by = max(today, gone_by or today)
        else:
            ends_on, by = _creator_let_go_on(at.payment), today
        argued = at.has_open_dispute and not leaving
        if ends_on is not None and by >= ends_on and not argued:
            continue
        found.append(DeletionHold(memo.id, None if argued else ends_on))
    return sorted(found, key=lambda hold: str(hold.memo_id))


def _rests_sent_on(db: Session, memo_ids: list[uuid.UUID]) -> dict[uuid.UUID, date]:
    """The day the brand last said it sent more, the rest or the money again, for
    each deal where it has.

    From the sealed record: the payment forgets the answer as soon as the creator
    says anything more, and the week is theirs to look in whatever they say.
    """
    return {
        memo_id: india_date(said_at)
        for memo_id, said_at in db.execute(
            select(DealRecordEntry.deal_memo_id, func.max(DealRecordEntry.occurred_at))
            .where(
                DealRecordEntry.deal_memo_id.in_(memo_ids),
                or_(
                    and_(
                        DealRecordEntry.kind == "payment_less_answered",
                        DealRecordEntry.facts["answer"].astext == SENT_REST,
                    ),
                    and_(
                        DealRecordEntry.kind == "payment_sent_again",
                        DealRecordEntry.facts["answer"].astext == "sent_again",
                    ),
                ),
            )
            .group_by(DealRecordEntry.deal_memo_id)
        ).tuples()
    }


def _brand_let_go_on(
    payment: PaymentStatus | None,
    rest_sent_on: date | None,
    creator_left_at: datetime | None,
) -> date | None:
    ends = []
    if payment is not None and payment.marked_paid_at is not None:
        end = india_date(payment.marked_paid_at) + BRAND_LET_GO_AFTER
        if rest_sent_on is not None:
            end = max(end, rest_sent_on + REST_SETTLES_IN)
        ends.append(end)
    if creator_left_at is not None:
        ends.append(india_date(creator_left_at) + BRAND_LET_GO_AFTER)
    return min(ends, default=None)


def _creator_let_go_on(payment: PaymentStatus | None) -> date | None:
    """Only of a payment not marked sent by then; one that was is theirs to answer."""
    if payment is None:
        return None
    unpaid_on = unpaid_date_for(payment.due_on)
    sent_at = payment.marked_paid_at
    if sent_at is not None and india_date(sent_at) < unpaid_on:
        return None
    return unpaid_on


def unfinished_by_brand(
    db: Session, now: datetime, brand_ids: set[uuid.UUID]
) -> dict[uuid.UUID, list[DealMemo]]:
    """Each brand's unfinished deals, whatever their age. The same few queries,
    whatever the number of brands."""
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
        if _unfinished(stages[memo.id]):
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
    """Whether a deal holds this side's deletion, before any date lets it go."""
    if not _unfinished(at, leaving=leaving):
        return False
    if not creator or (at.has_open_dispute and not leaving):
        return True
    # Said not to have come (D-249), or a memo only the brand can move (D-270).
    waits_on_brand = at.stage == stage.DRAFT or (
        at.stage == stage.MEMO_SENT and at.waiting_on == stage.BRAND
    )
    return not (at.not_received or waits_on_brand)


def _unfinished(at: stage.DealStage, *, leaving: bool = False) -> bool:
    if at.has_open_dispute and not leaving:
        return True
    return at.stage not in DONE or at.money_owed


def creators_waiting_on(
    db: Session, now: datetime, brand_id: uuid.UUID
) -> dict[uuid.UUID, int]:
    """Each creator account with a deal unfinished with this brand, and how many.
    None for a creator who has deleted theirs.

    For telling them when the brand changes hands (D-151), so never of a memo
    the brand has not sent them (`ever_sent`). A fixed number
    of queries, however many deals.
    """
    memos = [memo.id for memo in unfinished_by_brand(db, now, {brand_id})[brand_id]]
    if not memos:
        return {}
    waiting: dict[uuid.UUID, int] = {}
    for account_id in db.scalars(
        select(Creator.account_id)
        .select_from(DealMemo)
        .join(Application, Application.id == DealMemo.application_id)
        .join(Creator, Creator.id == Application.creator_id)
        .join(Account, Account.id == Creator.account_id)
        .where(DealMemo.id.in_(memos), ever_sent(), Account.deleted_at.is_(None))
    ):
        waiting[account_id] = waiting.get(account_id, 0) + 1
    return waiting
